"""Portfolio driver for direct-insertion chains (plan-phase9 task A).

The sequential driver (:meth:`fgen.gen.direct_chain.DirectChain.generate` before phase
9) tries the period types of :func:`~fgen.gen.direct_chain.plans` one after another,
each with the whole ``time_limit`` box on the full palette, and stops at the first type
with a period. This driver solves **members** side by side instead: a member is one
period type times one sub-palette **level** of its spec (:func:`levels`), solved by the
unchanged :func:`~fgen.gen.direct_chain.period_for` (the anytime driver, its own whole
deterministic budget) in its own forked process. A period of a sub-palette is a period
of the palette (plan-phase4c A6), so every member answers the same question.

- **Levels** (all from the data, after :func:`fgen.solve.cpsat.undominated`): ``reach``
  = the primary inserter plus the extra inserters whose pickup/drop tiles differ from
  the primary's, the primary pole and belt, no undergrounds; ``no-underground`` = the
  palette without underground belts; ``full`` = the spec as it is (the member the
  sequential driver ran). Equal specs are merged under the fuller name.
- **Winner**: the first period type (in ``plans()`` order: fewest machines) that has a
  period; within it the smallest preset key, every member's period re-ranked on the
  full palette's scale (:func:`fgen.solve.cpsat.palette_scale`); ties go to the fuller
  level, so the ``full`` member's period stays where nothing beats it.
- **Cancellation is decided, not timed**: once type ``i`` has a period, every member of
  a later type is dropped (queued) or killed (running: its process group); the members
  of types ``<= i`` run to their own budgets. The winner therefore depends only on each
  member's own (deterministic) result: the same for any slot count or completion order,
  only the wall clock differs. An optional ``deadline`` (wall seconds) kills what is
  still running and marks the outcome ``wall_capped``.
- **Selection and cross-type rank** (plan-phase9 E1, fields of
  :class:`~fgen.gen.direct_chain.DirectChainParams`): ``period_types`` / ``levels`` /
  ``members`` keep only the named members (:func:`members`; nothing named: every one,
  exactly as above). ``type_rank`` set to a unit preset
  (:data:`fgen.solve.preset.UNIT_PRESETS`) replaces "the first type with a period" by
  "the smallest unit key over every type" (:func:`fgen.solve.preset.unit_metrics`: the
  period terms times ``k``, exact costs, machines); ties go to plans() order, then the
  period key, then the fuller level. Nothing is cancelled for being late; when the
  preset's first term is ``machines``, a member whose unit has more machines than one
  already solved is (it cannot win, so the winner is still decided by results only).
- **Task-level constraints** (plan-phase9 F2): the types :func:`~fgen.gen.direct_chain.
  constrain` rules out before solving (``max_machines``, an area budget below the
  machines' footprint) get no members and a ``task constraint:`` failure line; nothing
  set: every type, as above. An area budget on solved periods is applied inside
  ``period_for`` (plan-phase10 10A: as the CP-SAT drivers' width bound, so every member
  searches within it).
- **Static pruning**: a member :func:`fgen.solve.cpsat.static_refutation` refutes
  (lane capacities, slot count, static belt rows at every height) gets no process; a
  type with capacity problems gets no members (as before).
- **Cores**: ``slots = floor(CORES / cpsat.CORES_PER_MODEL)`` members at a time, each
  with ``cpsat.PROCS = 1`` (no nested pools): members x processes per member x 1.5
  cores <= ``CORES`` (default ``os.cpu_count()``). One slot: the members run one after
  another in this process, same results. A caller that runs several portfolios side by
  side (``fgen compare --procs N``) sets ``CORES`` to its share.
- **First period**: every member reports each period its driver accepts
  (:data:`fgen.solve.cpsat.ON_PERIOD`) through its pipe; the earliest is the
  portfolio's ``first_feasible_s``. The report carries the period itself
  (``Result.seen``, plan-phase9 F1), so a member cancelled or killed later still leaves
  what it had found for the blueprint library; the parent only stores it.

The proof driver (``prove=True``) is not run here: a proof on the full palette is at
least as good as one on any sub-palette, and its own ``PROCS`` processes already fill
the box.
"""

from __future__ import annotations

import contextlib
import math
import os
import pickle
import select
import signal
import struct
import time
from dataclasses import dataclass, field, replace
from typing import Any

from fgen.data.schema import GameData
from fgen.gen.base import Infeasible
from fgen.geom import inserter
from fgen.geom.vec import CARDINALS, Tile
from fgen.solve import cpsat
from fgen.solve import preset as presets
from fgen.solve.period import CycleSpec, Period

ENABLED = True  # DirectChain.generate uses this driver for anytime CP-SAT chains
# cores the portfolio may fill (None: os.cpu_count()); ``FGEN_PORTFOLIO_CORES`` sets it
# for a whole command (a shared box: leave the other jobs their cores)
CORES: int | None = (
    int(os.environ["FGEN_PORTFOLIO_CORES"]) if os.environ.get("FGEN_PORTFOLIO_CORES") else None
)
LEVELS = ("reach", "no-underground", "full")  # start order (smaller models first)
_FRAME = struct.Struct("!I")


def slots(cores: int | None = None) -> int:
    """Members solved at a time: the cores over one CP-SAT model's share (at least 1)."""
    c = cores if cores is not None else CORES if CORES is not None else os.cpu_count() or 1
    return max(1, math.floor(c / cpsat.CORES_PER_MODEL))


def _geometry(gd: GameData, name: str) -> tuple[Any, ...]:
    c0 = Tile(0, 0).center()
    return tuple(
        (inserter.pickup_tile(gd, name, c0, d), inserter.drop_tile(gd, name, c0, d))
        for d in CARDINALS
    )


def levels(spec: CycleSpec, gd: GameData) -> list[tuple[str, CycleSpec]]:
    """The sub-palette levels of ``spec`` in start order (module docstring), equal specs
    merged under the fuller level's name."""
    return [(name, sp) for name, sp, _ in level_covers(spec, gd)]


def level_covers(spec: CycleSpec, gd: GameData) -> list[tuple[str, CycleSpec, tuple[str, ...]]]:
    """:func:`levels` with the level names each kept level stands for (itself and the
    leaner levels merged into it): a selection naming a merged level (``levels``,
    ``members``, plan-phase9 E1) selects the level that has its spec. The last entry is
    always ``full``."""
    und, _ = cpsat.undominated(spec, gd)
    g0 = _geometry(gd, und.inserter)
    reach = tuple(n for n in und.extra_inserters if _geometry(gd, n) != g0)
    cands = [
        (
            "reach",
            replace(spec, extra_inserters=reach, extra_poles=(), extra_belts=(), undergrounds=()),
        ),
        ("no-underground", replace(spec, undergrounds=())),
        ("full", spec),
    ]
    out: list[tuple[str, CycleSpec, tuple[str, ...]]] = []
    for i, (name, sp) in enumerate(cands):
        if any(sp == later for _, later in cands[i + 1 :]):
            continue  # the fuller level has the same spec
        out.append((name, sp, tuple(n for n, s in cands if s == sp)))
    return out


@dataclass(frozen=True)
class Member:
    index: int  # start order
    plan: int  # index into plans()
    level: str
    pl: Any  # ChainPlan with this member's spec
    # the type's full spec (its ``full`` level): the cost scale every level of the type
    # is ranked on, selected or not (None: ``pl.spec``)
    full: CycleSpec | None = field(default=None, compare=False)

    @property
    def name(self) -> str:
        from fgen.gen.direct_chain import _tag

        return f"{_tag(self.pl.spec)} x{self.pl.periods} {self.level}"

    @property
    def type_name(self) -> str:
        """The period type's unique name (:func:`fgen.gen.direct_chain.type_name`)."""
        from fgen.gen.direct_chain import type_name

        return type_name(self.pl)

    @property
    def machines(self) -> int:
        """The unit's machines (the spec's stage counts times the period count)."""
        return self.pl.spec.machines() * self.pl.periods


@dataclass
class Result:
    """One member's outcome. ``status``: ``ok`` / ``infeasible`` / ``refuted`` (static,
    no process) / ``cancelled`` (a period type before it had a period) / ``wall_capped``
    (killed at the deadline)."""

    member: Member
    status: str = "queued"
    reason: str = ""
    period: Period | None = None
    info: dict[str, Any] | None = None
    key: int | None = None
    started_s: float | None = None
    first_s: float | None = None  # portfolio clock: its first period
    wall_s: float | None = None  # its own wall seconds
    det_s: float = 0.0  # CP-SAT deterministic seconds of its solves (0: memoised)
    models: int = 0
    wall_capped: int = 0  # its models stopped by the wall clock (plan-phase9 C3)
    unit: dict[str, Any] | None = None  # E1 type_rank: the unit-level terms
    # F1: every period the member's driver reported, in order (stored, never ranked)
    seen: list[Period] = field(default_factory=list)

    def row(self) -> dict[str, Any]:
        per = self.period
        out = self._row(per)
        if self.unit is not None:  # only under a type_rank (the default row is unchanged)
            out["type"] = self.member.type_name
            out["unit"] = {k: float(v) if k == "cost" else v for k, v in self.unit.items()}
        return out

    def _row(self, per: Period | None) -> dict[str, Any]:
        return {
            "member": self.member.name,
            "plan": self.member.plan,
            "level": self.member.level,
            "status": self.status,
            "reason": self.reason[:200],
            "key": self.key,
            "started_s": self.started_s,
            "first_feasible_s": self.first_s,
            "wall_s": self.wall_s,
            "det_s": round(self.det_s, 3),
            "models": self.models,
            "wall_capped": self.wall_capped,
            "period": None
            if per is None
            else {
                "width": per.width,
                "height": per.height,
                "poles": per.meta["poles"],
                "inserters": per.meta["inserters"],
            },
        }


@dataclass
class Outcome:
    members: list[Result]
    winner: Result | None
    failures: list[str]  # the sequential driver's ``rejected`` lines (types before the winner)
    slots: int
    wall_s: float = 0.0
    first_feasible_s: float | None = None
    wall_capped: bool = False
    extra: dict[str, Any] = field(default_factory=dict)
    # 10G B8: with no winner, ``failures`` led by each type's full name (else empty)
    named_failures: list[str] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        """What the unit's ``period.portfolio`` meta records."""
        return {
            "slots": self.slots,
            "cores": CORES if CORES is not None else os.cpu_count(),
            "wall_s": round(self.wall_s, 3),
            "first_feasible_s": self.first_feasible_s,
            "wall_capped": self.wall_capped,
            "winner": None if self.winner is None else self.winner.member.name,
            "members": [r.row() for r in self.members],
            **self.extra,  # E1: type_rank when one is set (empty by default)
        }


def members(p: Any, gd: GameData) -> tuple[list[Member], list[tuple[int, str]]]:
    """Every (period type, level) of ``p`` in start order, and the types refused for
    capacity (type index, the sequential driver's ``rejected`` line)."""
    from fgen.gen import direct_chain as dc

    out: list[Member] = []
    failures: list[tuple[int, str]] = []
    every = dc.selects_all(p)  # E1: no selection field set -> every type x level
    types = list(enumerate(dc.plans(p, gd))) if every else dc.select_plans(p, gd)
    # F2: the task-level constraints decided before solving (none set: every type, no line)
    types, ruled = dc.constrain(p, gd, types)
    failures.extend(ruled)
    for i, pl in types:
        problems = dc._capacity_problems(pl, p, gd)
        if problems:
            failures.append((i, f"{dc._tag(pl.spec)}: " + "; ".join(problems)))
            continue
        for name, sp, covers in level_covers(pl.spec, gd):
            if every or dc.level_selected(p, pl, covers):
                out.append(Member(len(out), i, name, replace(pl, spec=sp), pl.spec))
    return out, failures


def _send(fd: int, obj: Any) -> None:
    data = pickle.dumps(obj, protocol=pickle.HIGHEST_PROTOCOL)
    buf = memoryview(_FRAME.pack(len(data)) + data)
    while buf:
        n = os.write(fd, buf)
        buf = buf[n:]


def _solve_member(m: Member, p: Any, gd: GameData, report: Any) -> tuple[Any, ...]:
    """``(("ok", period, info) | ("infeasible", reason), new memo entries)``, with the
    anytime driver's periods reported as they come."""
    from fgen.gen import direct_chain as dc

    machines = m.pl.spec.machines()
    old = cpsat.ON_PERIOD
    before = set(dc._SOLVED)

    def hook(per: Period) -> None:
        if per.spec.machines() == machines:  # not a sub-period tiling's smaller spec
            report(per)

    cpsat.ON_PERIOD = hook
    try:
        per, info = dc.period_for(m.pl, p, gd)
        out: tuple[Any, ...] = ("ok", per, info)
    except Infeasible as exc:
        out = ("infeasible", exc.reason)
    finally:
        cpsat.ON_PERIOD = old
    return out, {k: v for k, v in dc._SOLVED.items() if k not in before}


def _child(m: Member, p: Any, gd: GameData, fd: int) -> None:
    cpsat.PROCS = 1
    out, solved = _solve_member(m, p, gd, lambda per: _send(fd, ("period", per)))
    _send(fd, ("done", out, solved))


class _Running:
    def __init__(self, r: Result, pid: int, fd: int) -> None:
        self.r, self.pid, self.fd, self.buf = r, pid, fd, b""


def _kill(run: _Running) -> None:
    for f in (os.killpg, os.kill):
        with contextlib.suppress(ProcessLookupError, PermissionError):
            f(run.pid, signal.SIGKILL)
    os.waitpid(run.pid, 0)
    os.close(run.fd)


def run(
    p: Any,
    gd: GameData,
    *,
    n_slots: int | None = None,
    deadline: float | None = None,
) -> Outcome:
    """Solve ``p``'s members (module docstring); ``n_slots`` overrides :func:`slots`,
    ``deadline`` is a wall cap in seconds (default none: reproducible)."""
    from fgen.gen import direct_chain as dc

    t0 = time.monotonic()
    ms, failures = members(p, gd)
    results = [Result(m) for m in ms]
    k = n_slots if n_slots is not None else slots()
    # one cost scale per type, on its full spec whatever levels are selected (plan-phase10
    # 10E: falling back to the first finished member's palette made later levels KeyError)
    scales: dict[int, presets.Scale] = {}
    first: list[float] = []
    capped = False
    # E1: type_rank "plans" (default) = the first type in plans() order with a period;
    # a unit preset = the smallest unit key over every type (module docstring)
    cross = p.type_rank != "plans"
    machines_first = cross and presets.UNIT_PRESETS[p.type_rank][0] == "machines"

    def now() -> float:
        return round(time.monotonic() - t0, 3)

    def decided() -> int:  # the earliest period type with a period (inf: none yet)
        return min((r.member.plan for r in results if r.status == "ok"), default=math.inf)

    def beaten(r: Result) -> bool:
        """It cannot win whatever it finds (decided by results, not by time)."""
        if not cross:
            return r.member.plan > decided()
        if machines_first:  # a unit with more machines than one already solved
            best = min((x.member.machines for x in results if x.status == "ok"), default=None)
            return best is not None and r.member.machines > best
        return False

    def finish(r: Result, out: tuple[Any, ...], solved: dict[Any, Any]) -> None:
        r.wall_s = round(now() - (r.started_s or 0), 3)
        for res in solved.values():
            r.det_s += res.stats.nodes.get("cp_det_ms", 0) / 1000
            r.models += res.stats.nodes.get("cp_models", 0)
            r.wall_capped += res.stats.nodes.get("cp_wall_capped", 0)
        if out[0] == "ok":
            r.status, r.period, r.info = "ok", out[1], out[2]
            pi = r.member.plan
            if pi not in scales:
                scales[pi] = cpsat.palette_scale(r.member.full or r.member.pl.spec, gd)
            sc = scales[pi]
            mt = presets.metrics(r.period, gd, sc)
            r.period.meta["metrics"] = mt
            r.key = sc.key(p.preset, mt)
            if cross:
                r.unit = presets.unit_metrics(r.period, r.member.pl.periods, gd, sc)
        else:
            r.status, r.reason = "infeasible", out[1]

    def on_period(r: Result, per: Period | None = None) -> None:
        if per is not None:
            r.seen.append(per)
        t = now()
        if r.first_s is None:
            r.first_s = t
        if not first:
            first.append(t)

    def startable(r: Result) -> bool:
        """Not beaten by an earlier type and not refuted statically (checked when its
        turn comes: a cancelled member costs nothing)."""
        if beaten(r):
            r.status = "cancelled"
            return False
        why = cpsat.static_refutation(r.member.pl.spec, gd)
        if why is not None:
            r.status, r.reason = "refuted", why
            return False
        return True

    queue = list(results)
    if k <= 1:
        for r in queue:
            if not startable(r):
                continue
            r.started_s = now()
            finish(r, *_solve_member(r.member, p, gd, lambda per, r=r: on_period(r, per)))
    else:
        running: dict[int, _Running] = {}
        try:
            while queue or running:
                if deadline is not None and time.monotonic() - t0 >= deadline:
                    capped = True
                    for run_ in list(running.values()):
                        _kill(run_)
                        run_.r.status, run_.r.wall_s = "wall_capped", now()
                    running.clear()
                    for r in queue:
                        r.status = "wall_capped"
                    queue.clear()
                    break
                while queue and len(running) < k:
                    r = queue.pop(0)
                    if not startable(r):
                        continue
                    rfd, wfd = os.pipe()
                    pid = os.fork()
                    if pid == 0:  # the member
                        code = 0
                        try:
                            os.setpgid(0, 0)
                            os.close(rfd)
                            _child(r.member, p, gd, wfd)
                        except BaseException:
                            code = 1
                        finally:
                            os._exit(code)
                    os.close(wfd)
                    with contextlib.suppress(ProcessLookupError, PermissionError):
                        os.setpgid(pid, pid)
                    r.status, r.started_s = "running", now()
                    running[rfd] = _Running(r, pid, rfd)
                if not running:
                    continue
                wait = None if deadline is None else max(0.0, deadline - (time.monotonic() - t0))
                ready, _, _ = select.select(list(running), [], [], wait)
                for fd in ready:
                    run_ = running[fd]
                    chunk = os.read(fd, 1 << 20)
                    if chunk:
                        run_.buf += chunk
                        while len(run_.buf) >= _FRAME.size:
                            (n,) = _FRAME.unpack_from(run_.buf)
                            if len(run_.buf) < _FRAME.size + n:
                                break
                            msg = pickle.loads(run_.buf[_FRAME.size : _FRAME.size + n])
                            run_.buf = run_.buf[_FRAME.size + n :]
                            if msg[0] == "period":
                                on_period(run_.r, msg[1] if len(msg) > 1 else None)
                            else:
                                dc._SOLVED.update(msg[2])
                                finish(run_.r, msg[1], msg[2])
                        continue
                    os.waitpid(run_.pid, 0)  # EOF: the member exited
                    os.close(fd)
                    del running[fd]
                    if run_.r.status == "running":
                        run_.r.status, run_.r.reason = "infeasible", "member process died"
                        run_.r.wall_s = round(now() - (run_.r.started_s or 0), 3)
                for fd, run_ in list(running.items()):
                    if beaten(run_.r):
                        _kill(run_)
                        run_.r.status, run_.r.wall_s = "cancelled", now()
                        del running[fd]
        finally:
            for run_ in running.values():
                _kill(run_)
                if run_.r.status == "running":
                    run_.r.status = "cancelled"
    d = decided()
    winner = None
    pref = {name: i for i, name in enumerate(reversed(LEVELS))}  # fuller first
    if cross:
        oks = [r for r in results if r.status == "ok"]
        if oks:  # the unit key over every type; ties: plans() order, then the fuller level
            winner = min(
                oks,
                key=lambda r: (
                    presets.unit_key(p.type_rank, r.unit or {}),
                    r.member.plan,
                    r.key,
                    pref[r.member.level],
                ),
            )
    elif d != math.inf:
        winner = min(
            (r for r in results if r.status == "ok" and r.member.plan == d),
            key=lambda r: (r.key, pref[r.member.level]),
        )
    solved = {r.member.plan for r in results if r.status == "ok"}
    for pi in sorted({r.member.plan for r in results}):
        if cross and pi in solved:
            continue  # a type with a period is no failure line under a type_rank
        if not cross and winner is not None and pi >= winner.member.plan:
            break
        rs = [r for r in results if r.member.plan == pi]
        tag = rs[0].member.name.rsplit(" ", 1)[0]
        if len(rs) == 1:
            failures.append((pi, f"{tag}: {rs[0].reason}"))
        else:
            why = " | ".join(f"{r.member.level}: {r.reason or r.status}" for r in rs)
            failures.append((pi, f"{tag}: {why}"))
    if winner is not None and not cross:
        failures = [f for f in failures if f[0] < winner.member.plan]
    ordered = sorted(failures, key=lambda f: f[0])
    return Outcome(
        results,
        winner,
        [line for _, line in ordered],
        k,
        time.monotonic() - t0,
        first[0] if first else None,
        capped,
        {"type_rank": p.type_rank} if cross else {},
        named_failures=_named(p, gd, ordered) if winner is None else [],
    )


def _named(p: Any, gd: GameData, failures: list[tuple[int, str]]) -> list[str]:
    """The failure lines of a chain with no period at all, each led by its period type's
    full name (:func:`~fgen.gen.direct_chain.type_name`: ``... direct`` / ``... lanes=...``)
    instead of the base name two kinds of :func:`plans` can share (plan-phase10 10G, B8:
    the blind run read two ``1:2:4 x1`` blocks it could not tell apart)."""
    from fgen.gen import direct_chain as dc

    names = {i: dc.type_name(pl) for i, pl in enumerate(dc.plans(p, gd))}
    out = []
    for pi, line in failures:
        head, sep, rest = line.partition(": ")
        full = names.get(pi)
        if sep and full is not None and full != head and full.startswith(head):
            line = f"{full}: {rest}"
        out.append(line)
    return out
