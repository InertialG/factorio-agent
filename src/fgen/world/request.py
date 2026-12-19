"""The request channel (plan-phase12 §3): the planning agent writes
``world/<name>/requests/<NNN>.json``; the outer agent judges every item, executes what it
grants (god power, on the ledger with the request number) and writes
``requests/<NNN>.result.json``; a snapshot closes the round so the planner reads the
world as it now is.

A request file is a JSON list of items, or ``{"items": [...], "note": "..."}``. Every
item has a ``kind``: ``plan`` (dry runs of station specs on a throwaway instance of the
latest snapshot, several specs allowed), ``deploy`` (the station in the live world),
``research`` (queue technologies), ``wait`` (ticks or a Lua condition, faster when nobody
is online), ``snapshot``, ``query`` (queries kept in the result file) or ``other`` (free
text; never executed here — the outer agent does it by hand and records the verdict with
``--grant`` / ``--refuse``). Executors are injectable so the channel is tested without a
game.
"""

from __future__ import annotations

import json
import re
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fgen.data.loader import GameData
from fgen.world.state import World, WorldError, utc_now

KINDS = ("plan", "deploy", "research", "wait", "snapshot", "query", "lua", "other")
VERDICTS = ("granted", "refused", "failed")
REQUESTS_DIR = "requests"
MAX_SPEED = 8.0
DEFAULT_WAIT_TICKS = 36000  # ten game minutes
POLL_S = 1.0
QUEUE_LOW = 1  # refill the research queue when it is down to this many entries


@dataclass
class Item:
    index: int
    kind: str
    body: dict[str, Any]


@dataclass
class Request:
    id: int
    path: Path
    items: list[Item]
    note: str | None = None


@dataclass
class Verdict:
    index: int
    kind: str
    verdict: str
    reason: str | None = None
    result: Any = None
    seconds: float | None = None

    def to_json(self) -> dict[str, Any]:
        d: dict[str, Any] = {"index": self.index, "kind": self.kind, "verdict": self.verdict}
        if self.reason is not None:
            d["reason"] = self.reason
        if self.result is not None:
            d["result"] = self.result
        if self.seconds is not None:
            d["seconds"] = round(self.seconds, 1)
        return d


@dataclass
class Outcome:
    request: int
    verdicts: list[Verdict] = field(default_factory=list)
    snapshot: str | None = None
    tick: int | None = None
    paused: Any = None

    def to_json(self) -> dict[str, Any]:
        return {
            "request": self.request,
            "utc": utc_now(),
            "tick": self.tick,
            "items": [v.to_json() for v in self.verdicts],
            "snapshot": self.snapshot,
            "paused": self.paused,
        }


# ---- files ---------------------------------------------------------------------------------


def requests_dir(w: World) -> Path:
    return w.path / REQUESTS_DIR


def request_path(w: World, rid: int) -> Path:
    return requests_dir(w) / f"{rid:03d}.json"


def result_path(w: World, rid: int) -> Path:
    return requests_dir(w) / f"{rid:03d}.result.json"


_REQ = re.compile(r"^(\d+)\.json$")


def ids(w: World) -> list[int]:
    d = requests_dir(w)
    if not d.exists():
        return []
    return sorted(int(m.group(1)) for p in d.iterdir() if (m := _REQ.match(p.name)))


def next_id(w: World) -> int:
    got = ids(w)
    return (got[-1] + 1) if got else 1


def load(w: World, rid: int) -> Request:
    p = request_path(w, rid)
    if not p.exists():
        raise WorldError(f"world {w.name!r} has no request {rid:03d} ({p})")
    try:
        raw = json.loads(p.read_text())
    except json.JSONDecodeError as exc:
        raise WorldError(f"{p}: not JSON ({exc})") from exc
    note = None
    if isinstance(raw, dict):
        note = raw.get("note")
        raw = raw.get("items")
    if not isinstance(raw, list) or not raw:
        raise WorldError(f"{p}: a request is a non-empty list of items (or {{items: [...]}})")
    items = []
    for k, it in enumerate(raw):
        if not isinstance(it, dict) or "kind" not in it:
            raise WorldError(f"{p}: item {k} has no kind")
        kind = str(it["kind"])
        if kind not in KINDS:
            raise WorldError(f"{p}: item {k} kind {kind!r} not in {KINDS} (use 'other')")
        body = {x: y for x, y in it.items() if x != "kind"}
        if kind == "deploy" and "spec" in body:
            # the spec under its own key, as in a plan's ``specs``: the only way a
            # deploy item can say the spec's own ``kind`` ("labs" / "power", plan-phase15;
            # the item's ``kind`` is "deploy") without planning first and naming the sha
            spec = body.pop("spec")
            if not isinstance(spec, dict):
                raise WorldError(f"{p}: item {k}: `spec` is one spec (an object)")
            body = {**body, **spec}
        items.append(Item(k, kind, body))
    return Request(rid, p, items, note)


def answered(w: World, rid: int) -> dict[str, Any] | None:
    p = result_path(w, rid)
    return json.loads(p.read_text()) if p.exists() else None


def listing(w: World) -> list[dict[str, Any]]:
    """One row per request: id, kinds, whether a result exists and its verdicts."""
    rows = []
    for rid in ids(w):
        try:
            req = load(w, rid)
            kinds = [it.kind for it in req.items]
            bad = None
        except WorldError as exc:
            kinds, bad = [], str(exc)
        res = answered(w, rid)
        rows.append(
            {
                "id": rid,
                "kinds": kinds,
                "error": bad,
                "answered": res is not None,
                "verdicts": [it["verdict"] for it in res["items"]] if res else None,
            }
        )
    return rows


# ---- executors -----------------------------------------------------------------------------

Executor = Callable[[World, GameData, Item], Any]


def _station_kwargs(spec: dict[str, Any]) -> dict[str, Any]:
    """``deploy_station`` keyword arguments from a spec (``plan`` / ``deploy`` item)."""
    from fgen.site.decide import Decisions

    kind = str(spec.get("kind", "station"))
    default = "automation-science-pack"
    if kind == "labs" and spec.get("packs") and not spec.get("product"):
        default = str(next(iter(spec["packs"])))  # a research centre: its first pack
    if kind == "power":  # plan-phase15 §2.4: a plant station is sized in watts
        if spec.get("watts") is None:
            raise WorldError("kind power: give `watts` (what the plant is sized to)")
        from fgen.world import god

        # the record's identity (``deploy_station`` sets the same): the engine, the watts
        spec = {**spec, "product": god.plant_product(), "rate": float(spec["watts"])}
    kw: dict[str, Any] = {
        "product": spec.get("product") or default,
        "rate": float(spec.get("rate", 0.5)),
        "params": spec.get("params"),
        "lab": spec.get("lab"),
        "trigger": bool(spec.get("trigger", False)),
        "station": spec.get("station"),
    }
    if spec.get("queue") is False:  # plan-phase17 §2: do not queue the pack set's research
        kw["queue"] = False
    if spec.get("packs"):
        kw["packs"] = tuple(sorted({*(str(x) for x in spec["packs"]), kw["product"]}))
    for k in ("radius", "margin"):
        if k in spec:
            kw[k] = int(spec[k])
    if "window_s" in spec:
        kw["window_s"] = float(spec["window_s"])
    dec = spec.get("decisions")
    if dec:
        kw["decisions"] = Decisions.load(dec)
    if spec.get("anchors"):  # plan-phase13 §2.1: {material: {spare, reserve}}
        kw["anchors"] = {str(m): dict(a) for m, a in dict(spec["anchors"]).items()}
    if spec.get("buffers"):  # holo 2026-11-11: {material: {grow_to?, bar?}}
        kw["buffers"] = {str(m): dict(b or {}) for m, b in dict(spec["buffers"]).items()}
    if spec.get("mines"):  # holo 2026-11-11: [material, ...] or {material: {share?, axis?, flow?}}
        ms = spec["mines"]
        ms = dict(ms) if isinstance(ms, dict) else dict.fromkeys(ms)
        kw["mines"] = {str(m): dict(v or {}) for m, v in ms.items()}
    if spec.get("blocks"):  # holo 2026-11-11: [material, ...]
        kw["blocks"] = [str(m) for m in spec["blocks"]]
    if spec.get("outlet") is not None:  # plan-phase15 §2.1: {"ports": N} or N
        o = spec["outlet"]
        kw["outlet"] = dict(o) if isinstance(o, dict) else {"ports": o}
    if kind != "station":  # plan-phase15 §2.2: "labs" = a research centre
        kw["kind"] = kind
    if spec.get("near") is not None:  # §2.2: [x, y] the centre stands nearest
        near = spec["near"]
        if not isinstance(near, list | tuple) or len(near) != 2:
            raise WorldError("near: [x, y], the tile a research centre stands nearest")
        kw["near"] = (int(near[0]), int(near[1]))
    if spec.get("watts") is not None:  # §2.4: with kind power
        kw["watts"] = float(spec["watts"])
    return kw


def from_record(body: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """plan-phase14: a spec that names a site record. ``blueprint: SHA`` (§3.2) builds
    the record as it is; ``base: SHA`` with an optional ``release: {units, links}``
    (§3.3) plans on top of it. Either way the record's own spec fills in whatever the
    item leaves out, so the item may be the sha and what changes. Returns the full
    spec and the extra ``deploy_station`` arguments."""
    key = next((k for k in ("blueprint", "base") if body.get(k)), None)
    if key is None:
        if body.get("release") is not None:
            raise WorldError("`release` goes with `base` (the plan to start from)")
        return body, {}
    if body.get("blueprint") and body.get("base"):
        raise WorldError("`blueprint` builds a record as it is, `base` plans on one: not both")
    from fgen.blueprint import siterecord as sr

    try:
        rec = sr.load(str(body[key]))
    except sr.RecordError as exc:
        raise WorldError(str(exc)) from exc
    given = {k: v for k, v in body.items() if k not in ("blueprint", "base", "release")}
    spec = {**rec.summary.get("spec", {}), **given}
    if key == "blueprint":
        if body.get("release") is not None:
            raise WorldError("`release` goes with `base`, not with `blueprint`")
        return spec, {"record": rec}
    rel = body.get("release")
    if rel is not None:
        if not isinstance(rel, dict) or set(rel) - {"units", "links"}:
            raise WorldError('`release` is {"units": [names], "links": [labels]}')
        rel = {k: [str(x) for x in v] for k, v in rel.items()}
    return spec, {"base": rec, "release": rel}


def supplies_of(w: World, spec: dict[str, Any]) -> dict[str, Any]:
    """plan-phase13 §2.1: ``supplies`` ({material: "record#port"}) resolved against the
    world's records (a deployed anchor's spare port) into ``deploy_station``'s
    ``supplies``; empty when the spec has none."""
    from fgen.world import god

    sup = spec.get("supplies")
    if not sup:
        return {}
    return {"supplies": god.resolve_supplies(w, {str(m): str(r) for m, r in dict(sup).items()})}


def delivery_of(w: World, spec: dict[str, Any]) -> dict[str, Any]:
    """plan-phase15 §2.3: ``deliver`` ("record#port", a free input of a deployed unit --
    a research centre's pack port) resolved against the world's records into
    ``deploy_station``'s ``deliver``; empty when the spec has none."""
    from fgen.world import god

    ref = spec.get("deliver")
    if not ref:
        return {}
    product = str(spec.get("product") or "automation-science-pack")
    return {"deliver": god.resolve_delivery(w, str(ref), product)}


def grid_of(
    w: World, spec: dict[str, Any], kw: dict[str, Any], measure: Callable[[Any], Any] | None = None
) -> dict[str, Any]:
    """plan-phase15 §2.4: ``grid`` (a deployed plant's record) and the optional
    ``grid_at`` (a record of that grid whose pole to chain from) resolved against the
    world's records into ``deploy_station``'s ``grid``; ``kw``: the supply and delivery
    ends resolved so far (one of them on the grid makes ``grid_at`` unnecessary). Empty
    when the spec has no ``grid``."""
    from fgen.world import god

    ref = spec.get("grid")
    if not ref:
        if spec.get("grid_at"):
            raise WorldError("`grid_at` goes with `grid` (the plant whose grid is joined)")
        return {}
    ends = [pu for pu, _ in (kw.get("supplies") or {}).values()]
    if kw.get("deliver") is not None:
        ends.append(kw["deliver"][0])
    at = spec.get("grid_at")
    basis = spec.get("grid_basis", "peak")
    if basis not in ("peak", "measured"):
        raise WorldError(f"grid_basis: 'peak' (default) or 'measured', not {basis!r}")
    measured = None
    if basis == "measured":  # scaffold request 023
        if measure is None:
            raise WorldError("grid_basis measured: needs the live world")
        plant = next((r for r in w.records() if r.name == str(ref)), None)
        if plant is None:
            raise WorldError(f"grid: no record {ref!r} in world {w.name!r}")
        measured = measure(plant)
    g = god.resolve_grid(w, str(ref), str(at) if at else None, ends, measured=measured)
    return {"grid": g, **({"grid_measured": measured} if measured else {})}


def resolve_decisions(w: World, spec: dict[str, Any]) -> dict[str, Any]:
    """A ``decisions`` name or path is looked up under ``world/<name>/decisions/`` first
    (the planner's answers), then as given (``config/decisions/...``)."""
    dec = spec.get("decisions")
    if not dec:
        return spec
    cands = [w.path / "decisions" / dec, w.path / "decisions" / f"{dec}.json", Path(dec)]
    for c in cands:
        if c.exists():
            return {**spec, "decisions": str(c)}
    raise WorldError(f"no answer file {dec!r} (looked under {w.path / 'decisions'} and as given)")


def exec_plan(w: World, gd: GameData, item: Item) -> Any:
    """Dry runs on a throwaway instance of the latest snapshot: nothing in the world
    changes; the instance's own ledger and records go to a scratch directory."""
    from fgen.gen.base import Infeasible
    from fgen.site.build import ContractUnmet
    from fgen.world import god, run
    from fgen.world import query as wq

    specs = item.body.get("specs") or [item.body]
    if not isinstance(specs, list) or not specs:
        raise WorldError("plan: 'specs' is a non-empty list of station specs")
    snap = wq.latest_snapshot(w)
    out = []
    with tempfile.TemporaryDirectory() as tmp, run.instance(snap) as srv:
        for k, spec in enumerate(specs):
            scratch = World("plan", Path(tmp) / str(k))
            t0 = time.monotonic()
            try:
                full, how = from_record(spec)
                kw = {
                    **_station_kwargs(resolve_decisions(w, full)),
                    **supplies_of(w, full),
                    **delivery_of(w, full),
                }
                kw.update(grid_of(w, full, kw))
                src = {"world": w.name, "snapshot": snap.name, "by": "plan", "spec": k}
                rep = god.deploy_station(scratch, srv, gd, dry_run=True, source=src, **kw, **how)
                prep = next((e for e in scratch.ledger() if e["act"] == "deploy.prepare"), {})
                out.append(
                    {
                        "spec": spec,
                        "ok": True,
                        "units": rep["units"],
                        "entities": rep["entities"],
                        # a station with labs, or an outlet station (plan-phase15 §2.1)
                        **{k: rep[k] for k in ("labs", "lab_params", "order") if k in rep},
                        **{k: rep[k] for k in ("outlet", "anchors") if rep.get("outlet")},
                        # a research centre (§2.2) and a station that delivers (§2.3)
                        **{
                            k: rep[k]
                            for k in ("kind", "packs", "inputs")
                            if rep.get("kind") and k in rep
                        },
                        **{k: rep[k] for k in ("deliver",) if k in rep},
                        # a plant station and a station on a plant's grid (§2.4)
                        **{k: rep[k] for k in ("watts", "power") if k in rep},
                        "demand": rep["demand"],
                        "recipes": rep["recipes"],
                        "connection": rep.get("connection"),
                        "patches": prep.get("patches"),
                        "cleared": prep.get("cleared"),
                        "render": rep.get("render"),
                        "seconds": round(time.monotonic() - t0, 1),
                        "timing": rep.get("timing"),
                        "blueprint_sha": rep.get("blueprint_sha"),
                        **{k: rep[k] for k in ("base", "pin") if k in rep},
                    }
                )
            except (Infeasible, ContractUnmet, WorldError, ValueError) as exc:
                reason = getattr(exc, "reason", None) or str(exc)
                out.append(
                    {
                        "spec": spec,
                        "ok": False,
                        "error": f"{type(exc).__name__}: {reason}",
                        "seconds": round(time.monotonic() - t0, 1),
                        "timing": getattr(exc, "timing", None),
                        "blueprint_sha": getattr(exc, "blueprint_sha", None),
                        **(getattr(exc, "pin_info", None) or {}),
                        **_failed_placement(exc, gd),
                        **dump_failed_site(w, exc, k),
                    }
                )
    return {"snapshot": str(snap.relative_to(w.path)), "plans": out}


def dump_failed_site(w: World, exc: BaseException, k: int) -> dict[str, Any]:
    """plan-phase13 (beta round 11): the site a routing failure left behind (terrain
    snapshot, placed units, links), pickled under ``work/`` (not in the repository) so
    the outer can rerun ``connect`` on it offline in seconds instead of re-planning for
    half an hour. Returns the path for the result file; nothing when there is no site."""
    import pickle

    site = getattr(exc, "site", None)
    if site is None:
        return {}
    w.workdir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    path = w.workdir / f"failed-site-{stamp}-{k}.pickle"
    with path.open("wb") as fh:
        pickle.dump({"site": site, "link": getattr(exc, "link", None)}, fh)
    return {"site_dump": str(path.relative_to(w.path))}


def _failed_placement(exc: BaseException, gd: GameData) -> dict[str, Any]:
    """What a failed routing attempt leaves behind (``plan_and_connect`` attaches the
    attempt log and the last site): where every unit stood, so the planner can pick
    the next knob instead of guessing."""
    out: dict[str, Any] = {}
    log = getattr(exc, "attempts", None)
    if log is not None:
        out["attempts"] = log
    site = getattr(exc, "site", None)
    if site is not None:
        units = {}
        for u in site.units:
            lo, hi = u.world().layout.bounds(gd)
            units[u.name] = {
                "family": u.unit.meta.get("family"),
                "bounds": [[lo.x, lo.y], [hi.x, hi.y]],
            }
        out["placement"] = units
        where = getattr(exc, "where", None)
        if where is not None:
            out["terrain_at_failure"] = terrain_window(site, gd, where)
    return out


FAILURE_WINDOW = (40, 20)  # half-sizes of the window rendered around a routing failure


def terrain_window(site: Any, gd: GameData, where: Any) -> dict[str, Any]:
    """plan-phase13 (beta round 10): what the map looks like where a route gave up --
    the snapshot's terrain (``~`` water, ``x`` blocked or occupied, ``:`` ore) and the
    placed units inside a window around ``where``, as ASCII with rulers. The planner
    cannot generate chunks itself, so this is its only look at the far terrain."""
    from fgen.geom.vec import Tile
    from fgen.layout.model import Layout
    from fgen.layout.render import to_ascii
    from fgen.terrain.model import background

    hw, hh = FAILURE_WINDOW
    lo, hi = Tile(where.x - hw, where.y - hh), Tile(where.x + hw, where.y + hh)
    inside = [
        p
        for p in site.merged().placements
        if lo.x <= p.position.x <= hi.x + 1 and lo.y <= p.position.y <= hi.y + 1
    ]
    bg = background(site.terrain, None, (lo, hi))
    bg[where] = "?"  # the tile the search got closest to the goal at
    return {
        "where": [where.x, where.y],
        "window": [[lo.x, lo.y], [hi.x, hi.y]],
        "legend": "~ water, x blocked/occupied, : ore, ? where the route gave up, . land",
        "render": to_ascii(Layout(inside), gd, rulers=True, background=bg),
    }


def exec_deploy(w: World, gd: GameData, item: Item) -> Any:
    from fgen.world import god, run

    if item.body.get("kind") == "rail":  # plan-phase16: a shuttle line (fgen.world.rail)
        from fgen.world import rail

        srv = run.connect(w)
        try:
            return rail.deploy(w, srv, gd, item.body, dry_run=bool(item.body.get("dry_run")))
        finally:
            srv.rcon.close()
    body, how = from_record(item.body)
    kw = {
        **_station_kwargs(resolve_decisions(w, body)),
        **supplies_of(w, body),
        **delivery_of(w, body),
    }
    srv = run.connect(w)
    try:
        g = grid_of(w, body, kw, lambda rec: god.measured_draw(srv.rcon, gd, rec))
        measured = g.pop("grid_measured", None)
        kw.update(g)
        if measured is not None:
            w.ledger_append("deploy.grid_basis", basis="measured", **measured)
        src = {"world": w.name, "by": "deploy", "item": item.index}
        rep = god.deploy_station(w, srv, gd, source=src, **kw, **how)
    finally:
        srv.rcon.close()
    rep.pop("technologies", None)
    return rep


def exec_research(w: World, gd: GameData, item: Item) -> Any:
    """``technologies`` by name (trigger prerequisites granted when ``trigger`` is set)
    or every technology a ``product`` alone (or exactly ``packs``) researches. With
    ``until_done`` the item also waits and keeps the queue filled (:func:`_keep_queue`)."""
    from fgen.sim import lua
    from fgen.world import god, run

    srv = run.connect(w)
    try:
        rcon = srv.rcon
        names = item.body.get("technologies")
        if names:
            names = [str(n) for n in names]
            unknown = rcon.lua_json(
                lua.PRELUDE
                + f"local want, miss = {lua.lit(names)}, {{}}\n"
                + "for _, n in ipairs(want) do\n"
                + "  if not F.technologies[n] then miss[#miss+1] = n end end\n"
                + lua.emit("{miss = miss}")
            )["miss"]
            if unknown:
                raise WorldError(f"unknown technologies: {', '.join(unknown)}")
            out: dict[str, Any] = {"technologies": names}
            if item.body.get("trigger"):
                trig = rcon.lua_json(
                    lua.PRELUDE
                    + f"local want, t = {lua.lit(names)}, {{}}\n"
                    + "for _, n in ipairs(want) do local x = F.technologies[n]\n"
                    + "  if x.prototype.research_trigger ~= nil and not x.researched then\n"
                    + "    t[#t+1] = n end end\n"
                    + lua.emit("{t = t}")
                )["t"]
                granted = god.grant_technologies(rcon, trig) if trig else []
                if granted:
                    w.ledger_append(
                        "research.technologies",
                        tick=srv.tick(),
                        granted=granted,
                        god="trigger technologies marked researched",
                    )
                out["granted"] = granted
            rest = [n for n in names if n not in out.get("granted", [])]
            q = god.queue_research(rcon, rest) if rest else {"queued": [], "rejected": []}
            w.ledger_append("research.queue", tick=srv.tick(), **q)
            first = {**out, **q}

            def top() -> tuple[list[str], list[str], Any]:
                left = god.research_state(rcon, rest)["left"]
                added = god.queue_research(rcon, left)["added"] if left else []
                return added, left, None
        else:
            product = item.body.get("product", "automation-science-pack")
            packs = item.body.get("packs")
            want = tuple(sorted({*(str(x) for x in packs), product})) if packs else None
            first = god.research(
                w, srv, gd, product, trigger=bool(item.body.get("trigger")), packs=want
            )

            def top() -> tuple[list[str], list[str], Any]:
                techs = god.pack_technologies(rcon, gd, product, want)
                added = god.queue_research(rcon, god.research_order(techs))["added"]
                return added, [t.name for t in techs], god.outside_prerequisites(rcon, techs)

        if not item.body.get("until_done"):
            return first
        return {**first, "kept": _keep_queue(w, srv, item, top)}
    finally:
        srv.rcon.close()


def _keep_queue(w: World, srv: Any, item: Item, top: Callable[[], Any]) -> dict[str, Any]:
    """``until_done``: let the world run and refill the research queue whenever it is
    down to ``QUEUE_LOW`` entries (the game's queue holds a handful, a pack set has
    dozens), until every technology of the item is researched (``done``), the queue is
    empty with nothing left that the game accepts (``blocked``: ``left`` and what it
    waits on are in the result) or ``max_ticks`` pass. One ``wait`` line for the whole
    stretch, one ``research.queue`` line per refill that added something."""
    from fgen.world import god

    rcon = srv.rcon
    topups: list[dict[str, Any]] = []
    end: dict[str, Any] = {}

    def tend() -> str | None:
        before = god.research_state(rcon)["queue"]
        if len(before) > QUEUE_LOW:
            return None
        added, left, waits = top()
        if added:
            tick = srv.tick()
            topups.append({"tick": tick, "added": added})
            queue = god.research_state(rcon)["queue"]
            w.ledger_append("research.queue", tick=tick, added=added, refused=[], queue=queue)
        end.update(left=left, waits_on=waits)
        if not left:
            return "done"
        # blocked only when the queue was already empty and the game took nothing: a
        # technology finishing between the two reads is seen at the next poll
        return "blocked" if not before and not added else None

    rep = _wait(
        w,
        srv,
        cond=None,
        max_ticks=int(item.body.get("max_ticks", DEFAULT_WAIT_TICKS)),
        speed=item.body.get("speed"),
        tend=tend,
        why="research until_done",
    )
    rep.pop("condition"), rep.pop("met")
    return {**rep, "topups": topups, **end}


def exec_wait(w: World, gd: GameData, item: Item) -> Any:
    """Wait ``ticks`` or until a Lua boolean ``until`` holds (``S``, ``F`` in scope),
    at most ``max_ticks``; ``game.speed`` goes up (``speed``, capped) while nobody is
    online and back to 1 after (plan-phase11 §3). A paused world is resumed first and,
    when nobody is online at the end, paused again (plan-phase13 §2.4; a player online
    is never paused on and never sped up). The ``wait`` line's ``god`` says which of
    these happened; the ``resume`` / ``pause`` lines are written by :mod:`run`."""
    from fgen.world import run

    ticks = item.body.get("ticks")
    cond = item.body.get("until")
    if ticks is None and not cond:
        raise WorldError("wait: give 'ticks' and/or 'until' (a Lua boolean expression)")
    max_ticks = int(item.body.get("max_ticks", ticks if ticks is not None else DEFAULT_WAIT_TICKS))
    srv = run.connect(w)
    try:
        return _wait(w, srv, cond=cond, max_ticks=max_ticks, speed=item.body.get("speed"))
    finally:
        srv.rcon.close()


def _wait(
    w: World,
    srv: Any,
    *,
    cond: str | None,
    max_ticks: int,
    speed: Any = None,
    tend: Callable[[], str | None] | None = None,
    **fields: Any,
) -> dict[str, Any]:
    """The waiting loop of :func:`exec_wait` on an open connection. ``tend`` runs at
    every poll before the condition and ends the wait by returning a reason (kept in
    ``stopped``); ``fields`` go into the ``wait`` ledger line."""
    from fgen.sim import lua
    from fgen.world import probe, run

    speed = min(float(MAX_SPEED if speed is None else speed), MAX_SPEED)
    sped = False
    resumed = paused_after = False
    stopped: str | None = None
    try:
        resumed = run.resume(w, srv, why="wait") is not None
        t0 = srv.tick()
        target = t0 + max_ticks
        online = probe.overview(srv.rcon)["online"]
        if not online and speed > 1.0:
            srv.set_speed(speed)
            sped = True
        met = False
        check = (
            lua.PRELUDE + f"local ok = ({cond})\n" + lua.emit("{ok = ok and true or false}")
            if cond
            else None
        )
        while True:
            t = srv.tick()
            if tend is not None:
                stopped = tend()
                if stopped is not None:
                    break
            if check is not None and srv.rcon.lua_json(check)["ok"]:
                met = True
                break
            if t >= target:
                break
            if sped and probe.overview(srv.rcon)["online"]:
                srv.set_speed(1.0)  # a player arrived: real time from here
                sped = False
            time.sleep(POLL_S)
        t1 = srv.tick()
        if sped:
            srv.set_speed(1.0)
        if not probe.overview(srv.rcon)["online"]:
            paused_after = run.pause(w, srv, why="wait: nobody online") is not None
            t1 = srv.tick()
    finally:
        if sped:
            srv.set_speed(1.0)
    rep = {"from_tick": t0, "to_tick": t1, "ticks": t1 - t0, "condition": cond, "met": met}
    rep |= {"resumed": resumed, "paused_after": paused_after}
    if tend is not None:
        rep["stopped"] = stopped or "max_ticks"
    notes = []
    if resumed:
        notes.append("game.tick_paused false at the start")
    if sped:
        notes.append(f"game.speed {speed:g} while nobody online")
    if paused_after:
        notes.append("game.tick_paused true after (nobody online)")
    god_note = {"god": "; ".join(notes)} if notes else {}
    w.ledger_append("wait", tick=t1, **rep, **fields, **god_note)
    return rep


def exec_snapshot(w: World, gd: GameData, item: Item) -> Any:
    from fgen.world import run

    return {"snapshot": str(run.snapshot(w).relative_to(w.path))}


def exec_query(w: World, gd: GameData, item: Item) -> Any:
    from fgen.world import query as wq

    names = [str(n) for n in item.body.get("names", [])]
    qs = [wq.resolve(n, w) for n in names]
    if item.body.get("lua"):
        qs.append(wq.inline(str(item.body["lua"])))
    if not qs:
        raise WorldError("query: give 'names' and/or 'lua'")
    a = {
        "lane_full": gd.constant("belt_items_per_tile") / gd.constant("belt_lanes"),
        "ticks_per_second": gd.constant("ticks_per_second"),
        **(item.body.get("args") or {}),
    }
    res = wq.run(wq.latest_snapshot(w), qs, a, world=w, by=f"planner:{item.index}")
    return res.to_json()


def exec_lua(w: World, gd: GameData, item: Item) -> Any:
    """plan-phase17 §2.1: a Lua chunk run on the server -- only in a rehearsal (the copy
    ``fgen world do --rehearse`` serves), to check what is downstream of a new part (ore
    in a wagon, a full chest). Never in the live world: that would be god power with no
    rule behind it. What the chunk ``rcon.print``s comes back as ``output``."""
    from fgen.world import rehearse, run

    if not rehearse.is_rehearsal(w):
        raise WorldError("lua items run only in a rehearsal (fgen world do --rehearse)")
    code = item.body.get("lua")
    if not code:
        raise WorldError("lua: give 'lua' (a chunk)")
    srv = run.connect(w)
    try:
        out = srv.rcon.lua(str(code))
        tick = srv.tick()
    finally:
        srv.rcon.close()
    w.ledger_append("lua", by="player", tick=tick, god="rehearsal: lua", bytes=len(str(code)))
    return {"output": out, "tick": tick}


MOVING = ("deploy", "research", "wait", "lua")  # the world is no longer as the snapshot

EXECUTORS: dict[str, Executor] = {
    "plan": exec_plan,
    "deploy": exec_deploy,
    "research": exec_research,
    "wait": exec_wait,
    "snapshot": exec_snapshot,
    "query": exec_query,
    "lua": exec_lua,
}


# ---- judging and applying ------------------------------------------------------------------


def parse_marks(pairs: list[str]) -> dict[int, str]:
    """``K:TEXT`` pairs (``--refuse`` / ``--grant``) to ``{index: text}``."""
    out: dict[int, str] = {}
    for kv in pairs:
        if ":" not in kv:
            raise WorldError(f"want K:TEXT, got {kv!r}")
        k, text = kv.split(":", 1)
        try:
            out[int(k)] = text.strip()
        except ValueError as exc:
            raise WorldError(f"item index must be an integer: {kv!r}") from exc
    return out


def apply(
    w: World,
    gd: GameData,
    rid: int,
    *,
    refuse: dict[int, str] | None = None,
    grant: dict[int, str] | None = None,
    only: set[int] | None = None,
    snapshot_after: bool = True,
    pause_after: bool = True,
    executors: dict[str, Executor] | None = None,
    player: bool = False,
) -> Outcome:
    """Judge and execute request ``rid``. ``player`` (plan-phase16, direct play): the
    one who wrote the items also runs them -- the ledger says ``by: player`` and there is
    no ``judge`` line (``done`` instead); everything else is as in a round.
    ``refuse[k]`` refuses item k with a reason;
    ``grant[k]`` marks an ``other`` item granted with what was done by hand (an ``other``
    without either is an error: the outer agent must decide); ``only`` limits execution
    to those indices (the rest stay unanswered in this result). God lines the executors
    write carry ``request``. The result file is written even when items fail.

    After every item and before the closing snapshot (so the snapshot is the paused
    state), ``pause_after`` pauses the world when nobody is online (plan-phase13 §2.4,
    :func:`pause_if_alone`); the result's
    ``paused`` says what happened (the tick, ``"already"``, who was online, or why it
    could not)."""
    refuse = refuse or {}
    grant = grant or {}
    ex = {**EXECUTORS, **(executors or {})}
    req = load(w, rid)
    if answered(w, rid) is not None:
        raise WorldError(f"request {rid:03d} already has a result ({result_path(w, rid)})")
    for k in (*refuse, *grant, *(only or ())):
        if k >= len(req.items) or k < 0:
            raise WorldError(f"request {rid:03d} has no item {k}")
    for it in req.items:
        undecided = it.kind == "other" and it.index not in refuse and it.index not in grant
        if undecided and (only is None or it.index in only):
            raise WorldError(
                f"item {it.index} is 'other': decide it with --grant {it.index}:TEXT "
                f"or --refuse {it.index}:REASON"
            )
    w.ledger_append(
        "request",
        by="player" if player else f"planner:{rid}",
        file=str(req.path.relative_to(w.path)),
        kinds=[it.kind for it in req.items],
        note=req.note,
    )
    out = Outcome(rid)
    w.extra = {"request": rid}
    w.acting = "player" if player else None
    stopped: int | None = None  # the deploy that failed: the items after it are moot
    # beta round 16: a query reads the latest snapshot, so after items that moved the
    # world (deploy / research / wait) it gets a fresh one first, or it answers from the
    # state before this request; None = no snapshot taken inside this request yet
    moved: bool | None = None
    try:
        for it in req.items:
            if only is not None and it.index not in only:
                continue
            if it.index in refuse:
                out.verdicts.append(Verdict(it.index, it.kind, "refused", refuse[it.index]))
                continue
            if stopped is not None:
                out.verdicts.append(
                    Verdict(
                        it.index,
                        it.kind,
                        "refused",
                        f"not run: the deploy in item {stopped} failed (beta round 14: the "
                        "waits after a failed deploy only burned world time)",
                    )
                )
                continue
            if it.kind == "other":
                out.verdicts.append(Verdict(it.index, it.kind, "granted", grant[it.index]))
                continue
            t0 = time.monotonic()
            try:
                if it.kind == "query" and moved and "snapshot" in ex:
                    snap = ex["snapshot"](w, gd, Item(it.index, "snapshot", {}))
                    out.snapshot = snap.get("snapshot") if isinstance(snap, dict) else str(snap)
                    moved = False
                res = ex[it.kind](w, gd, it)
                v = Verdict(it.index, it.kind, "granted", grant.get(it.index), res)
                if it.kind in MOVING:
                    moved = True
            except Exception as exc:  # every failure goes in the result file
                reason = getattr(exc, "reason", None) or str(exc)
                v = Verdict(it.index, it.kind, "failed", f"{type(exc).__name__}: {reason}")
                if it.kind == "deploy":
                    stopped = it.index
                    # what a failed plan's result carries (world delta, request 004: a
                    # failed deploy left one sentence, so the planner had to plan the
                    # same spec again to see where it broke)
                    v.result = {
                        k: x
                        for k, x in {
                            "ok": False,
                            "error": f"{type(exc).__name__}: {reason}",
                            "suggestions": getattr(exc, "suggestions", None),
                            "blueprint_sha": getattr(exc, "blueprint_sha", None),
                            "failed_link": getattr(exc, "link", None),
                            "timing": getattr(exc, "timing", None),
                            **_failed_placement(exc, gd),
                        }.items()
                        if x is not None
                    }
            v.seconds = time.monotonic() - t0
            out.verdicts.append(v)
        if pause_after:
            try:
                out.paused = pause_if_alone(w, why=f"after request {rid:03d}")
            except Exception as exc:
                out.paused = f"failed: {exc}"
        if snapshot_after and "snapshot" in ex and _needs_snapshot(out) and moved is not False:
            try:
                snap = ex["snapshot"](w, gd, Item(-1, "snapshot", {}))
                out.snapshot = snap.get("snapshot") if isinstance(snap, dict) else str(snap)
            except Exception as exc:
                out.snapshot = f"failed: {exc}"
        elif out.verdicts and out.verdicts[-1].kind == "snapshot" and out.verdicts[-1].result:
            out.snapshot = out.verdicts[-1].result.get("snapshot")
    finally:
        w.extra = {}
        w.acting = None
    out.tick = _last_tick(w)
    w.ledger_append(
        "done" if player else "judge",
        by="player" if player else "outer",
        request=rid,
        verdicts={str(v.index): v.verdict for v in out.verdicts},
        reasons={str(v.index): v.reason for v in out.verdicts if v.reason},
        snapshot=out.snapshot,
    )
    text = json.dumps(out.to_json(), indent=1, sort_keys=True, default=str)
    result_path(w, rid).write_text(text + "\n")
    return out


def do(w: World, gd: GameData, items: Any, **kw: Any) -> tuple[int, Outcome]:
    """plan-phase16: file ``items`` (a request body: a list or ``{note, items}``) as the
    next request and apply it at once as the player. Returns the id and the outcome."""
    rid = next_id(w)
    p = request_path(w, rid)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(items, indent=1, ensure_ascii=False) + "\n")
    try:
        load(w, rid)
    except WorldError:
        p.unlink()
        raise
    return rid, apply(w, gd, rid, player=True, **kw)


def pause_if_alone(w: World, **fields: Any) -> Any:
    """Pause the live world unless someone is online (``probe.overview``'s ``online``).
    Returns the pause tick, ``"already"`` (it was paused; no ledger line) or
    ``{"online": [...]}`` (left running)."""
    from fgen.world import probe, run

    srv = run.connect(w)
    try:
        online = probe.overview(srv.rcon)["online"]
        if online:
            names = list(online.values()) if isinstance(online, dict) else list(online)
            return {"online": names}
        e = run.pause(w, srv, **fields)
    finally:
        srv.rcon.close()
    return "already" if e is None else e["tick"]


def _needs_snapshot(out: Outcome) -> bool:
    """A round that only read or was refused changes nothing; a snapshot is still taken
    (the world moved on) unless the last granted item was itself a snapshot."""
    last = out.verdicts[-1] if out.verdicts else None
    return not (last is not None and last.kind == "snapshot" and last.verdict == "granted")


def _last_tick(w: World) -> int | None:
    for e in reversed(w.ledger()):
        if e.get("tick") is not None:
            return int(e["tick"])
    return None


__all__ = [
    "EXECUTORS",
    "KINDS",
    "VERDICTS",
    "Item",
    "Outcome",
    "Request",
    "Verdict",
    "answered",
    "apply",
    "do",
    "ids",
    "listing",
    "load",
    "next_id",
    "parse_marks",
    "pause_if_alone",
    "request_path",
    "requests_dir",
    "result_path",
]
