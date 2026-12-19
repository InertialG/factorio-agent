"""The direct chain's recipe-level question (plan-phase9 E1): candidates and facts.

:func:`fgen.gen.direct_chain.plans` decides which period types exist (ratio, split into
``k`` equal periods, direct insertion or lanes); which of them deserve a member is a
judgment, and its input is this file's output, written by ``fgen ask chain`` like the
site's questions (``fgen ask site``). It gives **candidates and facts, no preference**:

- the palette (every inserter with its reach and throughput, poles, belts with their
  lane capacity, undergrounds) and its sub-palette levels
  (:func:`fgen.gen.portfolio.level_covers`);
- per period type (in plans() order, the default's tie order: fewest machines, direct
  before lanes, closer to the exact ratio): its name (what ``period_types`` /
  ``members`` take), machines per period, period count ``k``, unit machines and rate,
  surplus over the target, every belt material's share of one lane (and of a full
  belt) of each palette belt, every intermediate's supply and demand and, on a lane,
  its share of one lane per period;
- **reach**: the shortest inserter reach (tiles from the inserter to its farthest
  pickup or drop tile) whose inserters, with no underground belts, are not refuted by
  the static checks :func:`fgen.solve.cpsat.static_refutation` makes (lane capacities,
  inserter slots, the static belt rows at every height: an exact relaxation, so a
  refuted spec has no period within its bounds). It is a lower bound on the reach a
  period without undergrounds needs; with undergrounds (or fluids) rows are not whole
  and nothing is refuted;
- each static refutation has a deterministic budget (:data:`STATIC_BUDGET` belt-row
  assignments, a count known before it runs, plan-phase10 10E): over it the rows are
  checked only up to the heights the budget covers, and a spec refuted there is marked
  ``unproven`` (on its level, or per reach), never refuted;
- **excluded** types, only for provable reasons: a material's rate exceeds one belt of
  the fastest palette tier (``throughput``, the check the drivers make before solving),
  or every sub-palette level is statically refuted (``static``).
"""

from __future__ import annotations

import inspect
from dataclasses import replace
from typing import Any

from fgen.data.schema import GameData
from fgen.gen import direct_chain as dc
from fgen.gen import throughput as tp
from fgen.gen.base import Infeasible
from fgen.gen.sweep import _jsonable
from fgen.geom import belt as beltgeom
from fgen.geom import inserter
from fgen.geom.vec import CARDINALS, Tile
from fgen.solve import cpsat
from fgen.solve.period import CycleSpec, flows
from fgen.solve.preset import UNIT_PRESETS

FORMAT = "fgen-chain-question/1"


def reach(gd: GameData, name: str) -> int:
    """Tiles from an inserter to its farthest pickup or drop tile (any direction)."""
    c0 = Tile(0, 0).center()
    out = 0
    for d in CARDINALS:
        for t in (inserter.pickup_tile(gd, name, c0, d), inserter.drop_tile(gd, name, c0, d)):
            out = max(out, abs(t.x), abs(t.y))
    return out


def _bounds() -> dict[str, int]:
    sig = inspect.signature(cpsat.static_refutation).parameters
    return {k: sig[k].default for k in ("max_width", "max_height")}


def _shares(rate: float, belts: tuple[str, ...], gd: GameData) -> dict[str, float]:
    return {b: round(rate / tp.belt_lane_capacity(gd, b), 6) for b in belts}


# plan-phase10 10E: the static belt rows enumerate every assignment of a skeleton's belts
# to rows (permutations of h rows), so their cost is a count known before running; one
# refutation may enumerate at most this many (about 2 million a second on one core: 16 s
# at most). Above it only the heights within the budget are checked, and a spec they
# refute is "unproven", never refuted. Green 0.5 without belt circuits: 232 skeletons of
# up to 8 belts, 5e9 assignments for one spec (unfinished after 30 min) -> 205 s; with
# belt circuits the largest spec is 3.1e7, so every answer there stays exact (10-fixes)
STATIC_BUDGET = 32_000_000

# per process: specs repeat; (refuted, unproven)
_REFUTED: dict[tuple[CycleSpec, int, int], tuple[str | None, str | None]] = {}


def static_cost(spec: CycleSpec, gd: GameData) -> list[tuple[int, int]]:
    """``(height, belt-row assignments up to it)`` of :func:`fgen.solve.cpsat.
    static_refutation`'s row check, heights up: every (height, skeleton) pair within its
    width bound costs the permutations of its belts over the rows. Empty when rows are
    not checked (fluids, underground belts) or no skeleton is left."""
    from math import perm

    from fgen.solve.period import belt_sets, input_lanes_ok

    b = _bounds()
    und, _ = cpsat.undominated(spec, gd)
    ctx = cpsat._Ctx(und, gd, 1)
    if ctx.fluid is not None or any(ctx.ug):
        return []
    sks = [
        bs
        for bs in belt_sets(ctx.flows, ctx.lanes, und.lane_items)
        if input_lanes_ok(bs, ctx.flows, ctx.lane_cap, ctx.lanes, 1)
    ]
    out: list[tuple[int, int]] = []
    total = 0
    for h in range(max(h for _, h in ctx.msize) + 1, b["max_height"] + 1):
        total += sum(
            perm(h, len(s))
            for s in sks
            if cpsat._bounds(ctx, h, s, b["max_width"]) <= b["max_width"]
        )
        out.append((h, total))
    return out


def _refutation(spec: CycleSpec, gd: GameData) -> tuple[str | None, str | None]:
    """``(why refuted, why unproven)``: :func:`fgen.solve.cpsat.static_refutation` within
    :data:`STATIC_BUDGET` (deterministic: a count, not a clock). Over budget it runs up to
    the last height the budget covers: a period found there is decided (not refuted), a
    refutation there only says "unproven" above it."""
    key = (spec, id(gd), STATIC_BUDGET)
    if key not in _REFUTED:
        cost = static_cost(spec, gd)
        b = _bounds()
        if not cost or cost[-1][1] <= STATIC_BUDGET:
            _REFUTED[key] = (cpsat.static_refutation(spec, gd), None)
        else:
            top = max([h for h, c in cost if c <= STATIC_BUDGET], default=cost[0][0] - 1)
            why = cpsat.static_refutation(spec, gd, max_height=top)
            rows = f"static belt rows refute every height up to {top} at width {b['max_width']}"
            if why is None or why != rows:
                _REFUTED[key] = (why, None)  # a period within the budget, or a cheap check
            else:
                _REFUTED[key] = (
                    None,
                    f"static budget: rows checked up to height {top} only (heights "
                    f"{top + 1}-{b['max_height']} need {cost[-1][1]} row assignments, budget "
                    f"{STATIC_BUDGET})",
                )
    return _REFUTED[key]


def _reach_facts(spec: CycleSpec, gd: GameData) -> dict[str, Any]:
    """The shortest reach not refuted without undergrounds (module docstring)."""
    f = flows(spec, gd)
    if f.fluid_inputs or f.fluid_outputs:
        return {"min_reach_without_undergrounds": None, "decided": False, "by_reach": {}}
    by: dict[str, Any] = {}
    unproven: dict[str, str] = {}
    need = None
    decided = True
    r0 = reach(gd, spec.inserter)
    for r in sorted({reach(gd, n) for n in spec.inserters}):
        if r < r0:
            continue  # the primary inserter stays in every sub-palette
        sp = replace(
            spec,
            extra_inserters=tuple(n for n in spec.extra_inserters if reach(gd, n) <= r),
            undergrounds=(),
        )
        why, open_ = _refutation(sp, gd)
        by[str(r)] = why
        if open_ is not None:
            unproven[str(r)] = open_
        if why is None and need is None:
            need = r  # not refuted: still a lower bound when only unproven
            decided = open_ is None
    out = {"min_reach_without_undergrounds": need, "decided": decided, "by_reach": by}
    if unproven:  # plan-phase10 10E: over the static budget (absent: every reach decided)
        out["unproven"] = unproven
    return out


def type_facts(
    i: int, pl: dc.ChainPlan, p: dc.DirectChainParams, gd: GameData, *, static: bool = True
) -> dict[str, Any]:
    """The facts of one period type (module docstring)."""
    spec, k = pl.spec, pl.periods
    f = flows(spec, gd)
    belts = spec.belts
    fast = max(belts, key=lambda b: beltgeom.items_per_second(gd, b))
    on_belts = []
    for role, rates in (("input", f.input_rate), ("output", f.output_rate)):
        for m, r in sorted(rates.items()):
            if gd.is_fluid(m):
                continue
            on_belts.append(
                {
                    "material": m,
                    "role": role,
                    "per_s": round(r * k, 6),
                    "lane_share": _shares(r * k, belts, gd),
                    "belt_share_fastest": round(r * k / beltgeom.items_per_second(gd, fast), 6),
                }
            )
    inter = []
    for item, (supply, demand) in sorted(f.internal.items()):
        on_lane = item in spec.lane_items
        inter.append(
            {
                "item": item,
                "on": "lane" if on_lane else "machine-to-machine",
                "supply_per_s": round(supply * k, 6),
                "demand_per_s": round(demand * k, 6),
                "surplus": round(f.surplus[item], 6),
                # a lane intermediate's load on its stretch of lane, per period (it is
                # made and used inside the period); a direct one never touches a belt
                "lane_share_per_period": _shares(demand, belts, gd) if on_lane else None,
            }
        )
    problems = dc._capacity_problems(pl, p, gd)
    out: dict[str, Any] = {
        "type": dc.type_name(pl),
        "base": dc.type_base(pl),
        "order": i,
        "kind": "lane" if spec.lane_items else "direct",
        "lane_items": list(spec.lane_items),
        "stages": [
            {"recipe": st.recipe, "machines": st.count} for st in (*spec.stages[1:], spec.stages[0])
        ],
        "machines_per_period": spec.machines(),
        "periods": k,
        "machines": spec.machines() * k,
        "rate_per_period": round(pl.rate, 6),
        "rate": round(pl.rate * k, 6),
        "over_target": round(pl.rate * k / p.target_rate - 1, 6),
        "exact_ratio": list(pl.exact),
        "belts": on_belts,
        "intermediates": inter,
        "throughput_problems": problems,
    }
    from fgen.gen import portfolio

    if static and not problems:
        out["reach"] = _reach_facts(spec, gd)
        out["levels"] = []
        for name, sp, covers in portfolio.level_covers(spec, gd):
            why, open_ = _refutation(sp, gd)
            lv: dict[str, Any] = {"level": name, "covers": list(covers), "refuted": why}
            if open_ is not None:  # plan-phase10 10E: over the static budget
                lv["unproven"] = open_
            out["levels"].append(lv)
    else:
        out["reach"] = None
        out["levels"] = [
            {"level": name, "covers": list(covers), "refuted": None}
            for name, _, covers in portfolio.level_covers(spec, gd)
        ]
    return out


def machine_facts(p: dc.DirectChainParams, gd: GameData) -> list[dict[str, Any]]:
    """Every machine that can craft the recipe (the data's crafting categories, the
    machine type :func:`~fgen.gen.direct_chain.plans` takes), each with its period types
    (name, machines per period, ``k``, unit machines, rate) and fewest unit machines:
    the ``machine`` dimension of the selection (plan-phase10 10E, 9-blind A7). Only
    ``plans()``, no static checks: ask again with that machine for its full facts."""
    cats = set(gd.recipe(p.recipe).categories)
    names = sorted(
        n
        for n, e in gd.entities.items()
        if e.type == "assembling-machine" and cats & set(e.crafting_categories or ())
    )
    out: list[dict[str, Any]] = []
    for name in names:
        row: dict[str, Any] = {
            "machine": name,
            "current": name == p.machine,
            "crafting_speed": gd.entity(name).crafting_speed,
        }
        try:
            pls = dc.plans(replace(p, machine=name), gd)
        except Infeasible as exc:
            out.append({**row, "error": exc.reason, "types": [], "fewest_machines": None})
            continue
        row["types"] = [
            {
                "type": dc.type_name(pl),
                "machines_per_period": pl.spec.machines(),
                "periods": pl.periods,
                "machines": pl.spec.machines() * pl.periods,
                "rate": round(pl.rate * pl.periods, 6),
            }
            for pl in pls
        ]
        row["fewest_machines"] = min((t["machines"] for t in row["types"]), default=None)
        out.append(row)
    return out


def chain_facts(p: dc.DirectChainParams, gd: GameData, *, static: bool = True) -> dict[str, Any]:
    """The chain's question file (module docstring), JSON-serialisable. ``static=False``
    skips the static refutations (reach and per-level facts; seconds on large
    recipes)."""
    from fgen.gen import portfolio

    p = dc.resolve_backend(p)
    pls = dc.plans(p, gd)
    pal = dc.palette(p, gd)
    types = [type_facts(i, pl, p, gd, static=static) for i, pl in enumerate(pls)]
    excluded = []
    for t in types:
        why = [f"throughput: {x}" for x in t["throughput_problems"]]
        lv = t["levels"]
        if static and not why and lv and all(x["refuted"] for x in lv):
            why = [f"static: {x['level']}: {x['refuted']}" for x in lv]
        if why:
            excluded.append({"type": t["type"], "reasons": why})
    levels = []
    if pls:
        for name, sp, covers in portfolio.level_covers(pls[0].spec, gd):
            levels.append(
                {
                    "level": name,
                    "covers": list(covers),
                    "inserters": list(sp.inserters),
                    "poles": list(sp.poles),
                    "belts": list(sp.belts),
                    "undergrounds": list(sp.undergrounds),
                }
            )
    q = {
        "format": FORMAT,
        "recipe": p.recipe,
        "target_rate": p.target_rate,
        "machine": p.machine,
        "params": dc.params_json(p),
        "palette": {
            "inserters": [
                {
                    "name": n,
                    "reach": reach(gd, n),
                    "items_per_s": round(tp.inserter_throughput_estimate(gd, n), 6),
                }
                for n in pal["inserters"]
            ],
            "poles": list(pal["poles"]),
            "belts": [
                {
                    "name": b,
                    "lane_items_per_s": tp.belt_lane_capacity(gd, b),
                    "items_per_s": beltgeom.items_per_second(gd, b),
                }
                for b in pal["belts"]
            ],
            "undergrounds": [
                {"name": u, "max_distance": gd.entity(u).max_distance} for u in pal["undergrounds"]
            ],
        },
        "levels": levels,
        "static_bounds": _bounds() if static else None,
        "static_budget": STATIC_BUDGET if static else None,  # row assignments per spec
        "types": types,
        "excluded": excluded,
        "machines": machine_facts(p, gd),
        "selection": {
            "machine": "the chain's machine (params 'machine'), one of `machines`: each has "
            "its own period types; `types` above are the current machine's",
            "period_types": "type names (or a base 'R x k': every kind of it) to open; "
            "empty = every type",
            "levels": f"sub-palette levels to open, of {list(portfolio.LEVELS)}; empty = every one",
            "members": "exact members '<type> <level>'; empty = every type x level",
            "type_rank": "how types compare: 'plans' (default: the first type in this order "
            f"with a period) or a unit preset of {sorted(UNIT_PRESETS)}",
            "unit_presets": {k: list(v) for k, v in UNIT_PRESETS.items()},
        },
    }
    return _jsonable(q)


__all__ = ["FORMAT", "chain_facts", "machine_facts", "reach", "type_facts"]
