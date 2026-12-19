"""The judgment calls of a site, as questions an agent answers (plan-phase8 task A).

Two things in a site are preferences rather than computations: **which patch** of each
resource to mine, and **how placement trades belt length against turns, detours and
ore under a unit** (:class:`fgen.site.place.PlaceCosts`, plus the placement order's
priorities). This module turns each into a structured question — candidates, facts,
the default answer, what every knob means — and reads the answer back from a file.

Facts come only from the terrain snapshot, the contracts and the generators
(:func:`fgen.gen.site_sweep.choose_mining` run on every candidate at the demanded rate:
drills placed, belt rate, how long before a drill runs dry, what was dropped and why).
An answer names a candidate by its id and gives weights; it never holds a coordinate:
placement stays with the rule. Without an answer file every question takes its default,
which is exactly the behaviour before this module existed (nearest patch of at least
``min_tiles`` tiles, the default ``PlaceCosts``).

Answers are files under ``config/decisions/`` so the characterization rows that use
them are reproducible; ``fgen sweep site --decisions FILE`` reads one and suffixes the
case names with ``@<name>``.
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass, field, fields
from fractions import Fraction
from pathlib import Path
from typing import Any

from fgen.data.schema import GameData
from fgen.geom.vec import Tile
from fgen.route.grid import Costs as RouteCosts
from fgen.site.build import ORDER_KEYS
from fgen.site.place import PlaceCosts
from fgen.terrain.model import Patch, Terrain, area_tiles, nearest_patch, patches

MIN_TILES = 50  # a candidate patch has at least this many tiles (as real_map_prepare)
NEAR = 45  # tiles around a patch's box counted for water / blocked / mixed ore (= margin)


def patch_id(p: Patch) -> str:
    lo, _ = p.bounds
    return f"{p.resource}@({lo.x},{lo.y})"


def patch_rule(
    gd: GameData | None, resource: str, min_tiles: int = MIN_TILES
) -> tuple[int | None, int]:
    """``(reach, min_tiles)`` of a resource's candidates: a resource the data groups by
    ``resource_patch_search_radius`` (crude oil: single-tile wells) is clustered by it and
    any field of one well or more is a candidate; ores stay 4-connected patches of at
    least ``min_tiles`` tiles (plan-phase10 B)."""
    r = gd.resources.get(resource) if gd is not None else None
    reach = r.resource_patch_search_radius if r is not None else None
    return (reach, 1) if reach is not None else (None, min_tiles)


def candidates(
    terrain: Terrain,
    resource: str,
    min_tiles: int = MIN_TILES,
    reach: int | None = None,
) -> list[Patch]:
    """Patches of ``resource`` with at least ``min_tiles`` tiles, nearest to the spawn
    first (the first one is the default answer); ``reach``: see :func:`patch_rule`."""
    cands = [p for p in patches(terrain, resource, reach) if len(p.tiles) >= min_tiles]
    return sorted(cands, key=lambda p: (_dist(p, (0.0, 0.0)), patch_id(p)))


def _dist(p: Patch, point: tuple[float, float]) -> float:
    return math.sqrt(
        min((t.x + 0.5 - point[0]) ** 2 + (t.y + 0.5 - point[1]) ** 2 for t in p.tiles)
    )


def _between(a: Patch, b: Patch) -> float:
    """Shortest tile distance between two patches' boxes (0 when they touch)."""
    (alo, ahi), (blo, bhi) = a.bounds, b.bounds
    dx = max(0, blo.x - ahi.x, alo.x - bhi.x)
    dy = max(0, blo.y - ahi.y, alo.y - bhi.y)
    return float(dx + dy)


def cleared(terrain: Terrain) -> Terrain:
    """The terrain as it will be after clearing obstacles (trees, rocks, cliffs go; water
    and the map edge stay): what the mining generator sees on a real-map run."""
    return Terrain(terrain.buildable, terrain.resources, terrain.water, frozenset())


def _box_to_tile(p: Patch, t: Tile) -> float:
    """Shortest tile distance from a patch's box to a tile (0 when the tile is in it)."""
    lo, hi = p.bounds
    return float(max(0, lo.x - t.x, t.x - hi.x) + max(0, lo.y - t.y, t.y - hi.y))


def shore_facts(patch: Patch, shores: list[Tile], near: int = NEAR) -> dict[str, Any]:
    """Where the nearest shore is for a candidate (10-fixes3 C7, blind test 2): the
    steam plant and the water source are anchored on the shore tile nearest the patch
    they serve (``power.shore_anchor``; the plant near the fuel's patch), so a patch far
    from any shore gets a long fuel belt or no plant at all. ``distance``: box to the
    nearest shore tile (the ``distance_to_other_candidates`` measure); ``within_<near>``:
    shore tiles in the box the site clears around the patch; no shore in the snapshot:
    ``distance`` None."""
    if not shores:
        return {"nearest": None, "distance": None, f"within_{near}": 0}
    d, t = min((_box_to_tile(patch, s), (s.x, s.y)) for s in shores)
    return {
        "nearest": [t[0], t[1]],
        "distance": d,
        f"within_{near}": sum(1 for s in shores if _box_to_tile(patch, s) <= near),
    }


def patch_facts(
    gd: GameData,
    terrain: Terrain,
    patch: Patch,
    demand: float,
    window_s: float,
    *,
    others: dict[str, list[Patch]] | None = None,
    near: int = NEAR,
    planned: float | None = None,
    planned_window: float | None = None,
    shores: list[Tile] | None = None,
) -> dict[str, Any]:
    """Everything an agent may weigh about one candidate patch: size, amount, place,
    distances, mixed ore, water and blocked tiles around it, and what the mining
    generator makes of it at ``demand`` items/s (one belt, as the site would). With
    ``planned`` (plan-phase10 10G, B3 / B15: the contract the planned station sizes this
    resource's mine to) also ``mining_at_planned`` at that rate and the site's window
    ``planned_window``: the drills the station would lay here. With ``shores`` (the
    snapshot's shore tiles, :func:`fgen.gen.power.shore_tiles`; 10-fixes3 C7) also
    ``shore``: how far the nearest shore -- where a steam plant or water source can be
    anchored -- is from this patch's box."""
    lo, hi = patch.bounds
    box = (Tile(lo.x - near, lo.y - near), Tile(hi.x + near, hi.y + near))
    around = area_tiles(box)
    water = sum(1 for t in around if t in terrain.water)
    blocked = sum(1 for t in around if t not in terrain.buildable and t not in terrain.water)
    mixed = sum(
        1
        for t in area_tiles((Tile(lo.x - 2, lo.y - 2), Tile(hi.x + 2, hi.y + 2)))
        if (r := terrain.resource_at(t)) is not None and r[0] != patch.resource
    )
    cx, cy = patch.centroid()
    facts: dict[str, Any] = {
        "id": patch_id(patch),
        "resource": patch.resource,
        "tiles": len(patch.tiles),
        "total_amount": patch.total_amount,
        "bounds": [[lo.x, lo.y], [hi.x, hi.y]],
        "size": list(patch.size),
        "centroid": [round(cx, 1), round(cy, 1)],
        "distance_to_spawn": round(_dist(patch, (0.0, 0.0)), 1),
        "mixed_ore_tiles_at_edge": mixed,
        f"water_tiles_within_{near}": water,
        f"blocked_tiles_within_{near}": blocked,
        "distance_to_other_candidates": {
            r: [[patch_id(q), _between(patch, q)] for q in qs]
            for r, qs in (others or {}).items()
            if r != patch.resource
        },
    }
    if shores is not None:
        facts["shore"] = shore_facts(patch, shores, near)
    # 10G: the generators see the patch's neighbourhood only (the box the real-map flow
    # clears around a patch): on the whole snapshot the mining generator rotated every
    # tile of it for each try, half an hour of a radius-600 question (B7)
    local = cleared(crop(terrain, box))
    if gd.is_fluid(gd.resource(patch.resource).product):
        facts["wells"] = len(patch.tiles)
        facts["field_at_demand"] = field_facts(gd, local, patch, demand, window_s)
        if planned is not None:
            facts["field_at_planned"] = field_facts(
                gd, local, patch, planned, planned_window or window_s
            )
        facts["supplies"] = _supplies(facts["field_at_demand"], facts.get("field_at_planned"))
        return facts
    facts["mining_at_demand"] = mining_facts(gd, local, patch, demand, window_s)
    if planned is not None:
        facts["mining_at_planned"] = mining_facts(
            gd, local, patch, planned, planned_window or window_s
        )
    facts["supplies"] = _supplies(facts["mining_at_demand"], facts.get("mining_at_planned"))
    return facts


def mining_facts(
    gd: GameData, terrain: Terrain, patch: Patch, demand: float, window_s: float
) -> dict[str, Any]:
    """What the mining generator makes of a patch at ``demand`` items/s, no drill dry
    within ``window_s`` (one belt, as the site would; ``terrain`` as cleared)."""
    from fgen.gen.mining_patch import generate as gen_mining
    from fgen.gen.site_sweep import choose_mining

    try:
        mp = choose_mining(gd, terrain, patch, max_rate=demand, window_s=window_s)
        u = gen_mining(mp, gd, patch, terrain)
    except ValueError as exc:
        return {"demand": demand, "error": str(exc)}
    a = u.meta["anchor"]
    return {
        "demand": demand,
        "window_s": window_s,
        "drills": a["drills"],
        "belt_rate": a["rate"],
        # the site refuses a supplier short of its consumers' MinRate (task C)
        "meets_demand": a["rate"] + 1e-9 >= demand,
        "first_dry_s_lower_bound": a["first_dry_s_lower_bound"],
        "est_depletion_s": a["est_depletion_s"],
        "dropped_by_reason": u.meta.get("dropped_by_reason"),
        "params": {"axis": mp.axis, "flow": mp.flow, "min_ore": mp.min_ore_amount_per_drill},
    }


def _supplies(at_demand: dict[str, Any], at_planned: dict[str, Any] | None) -> str:
    """One sentence (10G, B10): what the candidate gives of what is needed."""

    def one(f: dict[str, Any], what: str) -> str:
        if f.get("error"):
            return f"nothing at the {what} {f['demand']:g}/s ({f['error']})"
        got = f.get("belt_rate", f.get("rate_after_window", f.get("rate")))
        if got is None:
            return f"unknown at the {what} {f['demand']:g}/s"
        short = "" if f.get("meets_demand") else " (short)"
        return f"{got:g}/s of the {f['demand']:g}/s needed ({what}){short}"

    s = "supplies " + one(at_demand, "recipes' lower bound")
    if at_planned is not None:
        s += "; " + one(at_planned, "planned station's contract")
    return s


def crop(terrain: Terrain, area: tuple[Tile, Tile]) -> Terrain:
    """The part of a snapshot inside ``area`` (inclusive corners)."""
    tiles = area_tiles(area)
    return Terrain(
        frozenset(t for t in tiles if t in terrain.buildable),
        {t: terrain.resources[t] for t in tiles if t in terrain.resources},
        frozenset(t for t in tiles if t in terrain.water),
        frozenset(t for t in tiles if t in terrain.occupied),
        {k: f for k, f in terrain.fluid_ports.items() if k[0] in tiles},
    )


def field_facts(
    gd: GameData, terrain: Terrain, patch: Patch, demand: float, window_s: float
) -> dict[str, Any]:
    """What the oil-field generator makes of a field at ``demand`` per second
    (plan-phase10 B): the wells it pumps (amount, rate now and at the end of the
    window), pumpjacks, pipes, and whether it meets the demand."""
    from fgen.gen import oil_field as of
    from fgen.gen.base import Infeasible

    every = [
        {
            "tile": [t.x, t.y],
            "amount": a,
            "rate": round(of.well_rate(gd, of.OilFieldParams().drill, patch.resource, a), 4),
        }
        for t, a in sorted(patch.amounts.items(), key=lambda kv: (kv[0].y, kv[0].x))
    ]
    out: dict[str, Any] = {
        "demand": demand,
        "all_wells": every,
        "field_rate": round(sum(w["rate"] for w in every), 4),
    }
    try:
        p = of.OilFieldParams(resource=patch.resource, max_rate=demand, window_s=window_s)
        u = of.generate(p, gd, patch, cleared(terrain))
        a = u.meta["anchor"]
        out.update(
            {
                "pumpjacks": a["drills"],
                "rate": round(a["rate"], 4),
                "rate_after_window": round(a["rate_after_window"], 4),
                "meets_demand": a["rate_after_window"] + 1e-9 >= demand,
                "wells": a["wells"],
                "pipes": u.meta["pipes"],
            }
        )
    except (Infeasible, ValueError) as exc:
        out["error"] = str(getattr(exc, "reason", exc))
    return out


# ---- the ore budget (plan-phase9 F2): a goal of the question, judged from the recipes ----


def ore_demand(
    gd: GameData,
    product: str,
    rate: float,
    resources: tuple[str, ...] | list[str],
    stop: frozenset[str] = frozenset(),
) -> dict[str, Fraction]:
    """Items/s of each mined resource's product a station of ``product`` at ``rate``
    draws: down the recipe tree, each material supplied as the site supplies it
    (:func:`fgen.gen.site_sweep.supplier_family`: a mine of a resource in ``resources``,
    a smelting row, a chain; anything else is a fixture and draws no ore), exact
    fractions from the recipes' amounts. The site's contracts scale linearly with the
    target (an intermediate's surplus machines idle), so this is the ore its mines'
    consumers ask for; no productivity (no research, no modules). A smelting row's
    furnaces burn fuel (plan-phase10 10C): when the fuel's resource is in ``resources``
    its demand counts what the rows burn for their products (``fuel_rate /
    machine_rate`` per item); the steam plant's fuel depends on the layout and is
    :func:`power_estimate`'s."""
    from fgen.gen import site_sweep as ss
    from fgen.gen import throughput as tp
    from fgen.gen.smelting_row import SmeltingRowParams

    patches: dict[str, Any] = {r: None for r in resources}
    out: dict[str, Fraction] = {}
    furnace = SmeltingRowParams().furnace
    fuel = ss.row_fuel(gd)

    def need(material: str, per_s: Fraction, depth: int) -> None:
        if depth > 32:
            raise ValueError(f"recipe tree of {product} too deep at {material}")
        if material in stop:  # plan-phase13 §2.1: supplied from outside the station
            return
        fam = ss.supplier_family(gd, material, patches)
        if fam is None:
            return
        kind, what = fam
        if kind in (ss.MINE, ss.FIELD):  # keyed by the resource (``patches`` keys)
            out[what] = out.get(what, Fraction(0)) + per_s
            return
        r = gd.recipe(what)
        made = Fraction(dict(r.results)[tp.main_product(gd, what)[0]]).limit_denominator()
        for n, a in r.ingredients:
            # plan-phase10 B: fluids too (petroleum gas -> refinery -> crude oil); a fluid
            # nobody in the site makes (water) is a fixture and draws nothing
            need(n, per_s * Fraction(a).limit_denominator() / made, depth + 1)
        if kind == ss.ROW and fuel is not None:
            burn = Fraction(tp.fuel_rate(gd, furnace, fuel)).limit_denominator(10**9)
            each = Fraction(tp.machine_rate(gd, what, furnace)).limit_denominator(10**9)
            need(fuel, per_s * burn / each, depth + 1)

    need(product, Fraction(rate).limit_denominator(10**6), 0)
    return out


def power_estimate(
    gd: GameData,
    product: str,
    rate: float,
    resources: tuple[str, ...] | list[str],
    stop: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    """A lower bound on a station's electric draw and on the fuel its steam plant burns
    for it (plan-phase10 10C), from the recipes alone: down the same tree as
    :func:`ore_demand`, every chain's machines (fractional: ``items/s / machine_rate``)
    at their ``energy_usage``, every mine's drills (``items/s / drill rate``) likewise,
    electric furnaces too. Leaves out what only a layout knows (inserters, the whole
    machines a contract rounds up to) — the planned site's peak
    (:func:`fgen.gen.power.site_demand_w`) is higher."""
    from fgen.data.schema import parse_energy
    from fgen.gen import site_sweep as ss
    from fgen.gen import throughput as tp
    from fgen.gen.direct_chain import DirectChainParams
    from fgen.gen.mining_patch import MiningPatchParams
    from fgen.gen.power import SteamPowerParams
    from fgen.gen.smelting_row import SmeltingRowParams
    from fgen.geom import mining as mining_geom

    patches: dict[str, Any] = {r: None for r in resources}
    machine = DirectChainParams().machine
    furnace = SmeltingRowParams().furnace
    drill = MiningPatchParams().drill
    watts = 0.0

    def usage(name: str) -> float:
        e = gd.entity(name)
        return parse_energy(e.energy_usage) if e.is_electric and e.energy_usage else 0.0

    def walk(material: str, per_s: float, depth: int) -> None:
        nonlocal watts
        if depth > 32:
            raise ValueError(f"recipe tree of {product} too deep at {material}")
        if material in stop:
            return
        fam = ss.supplier_family(gd, material, patches)
        if fam is None:
            return
        kind, what = fam
        if kind == ss.MINE:
            watts += per_s / mining_geom.drill_rate(gd, drill, what) * usage(drill)
            return
        if kind == ss.FIELD:  # an oil field's pumpjacks (10B): not counted, a lower bound
            return
        # the furnace for a row; a chain's machine is the default one or, when it cannot
        # craft the recipe (plastic: chemistry), the first of the data that can (10B)
        m = furnace if kind == ss.ROW else ss.chain_machine(gd, what, machine)
        watts += per_s / tp.machine_rate(gd, what, m) * usage(m)
        r = gd.recipe(what)
        made = dict(r.results)[tp.main_product(gd, what)[0]]
        for n, a in r.ingredients:  # fluids too (10B): the refinery behind petroleum gas
            walk(n, per_s * a / made, depth + 1)

    walk(product, rate, 0)
    sp = SteamPowerParams(demand_w=watts)
    fuel = gd.items[sp.fuel]
    eff = gd.entity(sp.boiler).energy_source
    burn = watts / parse_energy(fuel.fuel_value or 0) / ((eff.effectivity if eff else None) or 1.0)
    return {
        "electric_w_lower_bound": round(watts, 1),
        "fuel": sp.fuel,
        "fuel_per_s_lower_bound": round(burn, 6),
        "meaning": "the steam plant's draw from the recipes alone: chain machines and "
        "drills at their energy usage in fractional numbers; inserters and rounding "
        "to whole machines come with the layout (the planned site's peak is higher)",
    }


def ore_budget(
    gd: GameData,
    product: str,
    rate: float,
    resources: tuple[str, ...] | list[str],
    budget: dict[str, float],
    chain: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The verdict of an ore budget (items/s available per resource) on a station of
    ``product`` at ``rate``: each resource's demand, its share of the budget, the
    largest rate the budget allows (the tightest resource: budget / demand per product),
    and the top chain at that rate (the first type of ``plans()``, its machines and
    period count; ``chain`` = the chain's parameter overrides). ``ok`` is False when a
    budgeted resource is short; resources without a budget are unlimited."""
    per1 = ore_demand(gd, product, 1.0, resources)
    rows = {}
    caps = []
    for res, d1 in sorted(per1.items()):
        have = budget.get(res)
        want = float(d1 * Fraction(rate).limit_denominator(10**6))
        row: dict[str, Any] = {"per_product": round(float(d1), 6), "demand": round(want, 6)}
        if have is not None:
            row["budget"] = have
            row["share"] = round(want / have, 6) if have > 0 else None
            row["ok"] = want <= have + 1e-9
            caps.append((have / float(d1), res))
        rows[res] = row
    unused = sorted(k for k in budget if k not in per1)  # budgeted, not drawn (or a typo)
    out: dict[str, Any] = {
        "product": product,
        "rate": rate,
        "budget": dict(budget),
        "resources": rows,
        "unused_budget": unused,
        "ok": all(r.get("ok", True) for r in rows.values()),
        "max_rate": None,
        "binding": None,
    }
    if caps:
        cap, res = min(caps)
        out["max_rate"], out["binding"] = round(cap, 6), res
        out["chain_at_max_rate"] = _chain_scale(gd, product, cap, chain)
    return out


def _chain_scale(
    gd: GameData, product: str, rate: float, chain: dict[str, Any] | None
) -> dict[str, Any] | None:
    from dataclasses import replace

    from fgen.gen import direct_chain as dc
    from fgen.gen.base import Infeasible

    if rate <= 0:
        return None
    try:
        p = replace(dc.DirectChainParams(**(chain or {})), recipe=product, target_rate=rate)
        pl = dc.plans(p, gd)[0]
    except (Infeasible, TypeError, ValueError) as exc:
        return {"error": str(getattr(exc, "reason", exc))}
    return {
        "type": dc.type_name(pl),
        "machines": dc.unit_machines(pl),
        "periods": pl.periods,
        "rate": round(pl.rate * pl.periods, 6),
    }


def require_ore_budget(verdict: dict[str, Any]) -> None:
    """Raise the honest failure (``task constraint``) of a verdict that is not ok."""
    from fgen.gen.base import CONSTRAINT, Infeasible

    if verdict["ok"]:
        return
    short = [
        f"{res} {r['demand']:g}/s > budget {r['budget']:g}/s"
        for res, r in verdict["resources"].items()
        if r.get("ok") is False
    ]
    raise Infeasible(
        f"{CONSTRAINT} ore budget: {verdict['product']} at {verdict['rate']:g}/s needs "
        + "; ".join(short)
        + f"; the budget allows at most {verdict['max_rate']:g}/s ({verdict['binding']} binds)"
    )


def route_cost_docs() -> dict[str, str]:
    return {
        "step": "per belt or pipe tile laid",
        "turn": "per turn of the belt",
        "resource": "extra per tile laid on ore",
        "underground": "extra per underground pair over its span",
        "max_expansions": "the A* search budget per link (states expanded); a link of a few "
        "hundred tiles across a cluttered map can run out of it ('gave up after N "
        "expansions' is this budget, 'unreachable' is a wall); more costs time, not belts",
    }


def cost_docs() -> dict[str, str]:
    return {
        "step": "per tile of estimated belt between a unit's port and its neighbour's",
        "turn": "per 90-degree turn the two ports' directions force on the belt",
        "detour": "per tile of overshoot when the goal lies behind the start",
        "resource": "per footprint tile a free unit would put on an ore tile",
        "slack": "placement window radius beyond the unit's longer side (tiles); "
        "doubled once when nothing fits",
        "pipe": "per tile between a fluid link's two connections (plan-phase10 10D); above "
        "step, a unit fed by both a pipe and a belt from far apart sits by its fluid "
        "producer (a fluid segment stops at the pipeline extent, a belt never does)",
        "ore_clear": "tiles a free unit's footprint keeps from any resource tile (0: off); "
        "a unit beside a patch is in the way of whoever mines that patch later",
    }


def questions(
    gd: GameData,
    terrain: Terrain,
    demand: dict[str, float],
    window_s: float,
    *,
    min_tiles: int = MIN_TILES,
    product: str | None = None,
    goal: dict[str, Any] | None = None,
    planned: dict[str, Any] | None = None,
    radius_hints: dict[str, dict[str, Any]] | None = None,
    snapshot: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The site's questions: one per resource in ``demand`` (items/s wanted from it,
    from the station's contracts) with its candidates' facts, and the placement
    preferences. The first candidate is the default (nearest). ``goal`` (plan-phase9
    F2, 8A §4 point 2: the task's goal belongs in the question) is written as the
    question's ``goal`` field: the ore budget and its verdict (:func:`ore_budget`).

    Plan-phase10 10G adds, keeping every key above: ``planned`` (:func:`plan_facts`,
    the station planned once on the default patches) at the top and, per resource, the
    contract it sizes the mine to (``planned_demand``) with every candidate's
    ``mining_at_planned``; per candidate ``supplies`` (one sentence) and, when a fluid
    resource is needed, ``fluid_resources`` (distance to its nearest field against the
    pipeline extent); per resource without a candidate a ``note`` (with
    ``radius_hints``, the radius that holds one); ``default_check``: the facts that
    already rule against the default answer.

    10-fixes3 adds: ``snapshot`` (C2: the radius the snapshot was taken at and whether
    it was grown from the default), ``shore`` at the top (C7: how many shore tiles the
    snapshot has and the nearest one to the spawn) and per candidate (:func:`shore_facts`)."""
    from fgen.gen.power import shore_tiles

    cands = {}
    least_of = {}
    for r in sorted(demand):
        reach, least = patch_rule(gd, r, min_tiles)
        least_of[r] = least
        cands[r] = candidates(terrain, r, least, reach)
    contracts = (planned or {}).get("contracts") or {}
    pwin = (planned or {}).get("window_s")
    fluids = [r for r in sorted(demand) if gd.is_fluid(gd.resource(r).product)]
    extent = gd.constants.get("pipeline_extent")
    shores = shore_tiles(terrain)
    nearest_shore = min(shores, key=lambda t: (t.x * t.x + t.y * t.y, t.x, t.y), default=None)
    out: dict[str, Any] = {
        "product": product,
        **({"goal": goal} if goal is not None else {}),
        "window_s": window_s,
        **({"snapshot": snapshot} if snapshot is not None else {}),
        "shore": {
            "tiles": len(shores),
            "nearest_to_spawn": None
            if nearest_shore is None
            else round(math.hypot(nearest_shore.x + 0.5, nearest_shore.y + 0.5), 1),
            "meaning": "shore = buildable land beside water, where the steam plant (near "
            "its fuel's patch) and a water source (near its consumers' upstream patches) "
            "are anchored; each candidate's `shore` gives its distance to the nearest one",
        },
        "patches": {},
        "place_costs": {
            "default": asdict(PlaceCosts()),
            "meaning": cost_docs(),
        },
        "route_costs": {
            "default": asdict(RouteCosts()),
            "meaning": route_cost_docs(),
        },
        "order_priority": {
            "default": list(ORDER_KEYS),
            "meaning": "placement order among the units whose producers are placed: "
            "generated units before fixtures, then most placed neighbours, then the "
            "largest linked rate; a permutation of these keys",
        },
    }
    if planned is not None:
        out["planned"] = planned
    for r, ps in cands.items():
        q: dict[str, Any] = {
            "demand": demand[r],
            "default": patch_id(ps[0]) if ps else None,
            "candidates": [
                patch_facts(
                    gd,
                    terrain,
                    p,
                    demand[r],
                    window_s,
                    others=cands,
                    planned=contracts.get(r),
                    planned_window=pwin,
                    shores=shores,
                )
                for p in ps
            ],
        }
        if r in contracts:
            q["planned_demand"] = contracts[r]
        if fluids and r not in fluids:
            for c, p in zip(q["candidates"], ps, strict=True):
                c["fluid_resources"] = {f: _fluid_distance(p, cands[f], extent) for f in fluids}
        if not ps:
            q["note"] = no_candidate_note(terrain, r, least_of[r], (radius_hints or {}).get(r))
        out["patches"][r] = q
    out["default_check"] = default_check(out)
    return out


def _fluid_distance(p: Patch, fields: list[Patch], extent: float | None) -> dict[str, Any]:
    """The nearest field of a fluid resource to a candidate (box to box, the
    ``distance_to_other_candidates`` measure) against the pipeline extent (10G, 10D's
    open item): a fluid link longer than the extent cannot be routed, a belt can."""
    if not fields:
        return {"nearest": None, "distance": None, "pipeline_extent": extent}
    d, q = min((_between(p, f), patch_id(f)) for f in fields)
    return {
        "nearest": q,
        "distance": d,
        "pipeline_extent": extent,
        "exceeds_pipeline_extent": extent is not None and d >= extent,
    }


def no_candidate_note(
    terrain: Terrain, resource: str, least: int, hint: dict[str, Any] | None
) -> str:
    """Why a needed resource has no candidate (10G, B7), and the radius to ask for."""
    lo, hi = terrain.bounds()
    s = (
        f"no {resource} candidate (at least {least} tile(s)) in this snapshot "
        f"(({lo.x},{lo.y})-({hi.x},{hi.y})): the station cannot be planned on it"
    )
    if hint and hint.get("radius"):
        s += (
            f"; the nearest {resource} the server found is {hint['distance']:g} tiles from the "
            f"spawn: ask again with --radius {hint['radius']}"
        )
    elif hint:
        s += f"; none within {hint.get('searched')} tiles of the spawn either"
    else:
        s += "; ask again with a larger --radius"
    return s


def plan_facts(
    gd: GameData,
    raw: Terrain,
    product: str,
    rate: float,
    params: dict[str, Any],
    *,
    margin: int = NEAR,
) -> dict[str, Any]:
    """The station planned once on the default patches (plan-phase10 10G, B2 / B14 /
    B3 / B15 / B13): :func:`fgen.gen.site_sweep.station_plan` with the site variant
    parameters ``params`` (``SiteParams`` fields, ``product`` and ``rate`` given here)
    on the rectangle the real-map flow would clear (``site_measure.work_area``), no
    placement, no routing. What it reports is what the site would build, not a bound:
    each anchored supplier's contract (``contracts``: the items/s its consumers'
    contracts ask, whole machines and the plant's fuel included) and what it was
    generated to give, the steam plant (its peak sizing, boilers, engines, its fuel
    contract), and every chain with the rate it was solved at and its blueprint sha.
    Raises what planning raises (the caller records it)."""
    import time

    from fgen.compare.families import SiteFamily, SiteParams, base_window, chain_rows
    from fgen.gen import power as pw
    from fgen.gen import site_sweep as ss
    from fgen.gen import water as wt
    from fgen.sim.site_measure import work_area

    t0 = time.monotonic()
    p = SiteParams(product=product, rate=rate, **params)
    SiteFamily().check(p)
    snap = cleared(raw)
    patches = {}
    for r in p.resources:
        patch = DEFAULT.choose(snap, r, gd=gd)
        if patch is None:
            raise ValueError(f"no {r} candidate in the snapshot")
        patches[r] = patch
    steam = p.power == "steam"
    pumps = tuple(ss.pump_resources(gd, product, p.resources)) if p.water == "pump" else ()
    work, _, _ = work_area(
        snap,
        patches,
        margin=margin,
        water=steam,
        water_near=pw.SteamPowerParams(demand_w=0.0).fuel,
        pumps_near=pumps,
    )
    local = crop(snap, work)
    window = p.window_s if p.window_s is not None else base_window()
    spec = SiteFamily.spec(p, local, patches, window, None, suggest=False)
    plan = ss.station_plan(gd, local, spec)
    mines = {}
    for s in plan.supplies:
        anchor = next(u.unit.meta.get("anchor") or {} for u in plan.fixed if u.name == s["unit"])
        mines[s["resource"]] = {
            **{k: v for k, v in s.items() if k != "cut"},
            "drills": anchor.get("drills"),
            "first_dry_s_lower_bound": anchor.get("first_dry_s_lower_bound"),
        }
    out: dict[str, Any] = {
        "params": {k: v for k, v in params.items()},
        "patches": {r: patch_id(q) for r, q in patches.items()},
        "window_s": window,
        "contracts": {r: m["wanted"] for r, m in sorted(mines.items())},
        "mines": dict(sorted(mines.items())),
        "chains": chain_rows(plan.free, gd),
    }
    plant = next((u for u in plan.fixed if u.unit.meta.get("family") == pw.FAMILY), None)
    if plant is not None:
        m = plant.unit.meta["power"]
        fuel = next(
            (i for i in plant.unit.interfaces if i.role == "input" and i.kind == "item"), None
        )
        out["power"] = {
            "peak_w": m["demand_w"],
            "boilers": m["boilers"],
            "engines": m["engines"],
            "capacity_w": m["capacity_w"],
            "fuel": fuel.material if fuel is not None else None,
            "fuel_contract_per_s": fuel.min_rate() if fuel is not None else None,
            "fuel_per_s_full": m["fuel_per_s_full"],
            "anchor": _anchor_facts(plant),  # 10-fixes3 C7: the shore it stands on
        }
    water = next((u for u in plan.fixed if u.unit.meta.get("family") == wt.FAMILY), None)
    if water is not None:
        out["water"] = {"unit": water.name, "anchor": _anchor_facts(water)}
    out["fluid_networks"] = fluid_networks(plan, gd)  # 10-fixes3 C4: the extent left
    out["seconds"] = round(time.monotonic() - t0, 1)
    out["meaning"] = (
        "the station as the site family would build it on the default patches (planned "
        "once, not placed or routed): `contracts` = items/s each anchored supplier is sized "
        "to (its consumers' contracts: chains rounded to whole machines, smelting rows, the "
        "steam plant's fuel input), `mines` = what the mine generated there gives and its "
        "first drill to run dry within `window_s`; `power.peak_w` = the draw the plant is "
        "sized to (every machine busy, every inserter swinging: an upper side, the measured "
        "load is lower), `fuel_contract_per_s` = the fuel the plant's input asks at that "
        "peak. `demand` (top level) and each resource's `demand` stay the recipes' lower "
        "bound; judge a candidate against `planned_demand`. `power.anchor` / `water.anchor` "
        "= the shore the plant / water source was anchored on and its distance from the "
        "point it serves; `fluid_networks` = per fluid output port its consumers, the "
        "segment extents already spent by the units at both ends and `pipes_may_span`, "
        "the tiles the network's pipes may still cover (the router refuses a network "
        "whose box plus those extents reaches the pipeline extent; raise `pipe` in the "
        "answer file to pull a consumer toward its producer)"
    )
    return out


def _anchor_facts(u: Any) -> dict[str, Any] | None:
    """The shore an anchored unit stands on (``meta["anchor"]`` of ``power.shore_anchor``):
    the tile, the point it was placed nearest to and the distance between them."""
    a = u.unit.meta.get("anchor")
    if not a:
        return None
    return {k: a.get(k) for k in ("shore", "near", "distance")}


def fluid_networks(plan: Any, gd: GameData) -> list[dict[str, Any]]:
    """Per fluid output port of a plan with at least one consumer (10-fixes3 C4, blind
    test 2): what the router will measure the network against. One port feeding several
    consumers is one pipe network (10D), and ``route.pipe`` refuses it when the box of
    all its pipes plus the producer's ``segment_extent`` plus **every** consumer's reaches
    the pipeline extent -- so with two chemical plants on one gas port the pipes may span
    ``pipes_may_span`` tiles in all, not the extent each. Read from the contracts only
    (nothing placed)."""
    units = {u.name: u.unit for u in plan.fixed} | dict(plan.free)
    extent = gd.constants.get("pipeline_extent")
    nets: dict[str, dict[str, Any]] = {}
    for ln in plan.links:
        src = units[ln.src.unit].interfaces[ln.src.iface]
        if src.kind != "fluid":
            continue
        dst = units[ln.dst.unit].interfaces[ln.dst.iface]
        n = nets.setdefault(
            str(ln.src),
            {
                "port": str(ln.src),
                "producer": ln.src.unit,
                "material": src.material or dst.material,
                "producer_extent": src.segment_extent or 0,
                "consumers": [],
                "consumers_extent": 0,
            },
        )
        n["consumers"].append(ln.dst.unit)
        n["consumers_extent"] += dst.segment_extent or 0
    out = []
    for key in sorted(nets):
        n = nets[key]
        spent = n["producer_extent"] + n["consumers_extent"]
        n["pipeline_extent"] = extent
        n["pipes_may_span"] = None if extent is None else max(0, int(extent) - spent - 1)
        out.append(n)
    return out


def default_check(q: dict[str, Any]) -> list[str]:
    """The facts of a question that speak against its default answer (10G, B10): a
    default patch short of the demand or of the planned contract, far from the fluid
    resource it pairs with, or no candidate at all. Empty: nothing known against it
    (routing may still fail)."""
    out = []
    for r, x in sorted(q["patches"].items()):
        if x["default"] is None:
            out.append(f"{r}: {x.get('note') or 'no candidate'}")
            continue
        c = x["candidates"][0]
        for key, what in (
            ("mining_at_demand", "the recipes' demand"),
            ("mining_at_planned", "the planned contract"),
            ("field_at_demand", "the recipes' demand"),
            ("field_at_planned", "the planned contract"),
        ):
            f = c.get(key)
            if f is not None and not f.get("meets_demand"):
                out.append(f"{r}: default {c['id']} {c['supplies']} -- short of {what}")
                break
        for f, d in sorted((c.get("fluid_resources") or {}).items()):
            if d.get("exceeds_pipeline_extent"):
                out.append(
                    f"{r}: default {c['id']} is {d['distance']:g} tiles from the nearest {f} "
                    f"({d['nearest']}); the pipeline extent is {d['pipeline_extent']:g}"
                )
    # 10-fixes3 C7: a station with a steam plant or a water source needs a shore
    params = (q.get("planned") or {}).get("params") or {}
    shore = q.get("shore") or {}
    if "tiles" in shore and not shore["tiles"]:
        needs = [
            w
            for w, k, v in (("steam plant", "power", "steam"), ("water source", "water", "pump"))
            if params.get(k) == v
        ]
        if needs:
            out.append(
                f"no shore (land beside water) in this snapshot: the {' and the '.join(needs)} "
                "cannot be anchored; ask with a larger --radius"
            )
    return out


@dataclass
class Decisions:
    """An answer file: which candidate per resource (by id; a resource left out takes
    the default), the placement weights, the order priorities, and who answered."""

    name: str = "default"
    patches: dict[str, str] = field(default_factory=dict)
    place_costs: PlaceCosts = field(default_factory=PlaceCosts)
    # plan-phase13 (beta round 10): the router's weights and its search budget per link
    # (``max_expansions``); None = the router's defaults
    route_costs: RouteCosts | None = None
    order_priority: tuple[str, ...] = ORDER_KEYS
    answered_by: dict[str, Any] = field(default_factory=dict)
    rationale: str = ""

    @classmethod
    def load(cls, path: str | Path) -> Decisions:
        d = json.loads(Path(path).read_text())
        costs = d.get("place_costs") or {}
        known = {f.name for f in fields(PlaceCosts)}
        bad = set(costs) - known
        if bad:
            raise ValueError(f"{path}: unknown place_costs {sorted(bad)}")
        rc = d.get("route_costs") or {}
        bad = set(rc) - {f.name for f in fields(RouteCosts)}
        if bad:
            raise ValueError(f"{path}: unknown route_costs {sorted(bad)}")
        order = tuple(d.get("order_priority") or ORDER_KEYS)
        if sorted(order) != sorted(ORDER_KEYS):
            raise ValueError(f"{path}: order_priority must permute {ORDER_KEYS}")
        for v in (d.get("patches") or {}).values():
            if not isinstance(v, str) or "@" not in v:
                raise ValueError(f"{path}: a patch answer is a candidate id, got {v!r}")
        return cls(
            name=d.get("name") or Path(path).stem,
            patches=dict(d.get("patches") or {}),
            place_costs=PlaceCosts(**costs),
            route_costs=RouteCosts(**rc) if rc else None,
            order_priority=order,
            answered_by=dict(d.get("answered_by") or {}),
            rationale=str(d.get("rationale") or ""),
        )

    def to_json(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "patches": dict(self.patches),
            "place_costs": asdict(self.place_costs),
            **({"route_costs": asdict(self.route_costs)} if self.route_costs else {}),
            "order_priority": list(self.order_priority),
            "answered_by": dict(self.answered_by),
            "rationale": self.rationale,
        }

    def choose(
        self,
        terrain: Terrain,
        resource: str,
        min_tiles: int = MIN_TILES,
        gd: GameData | None = None,
    ) -> Patch | None:
        """The answered candidate of ``resource`` (by id), else the default (with ``gd``,
        a clustered resource's fields: :func:`patch_rule`)."""
        reach, min_tiles = patch_rule(gd, resource, min_tiles)
        want = self.patches.get(resource)
        if want is None:
            return nearest_patch(terrain, resource, (0.0, 0.0), min_tiles=min_tiles, reach=reach)
        for p in candidates(terrain, resource, min_tiles, reach):
            if patch_id(p) == want:
                return p
        raise ValueError(f"{self.name}: no candidate {want!r} for {resource} in this snapshot")


DEFAULT = Decisions()

__all__ = [
    "DEFAULT",
    "Decisions",
    "candidates",
    "ore_budget",
    "ore_demand",
    "patch_facts",
    "patch_id",
    "questions",
]
