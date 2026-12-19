"""Generate every member of a variant set side by side, rank the rows, measure finalists.

Each member runs its family's build exactly as it would alone (the anytime solver's box
is a deterministic budget, so a member's period does not depend on how many members
run beside it; only the wall seconds do), in a forked process when ``procs > 1``.
Inside a worker the proof driver's own process pool is turned off (``cpsat.PROCS =
1``): members are the parallelism, nested pools would oversubscribe the box. A CP-SAT
model takes about 1.5 cores, so ``procs`` of half the cores is the default the CLI uses.

Costs (plan-phase9 task B):

- **Suggestions are off** (``suggest=False``): an infeasible direct chain raises without
  re-solving for a faster belt and a smaller target; the first green-chain table paid
  4-24 minutes per failed member for them. The row still says *why* it failed
  (:func:`classify`): the time box ran out (``time-box``), a model was stopped by the
  wall clock (``wall-clock``, may differ on a rerun), every period type was searched
  out (``proven``), the parameters or contracts rule it out (``rejected`` /
  ``contract`` / ``route``).
- **Every member starts from an empty memo** (``memo=False``, the default): the direct
  chain memoises solved specs per process, so without clearing, a member whose spec an
  earlier member of the same worker solved returns at once, and which members hit
  depends on how members fall on workers. Cleared, every row's wall seconds are its own
  cost and the same at any ``procs``. ``memo=True`` keeps the shared memo (faster when
  many members share a spec); such rows are flagged ``memoised`` and shown ``(memo)``.

A row holds hard metrics only: status (``ok`` / ``infeasible`` / ``error``) and the
reason and failure kind, wall seconds, the predicted throughput and size, the period
(size, poles, inserters, pipes, solver seconds, proven, seconds to the first period,
preset metrics, entities) when the family has one, the blueprint hash, the ASCII render
and the contract.

**Resume**: ``run(previous=...)`` reuses rows of a previous (possibly interrupted) run
whose ``variant`` name and parameter key (:func:`member_key`: parameters + inputs) are
unchanged, and only builds the rest. **Finals**: :func:`measure_finalists` measures the
``k`` best feasible rows after every member is built (never while solving): it rebuilds
each finalist in this process (one at a time, empty memo), checks the blueprint is the
row's, then hands the units to the measurer; a measurement of the same blueprint
already in the row is kept.

:func:`rank` orders the feasible rows by the set's ``rank``: a preset's lexicographic
terms (:data:`fgen.solve.preset.PRESETS`) over the family's metrics (the period
metrics for the direct chain; area, poles, inserters where the family has them), or
``first`` = fewest seconds to the first period, or ``rate`` (plan-phase9 F2) = the
largest predicted product rate first; :func:`frontier` summarises a rate sweep (the
largest feasible rate per constraint set). Ties keep member order.
"""

from __future__ import annotations

import json
import os
import re
import time
from collections.abc import Callable
from typing import Any

from fgen.blueprint import library as blib
from fgen.compare.families import Built, params_json
from fgen.compare.variants import Member, VariantSet, families
from fgen.data.schema import GameData
from fgen.gen.base import CONSTRAINT, OVER_BUDGET, Infeasible
from fgen.gen.sweep import _jsonable
from fgen.solve.preset import PRESETS, UNIT_PRESETS

# plan-phase9 F2: ``rank: "rate"`` = the largest predicted product rate first, ties by
# the ``fewest`` unit preset's terms (``rate`` is the negated throughput: smaller first)
RATE_TERMS = ("rate", "machines", "area", "poles", "inserters")

_WORKER: dict[str, Any] = {}


def member_key(m: Member) -> str:
    """What a resumed row must match besides the name: parameters and inputs."""
    return json.dumps(
        {"params": params_json(m.params), "inputs": _jsonable(dict(m.inputs))}, sort_keys=True
    )


def row_key(row: dict[str, Any]) -> str:
    return json.dumps(
        {"params": row.get("params"), "inputs": row.get("inputs") or {}}, sort_keys=True
    )


_WALL = re.compile(r"cp_wall_capped (\d+)")
# which part names a row with several period types (first match wins): "more time may
# find one" first, then the task constraints (plan-phase9 F2: ``over-budget`` is
# unproven, ``constraint`` provable; a constraint that rules a type out bounds the
# feasibility more than "searched out" does), then the rest
KIND_ORDER = ("wall-clock", "time-box", "over-budget", "constraint", "proven")


def classify(kind: str, reason: str) -> dict[str, Any]:
    """Why an infeasible member failed, from the generator's reason (the direct chain
    joins one reason per period type with ``|``). ``kind`` is the exception's class.
    A part with a task-constraint marker (:data:`fgen.gen.base.CONSTRAINT` /
    :data:`~fgen.gen.base.OVER_BUDGET`, plan-phase9 F2) is ``constraint`` /
    ``over-budget`` whatever else it says."""
    if kind == "ContractUnmet":
        return {"kind": "contract", "parts": ["contract"]}
    if kind == "RouteError":
        return {"kind": "route", "parts": ["route"]}
    parts = []
    for part in reason.split(" | "):
        m = _WALL.search(part)
        if OVER_BUDGET in part:  # plan-phase9 F2: the markers first, never the wording
            parts.append("over-budget")
        elif CONSTRAINT in part:
            parts.append("constraint")
        elif m and int(m.group(1)) > 0:
            parts.append("wall-clock")
        elif "timed out" in part or "unproven" in part:
            parts.append("time-box")
        elif "no period within the search bounds" in part:
            parts.append("proven")
        else:
            parts.append("rejected")
    out = {"kind": _worst(parts), "parts": parts}
    types = by_type(reason, parts)
    if len(types) > 1:  # 10G B8: one entry per period type (a single type adds nothing)
        out["types"] = types
    return out


def _worst(kinds: list[str]) -> str:
    for k in KIND_ORDER:
        if k in kinds:
            return k
    return "rejected"


def by_type(reason: str, parts: list[str]) -> list[dict[str, Any]]:
    """The parts of a direct chain's reason grouped by period type (plan-phase10 10G,
    B8): a part led by a sub-palette level name (``reach: ``, ...) belongs to the type
    before it, any other part starts a type (its name is the text before the first
    ``": "``). Each type: its name, its levels' kinds (empty for a one-member type) and
    its own kind (the order of :data:`KIND_ORDER`)."""
    from fgen.gen.portfolio import LEVELS

    out: list[dict[str, Any]] = []
    for text, kind in zip(reason.split(" | "), parts, strict=True):
        level, sep, rest = text.partition(": ")
        if sep and level in LEVELS and out:
            out[-1]["levels"][level] = kind
            continue
        name, sep, rest = text.partition(": ")
        lv, sep2, _ = rest.partition(": ")
        entry: dict[str, Any] = {"type": name if sep else text, "levels": {}, "kinds": []}
        if sep2 and lv in LEVELS:
            entry["levels"][lv] = kind
        else:
            entry["kinds"].append(kind)
        out.append(entry)
    for e in out:
        ks = [*e.pop("kinds"), *e["levels"].values()]
        e["kind"] = _worst(ks)
    return out


def _clear_memo() -> None:
    from fgen.gen import direct_chain as dc

    dc._SOLVED.clear()


def build_row(
    gd: GameData, vset: VariantSet, m: Member, *, suggest: bool = False, memo: bool = False
) -> tuple[dict[str, Any], Built | None]:
    """One member, in this process: its row and what it built (None when it failed)."""
    row, b, _ = build_row_with(gd, vset, m, suggest=suggest, memo=memo)
    return row, b


def build_row_with(
    gd: GameData,
    vset: VariantSet,
    m: Member,
    *,
    suggest: bool = False,
    memo: bool = False,
    library: bool = False,
) -> tuple[dict[str, Any], Built | None, list[blib.Group]]:
    """:func:`build_row` plus, with ``library``, the member's solutions for the
    blueprint library (plan-phase9 F1): every one its generators offered (the direct
    chain: every member's periods, losers and cancelled ones included), built after the
    row's wall seconds were taken; ``row["library"]`` = how many distinct blueprints."""
    if not library:
        row, b = _build_row(gd, vset, m, suggest=suggest, memo=memo)
        return row, b, []
    fam = families()[vset.family]
    with blib.collecting() as col:
        row, b = _build_row(gd, vset, m, suggest=suggest, memo=memo)
        sha = row.get("blueprint_sha")
        if b is not None and any(s.sha == sha for g in col.groups for s in g.solutions):
            col.claim(m.name, sha)  # what is still pending (the row's unit is claimed)
        elif b is not None:
            col.claim(
                m.name,
                row.get("blueprint_sha"),
                unit=b.unit,
                gd=gd,
                family=fam.name,
                params=solution_params(row),
            )
        else:
            col.pending.clear()
    groups = col.groups
    for g in groups:  # a site's own rows (``case``) belong to this member
        if g.name != m.name:
            g.case, g.name = g.name, m.name
        g.row_sha = row.get("blueprint_sha")
        for s in g.solutions:
            if s.sha == g.row_sha:  # the row's unit: described by the member's parameters
                s.family, s.params, s.chosen = fam.name, solution_params(row), True
    row["library"] = len({s.sha for g in groups for s in g.solutions})
    return row, b, groups


def _build_row(
    gd: GameData, vset: VariantSet, m: Member, *, suggest: bool = False, memo: bool = False
) -> tuple[dict[str, Any], Built | None]:
    fam = families()[vset.family]
    row: dict[str, Any] = {
        "variant": m.name,
        "family": fam.name,
        "params": params_json(m.params),
        "inputs": _jsonable(dict(m.inputs)),
        "overrides": _jsonable(dict(m.overrides)),
        "note": m.note,
        "status": None,
        "wall_s": None,
        "suggest": suggest,
    }
    if not memo:
        _clear_memo()
    t0 = time.monotonic()
    try:
        b = fam.build(m.params, dict(m.inputs), gd, suggest=suggest)
    except Infeasible as exc:
        row.update(
            status="infeasible",
            reason=exc.reason,
            failure=classify(type(exc).__name__, exc.reason),
            suggestions=list(exc.suggestions),
            checks=_jsonable(getattr(exc, "checks", [])),
            wall_s=round(time.monotonic() - t0, 3),
        )
        return row, None
    except Exception as exc:  # a bug in a generator is a row, not the end of the table
        row.update(
            status="error",
            reason=f"{type(exc).__name__}: {exc}",
            wall_s=round(time.monotonic() - t0, 3),
        )
        return row, None
    row["wall_s"] = round(time.monotonic() - t0, 3)
    row["status"] = "ok"
    row.update(fam.describe(b, gd))
    per = row.get("period")
    if per is not None:
        # with the shared memo, a member whose spec another member of the same worker
        # already solved returns at once: its wall seconds say nothing about its cost
        secs = per.get("seconds") or 0.0
        row["memoised"] = bool(secs) and row["wall_s"] < 0.5 * secs
    return row, b


def solution_params(row: dict[str, Any]) -> dict[str, Any]:
    """The parameters the row's unit answers (the library files it under their recipe
    and rate): the member's, except that a maximized rate (plan-phase10 10A) is the
    rate the unit was generated for, not the floor."""
    mr = row.get("max_rate")
    if not mr:
        return row["params"]
    out = {k: v for k, v in row["params"].items() if k != "maximize_rate"}
    out["target_rate"] = mr["rate"]
    return out


def generate_row(gd: GameData, vset: VariantSet, m: Member, **kw: Any) -> dict[str, Any]:
    return build_row(gd, vset, m, **kw)[0]


def portfolio_cores(procs: int, nproc: int | None = None) -> int:
    """Cores one of ``procs`` member processes may give its portfolio driver
    (plan-phase9 task A): members x slots x 1.5 cores stays within the machine."""
    return max(1, (nproc or os.cpu_count() or 1) // max(1, procs))


def _work(task: tuple[int, Member]) -> tuple[int, dict[str, Any]]:
    from fgen.gen import portfolio
    from fgen.solve import cpsat

    cpsat.PROCS = 1  # members are the parallelism
    portfolio.CORES = _WORKER["cores"]  # the portfolio's share of the machine
    i, m = task
    row, _, groups = build_row_with(_WORKER["gd"], _WORKER["vset"], m, **_WORKER["kw"])
    return i, row, groups


def run(
    gd: GameData,
    vset: VariantSet,
    procs: int = 1,
    progress: Callable[[dict[str, Any]], None] | None = None,
    only: set[str] | None = None,
    *,
    suggest: bool = False,
    memo: bool = False,
    previous: list[dict[str, Any]] | None = None,
    built: dict[str, Built] | None = None,
    solutions: list[blib.Group] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """All members of ``vset`` -> ``(rows in member order, meta)``. ``progress`` is
    called with each row as it finishes (parallel: in completion order). ``previous``
    rows matching a member's name and key are reused (resume). ``built``, when given,
    receives what each member built (in-process runs only: ``procs <= 1``).
    ``solutions``, when given, receives every member's solution groups for the
    blueprint library (resumed rows add none)."""
    members = [m for m in vset.members() if only is None or m.name in only]
    if only is not None and len(members) < len(only):
        missing = sorted(only - {m.name for m in members})
        raise ValueError(f"{vset.name}: no variant named {missing}")
    prev = {(r["variant"], row_key(r)): r for r in previous or [] if r.get("status")}
    meta: dict[str, Any] = {
        "set": vset.name,
        "family": vset.family,
        "rank": vset.rank,
        "procs": max(1, procs),
        "nproc": os.cpu_count(),
        "load_before": _load(),
        "members": len(members),
        "suggest": suggest,
        "memo": memo,
    }
    t0 = time.monotonic()
    rows: list[dict[str, Any] | None] = [None] * len(members)
    todo: list[tuple[int, Member]] = []
    for i, m in enumerate(members):
        old = prev.get((m.name, member_key(m)))
        if old is not None:
            rows[i] = {**old, "resumed": True}
        else:
            todo.append((i, m))
    meta["resumed"] = len(members) - len(todo)
    kw = {"suggest": suggest, "memo": memo, "library": solutions is not None}
    if procs <= 1 or len(todo) <= 1:
        for i, m in todo:
            row, b, groups = build_row_with(gd, vset, m, **kw)
            if solutions is not None:
                solutions.extend(groups)
            rows[i] = row
            if built is not None and b is not None:
                built[m.name] = b
            if progress:
                progress(row)
    else:
        import multiprocessing as mp

        workers = min(procs, len(todo))
        meta["portfolio_cores"] = portfolio_cores(workers)
        _WORKER.update(gd=gd, vset=vset, kw=kw, cores=meta["portfolio_cores"])
        with mp.get_context("fork").Pool(workers) as pool:
            for i, row, groups in pool.imap_unordered(_work, todo, chunksize=1):
                if solutions is not None:
                    solutions.extend(groups)
                rows[i] = row
                if progress:
                    progress(row)
    meta["wall_s"] = round(time.monotonic() - t0, 3)
    meta["load_after"] = _load()
    out = [r for r in rows if r is not None]
    finish(out, vset, meta)
    return out, meta


def finish(rows: list[dict[str, Any]], vset: VariantSet, meta: dict[str, Any]) -> None:
    """Keys, ranks and the winner (again after a ``--rank`` change or a measurement)."""
    for r in rows:
        r["key"] = rank_key(r, vset.rank, vset.family)
        r.pop("rank", None)
    ranked = rank(rows, vset.rank, vset.family)
    for pos, r in enumerate(ranked, 1):
        r["rank"] = pos
    meta["winner"] = ranked[0]["variant"] if ranked else None
    fr = frontier(rows)  # F2: a rate sweep's largest feasible rate per constraint set
    if fr:
        meta["frontier"] = fr
    else:
        meta.pop("frontier", None)


def library_rerank(
    vset: VariantSet,
    rows: list[dict[str, Any]],
    old: blib.Library | None,
    new: blib.Library | None,
    gd: GameData,
) -> list[dict[str, Any]]:
    """plan-phase9 F2, "re-rank old solutions vs re-solve": per row, the best of
    ``old``'s solutions of the row's question (family, recipe, rate; ``rate`` rank:
    across rates) that meet the row's constraints, by the set's rank over the library's
    unit metrics (no solving), beside the row's own unit keyed the same way (its entry
    in ``new``, the library after this run). Cells stay None where there is nothing (no
    library, no earlier solution, an infeasible row, the ``first`` rank)."""
    how = vset.rank if vset.rank in (*UNIT_PRESETS, "rate") else None
    out = []
    for r in rows:
        cell: dict[str, Any] = {"variant": r["variant"]}
        out.append(cell)
        if how is None:
            continue
        params = r.get("params") or {}
        recipe, rate = blib.question(params)
        c = blib.Constraints.of(params)
        q = (vset.family, recipe, "*" if how == "rate" else rate)
        if old is not None:
            ranked = old.rerank(how, vset.family, recipe, c, gd).get(q, [])
            cell.update(old_n=len(ranked), excluded=old.excluded.get(q, 0))
            if ranked:
                cell.update(old_key=ranked[0][0], old_sha=ranked[0][1]["sha"])
        e = new.entries.get(r.get("blueprint_sha") or "") if new is not None else None
        if e is not None:
            cell.update(new_key=blib.entry_key(e, how), new_sha=e["sha"])
        cell["verdict"] = _verdict(cell, r)
    return out


def _verdict(cell: dict[str, Any], row: dict[str, Any]) -> str | None:
    o, n = cell.get("old_key"), cell.get("new_key")
    if o is None and n is None:
        return None
    if o is None:
        return "no earlier solution"
    if n is None:
        return "an earlier solution meets it; " + (
            "the re-solve failed" if row.get("status") != "ok" else "the row is not in the library"
        )
    if cell.get("old_sha") == cell.get("new_sha"):
        return "same unit"
    return "old better" if o < n else "re-solve better" if n < o else "tie (other unit)"


# failure kinds that prove a member infeasible (not "more time may find one"): a larger
# rate failing only for these makes the sweep's largest feasible rate exact
PROVEN_KINDS = frozenset({"constraint", "proven", "rejected", "contract"})


def frontier(rows: list[dict[str, Any]], axis: str = "target_rate") -> list[dict[str, Any]]:
    """plan-phase9 F2, the rate as the objective: rows whose parameters and inputs agree
    except ``axis`` form a group (one constraint set); for every group with two or more
    values of ``axis``: the values tried, the feasible ones, the largest feasible value
    (``max_feasible``) with its variant and predicted throughput, the failure kind of
    every larger value tried, and how far to trust the maximum: ``exact`` (every larger
    value failed provably: :data:`PROVEN_KINDS`), ``lower bound`` (a larger value failed
    for want of time or unproven), ``largest tried`` (nothing larger was tried).
    ``monotone`` is False when a smaller value failed while a larger one is feasible."""
    groups: dict[str, list[tuple[float, dict[str, Any]]]] = {}
    for r in rows:
        params = dict(r.get("params") or {})
        if axis not in params:
            continue
        x = params.pop(axis)
        key = json.dumps({"params": params, "inputs": r.get("inputs") or {}}, sort_keys=True)
        groups.setdefault(key, []).append((x, r))
    out = []
    for items in groups.values():
        if len({x for x, _ in items}) < 2:
            continue
        items.sort(key=lambda it: it[0])
        ok = [(x, r) for x, r in items if r.get("status") == "ok"]
        over = {k: v for k, v in (items[0][1].get("overrides") or {}).items() if k != axis}
        label = ", ".join(f"{k}={json.dumps(v, sort_keys=True)}" for k, v in sorted(over.items()))
        best = max(ok, key=lambda it: it[0]) if ok else None
        top = best[0] if best else None
        above = [
            {
                "value": x,
                "variant": r["variant"],
                "status": r.get("status"),
                "kind": (r.get("failure") or {}).get("kind"),
            }
            for x, r in items
            if r.get("status") != "ok" and (top is None or x > top)
        ]
        if top is not None and not above:
            bound = "largest tried"
        elif above and all(a["kind"] in PROVEN_KINDS for a in above):
            bound = "exact"
        else:
            bound = "lower bound"
        out.append(
            {
                "group": label or "(base)",
                "axis": axis,
                "tried": [x for x, _ in items],
                "feasible": [x for x, _ in ok],
                "max_feasible": top,
                "variant": best[1]["variant"] if best else None,
                "throughput": (best[1].get("predicted") or {}).get("throughput") if best else None,
                "above": above,
                "bound": bound if top is not None else "none feasible",
                "monotone": all(
                    r.get("status") == "ok" for x, r in items if top is not None and x < top
                ),
            }
        )
    return out


def carry_measured(rows: list[dict[str, Any]], old: list[dict[str, Any]]) -> int:
    """Keep an earlier table's measurement on a row whose blueprint is unchanged (as the
    characterization sweeps do). Returns how many were kept."""
    by_sha = {
        r["measured"]["blueprint_sha"]: r["measured"]
        for r in old
        if r.get("measured") and r["measured"].get("blueprint_sha")
    }
    n = 0
    for r in rows:
        sha = r.get("blueprint_sha")
        if not r.get("measured") and sha and sha in by_sha:
            r["measured"] = by_sha[sha]
            n += 1
    return n


def finalists(rows: list[dict[str, Any]], k: int) -> list[dict[str, Any]]:
    """The ``k`` best feasible rows (by their ``rank``)."""
    ok = sorted((r for r in rows if r.get("rank")), key=lambda r: r["rank"])
    return ok[: max(0, k)]


type Measure = Callable[[Member, Built], dict[str, Any]]


def measure_finalists(
    gd: GameData,
    vset: VariantSet,
    rows: list[dict[str, Any]],
    k: int,
    open_measure: Callable[[], Any],
    *,
    built: dict[str, Built] | None = None,
    progress: Callable[[str], None] | None = None,
) -> list[str]:
    """Measure the ``k`` best feasible rows (the ladder's last, dearest rung). Every
    finalist is rebuilt here first (unless ``built`` holds it, or the row already has a
    measurement of its blueprint), one at a time with an empty memo, and checked
    against the row's ``blueprint_sha``; only then is ``open_measure()`` entered (a
    context manager yielding ``measure(member, built) -> dict``, i.e. the server), so
    no solving runs beside a measurement. Returns the names measured."""
    fam = families()[vset.family]
    by_name = {m.name: m for m in vset.members()}
    todo: list[tuple[dict[str, Any], Member, Built]] = []
    for r in finalists(rows, k):
        m = by_name.get(r["variant"])
        if m is None:
            continue
        old = r.get("measured") or {}
        if old.get("blueprint_sha") and old["blueprint_sha"] == r.get("blueprint_sha"):
            continue  # already measured, same unit
        b = (built or {}).get(m.name)
        if b is None:
            row, b = build_row(gd, vset, m)
            if b is None or row.get("blueprint_sha") != r.get("blueprint_sha"):
                r["measure_error"] = (
                    "rebuilding the finalist gave another unit "
                    f"({row.get('blueprint_sha') or row.get('status')} != {r.get('blueprint_sha')})"
                )
                if b is None:
                    continue
        todo.append((r, m, b))
    done: list[str] = []
    if not todo:
        return done
    with open_measure() as measure:
        for r, m, b in todo:
            if progress:
                progress(f"measuring {m.name}")
            try:
                got = dict(measure(m, b))
            except Exception as exc:  # a harness that cannot be wired: record, go on
                r["measure_error"] = f"{type(exc).__name__}: {exc}"
                continue
            from fgen.data.runtime import RuntimeState
            from fgen.gen.sweep import blueprint_sha

            got["blueprint_sha"] = blueprint_sha(b.unit, gd)
            if got.get("runtime") is not None:
                pr = fam.predict(b, gd, RuntimeState.from_json(got["runtime"]))
                got["predicted_throughput"] = pr.get("throughput")
            got["measured_rate"] = fam.measured_rate(got)
            r["measured"] = _jsonable(got)
            done.append(m.name)
    return done


def rank_key(row: dict[str, Any], how: str, family: str | None = None) -> list[Any] | None:
    """The comparable key of a feasible row under ``how`` (None when not feasible)."""
    if row.get("status") != "ok":
        return None
    per = row.get("period") or {}
    if how == "first":
        ff = per.get("first_feasible_s")
        return [ff if ff is not None else row.get("wall_s")]
    fam = families()[family or row.get("family") or "direct-chain"]
    if how == "rate":  # F2: the product rate as the objective, then the fewest terms
        tp = (row.get("predicted") or {}).get("throughput")
        metrics = {**fam.unit_metrics(row), "rate": None if tp is None else -tp}
        return [metrics.get(t) if metrics.get(t) is not None else float("inf") for t in RATE_TERMS]
    if how in PRESETS:
        metrics, terms = fam.metrics(row), PRESETS[how]
    else:  # a unit preset (``fewest``): machines and the unit's terms (plan-phase9 E1)
        metrics, terms = fam.unit_metrics(row), UNIT_PRESETS[how]
    return [metrics.get(t) if metrics.get(t) is not None else float("inf") for t in terms]


def rank(rows: list[dict[str, Any]], how: str, family: str | None = None) -> list[dict[str, Any]]:
    """Feasible rows, best first; ties keep their order."""
    ok = [r for r in rows if r.get("status") == "ok"]
    return sorted(ok, key=lambda r: rank_key(r, how, family) or [])


def _load() -> float | None:
    try:
        return round(os.getloadavg()[0], 2)
    except (AttributeError, OSError):
        return None


__all__ = [
    "build_row",
    "build_row_with",
    "carry_measured",
    "classify",
    "finalists",
    "finish",
    "frontier",
    "generate_row",
    "library_rerank",
    "measure_finalists",
    "member_key",
    "rank",
    "rank_key",
    "run",
]
