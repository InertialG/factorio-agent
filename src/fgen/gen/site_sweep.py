"""Whole-site scenarios and their characterization (plan-phase3a §3.6, §4 M4/M5;
plan-phase7 task A).

Serverless half: describe each site as a :class:`fgen.site.build.SitePlan` (anchored
units, free units, links), let :mod:`fgen.site.build` place the free units from the
links (no hand-written coordinates or anchors: the first unit of an anchorless site sits
at the origin, every other unit goes where its links are cheapest), route it, list the
contract numbers each port is measured against, predict the steady flow under a force
state, and write ``characterization/site.{jsonl,md}`` (rows are kept per case: a run
that measures one case leaves the others as they were). The headless half is
:mod:`fgen.sim.site_measure`.

- ``flat``: a 7.5 plates/s stone-furnace row on the flat field; iron ore and coal come
  from two source fixtures side-loaded onto the row's ore (left) and fuel (right) lanes
  by the router; plates go to a sink fixture; power from a fixture.
- ``real-map``: nearest iron patch on the normal map -> mining unit (one belt) -> belt
  route -> smelting row (target = the belt's initial rate, at most 7.5/s); coal from a
  fixture; plates to a sink; one power fixture for both.
- ``red-science-<rate>``: nearest iron and copper patches -> two one-belt mining units
  sized to what the rows need -> two smelting rows sized to what the science chain's
  input contracts need -> the red-science direct chain; coal fixtures, a pack sink, one
  power fixture. Everything downstream of the patches is sized from the next unit's
  contract (``MinRate``) and placed from the links.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from fgen import timing
from fgen.blueprint import library
from fgen.data.runtime import RuntimeState
from fgen.data.schema import GameData
from fgen.gen import anchor as an
from fgen.gen import buffer as bf
from fgen.gen import direct_chain as dc
from fgen.gen import junction, tank
from fgen.gen import mining_outlet as mo
from fgen.gen import oil_field as of
from fgen.gen import power as pw
from fgen.gen import smelting_block as sb
from fgen.gen import throughput as tp
from fgen.gen import water as wt
from fgen.gen.base import Infeasible
from fgen.gen.direct_chain import DirectChainParams
from fgen.gen.direct_chain import generate as gen_chain
from fgen.gen.mining_patch import MiningPatchParams
from fgen.gen.mining_patch import generate as gen_mining
from fgen.gen.smelting_row import SmeltingRowParams
from fgen.gen.smelting_row import generate as gen_smelting
from fgen.gen.smelting_row import max_rate as row_max_rate
from fgen.gen.sweep import _jsonable, blueprint_sha
from fgen.gen.water import WaterSourceParams
from fgen.geom import belt as beltgeom
from fgen.geom.vec import Tile
from fgen.layout.model import Interface, MinRate, PlacedUnit, Unit
from fgen.layout.render import LEGEND, TERRAIN_LEGEND, to_ascii
from fgen.route.connect import Connection, connect
from fgen.route.grid import Costs as RouteCosts
from fgen.sim import harness as hs
from fgen.site.build import SitePlan, plan_and_connect
from fgen.site.decide import Decisions
from fgen.site.model import Endpoint, Link, Site
from fgen.site.place import PlaceCosts, port_tiles
from fgen.terrain.model import Area, Patch, Terrain, background

FLAT = "flat"
REAL_MAP = "real-map"
RED_SCIENCE = "red-science"
RED_SCIENCE_RATES = (0.5, 1.0)  # packs/s tiers of the red-science scenario
RED_RECIPE = "automation-science-pack"
GREEN_SCIENCE = "green-science"
GREEN_SCIENCE_RATES = (0.5, 1.0)  # packs/s tiers of the green-science scenario
GREEN_RECIPE = "logistic-science-pack"
# the green chain as characterized in phase 4b (``direct_chain_sweep``: the given tiers,
# fast + long-handed inserters, six final machines per period), lane kind only; the full
# palette on this chain has never been characterized and found no period in 17 minutes
GREEN_CHAIN = DirectChainParams(
    recipe=GREEN_RECIPE,
    belt_inputs=("electronic-circuit",),
    extra_inserters=("long-handed-inserter",),
    max_lane_consumers=6,
    intermediates="lane",
    palette="given",
)
TOLERANCE = 0.05  # M5: plates >= 95% of min(ore belt, 7.5)
FLAT_AREA: Area = (Tile(-40, -30), Tile(100, 40))
MINING_FAMILY = "anchor/mining-patch"
FIELD_FAMILY = of.FAMILY  # plan-phase10 B: pumpjacks on an oil field
FILL_FACTOR = 2.0  # measured warm-up = base + this x the estimated buffer fill time (phase 8:
#   1.25 left small-surplus links still filling; the estimate counts belts only)


def red_case(rate: float) -> str:
    return f"{RED_SCIENCE}-{rate:g}"


def green_case(rate: float) -> str:
    return f"{GREEN_SCIENCE}-{rate:g}"


def _iface(unit: Unit, kind: str, role: str, material: str | None = None) -> int:
    for k, i in enumerate(unit.interfaces):
        if i.kind == kind and i.role == role and (material is None or i.material == material):
            return k
    raise KeyError((kind, role, material))


def _item_ports(unit: Unit, role: str) -> list[tuple[int, Interface]]:
    return [
        (k, i)
        for k, i in enumerate(unit.interfaces)
        if i.kind == "item" and i.role == role and i.material is not None
    ]


def _material_ports(unit: Unit, role: str) -> list[tuple[int, Interface]]:
    """Item and fluid ports carrying a material (plan-phase10 B: the flow graph and the
    supply rule see pipes as well as belts; a unit without fluid ports has exactly its
    item ports here)."""
    return [
        (k, i)
        for k, i in enumerate(unit.interfaces)
        if i.kind in ("item", "fluid") and i.role == role and i.material is not None
    ]


def add_fixtures(
    plan: SitePlan,
    name: str,
    unit: Unit,
    gd: GameData,
    supplied: Callable[[str], bool] | None = None,
    *,
    power: bool = True,
) -> None:
    """A source fixture for every unlinked item input of ``name`` (except those whose
    material ``supplied`` says a generated unit will feed later), a sink for every
    unlinked item output, and (once per plan, unless ``power`` is False: a power unit
    supplies the site, plan-phase10 10C) a power fixture linked to its power input.
    Fixture names are ``<unit>.<material>`` / ``<unit>.power``."""
    linked = {ep for ln in plan.links for ep in (ln.src, ln.dst) if ep.unit == name}
    for k, i in _item_ports(unit, "input"):
        if Endpoint(name, k) in linked or (supplied is not None and supplied(str(i.material))):
            continue
        fx = f"{name}.{i.material}"
        plan.free.append((fx, hs.source_unit(gd, str(i.material), _belt(i))))
        plan.links.append(Link(Endpoint(fx, 0), Endpoint(name, k), fx))
    for k, i in _item_ports(unit, "output"):
        if Endpoint(name, k) in linked:
            continue
        fx = f"{name}.{i.material}"
        plan.free.append((fx, hs.sink_unit(gd, str(i.material), _belt(i))))
        plan.links.append(Link(Endpoint(name, k), Endpoint(fx, 0), fx))
    for k, i in enumerate(unit.interfaces):  # plan-phase10 B: unlinked fluid ports
        if i.kind != "fluid" or i.material is None or Endpoint(name, k) in linked:
            continue
        m = str(i.material)
        if i.role == "input" and supplied is not None and supplied(m):
            continue
        fx = f"{name}.{m}"
        if i.role == "input":
            plan.free.append((fx, hs.fluid_source_unit(gd, m)))
            plan.links.append(Link(Endpoint(fx, 0), Endpoint(name, k), fx))
        elif tank.is_byproduct(gd, unit, m):
            # plan-phase18: a recipe's other fluid product goes to a real tank (no
            # fixture: a world station may not leave one), named like a unit of its own
            tn = f"{name}-{m}-tank"
            plan.free.append((tn, tank.generate(gd, m)))
            plan.links.append(Link(Endpoint(name, k), Endpoint(tn, 0), tn))
        else:
            plan.free.append((fx, hs.fluid_sink_unit(gd, m)))
            plan.links.append(Link(Endpoint(name, k), Endpoint(fx, 0), fx))
    has_power = not power
    has_power |= any(u.unit.meta.get("fixture", {}).get("kind") == "power" for u in plan.fixed)
    has_power |= any(u.meta.get("fixture", {}).get("kind") == "power" for _, u in plan.free)
    for k, i in enumerate(unit.interfaces):
        if i.kind == "power" and i.role == "input" and not has_power:
            if i.entity is None:
                raise ValueError(f"{name}#{k}: power port names no pole")
            plan.free.append(("power", hs.power_unit(gd, i.entity)))
            plan.links.append(Link(Endpoint("power", 0), Endpoint(name, k), "power"))
            has_power = True


def _belt(i: Interface) -> str:
    if i.entity is None:
        raise ValueError(f"item port at {i.tile} names no belt entity")
    return i.entity


# ---- scenarios -------------------------------------------------------------------------


def flat_plan(gd: GameData, terrain: Terrain, rate: float = 7.5) -> SitePlan:
    """M4: one smelting row, every port on a fixture."""
    p = SmeltingRowParams(target_rate=rate)
    row = gen_smelting(p, gd)
    plan = SitePlan(terrain, free=[("row", row)])
    add_fixtures(plan, "row", row, gd)
    return plan


def flat_site(gd: GameData, terrain: Terrain, rate: float = 7.5) -> Site:
    return plan_and_connect(flat_plan(gd, terrain, rate), gd)[0]


def choose_mining(
    gd: GameData,
    terrain: Terrain,
    patch: Patch,
    *,
    max_rate: float,
    window_s: float,
    base: MiningPatchParams | None = None,
) -> MiningPatchParams:
    """One-belt mining params for the end-to-end site: for each axis and flow, raise
    ``min_ore_amount_per_drill`` until no drill can run dry within ``window_s`` (as in
    phase 2), then keep the variant with the highest belt rate not above the cap. The
    cap is ``max_rate`` (what the consumer needs) rounded up to whole drills: a consumer
    asking 0.75/s from 0.5/s drills gets two drills, not one (phase 8: the green 0.5
    station's copper mine starved its row), the surplus backs up on the belt. Every
    variant is asked for at most the cap per belt (``max_belt_rate``: the generator cuts
    upstream drills). A fixed selection rule, not a search over layouts; the patch's
    resource comes from ``patch``."""
    from fgen.geom import mining as mining_geom

    base = base or MiningPatchParams(max_belts=1)
    per_drill = mining_geom.drill_rate(gd, base.drill, patch.resource)
    cap = math.ceil(max_rate / per_drill - 1e-9) * per_drill
    base = replace(base, resource=patch.resource, max_belt_rate=cap)
    max_rate = cap
    need = math.ceil(per_drill * window_s)
    best: tuple[float, MiningPatchParams] | None = None
    for axis in ("x", "y"):
        for flow in ("+", "-"):
            p = replace(base, axis=axis, flow=flow)  # type: ignore[arg-type]
            u = gen_mining(p, gd, patch, terrain)
            while (u.meta["anchor"]["first_dry_s_lower_bound"] or 0) < window_s:
                p = replace(p, min_ore_amount_per_drill=max(need, p.min_ore_amount_per_drill * 2))
                u = gen_mining(p, gd, patch, terrain)
            rate = u.meta["anchor"]["rate"]
            if rate <= max_rate + 1e-9 and (best is None or rate > best[0]):
                best = (rate, p)
    if best is None:
        raise ValueError(f"every one-belt variant exceeds {max_rate:g}/s")
    return best[1]


@dataclass(frozen=True)
class MineSpec:
    """A whole-patch mine (``StationSpec.mines``, holo 2026-11-11): the patch is mined
    once, loosely (drills apart by their search area, none on a sliver of ore:
    :func:`fgen.gen.mining_outlet.cover_params`), and leaves by one port whatever the
    station's consumers take -- the rest is for whoever comes later: it leaves through
    an anchor unit (``fgen.gen.anchor``) with ``spare`` unlinked ports that promise all
    this station does not take (0: no anchor of the mine's own; ``StationSpec.anchors``
    may still ask one). ``share``: the part of a drill's search area that must lie on
    the patch; ``axis`` / ``flow``: the belt rows' direction (None: chosen,
    :func:`patch_mine`)."""

    share: float = 0.25
    axis: str | None = None
    flow: str | None = None
    spare: int = 1
    # the variants worth choosing among by where their outlet lies: those that give at
    # least this part of what the best variant gives (1: the one that gives most; 0: the
    # outlet's place alone decides). A set number, not a measured one (VERIFY §26)
    keep: float = 0.9

    def __post_init__(self) -> None:
        if not 0 <= self.keep <= 1:
            raise ValueError(f"mine keep {self.keep!r}: a part of the best rate, 0 <= k <= 1")
        if isinstance(self.spare, bool) or not isinstance(self.spare, int) or self.spare < 0:
            raise ValueError(f"mine spare {self.spare!r}: a number of ports >= 0")
        if not 0 < self.share <= 1:
            raise ValueError(f"mine share {self.share!r}: a part of the search area, 0 < s <= 1")
        if self.axis not in (None, "x", "y"):
            raise ValueError(f'mine axis {self.axis!r}: "x", "y" or null')
        if self.flow not in (None, "+", "-"):
            raise ValueError(f'mine flow {self.flow!r}: "+", "-" or null')


DRY_DOUBLINGS = 8  # times a variant's ore-per-drill floor is doubled before it is dropped


def patch_mines(
    gd: GameData,
    terrain: Terrain,
    patch: Patch,
    m: MineSpec,
    *,
    window_s: float,
    base: MiningPatchParams | None = None,
) -> list[Unit]:
    """The whole-patch mining units ``m`` allows on ``patch``: one per axis and flow
    that fits (loose rows, every drill with ore for ``window_s``, the rows merged into
    one outlet past the unit); ``base`` gives the tiers (drill, belt, pole)."""
    tiers = {} if base is None else {"drill": base.drill, "belt": base.belt, "pole": base.pole}
    out: list[Unit] = []
    for axis in ("x", "y"):
        for flow in ("+", "-"):
            if m.axis not in (None, axis) or m.flow not in (None, flow):
                continue
            p = mo.cover_params(
                gd, patch.resource, share=m.share, last_s=window_s, axis=axis, flow=flow, **tiers
            )
            try:
                u = gen_mining(p, gd, patch, terrain)
                for _ in range(DRY_DOUBLINGS):
                    if (u.meta["anchor"]["first_dry_s_lower_bound"] or 0) >= window_s:
                        break
                    p = replace(p, min_ore_amount_per_drill=p.min_ore_amount_per_drill * 2)
                    u = gen_mining(p, gd, patch, terrain)
                else:
                    continue
                out.append(mo.with_outlet(u, gd, terrain))
            except Infeasible:
                continue
    return out


def patch_mine(
    units: list[Unit],
    wanted: float,
    toward: tuple[float, float],
    resource: str = "",
    keep: float = 0.9,
) -> Unit:
    """The whole-patch variant a station takes: among those whose outlet gives what its
    consumers ask (``wanted``) and at least ``keep`` of what the best variant gives (the
    patch is to be mined whole: a variant that leaves a third of it is not that), the one
    whose outlet lies nearest ``toward`` (the middle of the station's patches: the
    buffer follows the outlet, the smelter the buffer -- an outlet facing away drags
    them all to the far side, 15-interfaces.md); when none gives enough, the one that
    gives most (the plan is then refused as short). A fixed rule; ``MineSpec.axis`` /
    ``flow`` pin the variant instead."""
    if not units:
        raise Infeasible(f"no whole-patch mine fits on the {resource} patch")
    rates = [port_rate(_one_output(u)[1]) for u in units]
    floor = max(wanted, keep * max(rates)) - 1e-9

    def key(k: int) -> tuple[bool, float, float, int]:
        i = _one_output(units[k])[1]
        short = rates[k] < floor
        d = abs(i.tile.x - toward[0]) + abs(i.tile.y - toward[1])
        return (short, 0.0 if short else d, -rates[k], k)

    return units[min(range(len(units)), key=key)]


def port_rate(i: Interface) -> float:
    """What an output port gives: its fixed rate, or an on-demand port's limit."""
    rp = i.rate_profile
    return i.fixed_rate() or (rp.limit if rp is not None and i.on_demand() else None) or 0.0


def _one_output(unit: Unit) -> tuple[int, Interface]:
    outs = _item_ports(unit, "output")
    if len(outs) != 1:
        raise ValueError(f"expected one item output, got {len(outs)}")
    return outs[0]


def _output_of(unit: Unit, material: str) -> tuple[int, Interface]:
    """The output port carrying ``material`` (item or fluid): a refinery has no item
    output, a chain one item output (plan-phase10 B)."""
    outs = [(k, i) for k, i in _material_ports(unit, "output") if i.material == material]
    if len(outs) != 1:
        raise ValueError(f"expected one {material} output, got {len(outs)}")
    return outs[0]


def real_map_plan(
    gd: GameData,
    terrain: Terrain,
    patch: Patch,
    *,
    mining: MiningPatchParams | None = None,
    max_rate: float = 7.5,
) -> SitePlan:
    """M5: mining unit on ``patch`` (one belt) -> a smelting row sized to the belt's
    initial rate (at most ``max_rate``) -> fixtures."""
    mp = mining or MiningPatchParams(max_belts=1, resource=patch.resource)
    unit = gen_mining(mp, gd, patch, terrain)
    ore_out, ore_iface = _one_output(unit)
    rate = min(ore_iface.fixed_rate() or 0.0, max_rate)
    sp = SmeltingRowParams(target_rate=rate, belt=mp.belt)
    row = gen_smelting(sp, gd)
    ore_k = _iface(row, "item", "input", ore_iface.material)
    plan = SitePlan(
        terrain,
        fixed=[PlacedUnit("mine", unit)],
        free=[("row", row)],
        links=[Link(Endpoint("mine", ore_out), Endpoint("row", ore_k), "ore")],
    )
    add_fixtures(plan, "row", row, gd)
    return plan


def real_map_site(
    gd: GameData,
    terrain: Terrain,
    patch: Patch,
    *,
    mining: MiningPatchParams | None = None,
    max_rate: float = 7.5,
) -> Site:
    plan = real_map_plan(gd, terrain, patch, mining=mining, max_rate=max_rate)
    return plan_and_connect(plan, gd)[0]


def smelting_for(need: Interface, gd: GameData, **params: Any) -> SmeltingRowParams:
    """The smelting row that feeds input port ``need`` (its material, its ``MinRate``)."""
    product = str(need.material)
    recipe = next(
        (n for n, r in sorted(gd.recipes.items()) if tp.main_product(gd, n)[0] == product),
        None,
    )
    if recipe is None:
        raise ValueError(f"no recipe makes {product}")
    rate = need.min_rate() or need.fixed_rate() or 0.0
    return SmeltingRowParams(recipe=recipe, target_rate=rate, belt=_belt(need), **params)


# ---- who supplies a material (plan-phase8 task A) ---------------------------------------
#
# One rule, read off the game data, never off a material's name: the product of a
# resource comes from an anchored mining unit (when the site has a patch for it; a
# resource without a patch, coal here, is left to a fixture); the main product of a
# recipe the smelting row's furnace can craft comes from a smelting row; of a recipe the
# direct chain's machine can craft, from a direct chain; anything else from a fixture.
# A material several generated units want is made by one supplier sized to the sum of
# their ``MinRate`` and handed out through a splitter (``fgen.gen.junction``).

MINE, ROW, CHAIN = "mine", "row", "chain"
FIELD = "field"  # plan-phase10 B: a resource whose product is a fluid (oil: pumpjacks)
WATER = "water"  # plan-phase10 10D: a fluid the shore's tiles give an offshore pump
TOP_NAME = "science"  # the site's product unit (the red/green science chain)


def recipe_for(gd: GameData, material: str, machine: str) -> str | None:
    """The first recipe (by name) whose main product is ``material`` and which
    ``machine`` can craft; None when there is none."""
    cats = set(gd.entity(machine).crafting_categories or ())
    for n, r in sorted(gd.recipes.items()):
        if tp.main_product(gd, n)[0] == material and set(r.categories) & cats:
            return n
    return None


def other_machine_recipe(gd: GameData, material: str) -> tuple[str, str] | None:
    """``(recipe, machine)``: the first recipe (by name) whose main product is
    ``material`` that some crafting machine of the data can craft, with the first such
    machine (by name) -- the chemical plant for plastic, the oil refinery for petroleum
    gas (``basic-oil-processing`` sorts before ``light-oil-cracking``; advanced oil
    processing's main product is heavy oil). Read off the data, never a name."""
    machines = sorted(n for n, e in gd.entities.items() if e.type == "assembling-machine")
    for r in sorted(gd.recipes):
        if tp.main_product(gd, r)[0] != material:
            continue
        cats = set(gd.recipe(r).categories)
        for m in machines:
            if cats & set(gd.entity(m).crafting_categories or ()):
                return r, m
    return None


def supplier_family(
    gd: GameData,
    material: str,
    patches: dict[str, Patch],
    *,
    furnace: str | None = None,
    machine: str | None = None,
    water: bool = False,
) -> tuple[str, str] | None:
    """``(family, recipe or resource)`` that makes ``material`` in a site, or None for a
    fixture (see the section comment). Plan-phase10 B adds, after the old rules: a
    resource whose product is a fluid is an oil field (``FIELD``, pumpjacks); a recipe
    no furnace or default machine crafts but another crafting machine of the data does
    is a chain on that machine (:func:`other_machine_recipe`). Plan-phase10 10D: with
    ``water`` (the site has a water source), a fluid an offshore pump of the data pumps
    (:func:`fgen.gen.water.pumpable`) comes from a pump on the shore (``WATER``, the
    pump entity), before any recipe rule."""
    furnace = furnace or SmeltingRowParams().furnace
    machine = machine or DirectChainParams().machine
    for name, res in sorted(gd.resources.items()):
        if res.product == material:
            if name not in patches:
                return None
            return (FIELD if gd.is_fluid(material) else MINE), name
    if water and gd.is_fluid(material):
        pump = WaterSourceParams().pump
        if wt.pumpable(gd, material):
            return WATER, pump
    r = recipe_for(gd, material, furnace)
    if r is not None:
        return ROW, r
    r = recipe_for(gd, material, machine)
    if r is not None:
        return CHAIN, r
    other = other_machine_recipe(gd, material)
    if other is not None:
        return CHAIN, other[0]
    return None


def chain_machine(gd: GameData, recipe: str, machine: str) -> str:
    """``machine`` when it can craft ``recipe``, else the first crafting machine of the
    data (by name) that can."""
    cats = set(gd.recipe(recipe).categories)
    if cats & set(gd.entity(machine).crafting_categories or ()):
        return machine
    for m in sorted(n for n, e in gd.entities.items() if e.type == "assembling-machine"):
        if cats & set(gd.entity(m).crafting_categories or ()):
            return m
    raise ValueError(f"no crafting machine crafts {recipe}")


def chain_fluid_inputs(p: DirectChainParams, gd: GameData) -> list[str]:
    """The fluids a chain with ``p`` takes on pipes (its recipes' fluid ingredients)."""
    out: list[str] = []
    for r in (p.recipe, *(rec for _, rec in dc.tree(p, gd))):
        for n, _ in gd.recipe(r).ingredients:
            if gd.is_fluid(n) and n not in out:
                out.append(n)
    return out


def chain_inputs(p: DirectChainParams, gd: GameData) -> list[str]:
    """The item materials a chain with ``p`` takes from outside (its recipe tree's
    ingredients that it does not make itself), without solving it."""
    inter = dc.tree(p, gd)
    made = {item for item, _ in inter}
    out: list[str] = []
    for r in (p.recipe, *(rec for _, rec in inter)):
        for n, _ in gd.recipe(r).ingredients:
            if n not in made and n not in out and not gd.is_fluid(n):
                out.append(n)
    return out


def stage_name(material: str) -> str:
    """Display stem of a material for unit names (``iron-plate`` / ``iron-ore`` ->
    ``iron``); naming only."""
    for suffix in ("-plate", "-ore"):
        if material.endswith(suffix):
            return material.removesuffix(suffix)
    return material


@dataclass(frozen=True)
class OutletSpec:
    """An outlet station (plan-phase15 §2.1, ``StationSpec.outlet``): the product is not
    consumed here -- no sink, no labs -- and leaves through anchor units whose outputs
    are all spare, ``ports`` of them, promising the station's rate between them (on
    demand once deployed: ``fgen.world.god.record_unit``). A rate above one smelting
    row is split into rows, the ports packed onto them like consumers are."""

    ports: int = 1

    def __post_init__(self) -> None:
        if isinstance(self.ports, bool) or not isinstance(self.ports, int) or self.ports < 1:
            raise ValueError(f"outlet ports must be a whole number >= 1, got {self.ports!r}")


@dataclass(frozen=True)
class GridSpec:
    """A deployed plant's grid a station joins instead of building a plant of its own
    (plan-phase15 §2.4). ``plant``: the plant's record name (the sentences' and the
    bookkeeping's). ``end``: a deployed unit of that grid carrying a pole to chain from
    (``fgen.world.god.record_unit``: a fixed end, neither rebuilt nor recorded again);
    None when a fixed end the plan already has (a supply, a delivery) is on the grid.
    ``capacity_w`` / ``drawn_w``: what the plant makes and what is drawn from it
    already -- the station is refused before placement when its peak draw does not fit
    (None: not checked)."""

    plant: str
    end: PlacedUnit | None = None
    capacity_w: float | None = None
    drawn_w: float = 0.0


def draw_w(gd: GameData, units: Iterable[Unit]) -> float:
    """The peak electric draw of a station's own units (watts): fixtures and the fixed
    ends rebuilt from records (other stations' units) left out."""
    return pw.site_demand_w(
        gd, [u for u in units if "fixture" not in u.meta and "record" not in u.meta]
    )


@dataclass
class StationSpec:
    """What :func:`station_plan` builds: ``product`` at ``rate``/s from ``patches``
    (resource name -> patch). ``chains`` gives the chain parameters per product
    (``recipe`` and ``target_rate`` are set by the planner); ``units`` caches generated
    chains by ``(product, rate)`` across plans (the solver takes a while)."""

    product: str
    rate: float
    patches: dict[str, Patch]
    window_s: float
    chains: dict[str, DirectChainParams] = field(default_factory=dict)
    mining: MiningPatchParams | None = None
    units: dict[tuple[str, float], Unit] = field(default_factory=dict)
    top_name: str = TOP_NAME
    costs: PlaceCosts | None = None
    route_costs: RouteCosts | None = None  # plan-phase13: the router's weights / budget
    order_priority: tuple[str, ...] | None = None
    suggest: bool = True  # False: an infeasible chain skips its re-solves for suggestions
    # plan-phase10 10C: "fixture" = an energy-interface fixture powers the site (the
    # behaviour before 10C); "steam" = a steam plant anchored on the shore nearest the
    # fuel's patch (``fgen.gen.power``), its fuel supplied like any material
    power: str = "fixture"
    power_params: pw.SteamPowerParams | None = None
    # plan-phase10 10D: "fixture" = a fluid the shore gives (water) comes from a fluid
    # fixture (the behaviour before 10D); "pump" = from an offshore pump anchored on
    # the shore nearest its consumer's upstream anchors (``fgen.gen.water``)
    water: str = "fixture"
    # plan-phase10 10G (B12): the product's chain is sized to ``rate x (1 + headroom)``
    # (everything upstream follows its contracts), the same idea as the steam plant's
    # ``SteamPowerParams.headroom``; 0 = sized to exactly ``rate`` (the behaviour before)
    headroom: float = 0.0
    # plan-phase11 item 1: what takes the product in a world (a lab bank,
    # ``fgen.gen.lab_bank``) in place of the counting sink a measurement uses:
    # ``consumer(gd, product, rate)`` returns a unit whose first item input of the
    # product is linked to the product's output; it is in the plan before the steam
    # plant is sized, so the plant covers it. None = a sink fixture (the behaviour before).
    consumer: Callable[[GameData, str, float], Unit] | None = None
    # plan-phase12 (the green leg): other materials the consumer takes, items/s — the
    # station makes each with its own chain and links it to the consumer's input of it
    # (a lab bank's second pack); their recipe trees count in :func:`demand_counts`
    co_products: dict[str, float] = field(default_factory=dict)
    # plan-phase13 §2.1: materials that leave their producer through an anchor unit
    # (``fgen.gen.anchor``): the consumers take its first outputs, ``spare`` outputs stay
    # unlinked for a later station and the producer is sized ``reserve`` items/s above
    # the consumers' shares
    anchors: dict[str, an.AnchorSpec] = field(default_factory=dict)
    # plan-phase13 §2.1: materials an already deployed unit supplies -- ``(unit, port)``
    # in world coordinates (``fgen.world.god.record_unit``): it goes to ``fixed`` as is
    # (not re-placed, not rebuilt) and the consumers link to that port; its contract
    # (``fixed_rate``) must cover what they ask (``SitePlan.supplies``)
    external: dict[str, tuple[PlacedUnit, int]] = field(default_factory=dict)
    # holo 2026-11-11: materials that leave their producer through a chest buffer
    # (``fgen.gen.buffer``, a unit of the site between the producer and whatever takes
    # the material -- its consumer, a splitter, an anchor): what is upstream runs at its
    # own rate, the stock is one reading, the ground it would grow into is kept
    buffers: dict[str, bf.BufferSpec] = field(default_factory=dict)
    # holo 2026-11-11: materials mined the whole patch at once, one outlet
    # (:class:`MineSpec`): the mine is not cut to this station's consumers, what they
    # leave is the next station's (an anchor's spare ports then promise all of it)
    mines: dict[str, MineSpec] = field(default_factory=dict)
    # holo 2026-11-11: materials smelted in a double-row block
    # (``fgen.gen.smelting_block``: two furnace rows over one output belt) in place of
    # the single row; the feed contract is the row's
    blocks: tuple[str, ...] = ()
    # plan-phase15 §2.1: the product leaves the station through spare ports instead of
    # being consumed (:class:`OutletSpec`); any material the station can make
    outlet: OutletSpec | None = None
    # plan-phase15 §2.2, a research centre: the station is ``consumer``'s unit alone (a
    # lab bank with one input per pack), nothing is made here and its item inputs stay
    # open -- no fixture -- for the stations that will deliver to them; it stands
    # nearest ``near`` (default: the map's origin), having no link to stand by
    labs_only: bool = False
    near: Tile | None = None
    # plan-phase15 §2.3: the product goes into a free input port of an already deployed
    # unit -- ``(unit, port)`` rebuilt from its record (``fgen.world.god.record_unit``),
    # a fixed end like ``external``'s: no sink, no labs, no other pack made here
    deliver: tuple[PlacedUnit, int] | None = None
    # plan-phase15 §2.4, a plant station: the steam plant alone (``power`` must be
    # "steam"), sized to ``plant_w`` watts for whoever joins its grid later -- its own
    # inserters and its fuel mine come on top, as for any plant; it is anchored on the
    # shore nearest ``near`` when that is given
    plant_only: bool = False
    plant_w: float = 0.0
    # plan-phase15 §2.4: the station joins a deployed plant's grid (:class:`GridSpec`)
    # -- no plant, no fuel mine for one, no power fixture; whatever ``power`` says
    grid: GridSpec | None = None
    mine_cache: dict[str, list[Unit]] = field(default_factory=dict, repr=False)

    def sized_rate(self) -> float:
        """The rate the product's chain is generated at."""
        if self.headroom < 0:
            raise ValueError(f"headroom must be >= 0, got {self.headroom}")
        return self.rate * (1.0 + self.headroom) if self.headroom else self.rate

    def pumps(self) -> bool:
        if self.water not in ("fixture", "pump"):
            raise ValueError(f"unknown water mode {self.water!r} (fixture | pump)")
        return self.water == "pump"

    def family(self, gd: GameData, material: str) -> tuple[str, str] | None:
        """:func:`supplier_family` of ``material`` in this station."""
        return supplier_family(gd, material, self.patches, water=self.pumps())

    def centre(self) -> tuple[float, float]:
        """The middle of the station's patches (their centroids' mean); of the ports it
        is supplied from when it has no patch of its own."""
        cs = [p.centroid() for p in self.patches.values()]
        if not cs:
            cs = [
                (i.tile.x + 0.5, i.tile.y + 0.5)
                for pu, k in self.external.values()
                for i in [pu.unit.interfaces[k]]
            ]
        if not cs:
            return 0.0, 0.0
        return sum(c[0] for c in cs) / len(cs), sum(c[1] for c in cs) / len(cs)

    def mine(self, gd: GameData, terrain: Terrain, material: str, total: float) -> Unit:
        """The mining unit of ``material`` (a mined one) for consumers asking ``total``:
        one belt cut to them (:func:`choose_mining`), or the whole patch
        (``mines``, :func:`patch_mine`)."""
        fam = self.family(gd, material)
        assert fam is not None and fam[0] == MINE
        patch = self.patches[fam[1]]
        m = self.mines.get(material)
        if m is None:
            mp = choose_mining(
                gd, terrain, patch, max_rate=total, window_s=self.window_s, base=self.mining
            )
            return gen_mining(mp, gd, patch, terrain)
        if material not in self.mine_cache:
            self.mine_cache[material] = patch_mines(
                gd, terrain, patch, m, window_s=self.window_s, base=self.mining
            )
        return patch_mine(self.mine_cache[material], total, self.centre(), fam[1], m.keep)

    def steam(self) -> pw.SteamPowerParams | None:
        if self.grid is not None and not self.plant_only:
            return None  # plan-phase15 §2.4: a deployed plant powers the station
        if self.power == "fixture":
            return None
        if self.power != "steam":
            raise ValueError(f"unknown power mode {self.power!r} (fixture | steam)")
        return self.power_params or pw.SteamPowerParams(demand_w=0.0)

    def chain_params(
        self, product: str, rate: float, gd: GameData | None = None, recipe: str | None = None
    ) -> DirectChainParams:
        """The chain making ``product``: ``recipe`` (default: the product's name, as
        before), on the given machine or, with ``gd``, the first that can craft it
        (plan-phase10 B: plastic on the chemical plant, gas on the refinery)."""
        base = self.chains.get(product) or DirectChainParams()
        p = replace(base, recipe=recipe or product, target_rate=rate)
        if gd is not None:
            m = chain_machine(gd, p.recipe, p.machine)
            if m != p.machine:
                p = replace(p, machine=m)
            if product not in self.chains:
                p = auto_split(p, gd)
        return p


MAX_TREE = 5  # intermediates one chain makes itself; green (5) always solved, blue (6) did not
# machines of one intermediate per final machine above which it gets a chain of its own:
# a period runs its final machines at full speed, so a fast final recipe on a slow
# ingredient multiplies the period (construction robot: 40 frame assemblers per robot
# assembler); red, green, blue and circuits stay below 2
MAX_RATIO = 12
# a chain whose own recipe takes a fluid (pipes and belts in one period) keeps at most
# this many intermediates: electric engine units on lubricant with their 5 timed out
# in every period type (plan-phase18 milestone 4); plastic and sulfuric acid have none
MAX_TREE_FLUID = 1


def auto_split(p: DirectChainParams, gd: GameData) -> DirectChainParams:
    """plan-phase18: a chain is not solved as one when its recipe tree has more than
    :data:`MAX_TREE` intermediates (:data:`MAX_TREE_FLUID` when the recipe takes a
    fluid) (world epsilon, milestone 3: the blue-pack tree as one
    chain enumerated for 70 minutes; split into engines and advanced circuits, the
    station planned in 4.5) or some intermediate needs more than :data:`MAX_RATIO`
    machines per final machine (milestone 4: construction robots on frames). Then a
    direct ingredient of the recipe comes on a belt (``belt_inputs``) and the station
    makes it in a chain of its own: for a large tree every one with craftable
    ingredients of its own, for a large ratio the one whose part of the tree holds it.
    Chains with ``belt_inputs`` given and the rest are returned as they are."""
    from fgen.gen.direct_chain import exact_counts, tree

    if p.belt_inputs:
        return p
    inter = dict(tree(p, gd))
    if not inter:
        return p
    direct = [n for n, _ in gd.recipe(p.recipe).ingredients if n in inter]
    split: list[str] = []
    fluid = any(gd.is_fluid(n) for n, _ in gd.recipe(p.recipe).ingredients)
    if len(inter) > (MAX_TREE_FLUID if fluid else MAX_TREE):
        split = [n for n in direct if any(m in inter for m, _ in gd.recipe(inter[n]).ingredients)]
    else:
        try:
            counts = exact_counts(p, gd)
        except ValueError:
            counts = {}
        for n in direct:
            under = _subtree(gd, n, inter)
            if any(float(counts.get(inter[m], 0)) > MAX_RATIO for m in under):
                split.append(n)
    return replace(p, belt_inputs=tuple(split)) if split else p


def _subtree(gd: GameData, item: str, inter: dict[str, str]) -> set[str]:
    """``item`` and every intermediate below it (``inter``: item -> recipe)."""
    out, queue = set(), [item]
    while queue:
        n = queue.pop()
        if n in out or n not in inter:
            continue
        out.add(n)
        queue += [m for m, _ in gd.recipe(inter[n]).ingredients]
    return out


def demand_counts(spec: StationSpec, gd: GameData) -> dict[str, int]:
    """How many generated units will want each material (fixtures excluded): walks the
    recipe tree of the station without generating anything, so the planner knows when
    the last consumer of a material has been generated."""
    counts: dict[str, int] = {}
    seen: set[str] = set()
    # a research centre makes nothing: only its plant's fuel is wanted (below)
    nothing = spec.labs_only or spec.plant_only  # (a plant station: its fuel only)
    queue = [] if nothing else [spec.product, *spec.co_products]
    while queue:
        m = queue.pop(0)
        if m in seen:
            continue
        seen.add(m)
        if m in spec.external:
            continue  # supplied from outside the station: nothing below it is made here
        fam = spec.family(gd, m)
        if fam is None:
            continue
        kind, what = fam
        if kind == CHAIN:
            p = spec.chain_params(m, spec.rate, gd, what)
            inputs = chain_inputs(p, gd) + chain_fluid_inputs(p, gd)
        elif kind == ROW:
            inputs = [n for n, _ in gd.recipe(what).ingredients]
            fuel = row_fuel(gd)
            if fuel is not None:  # a burner row's fuel port is a consumer too (10C)
                inputs.append(fuel)
        else:
            inputs = []
        for n in inputs:
            if n in spec.external or spec.family(gd, n) is not None:
                counts[n] = counts.get(n, 0) + 1
                queue.append(n)
    sp = spec.steam()
    if sp is not None and spec.family(gd, sp.fuel) is not None:
        counts[sp.fuel] = counts.get(sp.fuel, 0) + 1  # the plant burns it (10C)
    return counts


def row_fuel(gd: GameData, p: SmeltingRowParams | None = None) -> str | None:
    """The fuel a smelting row's furnaces burn (None: an electric furnace)."""
    p = p or SmeltingRowParams()
    return p.fuel if gd.entity(p.furnace).is_burner and p.fuel_lane else None


def _chain(spec: StationSpec, p: DirectChainParams, gd: GameData) -> Unit:
    # the keyword only when it is off: callers (and test doubles) see the old call
    with timing.span("chain", product=p.recipe):
        return gen_chain(p, gd) if spec.suggest else gen_chain(p, gd, suggest=False)


def station_plan(gd: GameData, terrain: Terrain, spec: StationSpec) -> SitePlan:
    """A site that makes ``spec.product`` at ``spec.rate``/s from the patches: the
    product's chain, then (depth first, in port order) a supplier per input material
    sized to what its consumers' contracts need (:func:`supplier_family`); a material
    wanted by several units gets one supplier sized to the sum and a splitter between.
    Anchored mines go to ``fixed``, everything else to ``free``; every unlinked port gets
    a fixture (:func:`add_fixtures`). Nothing here is a coordinate.
    Plan-phase15 §2.1: with ``spec.outlet`` the product (mined, smelted or made by a
    chain) has no sink and no consumer of the station's own; it leaves through anchors
    whose outputs are all spare."""
    library.drop_pending()  # plan-phase9 F1: the chains offered from here on are this site's
    plan = SitePlan(terrain)
    if spec.costs is not None:
        plan.costs = spec.costs
    if spec.route_costs is not None:
        plan.route_costs = spec.route_costs
    if spec.order_priority is not None:
        plan.order_priority = tuple(spec.order_priority)
    counts = demand_counts(spec, gd)
    steam = spec.steam()
    # plan-phase15 §2.4: a station on a deployed plant's grid has neither plant nor
    # power fixture; its poles are chained to the grid's fixed end
    fixture_power = steam is None and spec.grid is None
    wanted: dict[str, list[tuple[str, int, Interface]]] = {}
    names: set[str] = set()
    first: set[str] = set()  # consumers served first (a splitter's priority side): the plant
    anchored: dict[str, str] = {}  # anchored supplier -> its resource (10D: water_near)
    pumps: list[tuple[str, Unit]] = []  # water sources, anchored last (10D)
    buffered_materials: set[str] = set()
    for m in spec.buffers:  # refused here: a buffer nobody would build is a silent no
        if gd.is_fluid(m):
            raise Infeasible(f"buffers: {m} is a fluid; its buffer is a tank, not built yet")
        if m in spec.external:
            raise Infeasible(
                f"buffers: {m} comes from a deployed unit; buffer it where it is produced"
            )
    for what, ms, kind in (("mines", spec.mines, MINE), ("blocks", spec.blocks, ROW)):
        for m in ms:  # refused here, like a buffer nobody would build
            fam = None if m in spec.external else spec.family(gd, m)
            if fam is None or fam[0] != kind:
                how = "mined from a patch" if kind == MINE else "smelted"
                raise Infeasible(f"{what}: {m} is not {how} in this station")
    shaped: set[str] = set()  # the ``mines`` / ``blocks`` materials that were built
    if spec.plant_only:  # plan-phase15 §2.4: refused here, before anything is generated
        given = {
            "outlet": spec.outlet,
            "deliver": spec.deliver,
            "labs": spec.consumer or spec.labs_only,
            "co_products": spec.co_products,
            "grid": spec.grid,
            "blocks": spec.blocks,
        }
        bad = sorted(k for k, v in given.items() if v)
        if bad:
            raise Infeasible(
                f"power: a plant station is the plant and its fuel alone (no {', '.join(bad)})"
            )
        if steam is None:
            raise Infeasible("power: a plant station is a steam plant (power: steam)")
        if not spec.plant_w > 0:
            raise Infeasible(f"power: watts must be positive, got {spec.plant_w!r}")
        for m in (*spec.anchors, *spec.buffers, *spec.mines, *spec.external):
            if m != steam.fuel:
                raise Infeasible(
                    f"power: a plant station handles its fuel ({steam.fuel}) only, not {m}"
                )
    if spec.labs_only:  # plan-phase15 §2.2: refused here, before anything is generated
        if spec.consumer is None:
            raise Infeasible("labs: a research centre needs its lab bank (consumer)")
        given = {
            "outlet": spec.outlet,
            "deliver": spec.deliver,
            "co_products": spec.co_products,
            "anchors": spec.anchors,
            "supplies": spec.external,
            "buffers": spec.buffers,
        }
        bad = sorted(k for k, v in given.items() if v)
        if bad:
            raise Infeasible(
                f"labs: a research centre makes nothing and takes what is delivered to it "
                f"(no {', '.join(bad)})"
            )
    deliver = spec.deliver
    if deliver is not None:  # plan-phase15 §2.3: refused here, before anything is solved
        m = spec.product
        port = deliver[0].unit.interfaces[deliver[1]]
        where = f"{deliver[0].name}#{deliver[1]}"
        if spec.outlet is not None:
            raise Infeasible("deliver: the product goes to a deployed port, not to an outlet")
        if spec.consumer is not None or spec.co_products:
            raise Infeasible(
                "deliver: the product goes to a deployed port; no labs and no other pack "
                "are built here"
            )
        if port.kind != "item" or port.role != "input" or str(port.material) != m:
            raise Infeasible(f"deliver: {where} is not an input of {m}")
        if m in spec.external:
            raise Infeasible(f"deliver: {m} comes from a deployed unit; nothing is made here")
        if spec.family(gd, m) is None:
            raise Infeasible(f"deliver: this station cannot make {m} (no patch, row or chain)")
        if m in spec.anchors:
            raise Infeasible(f"deliver: {m} is the product; all of it goes to {where}")
        if port.rate is not None and spec.sized_rate() > port.rate + 1e-9:
            raise Infeasible(
                f"deliver: {where} accepts {port.rate:g}/s of {m}, the station makes "
                f"{spec.sized_rate():g}/s",
                [f"rate: {port.rate:g}", "another port"],
            )
    outlet = spec.outlet
    if outlet is not None:  # plan-phase15 §2.1: refused here, before anything is solved
        m = spec.product
        if spec.consumer is not None or spec.co_products:
            raise Infeasible("outlet: the product leaves the station; it has no consumer here")
        if gd.is_fluid(m):
            raise Infeasible(f"outlet: {m} is a fluid; its outlet is a tank, not built yet")
        if m in spec.external:
            raise Infeasible(f"outlet: {m} comes from a deployed unit; take it from that port")
        if spec.family(gd, m) is None:
            raise Infeasible(f"outlet: this station cannot make {m} (no patch, row or chain)")
        if m in spec.anchors:
            raise Infeasible(f"outlet: {m} is the product; its anchor is the outlet's (ports)")
        if spec.headroom:
            raise Infeasible("outlet: headroom is for a consumed product; ask a larger rate")

    def anchor_of(material: str) -> an.AnchorSpec | None:
        """The material's anchor spec; the outlet's for the product of an outlet station
        (every port spare, the whole rate their reserve)."""
        if outlet is not None and material == spec.product:
            return an.AnchorSpec(outlet.ports, spec.rate)
        return spec.anchors.get(material)

    def unique(name: str) -> str:
        n, k = name, 2
        while n in names:
            n, k = f"{name}{k}", k + 1
        names.add(n)
        return n

    def generated(material: str) -> bool:
        return material in spec.external or spec.family(gd, material) is not None

    def consume(name: str, unit: Unit) -> None:
        """Supply the item inputs of a generated unit (its consumers are known)."""
        for k, need in _material_ports(unit, "input"):
            m = str(need.material)
            if not generated(m):
                continue  # a fixture
            wanted.setdefault(m, []).append((name, k, need))
            if len(wanted[m]) >= counts.get(m, 1):
                supply(m)

    def feed(
        material: str,
        src: Endpoint,
        out: Interface,
        consumers: list[tuple[str, int, Interface]],
        rates: list[float],
        anchor: an.AnchorSpec | None = None,
        buffered: bool = True,
    ) -> None:
        """Links from one producer port to its consumers: one link; a fluid's network
        (plan-phase10 10D: one link per consumer from the same port, the router lays
        one pipe network); otherwise one splitter per extra consumer, the first
        consumers taking one side each, the last splitter's second side the rest.
        Plan-phase13 §2.1: a material with an anchor spec goes through one anchor unit
        instead (``anchor`` overrides the spec's, for a second smelting row's share).
        A material with a buffer spec passes a buffer unit first (``spec.buffers``)."""
        b = spec.buffers.get(material) if buffered else None
        if b is not None:  # producer -> buffer; everything below leaves the buffer
            unit = bf.buffer_unit(gd, material, out, b)
            name = unique(f"{src.unit}-buffer")  # named after what it stands behind
            plan.free.append((name, unit))
            plan.links.append(Link(src, Endpoint(name, 0), f"{material}>{name}"))
            src, out = Endpoint(name, 1), unit.interfaces[1]
            buffered_materials.add(material)
        a = anchor if anchor is not None else anchor_of(material)
        if a is not None and not gd.is_fluid(material) and (a.spare > 0 or len(consumers) > 1):
            prio = next((k for k, c in enumerate(consumers) if c[0] in first), None)
            unit = an.anchor_unit(
                gd, material, out, tuple(rates), spare=a.spare, reserve=a.reserve, priority=prio
            )
            name = unique(f"{stage_name(material)}-anchor")
            plan.free.append((name, unit))
            plan.links.append(Link(src, Endpoint(name, 0), material))
            for k, c in enumerate(consumers):
                plan.links.append(
                    Link(Endpoint(name, 1 + k), Endpoint(c[0], c[1]), f"{material}>{c[0]}")
                )
            return
        if len(consumers) == 1:
            plan.links.append(Link(src, Endpoint(consumers[0][0], consumers[0][1]), material))
            return
        if gd.is_fluid(material):
            for c in consumers:
                plan.links.append(Link(src, Endpoint(c[0], c[1]), f"{material}>{c[0]}"))
            return
        rest = list(zip(consumers, rates, strict=True))
        src_iface = out
        while len(rest) > 1:
            (c, r), tail = rest[0], rest[1:]
            shares = (r, sum(x for _, x in tail))
            prio = 0 if c[0] in first else None
            sp_unit = junction.splitter_unit(gd, material, src_iface, shares, priority=prio)
            sp_name = unique(f"{stage_name(material)}-split")
            plan.free.append((sp_name, sp_unit))
            label = material if src.unit != sp_name else f"{material}>{sp_name}"
            plan.links.append(Link(src, Endpoint(sp_name, 0), label))
            plan.links.append(
                Link(Endpoint(sp_name, 1), Endpoint(c[0], c[1]), f"{material}>{c[0]}")
            )
            src, src_iface = Endpoint(sp_name, 2), sp_unit.interfaces[2]
            rest = tail
        ((c, _),) = rest
        plan.links.append(Link(src, Endpoint(c[0], c[1]), f"{material}>{c[0]}"))

    def rows(material: str, what: str, consumers, rates) -> None:  # type: ignore[no-untyped-def]
        """Smelting rows for ``material`` (plan-phase10 10D): the consumers packed into
        as few rows as one row's capacity allows (:func:`pack_rows`, exact); each row
        sized to its consumers' sum and feeding them (:func:`feed`). One row is the
        behaviour before 10D, name for name."""
        # an outlet's rows have no consumer to take the belt tier from: the row's own
        belt = _belt(consumers[0][2]) if consumers else SmeltingRowParams(recipe=what).belt
        block = material in spec.blocks  # holo 2026-11-11: the double-row block
        if block:
            shaped.add(material)
            one = sb.SmeltingBlockParams(recipe=what, belt=belt, buffer=False).row()
        else:
            one = SmeltingRowParams(recipe=what, belt=belt)
        cap = row_max_rate(one, gd)
        # plan-phase15 §2.1: the outlet's ports are packed onto rows like consumers, each
        # an equal share of the rate (a share is what its port's row is sized for)
        n_real = len(consumers)
        ports = outlet.ports if outlet is not None and material == spec.product else 0
        if ports:
            need = max(1, math.ceil(spec.rate / cap - 1e-9))
            if ports < need:
                raise Infeasible(
                    f"outlet: {spec.rate:g}/s of {material} takes {need} smelting rows (one "
                    f"makes at most {cap:g}/s), each with a port of its own: ports >= {need}",
                    [f"outlet ports: {need}"],
                )
        rates = [*rates, *([spec.rate / ports] * ports)] if ports else list(rates)
        bins = pack_rows(rates, cap, material)
        if len(bins) > 1:  # every extra row is one more consumer of its ore and fuel
            extra = [n for n, _ in gd.recipe(what).ingredients]
            fuel = row_fuel(gd)
            if fuel is not None:
                extra.append(fuel)
            for n in extra:
                # a supplied material counts too (world delta, request 004: two rows
                # burning coal from a deployed port asked one by one, the port was
                # linked twice -- once to the first row, once to a splitter)
                if generated(n):
                    counts[n] = counts.get(n, 1) + len(bins) - 1
        # 13 §2.1: the first row carries the reserve (an outlet's ports carry their own)
        a = None if ports else spec.anchors.get(material)
        made = []
        for j, b in enumerate(bins):
            total = sum(rates[k] for k in b) + (a.reserve if a is not None and j == 0 else 0.0)
            if block:
                bp = sb.SmeltingBlockParams(recipe=what, target_rate=total, belt=belt, buffer=False)
                unit = sb.generate(bp, gd)
            else:
                unit = gen_smelting(
                    SmeltingRowParams(recipe=what, target_rate=total, belt=belt), gd
                )
            name = unique(f"{stage_name(material)}-{'block' if block else 'row'}")
            plan.free.append((name, unit))
            consume(name, unit)
            made.append((name, unit, b))
        for j, (name, unit, b) in enumerate(made):
            out_k, out = _output_of(unit, material)
            real = [k for k in b if k < n_real]
            if ports:  # this row's outlet: its ports, promising their shares
                virt = [k for k in b if k >= n_real]
                row_anchor = an.AnchorSpec(len(virt), sum(rates[k] for k in virt))
            else:
                row_anchor = a if j == 0 or a is None else an.AnchorSpec(0, 0.0)
            feed(
                material,
                Endpoint(name, out_k),
                out,
                [consumers[k] for k in real],
                [rates[k] for k in real],
                anchor=row_anchor,
            )
            add_fixtures(plan, name, unit, gd, generated, power=fixture_power)

    def supply(material: str) -> None:
        consumers = sorted(wanted[material], key=lambda c: c[0] not in first)
        rates = [(i.min_rate() or i.fixed_rate() or 0.0) for _, _, i in consumers]
        total = sum(rates)
        ext = spec.external.get(material)
        if ext is not None:  # 13 §2.1: an already deployed unit's port supplies it
            pu, k = ext
            if pu.name not in names:
                names.add(pu.name)
                plan.fixed.append(pu)
            out = pu.unit.interfaces[k]
            plan.supplies.append(
                {
                    "unit": pu.name,
                    "material": material,
                    "resource": None,
                    "rate": port_rate(out),
                    "wanted": total,
                    "external": f"{pu.name}#{k}",
                }
            )
            feed(material, Endpoint(pu.name, k), out, consumers, rates, buffered=False)
            return
        fam = spec.family(gd, material)
        assert fam is not None
        kind, what = fam
        a = anchor_of(material)
        if a is not None and not gd.is_fluid(material):
            total += a.reserve  # the producer makes the reserve for the spare ports too
        if kind == ROW:
            rows(material, what, consumers, rates)
            return
        if kind == FIELD:
            patch = spec.patches[what]
            fp = of.OilFieldParams(resource=what, max_rate=total, window_s=spec.window_s)
            unit = of.generate(fp, gd, patch, terrain)
            name = unique(f"{stage_name(material)}-field")
            plan.fixed.append(PlacedUnit(name, unit))
            anchored[name] = what
        elif kind == MINE:
            unit = spec.mine(gd, terrain, material, total)
            name = unique(f"{stage_name(material)}-mine")
            plan.fixed.append(PlacedUnit(name, unit))
            anchored[name] = what
            if material in spec.mines:
                shaped.add(material)
        elif kind == WATER:
            # anchored on the shore once every link is known (:func:`_anchor_water`)
            unit = wt.generate(WaterSourceParams(pump=what), gd)
            name = unique(f"{stage_name(material)}-pump")
            pumps.append((name, unit))
        else:
            key = (material, total)
            unit = spec.units.get(key)
            if unit is None:
                unit = _chain(spec, spec.chain_params(material, total, gd, what), gd)
                spec.units[key] = unit
            name = unique(stage_name(material))
            plan.free.append((name, unit))
            consume(name, unit)
        out_k, out = _output_of(unit, material)
        if kind in (MINE, FIELD):  # 10G B10 / B2: what it gives against what is asked
            plan.supplies.append(
                {
                    "unit": name,
                    "material": material,
                    "resource": what,
                    "rate": port_rate(out),
                    "wanted": total,
                    # how the mine was cut, for the refusal's sentence only (scaffold
                    # request 018): the window every drill must last, whole patch or not
                    **(
                        {"cut": {"window_s": spec.window_s, "whole": material in spec.mines}}
                        if kind == MINE
                        else {}
                    ),
                }
            )
        m = spec.mines.get(material) if kind == MINE else None
        if m is not None:
            # a whole patch: spare ports for whoever comes later, promising all that
            # this station leaves (nothing left: no ports of the mine's own)
            rest = port_rate(out) - sum(rates)
            spare = max(m.spare if rest > 1e-9 else 0, a.spare if a is not None else 0)
            if a is not None or spare:
                a = an.AnchorSpec(spare, max(rest, a.reserve if a is not None else 0.0))
        feed(material, Endpoint(name, out_k), out, consumers, rates, anchor=a)
        if kind not in (MINE, FIELD, WATER):
            add_fixtures(plan, name, unit, gd, generated, power=fixture_power)

    if spec.plant_only:
        pass  # plan-phase15 §2.4: nothing but the plant and its fuel (below)
    elif spec.labs_only:
        # plan-phase15 §2.2: the lab bank alone; its pack inputs get no fixture (every
        # material counts as supplied: the stations that deliver come later)
        assert spec.consumer is not None
        bank = spec.consumer(gd, spec.product, spec.rate)
        names.add(CONSUMER_NAME)
        plan.free.append((CONSUMER_NAME, bank))
        plan.near[CONSUMER_NAME] = spec.near if spec.near is not None else Tile(0, 0)
        add_fixtures(plan, CONSUMER_NAME, bank, gd, lambda m: True, power=fixture_power)
    elif outlet is not None:
        # nobody here asks for the product: its supplier is generated now, unless a unit
        # of the station takes it too (the plant burning the coal of a coal outlet) --
        # then with that consumer, like any material (``consume``)
        wanted.setdefault(spec.product, [])
        if counts.get(spec.product, 0) == 0:
            supply(spec.product)
    elif deliver is not None and spec.family(gd, spec.product)[0] != CHAIN:  # type: ignore[index]
        # plan-phase15 §2.3, a mined or smelted product: the deployed port is its one
        # consumer, asking the station's rate (the port itself asks nothing: free)
        pu, k = deliver
        if pu.name not in names:
            names.add(pu.name)
            plan.fixed.append(pu)
        asks = replace(pu.unit.interfaces[k], requires=(MinRate(spec.rate),))
        wanted.setdefault(spec.product, []).append((pu.name, k, asks))
        if len(wanted[spec.product]) >= counts.get(spec.product, 0) + 1:
            supply(spec.product)
    else:
        key = (spec.product, spec.sized_rate())
        top = spec.units.get(key)
        if top is None:
            top = _chain(spec, spec.chain_params(spec.product, key[1], gd), gd)
            spec.units[key] = top
        names.add(spec.top_name)
        plan.free.append((spec.top_name, top))
        consume(spec.top_name, top)
        if deliver is not None:  # plan-phase15 §2.3: the chain's output -> the deployed port
            pu, k = deliver
            if pu.name not in names:
                names.add(pu.name)
                plan.fixed.append(pu)
            out_k, _ = _output_of(top, spec.product)
            plan.links.append(
                Link(Endpoint(spec.top_name, out_k), Endpoint(pu.name, k), spec.product)
            )
        # a material a co-product's chain also wants is supplied once both have asked
        # (``demand_counts``), so the top chain's unlinked inputs of it are no fixtures
        add_fixtures(plan, spec.top_name, top, gd, generated, power=fixture_power)
    co_names: dict[str, str] = {}
    for m, r in spec.co_products.items():  # plan-phase12: the consumer's other materials
        key_m = (m, r)
        unit = spec.units.get(key_m)
        if unit is None:
            unit = _chain(spec, spec.chain_params(m, r, gd), gd)
            spec.units[key_m] = unit
        name = unique(stage_name(m))
        co_names[m] = name
        plan.free.append((name, unit))
        consume(name, unit)
        add_fixtures(plan, name, unit, gd, generated, power=fixture_power)
    if spec.consumer is not None and not spec.labs_only:
        take_product(plan, spec, gd, co_names)
    if steam is not None:
        plant = steam_plant(gd, terrain, spec, plan, steam, wanted)
        plan.fixed.append(plant)
        first.add(plant.name)
        names.add(plant.name)
        consume(plant.name, plant.unit)
        add_fixtures(plan, plant.name, plant.unit, gd, generated, power=False)
    for name, unit in pumps:
        plan.fixed.append(_anchor_water(gd, terrain, spec, plan, name, unit, anchored))
    for what, ms in (("mines", spec.mines), ("blocks", spec.blocks)):
        unused = sorted(set(ms) - shaped)
        if unused:
            raise Infeasible(f"{what}: this station asks no {', '.join(unused)}")
    if outlet is not None and fixture_power:
        # a mined product has no row or chain to hang the power fixture on: the mine
        fixtures = [u.meta.get("fixture", {}).get("kind") for _, u in plan.free]
        if "power" not in fixtures:
            for pu in plan.fixed:
                add_fixtures(plan, pu.name, pu.unit, gd, generated)
    unused = sorted(set(spec.buffers) - buffered_materials)
    if unused:
        made = sorted(m for m in wanted if generated(m))
        raise Infeasible(
            f"buffers: this station produces no {', '.join(unused)}",
            [f"materials it produces: {', '.join(made)}"],
        )
    if spec.grid is not None:
        join_grid(plan, spec.grid, gd, names)
    return plan


def join_grid(plan: SitePlan, grid: GridSpec, gd: GameData, names: set[str]) -> None:
    """Plan-phase15 §2.4: the grid's fixed end enters the plan (its pole is one more
    point of the router's pole tree) and the station's peak draw is held against what
    the plant still has; refused here, before placement, when it does not fit or when
    no deployed unit of the plan carries a pole to chain from."""
    if grid.end is not None and grid.end.name not in names:
        names.add(grid.end.name)
        plan.fixed.append(grid.end)
    poles = [
        u.name
        for u in plan.fixed
        if "record" in u.unit.meta and any(i.kind == "power" for i in u.unit.interfaces)
    ]
    if not poles:
        raise Infeasible(
            f"grid: no deployed unit of this plan carries a pole of {grid.plant}'s grid "
            "(records written before plan-phase15 keep no power_port)",
            ["grid_at: a record of that grid with a power_port", "a plant of the station's own"],
        )
    if grid.capacity_w is None:
        return
    draw = draw_w(gd, [u.unit for u in plan.fixed] + [u for _, u in plan.free])
    if grid.drawn_w + draw > grid.capacity_w + 1e-6:
        mw = 1e-6
        raise Infeasible(
            f"grid: {grid.plant} makes {grid.capacity_w * mw:g} MW, {grid.drawn_w * mw:g} MW "
            f"are drawn already, this station draws {draw * mw:g} MW at peak",
            ["a smaller rate", "another plant (kind: power)", "a plant of the station's own"],
        )


CONSUMER_NAME = "labs"


def take_product(
    plan: SitePlan, spec: StationSpec, gd: GameData, co_names: dict[str, str] | None = None
) -> Unit:
    """plan-phase11 item 1: swap the product's sink fixture for ``spec.consumer``'s unit
    (named :data:`CONSUMER_NAME`), keeping the link from the product's output to the
    consumer's first item input of that material; plan-phase12: each co-product's chain
    (``co_names``: material -> unit name) loses its sink the same way and feeds the
    consumer's input of that material. Returns the consumer."""
    assert spec.consumer is not None
    taker = spec.consumer(gd, spec.product, spec.rate)
    if "fixture" in taker.meta:
        raise ValueError("the consumer must be a generated unit, not a fixture")
    feeds = {spec.top_name: spec.product, **{n: m for m, n in (co_names or {}).items()}}
    first = True
    for unit_name, material in feeds.items():
        sink = f"{unit_name}.{material}"
        ks = [k for k, i in _item_ports(taker, "input") if str(i.material) == material]
        if not ks:
            raise ValueError(f"the consumer of {spec.product} has no item input for {material}")
        if first:
            plan.free = [
                (CONSUMER_NAME if n == sink else n, taker if n == sink else u) for n, u in plan.free
            ]
            first = False
        else:
            plan.free = [(n, u) for n, u in plan.free if n != sink]
        plan.links = [
            replace(ln, dst=Endpoint(CONSUMER_NAME, ks[0])) if ln.dst.unit == sink else ln
            for ln in plan.links
        ]
    return taker


def pack_rows(rates: list[float], cap: float, material: str = "") -> list[list[int]]:
    """Consumers (their ``MinRate`` s, in order) into as few smelting rows of capacity
    ``cap`` as fit, each consumer whole on one row (plan-phase10 10D): exact, by
    enumerating every assignment (restricted growth: consumer k goes to a row already
    used or the next new one); among the fewest rows the smallest largest load wins,
    then the first in enumeration order. One row when the sum fits (the behaviour
    before 10D). Raises :class:`Infeasible` when one consumer alone exceeds a row."""
    eps = 1e-9
    if any(r > cap + eps for r in rates):
        raise Infeasible(
            f"{material}: a consumer asks {max(rates):g}/s, one smelting row makes at most "
            f"{cap:g}/s (two rows into one belt is not built)"
        )
    n = len(rates)
    if sum(rates) <= cap + eps:
        return [list(range(n))]
    best: tuple[float, list[int]] | None = None
    lo = max(1, math.ceil(sum(rates) / cap - eps))
    for k in range(lo, n + 1):
        assign = [0] * n

        def walk(i: int, used: int, loads: list[float], k: int = k, assign=assign) -> None:  # type: ignore[no-untyped-def]
            nonlocal best
            if i == n:
                if used == k:
                    worst = max(loads)
                    if best is None or worst < best[0] - eps:
                        best = (worst, list(assign))
                return
            if n - i < k - used:
                return
            for b in range(min(used + 1, k)):
                if loads[b] + rates[i] > cap + eps:
                    continue
                assign[i] = b
                loads[b] += rates[i]
                walk(i + 1, max(used, b + 1), loads)
                loads[b] -= rates[i]

        walk(0, 0, [0.0] * k)
        if best is not None:
            return [[i for i in range(n) if best[1][i] == b] for b in range(k)]
    raise AssertionError("unreachable: n rows of one consumer each always fit")


def pump_resources(gd: GameData, product: str, resources: tuple[str, ...] | list[str]) -> list[str]:
    """The resources a station's water sources stand near (plan-phase10 10D), from the
    recipe tree alone (for clearing the map before any plan exists, the same answer
    :func:`water_near` gives a plan): for every recipe of the tree that takes a fluid the
    shore gives, the resources its other ingredients come from (sulfur: petroleum gas
    <- basic oil processing <- crude oil). Empty when nothing in the tree takes water."""
    patches: dict[str, Any] = {r: None for r in resources}

    def fam(m: str) -> tuple[str, str] | None:
        return supplier_family(gd, m, patches, water=True)

    def upstream(m: str, depth: int = 0) -> set[str]:
        f = fam(m)
        if f is None or depth > 32:
            return set()
        kind, what = f
        if kind in (MINE, FIELD):
            return {what}
        if kind == WATER:
            return set()
        out: set[str] = set()
        for n, _ in gd.recipe(what).ingredients:
            out |= upstream(n, depth + 1)
        return out

    found: set[str] = set()
    seen: set[str] = set()

    def walk(m: str, depth: int = 0) -> None:
        if m in seen or depth > 32:
            return
        seen.add(m)
        f = fam(m)
        if f is None or f[0] in (MINE, FIELD, WATER):
            return
        ings = [n for n, _ in gd.recipe(f[1]).ingredients]
        if any((fam(n) or ("",))[0] == WATER for n in ings):
            for n in ings:
                found.update(upstream(n, depth + 1))
        for n in ings:
            walk(n, depth + 1)

    walk(product)
    return sorted(found)


def water_near(
    spec: StationSpec,
    plan: SitePlan,
    consumers: list[str],
    anchored: dict[str, str],
) -> tuple[float, float]:
    """Where a water source should stand (plan-phase10 10D): the centre of the patches
    of the anchored units upstream of its consumers (walking the plan's links back
    from each consumer: the sulfur chain's gas comes from the refinery, the
    refinery's oil from the field), else of every patch. Nothing here names a
    material."""
    seen: set[str] = set()
    todo = list(consumers)
    res: list[str] = []
    while todo:
        n = todo.pop()
        if n in seen:
            continue
        seen.add(n)
        if n in anchored and anchored[n] not in res:
            res.append(anchored[n])
        todo += [ln.src.unit for ln in plan.links if ln.dst.unit == n]
    ps = [spec.patches[r] for r in sorted(res)] or list(spec.patches.values())
    if not ps:
        return 0.0, 0.0
    cs = [p.centroid() for p in ps]
    return sum(c[0] for c in cs) / len(cs), sum(c[1] for c in cs) / len(cs)


def _anchor_water(
    gd: GameData,
    terrain: Terrain,
    spec: StationSpec,
    plan: SitePlan,
    name: str,
    unit: Unit,
    anchored: dict[str, str],
) -> PlacedUnit:
    consumers = [ln.dst.unit for ln in plan.links if ln.src.unit == name]
    near = water_near(spec, plan, consumers, anchored)
    blocked: set[Tile] = set()
    for u in plan.fixed:
        w = u.world()
        blocked |= w.layout.tiles(gd)
        for i in w.interfaces:
            blocked.update(port_tiles(i))
    return wt.anchor(name, unit, gd, terrain, near, blocked=frozenset(blocked))


POWER_NAME = "power"  # the site's steam plant


def steam_plant(
    gd: GameData,
    terrain: Terrain,
    spec: StationSpec,
    plan: SitePlan,
    params: pw.SteamPowerParams,
    wanted: dict[str, list[tuple[str, int, Interface]]],
) -> PlacedUnit:
    """The steam plant of a station (plan-phase10 10C), sized to the peak draw of every
    unit in the plan plus the fuel mine it will need and its own inserters (a fixed
    point: the fuel mine is sized to the rows' fuel plus the plant's, its drills add to
    the demand), anchored on the shore nearest the fuel's patch (all patches' centre
    when the fuel is not mined), off every anchored unit, the fuel mine included."""
    units = [u.unit for u in plan.fixed] + [u for _, u in plan.free]
    units = [u for u in units if "fixture" not in u.meta]
    base = pw.site_demand_w(gd, units)
    if spec.plant_only:  # plan-phase15 §2.4: sized to what was asked, for later stations
        base += spec.plant_w
    fam = supplier_family(gd, params.fuel, spec.patches)
    if params.fuel in spec.external:
        fam = None  # the fuel comes from a deployed port: no mine of the plant's own
    others = [(i.min_rate() or i.fixed_rate() or 0.0) for _, _, i in wanted.get(params.fuel, [])]
    if spec.outlet is not None and spec.product == params.fuel:
        others.append(spec.rate)  # a fuel outlet's mine is sized to the outlet too
    extra, mine = 0.0, None
    unit = None
    for _ in range(8):
        unit = pw.generate(replace(params, demand_w=base + extra), gd)
        own = pw.site_demand_w(gd, [unit])
        mine_w = 0.0
        if fam is not None and fam[0] == MINE:
            rate = unit.interfaces[0].min_rate() or 0.0
            mine = spec.mine(gd, terrain, params.fuel, sum([*others, rate]))
            mine_w = pw.site_demand_w(gd, [mine])
        if abs(own + mine_w - extra) < 1e-6:
            break
        extra = own + mine_w
    assert unit is not None
    if spec.plant_only and spec.near is not None:
        cx, cy = float(spec.near.x), float(spec.near.y)
    elif fam is not None and fam[0] == MINE:
        cx, cy = spec.patches[fam[1]].centroid()
    else:
        cx, cy = spec.centre()
    held = [*plan.fixed] + ([PlacedUnit("fuel-mine", mine)] if mine is not None else [])
    blocked: set[Tile] = set()
    for u in held:
        w = u.world()
        blocked |= w.layout.tiles(gd)
        for i in w.interfaces:
            blocked.update(port_tiles(i))
    return pw.anchor(POWER_NAME, unit, gd, terrain, (cx, cy), blocked=frozenset(blocked))


def red_science_plan(
    gd: GameData,
    terrain: Terrain,
    patches: dict[str, Patch],
    rate: float,
    *,
    window_s: float,
    chain: DirectChainParams | None = None,
    mining: MiningPatchParams | None = None,
    chain_unit: Unit | None = None,
    units: dict[tuple[str, float], Unit] | None = None,
    decisions: Decisions | None = None,
    power: str = "fixture",
) -> SitePlan:
    """Two patches (``iron-ore``, ``copper-ore``) -> two one-belt mining units -> two
    smelting rows -> the red-science chain at ``rate`` packs/s: :func:`station_plan`
    for ``automation-science-pack``. ``chain_unit`` / ``units`` reuse already generated
    chains (the solver takes a while); ``decisions`` gives the placement preferences;
    ``power="steam"`` with a ``coal`` patch: a steam plant and a coal mine instead of the
    power and coal fixtures (plan-phase10 10C)."""
    spec = StationSpec(
        RED_RECIPE,
        rate,
        patches,
        window_s,
        chains={RED_RECIPE: chain or DirectChainParams(recipe=RED_RECIPE)},
        mining=mining,
        units=units if units is not None else {},
        costs=decisions.place_costs if decisions else None,
        order_priority=decisions.order_priority if decisions else None,
        power=power,
    )
    if chain_unit is not None:
        spec.units[(RED_RECIPE, rate)] = chain_unit
    return station_plan(gd, terrain, spec)


def green_science_plan(
    gd: GameData,
    terrain: Terrain,
    patches: dict[str, Patch],
    rate: float,
    *,
    window_s: float,
    chains: dict[str, DirectChainParams] | None = None,
    mining: MiningPatchParams | None = None,
    units: dict[tuple[str, float], Unit] | None = None,
    decisions: Decisions | None = None,
    power: str = "fixture",
) -> SitePlan:
    """Patches -> mines -> rows -> the circuit chain -> the green-science chain at
    ``rate`` packs/s (:func:`station_plan`); iron plates go to both chains through a
    splitter. The green chain's parameters are the phase-4b ones (circuits on a belt,
    long-handed inserters allowed, six final machines per period) plus the lane period
    kind outright: phase 4b found the direct kinds infeasible and the solver would spend
    a time box on each before getting there."""
    spec = StationSpec(
        GREEN_RECIPE,
        rate,
        patches,
        window_s,
        chains={GREEN_RECIPE: GREEN_CHAIN, **(chains or {})},
        mining=mining,
        units=units if units is not None else {},
        costs=decisions.place_costs if decisions else None,
        order_priority=decisions.order_priority if decisions else None,
        power=power,
    )
    return station_plan(gd, terrain, spec)


# ---- contracts per port ---------------------------------------------------------------


def ports(site: Site) -> list[dict[str, Any]]:
    """The unit (non-fixture) ports a site run is judged on: every linked item input
    (contract = ``MinRate``, also the interface's ``rate``) and item output (contract =
    ``rate_profile.initial``)."""
    out = []
    listed: set[str] = set()  # 10D: a port feeding a fluid network has several links
    for ln in site.links:
        for ep in (ln.src, ln.dst):
            meta = site.placed(ep.unit).unit.meta
            if "fixture" in meta or meta.get("family") in PASSING:
                continue  # a junction neither makes nor consumes: no counter for it
            if str(ep) in listed:
                continue
            listed.add(str(ep))
            i = site.interface(ep)
            if i.kind not in ("item", "fluid") or i.material is None:
                continue
            row = {
                "port": str(ep),
                "link": ln.label,
                "role": i.role,
                "material": i.material,
                "lane": i.lane,
            }
            if i.role == "input":
                row["min_rate"] = i.min_rate()
                row["rate"] = i.rate
            else:
                rp = i.rate_profile
                row["initial"] = i.fixed_rate()
                row["depletion_s_lower_bound"] = rp.depletion_s_lower_bound if rp else None
                if i.on_demand() and rp is not None:  # a whole-patch mine's outlet
                    row["on_demand"], row["limit"] = True, rp.limit
                peer = ln.dst if ep == ln.src else ln.src
                row["sink"] = peer.unit if "fixture" in site.placed(peer.unit).unit.meta else None
            out.append(row)
    return out


def describe_connection(site: Site, conn: Connection, gd: GameData) -> dict[str, Any]:
    counts: dict[str, int] = {}
    for p in conn.layout.placements:
        counts[p.name] = counts.get(p.name, 0) + 1
    return {
        "routes": [r.summary() for r in conn.routes],
        "entities": counts,
        "checks": conn.checks,
        "warnings": conn.warnings,
        "violations": [f"{v.code}: {v.message}" for v in conn.violations],
    }


def infeasible_row(case: str, exc: Infeasible, **extra: Any) -> dict[str, Any]:
    """The characterization row of a site that cannot be built honestly (its contracts
    do not hold, or it cannot be placed or routed): the reason and the suggestions, no
    render, no measurement (plan-phase9 task C)."""
    return {
        "case": case,
        "infeasible": {
            "kind": type(exc).__name__,
            "reason": exc.reason,
            "suggestions": exc.suggestions,
            "checks": getattr(exc, "checks", []),
        },
        "render": None,
        "measured": None,
        **extra,
    }


def render(site: Site, conn: Connection, gd: GameData, margin: int = 2) -> str:
    lay = conn.site_layout(site)
    lo, hi = lay.bounds(gd)
    area = (lo.translate(-margin, -margin), hi.translate(margin, margin))
    return to_ascii(lay, gd, rulers=True, background=background(site.terrain, None, area))


def plan_row(
    case: str,
    site: Site | SitePlan,
    gd: GameData,
    *,
    placement: list[dict[str, Any]] | None = None,
    **extra: Any,
) -> tuple[dict[str, Any], Connection]:
    """Place (for a plan) and route a site; the characterization row without
    measurement. ``row["placement"]`` records the placement attempts of a plan (or
    ``placement`` for a site built beforehand)."""
    if isinstance(site, SitePlan):
        site, conn, placement = plan_and_connect(site, gd)
    else:
        conn = connect(site, gd)
    row = {
        "case": case,
        "site": site.describe(),
        "params": {
            u.name: u.unit.meta.get("params") for u in site.units if u.unit.meta.get("params")
        },
        "ports": ports(site),
        "anchors": {
            u.name: {
                k: u.unit.meta["anchor"].get(k)
                for k in ("drills", "rate", "first_dry_s_lower_bound", "est_depletion_s")
            }
            for u in site.units
            # a deployed unit standing in as a supply end carries ``anchor: True``
            if isinstance(u.unit.meta.get("anchor"), dict)
        },
        "connection": describe_connection(site, conn, gd),
        "placement": placement,
        "render": render(site, conn, gd),
        "measured": None,
        **extra,
    }
    if shared(site):  # plan-phase10 10D: shared supplies must cover every contract
        alloc = allocation(site, gd)
        row["allocation"] = alloc
        short = [a for a in alloc if not a["ok"]]
        if short:
            from fgen.site.build import ContractUnmet

            raise ContractUnmet(
                "shared supply under-supplies: "
                + "; ".join(
                    f"{a['port']} gets {a['supply']:g}/s < {a['min_rate']:g}/s" for a in short
                ),
                [f"{a['link']}: a larger supplier" for a in short],
                [
                    {
                        "interface": a["port"],
                        "predicate": f"MinRate({a['min_rate']:g})",
                        "ok": False,
                        "detail": f"allocation {a['supply']:g}/s",
                    }
                    for a in short
                ],
            )
    if library.active() is not None:  # plan-phase9 F1: the site and its chains' solutions
        top = next((u.unit for u in site.units if u.name == TOP_NAME), None)
        icon = None if top is None else top.meta.get("icon")
        unit = Unit(conn.site_layout(site), meta={"icon": icon} if icon else {})
        params = {"case": case, "product": icon, "units": _jsonable(row["params"])}
        library.claim(case, blueprint_sha(unit, gd), unit=unit, gd=gd, family="site", params=params)
    return row, conn


# ---- prediction --------------------------------------------------------------------------
#
# Per generator family, the unit's own steady output under a force state (its
# ``predict``'s ``throughput``); a family missing here cannot be predicted. Anchored
# supply (mining) is read off the port contract instead: per-lane drill rates times the
# mining productivity, each lane capped by the belt.

CAPACITY: dict[str, Callable[[Unit, GameData, RuntimeState], dict[str, Any]]] = {
    "belt-fed-row/smelting": tp.predict,
    sb.FAMILY: tp.predict,
    dc.DirectChain.family: dc.predict,
    junction.FAMILY: junction.predict,
    an.FAMILY: an.predict,
    bf.FAMILY: bf.predict,
}
# units a material only passes through (no counter of their own in :func:`ports`)
PASSING = (junction.FAMILY, an.FAMILY, bf.FAMILY)


def allocate(cap: float, draws: list[float]) -> list[float]:
    """Split a capacity among demands the way a splitter does: every side gets what it
    draws while the total fits; beyond that the sides that take more share what is left
    equally (water-filling)."""
    out = [0.0] * len(draws)
    left, open_ = cap, list(range(len(draws)))
    while open_:
        fair = left / len(open_)
        small = [k for k in open_ if draws[k] <= fair + 1e-12]
        if not small:
            for k in open_:
                out[k] = fair
            return out
        for k in small:
            out[k] = draws[k]
            left -= draws[k]
        open_ = [k for k in open_ if k not in small]
    return out


def allocate_first(cap: float, draws: list[float], first: int | None) -> list[float]:
    """:func:`allocate` where output ``first`` (a splitter's ``output_priority``) takes
    what it draws before the others share the rest."""
    if first is None:
        return allocate(cap, draws)
    got = min(draws[first], cap)
    rest = allocate(cap - got, [d for k, d in enumerate(draws) if k != first])
    rest.insert(first, got)
    return rest


def register_capacity(family: str, fn: Callable[[Unit, GameData, RuntimeState], dict[str, Any]]):
    CAPACITY[family] = fn


def port_supply(i: Interface, unit: Unit, gd: GameData, rs: RuntimeState) -> float:
    """What a fixed-supply output port delivers under ``rs``: a mining port's drills x
    rate x (1 + mining productivity) per lane, each lane capped by the belt."""
    if unit.meta.get("family") == FIELD_FAMILY:  # every well x (1 + mining productivity)
        return of.predict(unit, gd, rs)["throughput"]
    if mo.is_outlet(unit):  # the rows' drills x the bonus, at most the one belt
        cap = tp.belt_lane_capacity(gd, i.entity or unit.meta["params"]["belt"])
        bonus = 1.0 + rs.mining_drill_productivity_bonus
        return min(unit.meta["outlet"]["rows_rate"] * bonus, cap * int(gd.constant("belt_lanes")))
    if unit.meta.get("family") == MINING_FAMILY and i.rate_profile and i.rate_profile.lanes:
        cap = tp.belt_lane_capacity(gd, i.entity or unit.meta["params"]["belt"])
        bonus = 1.0 + rs.mining_drill_productivity_bonus
        return sum(min(v * bonus, cap) for _, v in i.rate_profile.lanes)
    return port_rate(i)  # an on-demand port (a deployed unit's spare output): its limit


def flows(
    site: Site, gd: GameData, rs: RuntimeState, burns: dict[str, float] | None = None
) -> dict[str, dict[str, Any]]:
    """Per producing unit (not fixtures, not anchors) under the force state ``rs``:
    ``cap`` (what it can make: its own throughput and what its inputs receive) and
    ``actual`` (what it makes once its consumers' belts have backed up), by two passes
    over the units in link order; ``supply`` per endpoint is what each item link's source
    can deliver (:func:`port_supply` for anchors, ``cap`` of a unit, None for a fixture).

    Forward (capacity): a unit makes at most its own throughput under ``rs``
    (:data:`CAPACITY`) and at most what each input receives divided by that input's
    share of the output (the contract's input ``rate`` over output ``rate``: furnace
    capacity to furnace capacity, period flows to period flows); a fixture delivers on
    demand, an anchored unit :func:`port_supply`. Backward (demand): a unit only makes
    what its consumers take (belts back up), a sink takes everything."""
    units = {u.name: u.unit for u in site.units}
    fixture = {n for n, u in units.items() if "fixture" in u.meta}
    into: dict[str, list[Link]] = {n: [] for n in units}
    outof: dict[str, list[Link]] = {n: [] for n in units}
    for ln in site.links:
        if site.interface(ln.src).kind not in ("item", "fluid"):
            continue
        into[ln.dst.unit].append(ln)
        outof[ln.src.unit].append(ln)
    seq: list[str] = []  # topological order over item links
    pending = {n: len(into[n]) for n in units}
    ready = sorted(n for n, k in pending.items() if k == 0)
    while ready:
        n = ready.pop(0)
        seq.append(n)
        for ln in outof[n]:
            pending[ln.dst.unit] -= 1
            if pending[ln.dst.unit] == 0:
                ready.append(ln.dst.unit)
                ready.sort()
    if len(seq) != len(units):
        raise ValueError("item links form a cycle")
    out: dict[str, dict[str, Any]] = {}
    for n in seq:
        u = units[n]
        if n in fixture or "anchor" in u.meta or not _material_ports(u, "output"):
            continue
        fam = u.meta.get("family")
        if fam not in CAPACITY:
            raise ValueError(f"no capacity predictor for family {fam!r} ({n})")
        c = CAPACITY[fam](u, gd, rs)["throughput"]
        supply: dict[str, float | None] = {}
        for ln in into[n]:
            src = ln.src.unit
            if src in fixture:
                supply[str(ln.dst)] = None
                continue
            if src in out:
                # what that port can still deliver: the unit's capacity less what its
                # other outputs are drawn (one output: the capacity itself)
                got = out[src]["cap"]
            else:
                got = port_supply(site.interface(ln.src), units[src], gd, rs)
            supply[str(ln.dst)] = got
            sh = _share(units, n, ln.dst.iface, rs)
            if sh > 0:
                c = min(c, got / sh)
        out[n] = {
            "cap": c,
            "actual": c,
            "ports": {},
            "supply": supply,
            "into": into[n],
            "outof": outof[n],
        }
    for n in reversed(seq):
        if n not in out:
            continue
        # per output port, what its consumers draw (a sink takes the port's planned
        # rate); the unit's outputs share its capacity like a splitter's sides
        u = units[n]
        port_ks = [k for k, _ in _material_ports(u, "output")]
        draws: dict[int, float] = {}
        for ln in out[n]["outof"]:
            if ln.dst.unit in fixture:
                d = u.interfaces[ln.src.iface].fixed_rate() or out[n]["cap"]
            elif ln.dst.unit not in out:
                # a consumer that makes no item (the steam plant, 10C) draws ``burns``
                # (its predicted burn), else its contract
                dst = units[ln.dst.unit].interfaces[ln.dst.iface]
                d = (burns or {}).get(ln.dst.unit)
                if d is None:
                    d = dst.min_rate() or dst.fixed_rate() or 0.0
            else:
                d = out[ln.dst.unit]["actual"] * _share(units, ln.dst.unit, ln.dst.iface, rs)
            draws[ln.src.iface] = draws.get(ln.src.iface, 0.0) + d
        prio = (
            (u.meta.get("params") or {}).get("priority")
            if u.meta.get("family") in (junction.FAMILY, an.FAMILY)
            else None
        )
        if len(port_ks) == 1:
            got = allocate(out[n]["cap"], [draws.get(port_ks[0], 0.0)])
        else:
            got = allocate_first(out[n]["cap"], [draws.get(k, 0.0) for k in port_ks], prio)
        out[n]["ports"] = dict(zip(port_ks, got, strict=True))
        out[n]["actual"] = sum(got)
    # what each consumer's port receives from a multi-output source: the source's
    # capacity less what its other ports are drawn
    for f in out.values():
        for ln in f["into"]:
            src = ln.src.unit
            if src in out and len(out[src]["ports"]) > 1:
                others = sum(v for k, v in out[src]["ports"].items() if k != ln.src.iface)
                f["supply"][str(ln.dst)] = max(0.0, out[src]["cap"] - others)
    # plan-phase10 10D: one port feeding several consumers (a fluid network): each
    # consumer can get the port's capacity less what the others on it draw
    by_port: dict[str, list[Link]] = {}
    for f in out.values():
        for ln in f["into"]:
            if ln.src.unit not in fixture:
                by_port.setdefault(str(ln.src), []).append(ln)
    for lns in by_port.values():
        if len(lns) < 2:
            continue
        s, k = lns[0].src.unit, lns[0].src.iface
        if s in out:
            port = out[s]["cap"] - sum(v for j, v in out[s]["ports"].items() if j != k)
        else:
            port = port_supply(site.interface(lns[0].src), units[s], gd, rs)
        d = {
            str(ln.dst): out[ln.dst.unit]["actual"] * _share(units, ln.dst.unit, ln.dst.iface, rs)
            for ln in lns
        }
        for ln in lns:
            rest = sum(v for e, v in d.items() if e != str(ln.dst))
            out[ln.dst.unit]["supply"][str(ln.dst)] = max(0.0, port - rest)
    return out


def shared(site: Site) -> bool:
    """The site hands one supply to several consumers (a splitter, or one port with
    several links: a fluid network, plan-phase10 10D)."""
    if any(u.unit.meta.get("family") in (junction.FAMILY, an.FAMILY) for u in site.units):
        return True
    srcs = [str(ln.src) for ln in site.links if site.interface(ln.src).kind != "power"]
    return len(srcs) != len(set(srcs))


def allocation(site: Site, gd: GameData, rs: RuntimeState | None = None) -> list[dict[str, Any]]:
    """Shared supplies against the contracts (plan-phase10 10D, plan-phase10 §3 "no
    consumer under-supplied"): for every linked input with a ``MinRate`` whose producer
    is not a fixture, what the prediction (:func:`flows`, no research by default: the
    contract numbers) says it can get -- the producer port's capacity less what the
    port's other consumers draw, a splitter side what the splitter leaves it -- and
    whether that covers the ``MinRate``."""
    rs = rs or RuntimeState()
    fl = flows(site, gd, rs)
    units = {u.name: u.unit for u in site.units}
    out = []
    for ln in site.links:
        if site.interface(ln.src).kind not in ("item", "fluid"):
            continue
        if "fixture" in units[ln.src.unit].meta:
            continue
        need = site.interface(ln.dst).min_rate()
        if need is None:
            continue
        if ln.dst.unit in fl:
            got = fl[ln.dst.unit]["supply"].get(str(ln.dst))
        elif ln.src.unit in fl:  # a consumer that makes nothing (the steam plant)
            f = fl[ln.src.unit]
            got = f["cap"] - sum(v for k, v in f["ports"].items() if k != ln.src.iface)
        else:
            got = port_supply(site.interface(ln.src), units[ln.src.unit], gd, rs)
        if got is None:
            continue
        out.append(
            {
                "port": str(ln.dst),
                "link": ln.label,
                "min_rate": round(need, 6),
                "supply": round(got, 6),
                "ok": got + 1e-9 >= need,
            }
        )
    return out


def _share(units: dict[str, Unit], name: str, k: int, rs: RuntimeState | None = None) -> float:
    """Input port ``k``'s rate per unit of the unit's total output, from the contract;
    under ``rs`` a chain's final recipe productivity makes more output per input
    (plan-phase10 B: plastic +10% after research; 0 for every recipe of the red, green
    and circuit sites, so their shares are the contract's)."""
    u = units[name]
    total = sum(
        (
            i.fixed_rate()
            or (i.rate_profile.limit if i.on_demand() and i.rate_profile else 0.0)
            or 0.0
        )
        for _, i in _material_ports(u, "output")
    )  # an on-demand output (a buffer's) counts its limit
    i = u.interfaces[k]
    share = (i.fixed_rate() or 0.0) / (total or 1.0)
    recipe = u.meta.get("recipe") if u.meta.get("family") == dc.DirectChain.family else None
    if rs is not None and recipe:
        share /= tp.productivity_factor(str(recipe), rs)
    return share


def predict(site: Site, gd: GameData, rs: RuntimeState) -> dict[str, float]:
    """Steady flow per judged port under the force state ``rs`` (:func:`flows`): every
    output port carries its unit's ``actual``; every input, and the port that feeds it,
    follows the unit's actual output by the contract's input/output rate share."""
    units = {u.name: u.unit for u in site.units}
    fixture = {n for n, u in units.items() if "fixture" in u.meta}
    burn: dict[str, float] = {}
    # a steam plant (10C) burns fuel for the load, and its fuel mine's drills are part
    # of that load: a few rounds to the fixed point (a drill is small next to a boiler)
    for _ in range(12):
        out: dict[str, float] = {}
        fl = flows(site, gd, rs, burn)
        shared: dict[str, float] = {}
        for n, f in fl.items():
            for ln in f["outof"]:
                out[str(ln.src)] = f["ports"][ln.src.iface]
            for ln in f["into"]:
                drawn = f["actual"] * _share(units, n, ln.dst.iface, rs)
                out[str(ln.dst)] = drawn
                if ln.src.unit not in fixture:
                    out[str(ln.src)] = drawn
                    shared[str(ln.src)] = shared.get(str(ln.src), 0.0) + drawn
        # a port feeding several consumers (10D: a fluid network) carries their sum
        for ep, v in shared.items():
            if sum(1 for ln in site.links if str(ln.src) == ep) > 1:
                out[ep] = v
        pls = _power_load(site, gd, rs, fl, out)
        new = {name: pl["fuel_per_s"] for name, pl in pls.items()}
        for name, f in new.items():
            for ln in site.links:
                if ln.dst.unit == name and site.interface(ln.dst).kind == "item":
                    out[str(ln.dst)] = f
        if all(abs(new[k] - burn.get(k, -1.0)) < 1e-9 for k in new):
            break
        burn = new
    return out


def power_load(site: Site, gd: GameData, rs: RuntimeState) -> dict[str, dict[str, float]]:
    """Per steam plant (plan-phase10 10C): the predicted electric load under ``rs`` and
    the fuel it burns for it, at the fixed point :func:`predict` reaches (the plant's
    burn sets how busy its fuel mine is). Machines and drills draw their
    ``energy_usage`` times how busy their unit is: a producing unit its ``actual /
    cap`` (:func:`flows`), a mine what its consumers take over what it can deliver;
    inserters only their drain (``fgen.gen.power.load_w``: a swing's energy is not in
    the data, the continuous-swing peak sizes the plant instead; the measured residual
    is in ``docs/experiments/10-power.md``)."""
    drawn = predict(site, gd, rs)
    burn = {
        u.name: drawn[str(ln.dst)]
        for u in site.units
        if u.unit.meta.get("family") == pw.FAMILY
        for ln in site.links
        if ln.dst.unit == u.name and str(ln.dst) in drawn
    }
    return _power_load(site, gd, rs, flows(site, gd, rs, burn), drawn)


def _power_load(
    site: Site,
    gd: GameData,
    rs: RuntimeState,
    fl: dict[str, dict[str, Any]],
    drawn: dict[str, float],
) -> dict[str, dict[str, float]]:
    plants = [u for u in site.units if u.unit.meta.get("family") == pw.FAMILY]
    if not plants:
        return {}
    load = 0.0
    for u in site.units:
        meta = u.unit.meta
        if "fixture" in meta or meta.get("family") == pw.FAMILY:
            continue
        busy, idle = pw.load_w(gd, [u.unit])
        if not busy and not idle:
            continue
        util = 1.0
        if u.name in fl and fl[u.name]["cap"] > 0:
            util = fl[u.name]["actual"] / fl[u.name]["cap"]
        elif meta.get("family") == MINING_FAMILY:
            supply = sum(
                port_supply(site.interface(ln.src), u.unit, gd, rs)
                for ln in site.links
                if ln.src.unit == u.name and site.interface(ln.src).kind == "item"
            )
            took = sum(
                drawn.get(str(ln.src), 0.0)
                for ln in site.links
                if ln.src.unit == u.name and site.interface(ln.src).kind == "item"
            )
            util = min(1.0, took / supply) if supply > 0 else 0.0
        load += busy * util + idle
    out = {}
    for pu in plants:
        m = pu.unit.meta["power"]
        total = load + sum(pw.load_w(gd, [pu.unit]))
        out[pu.name] = {
            "load_w": total,
            "capacity_w": m["capacity_w"],
            "demand_w": m["demand_w"],
            "fuel_per_s": pw.fuel_per_s(gd, pu.unit, total) / max(1, len(plants)),
        }
    return out


def fill_time(site: Site, conn: Connection, gd: GameData, rs: RuntimeState) -> dict[str, Any]:
    """How long (game seconds) until every belt between producers and consumers has
    backed up, i.e. until the producers run at what their consumers draw: per item link
    whose source can deliver more than is drawn, the items its belts hold when full over
    the surplus; the largest wins. Machine input slots are not counted (a few items).

    Reads only the interface contracts and the routing result: the link's buffer is
    the producer's output ``buffer_items`` + the route's belt tiles (``conn``) at
    ``belt_items_per_tile`` over the lanes the producer fills + the consumer's input
    ``buffer_items`` (scaled down when the producer fills fewer lanes than the input
    belt has). A source fixture is on demand: nothing backs up on its links."""
    units = {u.name: u.unit for u in site.units}
    per_tile = float(gd.constant("belt_items_per_tile"))
    routes = {r.link: r for r in conn.routes}
    fl = flows(site, gd, rs)
    worst: dict[str, Any] = {"seconds": 0.0, "link": None}
    details = []
    for n, f in fl.items():
        for ln in f["into"]:
            got = f["supply"].get(str(ln.dst))
            if got is None:
                continue  # fixture: on demand, nothing backs up
            drawn = f["actual"] * _share(units, n, ln.dst.iface, rs)
            surplus = got - drawn
            if surplus <= 1e-9:
                continue
            src, dst = site.interface(ln.src), site.interface(ln.dst)
            r = routes.get(ln.label)
            if src.kind == "fluid":
                # plan-phase10 B: fluid units, not items -- the route's pipes, the
                # producer's own part of the segment and the consumer's machine boxes
                parts = {
                    "out": fluid_buffer(site, ln.src, gd),
                    "route": sum(_fluid_volume(gd, p.name) for p in (r.placements if r else [])),
                    "in": fluid_buffer(site, ln.dst, gd),
                }
                items = sum(parts.values())
                secs = items / surplus
                details.append(
                    {
                        "link": ln.label,
                        "supply": round(got, 4),
                        "drawn": round(drawn, 4),
                        "buffer_items": round(items),
                        "parts": {k: round(v) for k, v in parts.items()},
                        "seconds": round(secs),
                    }
                )
                if secs > worst["seconds"]:
                    worst = {"seconds": secs, "link": ln.label}
                continue
            if src.buffer_items is None or dst.buffer_items is None:
                raise ValueError(f"link {ln.label}: an end has no buffer_items")
            route_tiles = sum(
                1
                for p in (r.placements if r else [])
                if gd.entity(p.name).type in ("transport-belt", "underground-belt")
            )
            lanes = beltgeom.lane_share(gd, src.lane)
            items_in = dst.buffer_items * min(1.0, lanes / beltgeom.lane_share(gd, dst.lane))
            parts = {
                "out": src.buffer_items,
                "route": route_tiles * per_tile * lanes,
                "in": items_in,
            }
            items = sum(parts.values())
            secs = items / surplus
            details.append(
                {
                    "link": ln.label,
                    "supply": round(got, 4),
                    "drawn": round(drawn, 4),
                    "buffer_items": round(items),
                    "parts": {k: round(v) for k, v in parts.items()},
                    "seconds": round(secs),
                }
            )
            if secs > worst["seconds"]:
                worst = {"seconds": secs, "link": ln.label}
    return {**worst, "links": details}


def _fluid_volume(gd: GameData, name: str) -> float:
    e = gd.entity(name)
    fb = e.fluid_box or e.output_fluid_box
    return (fb.volume or 0.0) if fb is not None else 0.0


def fluid_buffer(site: Site, ep: Endpoint, gd: GameData) -> float:
    """Fluid units a fluid port's own side holds when full: its ``buffer_items`` when the
    contract gives it (an oil field), else the unit's pipes of that fluid
    (``meta.fluids``) plus the boxes of its machines that carry the fluid on the port's
    side (inputs for an input port, outputs for an output port), volumes from the data."""
    from fgen.geom import fluid as fluidgeom

    i = site.interface(ep)
    if i.buffer_items is not None:
        return float(i.buffer_items)
    u = site.placed(ep.unit).unit
    total = 0.0
    fl = u.meta.get("fluids") or {}
    for k, q in enumerate(u.layout.placements):
        if fl.get(k) == i.material or fl.get(str(k)) == i.material:
            total += _fluid_volume(gd, q.name)
        e = gd.entity(q.name)
        recipe = q.extra.get("recipe")
        if e.fluid_boxes and recipe:
            for fb, f in zip(e.fluid_boxes, fluidgeom.box_fluids(gd, q.name, recipe), strict=True):
                if f == i.material and fb.production_type == i.role:
                    total += fb.volume or 0.0
    return total


def judge(
    row: dict[str, Any],
    measured: dict[str, Any],
    site: Site | None = None,
    gd: GameData | None = None,
) -> dict[str, Any]:
    """Measured value (whole-window mean) and deviation per port (inputs: consumption
    of the material; outputs: the sink's count, else production of the material), from
    the prediction under the measured force state (``measured.runtime``) when the site is
    given, else from the contract.

    The force statistics are per material, not per port: when several judged ports of
    different units consume (or produce without a sink) the same material, they are
    judged together as one row (``port`` lists them joined by ``+``, contract and
    prediction summed); phase 7 changed this from one row per port, each showing the
    force-wide number (see ``docs/experiments/7-red-science-site.md``)."""
    sinks = {name: k for k, name in enumerate(measured.get("sink_units", []))}
    rs = RuntimeState.from_json(measured.get("runtime"))
    pred = predict(site, gd, rs) if site is not None and gd is not None else {}
    inner = plant_fluids(site, gd, rs) if site is not None and gd is not None else {}
    # group the ports that share one force-wide counter
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for p in row["ports"]:
        if p["role"] == "input":
            key = ("consumed", p["material"])
        elif p.get("sink") is not None:
            key = ("sink", p["sink"])
        else:
            key = ("produced", p["material"])
        groups.setdefault(key, []).append(p)
    out = []
    for (how, what), ps in groups.items():
        units = {p["port"].split("#")[0] for p in ps}
        # several ports of one unit (e.g. both plate ports): keep each; of several units
        # (two rows burning coal): one row for the shared counter
        members = [[p] for p in ps] if len(units) == 1 else [ps]
        for group in members:
            refs = [p["min_rate"] if p["role"] == "input" else p["initial"] for p in group]
            ref = None if any(r is None for r in refs) else sum(refs)
            exps = [pred.get(p["port"], p.get("min_rate", p.get("initial"))) for p in group]
            exp = None if any(e is None for e in exps) else sum(exps)
            # 10D: the force's counter of a fluid the steam plant also moves (its own pump
            # makes water, its boilers burn it) holds the plant's share too
            extra_in = inner.get(what, 0.0) if how != "sink" and group is members[0] else 0.0
            if exp is not None and extra_in:
                exp += extra_in
            if how == "consumed":
                got = measured["consumed_mean"].get(what)
            elif how == "sink":
                got = measured["sink_mean"][sinks[what]] if what in sinks else None
            else:
                got = measured["produced_mean"].get(what)
            out.append(
                {
                    "port": "+".join(p["port"] for p in group),
                    "material": group[0]["material"],
                    "contract": ref,
                    "predicted": exp,
                    "measured": got,
                    "deviation": None if not exp or got is None else round(got / exp - 1, 4),
                    "deviation_vs_contract": None
                    if not ref or got is None
                    else round(got / ref - 1, 4),
                    **({"steam_plant": round(extra_in, 6)} if extra_in else {}),
                }
            )
    res = {"ports": out, "runtime": rs.to_json()}
    if site is not None and gd is not None:
        pj = judge_power(site, gd, measured, rs)
        if pj is not None:
            res["power"] = pj
    return res


def plant_fluids(site: Site, gd: GameData, rs: RuntimeState) -> dict[str, float]:
    """Per fluid, what the site's steam plants move inside themselves at the predicted
    load (plan-phase10 10D): their own pump makes the water their boilers take, which
    is the steam the engines draw (:func:`fgen.gen.power.water_per_s`). Empty without a
    plant or without a judged port of that fluid (the 10C rows stay as they were)."""
    plants = [u for u in site.units if u.unit.meta.get("family") == pw.FAMILY]
    if not plants:
        return {}
    judged = {
        site.interface(ep).material
        for ln in site.links
        for ep in (ln.src, ln.dst)
        if site.interface(ep).kind == "fluid"
    }
    out: dict[str, float] = {}
    pl = power_load(site, gd, rs)
    for u in plants:
        water = u.unit.meta["power"]["water"]
        if water in judged and u.name in pl:
            out[water] = out.get(water, 0.0) + pw.water_per_s(u.unit, pl[u.name]["load_w"])
    return out


def judge_power(
    site: Site, gd: GameData, measured: dict[str, Any], rs: RuntimeState
) -> dict[str, Any] | None:
    """The site's own power (plan-phase10 10C) against its prediction: the plant's
    capacity and peak demand (the sizing), the predicted load under the measured force
    state (:func:`power_load`) and its fuel, against the electric network's measured
    mean output over the window (watts = joules per tick x ticks per second, from the
    network's flow statistics), the most electric consumers short of power at any
    sample, and the plant's fuel share of the measured fuel consumption (the fuel
    counter is per material: the plant's share is its measured energy over the fuel
    value)."""
    pl = power_load(site, gd, rs)
    if not pl:
        return None
    ((name, p),) = pl.items()
    unit = site.placed(name).unit
    e = measured.get("electric") or {}
    made = e.get("made_w_total")
    nb = unit.meta["power"]
    fuel_meas = None if made is None else pw.fuel_per_s(gd, unit, made)
    return {
        "unit": name,
        "boilers": nb["boilers"],
        "engines": nb["engines"],
        "capacity_w": p["capacity_w"],
        "demand_w": p["demand_w"],
        "predicted_load_w": round(p["load_w"], 1),
        "measured_w": None if made is None else round(made, 1),
        "measured_w_samples": e.get("made_w_samples"),
        "deviation": None if not made else round(made / p["load_w"] - 1, 4),
        "load_share_of_capacity": None if made is None else round(made / p["capacity_w"], 4),
        "used_w": e.get("used_w"),
        "low_power_max": max(e.get("low_power") or [0]),
        "fuel": unit.meta["startup"]["fuel"],
        "predicted_fuel_per_s": round(p["fuel_per_s"], 6),
        "fuel_per_s_at_measured_load": None if fuel_meas is None else round(fuel_meas, 6),
        "fuel_per_s_full": nb["fuel_per_s_full"],
    }


# ---- characterization file ------------------------------------------------------------


def _load(path: Path) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    if path.exists():
        for line in path.read_text().splitlines():
            if line.strip():
                r = json.loads(line)
                out[r["case"]] = r
    return out


def write(out_dir: Path, new_rows: list[dict[str, Any]], gd: GameData) -> tuple[Path, Path]:
    """Merge ``new_rows`` into ``site.jsonl`` (by case; an unmeasured new row keeps the
    old measurement when its render is unchanged) and rewrite ``site.md``."""
    out_dir.mkdir(parents=True, exist_ok=True)
    jsonl = out_dir / "site.jsonl"
    rows = _load(jsonl)
    for r in new_rows:
        old = rows.get(r["case"])
        if r.get("measured") is None and old and old.get("render") == r["render"]:
            r = {**r, "measured": old.get("measured"), "judged": old.get("judged")}
        rows[r["case"]] = r
    ordered = [rows[k] for k in sorted(rows, key=lambda c: (c != FLAT, c))]
    jsonl.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in ordered))
    md = [
        "# Sites: units + routes + fixtures",
        "",
        "Generated by `uv run fgen sweep site [--measure] [--real-map]`; do not edit by hand.",
        f"Game data: {gd.source} {gd.version}. The router (`fgen.route.connect`) only reads "
        "the interface contracts; fixtures (`fgen.sim.harness`) are units like any other.",
        "Inputs are measured as the force's consumption of the material (furnaces), outputs "
        "as the sink count; whole-window means in game time after warm-up.",
        "",
        LEGEND,
        TERRAIN_LEGEND,
        "",
    ]
    for r in ordered:
        md += _section(r)
    mdp = out_dir / "site.md"
    mdp.write_text("\n".join(md) + "\n")
    return jsonl, mdp


def _round(d: dict[str, float] | None) -> dict[str, float] | None:
    return None if d is None else {k: round(v, 4) for k, v in d.items() if v}


def _fmt(x: Any) -> str:
    return "-" if x is None else f"{x:.4g}" if isinstance(x, float) else str(x)


def _section(r: dict[str, Any]) -> list[str]:
    out = [f"## {r['case']}", ""]
    if r.get("note"):
        out += [r["note"], ""]
    if r.get("infeasible"):
        x = r["infeasible"]
        out += [f"**Infeasible** ({x['kind']}): {x['reason']}", ""]
        if x["suggestions"]:
            out += ["Try: " + "; ".join(x["suggestions"]) + ".", ""]
        return out
    c = r["connection"]
    out += [
        "Units: "
        + ", ".join(
            f"`{u['name']}` ({u['family']}) at ({u['origin'][0]},{u['origin'][1]}) "
            f"{u['rotation']}{' mirrored' if u['mirror'] else ''}"
            for u in r["site"]["units"]
        ),
        "",
        "Routes: "
        + "; ".join(
            f"{x['link']} [{x['kind']}{' ' + x['mode'] if x['mode'] else ''}"
            f"{' ' + x['lane'] if x['lane'] else ''}] "
            + ", ".join(f"{n} {k}" for n, k in sorted(x["entities"].items()))
            for x in c["routes"]
        ),
        "",
        "Contract checks: "
        + "; ".join(
            f"{x['interface']} {x['predicate']} -> {x['ok']} ({x['detail']})" for x in c["checks"]
        ),
        "",
        f"Warnings: {'; '.join(c['warnings']) or '-'}. Violations (whole site): "
        f"{'; '.join(c['violations']) or 'none'}.",
        "",
        "| port | material | contract/s (no research) | predicted/s (measured force state) | "
        "measured/s | Δ vs predicted |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    judged = (r.get("judged") or {}).get("ports") or [
        {
            "port": p["port"],
            "material": p["material"],
            "contract": p.get("min_rate", p.get("initial")),
            "measured": None,
            "deviation": None,
        }
        for p in r["ports"]
    ]
    for p in judged:
        dev = "-" if p["deviation"] is None else f"{p['deviation']:+.1%}"
        out.append(
            f"| {p['port']} | {p['material']} | {_fmt(p['contract'])} | "
            f"{_fmt(p.get('predicted'))} | {_fmt(p['measured'])} | {dev} |"
        )
    m = r.get("measured")
    if m:
        out += [
            "",
            f"Measured in {m.get('game_version', '?')}: warm-up {m.get('warmup_s')} s, "
            f"{len((m.get('sink_samples') or [[]])[0])} samples of {m.get('sample_s')} s; "
            f"electric networks {m.get('networks')}; consumed (mean) "
            f"{_round(m.get('consumed_mean'))}; produced (mean) {_round(m.get('produced_mean'))}.",
        ]
        if m.get("fill_time") and m["fill_time"].get("seconds"):
            ft = m["fill_time"]
            out += [
                "",
                f"Warm-up {m.get('warmup_s'):.0f} s = base + {FILL_FACTOR} x the estimated "
                f"buffer fill time {ft['seconds']:.0f} s (`site_sweep.fill_time`, slowest "
                f"link `{ft['link']}`: "
                + "; ".join(
                    f"{d['link']} {d['buffer_items']} items / ({d['supply']:g} - {d['drawn']:g})/s "
                    f"= {d['seconds']} s"
                    for d in ft["links"]
                )
                + ").",
            ]
        pj = (r.get("judged") or {}).get("power")
        if pj:
            dev = pj["deviation"]
            out += [
                "",
                f"Power (`{pj['unit']}`, {pj['boilers']} boilers, {pj['engines']} engines): "
                f"capacity {pj['capacity_w'] / 1e6:.3g} MW for a peak demand of "
                f"{pj['demand_w'] / 1e6:.3g} MW; predicted load {pj['predicted_load_w'] / 1e6:.3g}"
                f" MW, measured {_fmt(pj['measured_w'] and pj['measured_w'] / 1e6)} MW "
                f"({'-' if dev is None else f'{dev:+.1%}'}); consumers short of power at any "
                f"sample: {pj['low_power_max']}; "
                f"{pj['fuel']} for that load {_fmt(pj['fuel_per_s_at_measured_load'])}/s "
                f"(predicted {_fmt(pj['predicted_fuel_per_s'])}/s, full burn "
                f"{_fmt(pj['fuel_per_s_full'])}/s).",
            ]
        if m.get("explanation"):
            out += ["", m["explanation"]]
        rt = (r.get("judged") or {}).get("runtime") or m.get("runtime")
        if rt:
            out += [
                "",
                f"Force state: {RuntimeState.from_json(rt).describe()} (after "
                "`force.research_all_technologies()`). `predicted` = `site_sweep.predict`: "
                "each unit makes at most its own throughput under this state (`predict` of its "
                "family) and at most what its inputs receive (a mining port: drills x rate x "
                "(1 + mining productivity), each lane capped), and only what its consumers "
                "take; inputs and the ports feeding them follow the unit's output by the "
                "contract's input/output rate share. Contract values are the no-research "
                "design numbers.",
            ]
    out += ["", "```", r["render"], "```", ""]
    return out
