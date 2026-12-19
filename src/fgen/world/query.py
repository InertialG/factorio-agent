"""Questions to a snapshot (plan-phase11 §9): the planning agent reads the world as a
save, never the live server. Each query is a piece of Lua that returns a table; it runs
on a throwaway instance of a snapshot (``fgen.world.run.instance``), where whatever it
does dies with the instance, so nothing here needs a whitelist. Queries are files
(``world/<name>/queries/<q>.lua`` written by the planner, ``config/queries/<q>.lua`` the
repo's starters) or inline code. Only names and ``defines`` appear in the Lua shipped
here; engine constants a query needs come in through ``ARGS`` from the seed data.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fgen.sim import lua
from fgen.sim.rcon import LuaError, RconClient
from fgen.sim.server import REPO_CONFIG
from fgen.world.state import World, WorldError

STARTER_DIR = Path(REPO_CONFIG) / "queries"
DEFAULT_MAX_BYTES = 256 * 1024


@dataclass(frozen=True)
class Query:
    name: str  # what the ledger and the output call it
    code: str  # Lua returning a table (a scalar is wrapped as {value=...})
    source: str | None = None  # file it came from, None for inline code


@dataclass
class Answer:
    name: str
    tick: int
    ms: int
    bytes: int
    result: Any = None
    error: str | None = None

    def to_json(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "name": self.name,
            "tick": self.tick,
            "ms": self.ms,
            "bytes": self.bytes,
        }
        if self.error is not None:
            d["error"] = self.error
        else:
            d["result"] = self.result
        return d


@dataclass
class Run:
    snapshot: Path
    answers: list[Answer] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return all(a.error is None for a in self.answers)

    def to_json(self) -> dict[str, Any]:
        return {"snapshot": str(self.snapshot), "answers": [a.to_json() for a in self.answers]}


# ---- finding queries -----------------------------------------------------------------------


def query_dirs(w: World | None) -> list[Path]:
    """Where a query name is looked up: the world's own queries first, then the starters."""
    dirs = [w.path / "queries"] if w is not None else []
    return [*dirs, STARTER_DIR]


def resolve(spec: str, w: World | None = None) -> Query:
    """``spec`` is a query name (``<dir>/<spec>.lua`` in :func:`query_dirs`) or a path to a
    ``.lua`` file."""
    p = Path(spec)
    if spec.endswith(".lua") and p.exists():
        return Query(p.stem, p.read_text(), str(p))
    for d in query_dirs(w):
        f = d / f"{spec}.lua"
        if f.exists():
            return Query(spec, f.read_text(), str(f))
    where = ", ".join(str(d) for d in query_dirs(w))
    raise WorldError(f"no query {spec!r} (looked in {where}; a .lua path also works)")


def inline(code: str, name: str = "inline") -> Query:
    return Query(name, code)


def available(w: World | None = None) -> list[tuple[str, Path]]:
    """``(name, file)`` of every query a name resolves to (the world's shadow the starters)."""
    seen: dict[str, Path] = {}
    for d in query_dirs(w):
        if d.exists():
            for f in sorted(d.glob("*.lua")):
                seen.setdefault(f.stem, f)
    return sorted(seen.items())


def describe(q: Query) -> str:
    """The leading comment block of a query: what it answers and which ARGS it reads."""
    lines = []
    for ln in q.code.splitlines():
        if ln.startswith("--"):
            lines.append(ln[2:].strip())
        elif ln.strip():
            break
    return "\n".join(lines)


# ---- running -------------------------------------------------------------------------------


def wrap(q: Query, args: dict[str, Any]) -> str:
    """The Lua actually sent: prelude (``S``, ``F``), ``ARGS``, the query as a function,
    its return printed as JSON (a non-table return is wrapped as ``{value=...}``)."""
    return (
        lua.PRELUDE
        + f"local ARGS = {lua.lit(args)}\n"
        + "local function query()\n"
        + q.code
        + "\nend\n"
        + "local v = query()\n"
        + 'if type(v) ~= "table" then v = {value = v} end\n'
        + lua.emit("v")
    )


def ask(
    rcon: RconClient, q: Query, args: dict[str, Any], max_bytes: int = DEFAULT_MAX_BYTES
) -> Answer:
    """Run one query on a connected instance."""
    tick = int(rcon.lua_json(lua.emit("{t=game.tick}"))["t"])
    t0 = time.monotonic()
    try:
        out = rcon.lua(wrap(q, args)).strip()
    except LuaError as e:
        return Answer(q.name, tick, _ms(t0), 0, error=f"lua: {e.args[0]}")
    n = len(out.encode("utf-8"))
    if n > max_bytes:
        return Answer(
            q.name, tick, _ms(t0), n, error=f"output {n} bytes > {max_bytes}; aggregate in Lua"
        )
    if not out:
        return Answer(q.name, tick, _ms(t0), 0, error="the query printed nothing")
    try:
        result = json.loads(out.splitlines()[-1])
    except json.JSONDecodeError as e:
        return Answer(q.name, tick, _ms(t0), n, error=f"not JSON: {e}")
    return Answer(q.name, tick, _ms(t0), n, result=result)


def _ms(t0: float) -> int:
    return int((time.monotonic() - t0) * 1000)


def run(
    snapshot: Path,
    queries: list[Query],
    args: dict[str, Any] | None = None,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
    world: World | None = None,
    by: str = "planner",
) -> Run:
    """Open ``snapshot`` on a throwaway instance, ask every query, close it. With
    ``world`` one ``query`` line goes on its ledger (what was asked of which snapshot; not
    god power: nothing in the world changed)."""
    from fgen.world import run as wr

    res = Run(snapshot)
    with wr.instance(snapshot) as srv:
        for q in queries:
            res.answers.append(ask(srv.rcon, q, dict(args or {}), max_bytes))
    if world is not None:
        world.ledger_append(
            "query",
            by=by,
            snapshot=_rel(snapshot, world),
            queries=[q.name for q in queries],
            tick=res.answers[0].tick if res.answers else None,
            bytes=sum(a.bytes for a in res.answers),
            errors=[a.name for a in res.answers if a.error is not None],
        )
    return res


def _rel(p: Path, w: World) -> str:
    try:
        return str(p.resolve().relative_to(w.path.resolve()))
    except ValueError:
        return str(p)


def latest_snapshot(w: World) -> Path:
    files = sorted(w.snapshots.glob("*.zip")) if w.snapshots.exists() else []
    if not files:
        raise WorldError(
            f"world {w.name!r} has no snapshot yet: run `fgen world snapshot {w.name}`"
        )
    return files[-1]


def parse_args(pairs: list[str]) -> dict[str, Any]:
    """``k=v`` pairs for ``ARGS``; values that parse as JSON (numbers, true, lists) are
    passed as such, the rest as strings."""
    out: dict[str, Any] = {}
    for kv in pairs:
        if "=" not in kv:
            raise WorldError(f"--arg wants k=v, got {kv!r}")
        k, v = kv.split("=", 1)
        try:
            out[k] = json.loads(v)
        except json.JSONDecodeError:
            out[k] = v
    return out


__all__ = [
    "DEFAULT_MAX_BYTES",
    "STARTER_DIR",
    "Answer",
    "Query",
    "Run",
    "ask",
    "available",
    "describe",
    "inline",
    "latest_snapshot",
    "parse_args",
    "query_dirs",
    "resolve",
    "run",
    "wrap",
]
