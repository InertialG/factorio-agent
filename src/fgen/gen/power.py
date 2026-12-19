"""Generator family ``power/steam``: a steam power plant as an anchored unit
(plan-phase10 task 10C, ``docs/experiments/10-power.md`` §1).

One offshore pump on the shore feeds a column of boilers (their water boxes chained
top to bottom), each boiler drives ``engines_per_boiler`` steam engines in a row; an
inserter per boiler takes fuel from one belt along the column. In the unit's own frame
the water is north and the column runs south (coordinates are derived from the
footprints and the fluid connections in the game data, checked against each other)::

    y=-2  . ~ ~ ~                  water: the pump's buildability rule (not part of the unit)
    y=-1  . ~ ~ ~
    y= 0  . . O .                  O offshore pump, facing the water, output into the boiler
    y= 1  . . B B E E E E E E E E E E
    y= 2  b i B B E E E E E E E E E E    B boiler (facing E: steam out east)
    y= 3  b . B B E E E E E E E E E E    E steam engines (facing E, chained)
    y= 4  b P | . . P . . . . P . . .    gap row: poles covering both neighbours' engines,
    y= 5  b . B B E E ...                one pipe chaining the water boxes across it
    y= 6  b i B B E E ...                i inserter: fuel from the belt into the boiler
    y= 7  b . B B E E ...                b fuel belt, flowing north; its south end is the
    ...                                   unit's fuel input port

Every number comes from the game data: an engine's power is ``fluid_usage_per_tick x
ticks_per_second x (maximum_temperature - steam default temperature) x steam
heat_capacity x effectivity``; a boiler makes ``energy_consumption / ((target_temperature
- water default temperature) x steam heat_capacity)`` steam per second and burns
``energy_consumption / (fuel_value x effectivity)`` fuel; the pump moves
``pumping_speed x ticks_per_second``. The fluids are the boxes' ``filter`` s.

Sizing: ``engines = ceil(demand x (1 + headroom) / engine power)``, ``boilers =
ceil(engines / engines_per_boiler)``. ``demand_w`` is the site's peak electric draw
(:func:`site_demand_w`); ``headroom`` is a sizing preference, not game data (it covers
what the peak model leaves out: crafting machines' drain).

Anchoring (:func:`anchor`): the pump goes on a land tile next to water whose
buildability-rule area (rotated with the unit) lies on water tiles only; the rest of
the unit on buildable land off the ore and off the other anchored units; the shore tile
nearest to a given point wins. Contract: a fuel input (item, ``both`` lanes, straight
in, ``MinRate`` = the fuel burnt at the demanded power) and a power output (a pole).
``meta["startup"]`` asks the deployment for one stack of fuel in every boiler (a cold
plant cannot start itself: its drills and inserters need the power it makes).
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from typing import Any

from fgen.data.runtime import NO_RESEARCH, RuntimeState
from fgen.data.schema import GameData, PipeConnection, parse_energy
from fgen.gen.base import Infeasible
from fgen.geom import belt as beltgeom
from fgen.geom import footprint, inserter, pole
from fgen.geom.vec import CARDINALS, Direction, Tile, Vec2
from fgen.layout.model import (
    Interface,
    Layout,
    MinRate,
    PlacedUnit,
    Placement,
    PortGroup,
    PortSpace,
    Pose,
    RateProfile,
    Unit,
)
from fgen.layout.validate import Violation, validate_unit
from fgen.terrain.model import Terrain

FAMILY = "power/steam"
FUEL = "fuel"  # port group of the fuel belt
N, E, S, W = Direction.N, Direction.E, Direction.S, Direction.W
_EPS = 1e-9


@dataclass(frozen=True)
class SteamPowerParams:
    demand_w: float  # the site's peak electric draw (watts), :func:`site_demand_w`
    boiler: str = "boiler"
    engine: str = "steam-engine"
    pump: str = "offshore-pump"
    inserter: str = "inserter"
    pole: str = "small-electric-pole"
    belt: str = "transport-belt"
    pipe: str = "pipe"
    fuel: str = "coal"
    headroom: float = 0.1  # sizing preference (not game data): engines for demand x 1.1


# ---- numbers ---------------------------------------------------------------------------


def _fluid_heat(gd: GameData, fluid: str) -> float:
    f = gd.fluids.get(fluid)
    if f is None or f.heat_capacity is None:
        raise Infeasible(f"fluid {fluid!r} has no heat_capacity in the game data")
    return parse_energy(f.heat_capacity)


def numbers(p: SteamPowerParams, gd: GameData) -> dict[str, Any]:
    """Per-entity and whole-plant figures (watts, items or fluid units per second)."""
    tps = float(gd.constant("ticks_per_second"))
    b, g, pu = gd.entity(p.boiler), gd.entity(p.engine), gd.entity(p.pump)
    if b.fluid_box is None or b.output_fluid_box is None or b.target_temperature is None:
        raise Infeasible(f"{p.boiler} has no water / steam boxes or target temperature")
    if b.energy_consumption is None or not b.is_burner:
        raise Infeasible(f"{p.boiler} is not a burner boiler with an energy consumption")
    water, steam = b.fluid_box.filter, b.output_fluid_box.filter
    if water is None or steam is None:
        raise Infeasible(f"{p.boiler}: its boxes name no fluid filter")
    if g.fluid_box is None or g.fluid_box.filter not in (None, steam):
        raise Infeasible(f"{p.engine} does not run on {steam}")
    if g.fluid_usage_per_tick is None or g.maximum_temperature is None or g.effectivity is None:
        raise Infeasible(f"{p.engine} lacks fluid usage / temperature / effectivity")
    if pu.pumping_speed is None:
        raise Infeasible(f"{p.pump} has no pumping_speed")
    item = gd.items.get(p.fuel)
    if item is None or item.fuel_value is None:
        raise Infeasible(f"{p.fuel} is not a fuel item")
    assert b.energy_source is not None
    eff_b = b.energy_source.effectivity
    if eff_b is None:
        raise Infeasible(f"{p.boiler}: burner effectivity missing from the game data")
    heat = _fluid_heat(gd, steam)
    t_in = gd.fluids[water].default_temperature
    t_steam = min(b.target_temperature, g.maximum_temperature)
    boiler_w = parse_energy(b.energy_consumption) * eff_b  # heat into the water
    boiler_steam = boiler_w / ((b.target_temperature - t_in) * heat)
    engine_steam = g.fluid_usage_per_tick * tps
    engine_w = engine_steam * (t_steam - gd.fluids[steam].default_temperature) * heat
    engine_w *= g.effectivity
    per_boiler = max(1, math.floor(boiler_steam / engine_steam + _EPS))
    fuel_j = parse_energy(item.fuel_value)
    boiler_fuel = parse_energy(b.energy_consumption) / fuel_j  # items/s at full burn
    pump_out = pu.pumping_speed * tps
    want = p.demand_w * (1.0 + p.headroom)
    engines = max(1, math.ceil(want / engine_w - _EPS))
    boilers = max(1, math.ceil(engines / per_boiler - _EPS))
    engines = boilers * per_boiler  # full rows: every boiler drives its engines
    capacity = min(boilers * boiler_w, engines * engine_w)
    return {
        "water": water,
        "steam": steam,
        "steam_temperature": t_steam,
        "engine_w": engine_w,
        "engine_steam_per_s": engine_steam,
        "boiler_w": boiler_w,
        "boiler_steam_per_s": boiler_steam,
        "boiler_fuel_per_s": boiler_fuel,
        "engines_per_boiler": per_boiler,
        "pump_water_per_s": pump_out,
        "boilers": boilers,
        "engines": engines,
        "capacity_w": capacity,
        "demand_w": p.demand_w,
        # fuel burnt to deliver ``demand_w`` (boilers make steam only as it is drawn)
        "fuel_per_s_at_demand": p.demand_w / (eff_b * fuel_j) / (g.effectivity or 1.0),
        "fuel_per_s_full": boilers * boiler_fuel,
        "fuel_value_j": fuel_j,
        # 10D (measured on the blue station): a boiler turns water into steam at equal
        # heat capacity x amount, so one water makes heat(water) / heat(steam) steam
        "water_per_steam": heat / _fluid_heat(gd, water),
    }


def fuel_per_s(gd: GameData, unit: Unit, load_w: float) -> float:
    """Fuel items/s the plant burns while delivering ``load_w`` watts."""
    m = unit.meta["power"]
    return load_w * m["fuel_per_s_at_demand"] / m["demand_w"] if m["demand_w"] else 0.0


def water_per_s(unit: Unit, load_w: float) -> float:
    """Water/s the plant's boilers take while delivering ``load_w`` watts: the steam its
    engines draw (their steam per second over their power) times ``water_per_steam``
    (the two fluids' heat capacities: 1 water -> 10 steam in 2.1.23, measured on the
    blue station, 10-multi; plan-phase10 10D: the force's fluid counters include the
    plant's own pump and boilers)."""
    m = unit.meta["power"]
    if not m["engine_w"]:
        return 0.0
    return load_w * m["engine_steam_per_s"] / m["engine_w"] * m["water_per_steam"]


# ---- the site's demand -------------------------------------------------------------------


def peak_power_w(gd: GameData, name: str) -> float:
    """Peak electric draw of one entity: a crafting machine or drill its
    ``energy_usage``; an inserter swinging and extending without pause, ``ticks x
    (rotation_speed x energy_per_rotation + extension_speed x energy_per_movement)``
    plus its drain (VERIFY §15: 13.2 kW for the basic inserter, the game's tooltip);
    poles, belts and generators 0."""
    e = gd.entity(name)
    if not e.is_electric or e.type in ("electric-pole", "generator"):
        return 0.0
    assert e.energy_source is not None
    drain = parse_energy(e.energy_source.drain) if e.energy_source.drain else 0.0
    if e.type == "inserter":
        tps = float(gd.constant("ticks_per_second"))
        rot = parse_energy(e.energy_per_rotation or 0) * (e.rotation_speed or 0.0)
        ext = parse_energy(e.energy_per_movement or 0) * (e.extension_speed or 0.0)
        return tps * (rot + ext) + drain
    return (parse_energy(e.energy_usage) if e.energy_usage else 0.0) + drain


def load_w(gd: GameData, units: Iterable[Unit]) -> tuple[float, float]:
    """``(busy, idle)`` watts of ``units`` for the load model: ``busy`` = the
    ``energy_usage`` of machines and drills (scaled by how busy they are by the
    caller), ``idle`` = what inserters draw regardless (their drain; a swing's energy
    is not modelled)."""
    busy = idle = 0.0
    for u in units:
        for p in u.layout.placements:
            e = gd.entity(p.name)
            if not e.is_electric or e.type in ("electric-pole", "generator"):
                continue
            assert e.energy_source is not None
            drain = parse_energy(e.energy_source.drain) if e.energy_source.drain else 0.0
            if e.type == "inserter":
                idle += drain
            else:
                busy += (parse_energy(e.energy_usage) if e.energy_usage else 0.0) + drain
    return busy, idle


POWER_BOUND = "power_bound_w"  # ``Unit.meta`` key: the unit's own bound on its draw (W)


def site_demand_w(gd: GameData, units: Iterable[Unit]) -> float:
    """Sum of :func:`peak_power_w` over every placement of ``units`` (fixtures are the
    caller's to leave out)."""
    out = 0.0
    for u in units:
        # a unit that knows a tighter bound than "every inserter swings without pause"
        # says so (``gen.lab_block``: its inserters cannot move more than its labs eat)
        bound = u.meta.get(POWER_BOUND)
        out += (
            float(bound)
            if bound is not None
            else sum(peak_power_w(gd, p.name) for p in u.layout.placements)
        )
    return out


# ---- layout -----------------------------------------------------------------------------


def _conns(
    gd: GameData, name: str, pos: Vec2, d: Direction, box: str
) -> list[tuple[Tile, Direction]]:
    e = gd.entity(name)
    fb = getattr(e, box)
    out = []
    for c in fb.pipe_connections if fb is not None else ():
        assert isinstance(c, PipeConnection)
        v = Vec2(*c.position).rotate(d)
        out.append(
            ((pos + v).floor(), Direction(c.direction).rotate_cw(Direction(d).quarter_turns))
        )
    return out


def _put(gd: GameData, name: str, top_left: Tile, d: Direction) -> Placement:
    return Placement(name, footprint.center_for_tile_anchor(gd, name, top_left, d), d)


def _centre_with_port(
    gd: GameData, name: str, d: Direction, box: str, port: Tile, facing: Direction
) -> Vec2:
    """The centre of ``name`` (direction ``d``) whose ``box`` connection facing
    ``facing`` sits on tile ``port``."""
    probe = footprint.center_for_tile_anchor(gd, name, Tile(0, 0), d)
    for t, dd in _conns(gd, name, probe, d, box):
        if dd == facing:
            c = probe + Vec2(port.x - t.x, port.y - t.y)
            if footprint.is_aligned(gd, name, c, d):
                return c
    raise Infeasible(f"{name} facing {d.name} has no {box} connection facing {facing.name}")


def _inserter_dir(gd: GameData, name: str, at: Tile, pick: Tile, drop: Tile) -> Direction:
    c = at.center()
    for d in CARDINALS:
        if (
            inserter.pickup_tile(gd, name, c, d) == pick
            and inserter.drop_tile(gd, name, c, d) == drop
        ):
            return d
    raise Infeasible(f"{name} at {at} cannot pick from {pick} and drop into {drop}")


def _water_rule(gd: GameData, pump: str) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    rules = [r.area for r in gd.entity(pump).tile_buildability_rules if "water_tile" in r.required]
    if not rules:
        raise Infeasible(f"{pump} has no water buildability rule in the game data")
    return rules


def water_tiles(gd: GameData, pump: str, pos: Vec2, d: Direction) -> frozenset[Tile]:
    """Tiles the pump at ``pos`` facing ``d`` needs to be water: every tile its
    water rule's area (rotated with it) overlaps with positive area (conservative: a
    tile the area only partly covers must be water too; checked on 2.1.23, 10-power §0)."""
    out: set[Tile] = set()
    for (x1, y1), (x2, y2) in _water_rule(gd, pump):
        a, b = Vec2(x1, y1).rotate(d), Vec2(x2, y2).rotate(d)
        lo_x, hi_x = min(a.x, b.x) + pos.x, max(a.x, b.x) + pos.x
        lo_y, hi_y = min(a.y, b.y) + pos.y, max(a.y, b.y) + pos.y
        for x in range(math.floor(lo_x + _EPS), math.ceil(hi_x - _EPS)):
            for y in range(math.floor(lo_y + _EPS), math.ceil(hi_y - _EPS)):
                out.add(Tile(x, y))
    return frozenset(out)


def generate(p: SteamPowerParams, gd: GameData) -> Unit:
    """The plant for ``p.demand_w`` in its own frame (water north); see the module
    docstring. Raises :class:`Infeasible` when the data do not fit this layout."""
    nb = numbers(p, gd)
    boilers, k = nb["boilers"], nb["engines_per_boiler"]
    if boilers * nb["boiler_steam_per_s"] > nb["pump_water_per_s"] + _EPS:
        raise Infeasible(
            f"{boilers} boilers need {boilers * nb['boiler_steam_per_s']:g} water/s; one "
            f"{p.pump} gives {nb['pump_water_per_s']:g}/s (one pump per plant)",
            ["a smaller demand_w (split the site's power)"],
        )
    _, bh = footprint.size(gd, p.boiler, E)
    belt_x, ins_x, bx = 0, 1, 2  # fuel belt, inserters, boilers' west column
    ps: list[Placement] = []
    boiler_ps: list[int] = []
    ins_rows: list[int] = []
    engine_ps: list[int] = []
    gaps: list[int] = []
    pipes: list[Tile] = []
    y = 1
    prev_bottom: tuple[Tile, Direction] | None = None
    for i in range(boilers):
        bp = _put(gd, p.boiler, Tile(bx, y), E)
        water = _conns(gd, p.boiler, bp.position, E, "fluid_box")
        top = next((t for t, d in water if d == N), None)
        bottom = next((t for t, d in water if d == S), None)
        steam = next(
            (t for t, d in _conns(gd, p.boiler, bp.position, E, "output_fluid_box") if d == E), None
        )
        if top is None or bottom is None or steam is None:
            raise Infeasible(f"{p.boiler} facing E: water not north/south or steam not east")
        if prev_bottom is not None:
            pt, _ = prev_bottom
            if pt.neighbor(S) != top:  # one gap row between: a pipe joins the boxes
                if pt.neighbor(S, 2) != top:
                    raise Infeasible(f"{p.boiler}: water boxes do not line up across the gap")
                pipes.append(pt.neighbor(S))
        boiler_ps.append(len(ps))
        ps.append(bp)
        # engines in a row east of the steam port
        port, facing = steam.neighbor(E), W
        for _ in range(k):
            c = _centre_with_port(gd, p.engine, E, "fluid_box", port, facing)
            engine_ps.append(len(ps))
            ps.append(Placement(p.engine, c, E))
            out = next(t for t, d in _conns(gd, p.engine, c, E, "fluid_box") if d == E)
            port = out.neighbor(E)
        # inserter on the boiler's middle row: belt -> boiler
        row = y + bh // 2
        d = _inserter_dir(gd, p.inserter, Tile(ins_x, row), Tile(belt_x, row), Tile(bx, row))
        ps.append(Placement(p.inserter, Tile(ins_x, row).center(), d))
        ins_rows.append(row)
        prev_bottom = (bottom, S)
        if i % 2 == 0:  # pairs: boiler, gap row (poles, a pipe), boiler
            gaps.append(y + bh)
            y += bh + 1
        else:
            y += bh
    if p.pump not in gd.entities:
        raise Infeasible(f"no {p.pump} in the game data")
    # the pump: its output port faces the first boiler's top water port
    first_top = next(
        t for t, d in _conns(gd, p.boiler, ps[boiler_ps[0]].position, E, "fluid_box") if d == N
    )
    pump_c = None
    for d in (N,):  # facing the water (north in the unit's frame)
        c = first_top.neighbor(N).center()
        outs = _conns(gd, p.pump, c, d, "fluid_box")
        if outs and outs[0][0].neighbor(outs[0][1]) == first_top and outs[0][1] == S:
            pump_c = c
    if pump_c is None:
        raise Infeasible(f"{p.pump} facing north does not feed {p.boiler}'s water port")
    pump_i = len(ps)
    ps.append(Placement(p.pump, pump_c, N))
    for t in pipes:
        ps.append(Placement(p.pipe, t.center(), N))
    # the fuel belt along the inserters' pickup column, flowing north
    top_row, bottom_row = min(ins_rows), max(ins_rows)
    for r in range(top_row, bottom_row + 1):
        ps.append(Placement(p.belt, Tile(belt_x, r).center(), N))
    # poles in the gap rows, covering every electric entity (engines and inserters)
    taken = Layout(ps).tiles(gd)
    targets = [q for q in ps if gd.entity(q.name).is_electric]
    poles = _poles(gd, p.pole, targets, gaps, taken, width=_width(gd, ps))
    ps += poles
    lo, _hi = Layout(ps).bounds(gd)
    first_pole = min(poles, key=lambda q: (q.position.y, q.position.x))
    fuel_tiles = bottom_row - top_row + 1
    ifaces = [
        Interface(
            "item",
            p.fuel,
            Tile(belt_x, bottom_row),
            N,
            "both",
            nb["fuel_per_s_full"],
            "input",
            [
                f"{p.fuel} on either lane, at least {nb['fuel_per_s_at_demand']:g}/s for "
                f"{p.demand_w / 1e6:g} MW ({nb['fuel_per_s_full']:g}/s at full burn)"
            ],
            requires=(MinRate(nb["fuel_per_s_at_demand"]),),
            rate_profile=RateProfile.fixed(nb["fuel_per_s_full"]),
            entity=p.belt,
            port_group=FUEL,
            space=PortSpace.item("direct"),
            buffer_items=beltgeom.run_items(gd, fuel_tiles, "both"),
        ),
        Interface(
            "power",
            None,
            first_pole.position.floor(),
            N,
            None,
            nb["capacity_w"],
            "output",
            [
                f"{nb['capacity_w'] / 1e6:g} MW from {nb['engines']} {p.engine} on "
                f"{nb['boilers']} {p.boiler}; sized for a peak demand of "
                f"{p.demand_w / 1e6:g} MW"
            ],
            entity=p.pole,
            position=first_pole.position,
        ),
    ]
    stack = gd.items[p.fuel].stack_size
    meta = {
        "family": FAMILY,
        "params": asdict(p),
        "icon": p.engine,
        "power": nb,
        "boiler_placements": boiler_ps,
        "pump_placement": pump_i,
        "startup": {"fuel": p.fuel, "per_boiler": stack, "entity": p.boiler},
        "belt_terminals": [Tile(belt_x, top_row)],
        "fluid_links": _fluid_links(gd, ps),
        "origin_offset": [lo.x, lo.y],
    }
    unit = Unit(Layout(ps), ifaces, meta, (PortGroup(FUEL),))
    bad = invariants(unit, gd)
    if bad:
        raise Infeasible(f"steam plant breaks invariants: {[v.code for v in bad][:5]}")
    return unit


def _width(gd: GameData, ps: list[Placement]) -> tuple[int, int]:
    lo, hi = Layout(ps).bounds(gd)
    return lo.x, hi.x


def _poles(
    gd: GameData,
    name: str,
    targets: list[Placement],
    gaps: list[int],
    taken: frozenset[Tile],
    *,
    width: tuple[int, int],
) -> list[Placement]:
    """Greedy cover: walking each gap row east, a pole wherever the westernmost
    uncovered target can still be reached, placed as far east as reaches it; then
    every gap row must chain to the next by wire."""
    x0, x1 = width
    out: list[Placement] = []
    left = list(targets)
    for gy in gaps:
        cands = [Tile(x, gy) for x in range(x0, x1 + 2) if Tile(x, gy) not in taken]
        near = sorted(left, key=lambda q: (min(t.x for t in q.tiles(gd)), q.position.y))
        row: list[Placement] = []
        for q in near:
            qt = q.tiles(gd)
            if any(pole.supply_tiles(gd, name, r.position) & qt for r in row + out):
                continue
            fits = [c for c in cands if pole.supply_tiles(gd, name, c.center()) & qt]
            if not fits:
                continue
            c = max(fits, key=lambda t: t.x)
            if row and not pole.wire_reaches(gd, name, row[-1].position, name, c.center()):
                bridge = [
                    t
                    for t in cands
                    if t.x < c.x
                    and pole.wire_reaches(gd, name, row[-1].position, name, t.center())
                    and pole.wire_reaches(gd, name, t.center(), name, c.center())
                ]
                if not bridge:
                    raise Infeasible(f"{name}: cannot wire the poles of gap row {gy}")
                row.append(Placement(name, max(bridge, key=lambda t: t.x).center()))
            row.append(Placement(name, c.center()))
        out += row
    for q in left:
        if not any(pole.supply_tiles(gd, name, r.position) & q.tiles(gd) for r in out):
            raise Infeasible(f"{name}: {q.name} at {q.position} outside every pole's supply")
    # one network: each gap row's westernmost pole reaches the previous row's
    by_row: dict[float, list[Placement]] = {}
    for r in out:
        by_row.setdefault(r.position.y, []).append(r)
    rows = [by_row[k] for k in sorted(by_row)]
    for a, b in itertools.pairwise(rows):
        if not any(pole.wire_reaches(gd, name, x.position, name, y.position) for x in a for y in b):
            raise Infeasible(
                f"{name}: gap rows too far apart to wire ({a[0].position.y} -> {b[0].position.y})"
            )
    return out


def _fluid_links(gd: GameData, ps: list[Placement]) -> int:
    """Pairs of facing fluid connections between different placements."""
    ports: dict[tuple[Tile, Direction], int] = {}
    for i, q in enumerate(ps):
        e = gd.entity(q.name)
        if q.name == "pipe" or e.type == "pipe":
            for d in CARDINALS:
                ports[(q.position.floor(), d)] = i
            continue
        for box in ("fluid_box", "output_fluid_box"):
            for t, d in _conns(gd, q.name, q.position, q.direction, box):
                ports[(t, d)] = i
    n = 0
    for (t, d), i in ports.items():
        j = ports.get((t.neighbor(d), d.opposite))
        if j is not None and j != i:
            n += 1
    return n // 2


def invariants(unit: Unit, gd: GameData, terrain: Terrain | None = None) -> list[Violation]:
    """``validate_unit`` plus the plant's own: every boiler's water and steam and every
    engine joined (the count of facing fluid connections equals the design's), and on
    a terrain the pump's water tiles are water and the rest is buildable."""
    out = validate_unit(unit, gd)
    want = unit.meta.get("fluid_links")
    got = _fluid_links(gd, unit.layout.placements)
    if want is not None and got != want:
        out.append(Violation("power.fluid", f"{got} fluid joints, the design has {want}"))
    if terrain is not None:
        q = unit.layout.placements[unit.meta["pump_placement"]]
        dry = water_tiles(gd, q.name, q.position, q.direction) - terrain.water
        if dry:
            out.append(
                Violation("power.no_water", f"{q.name} needs water at {sorted(dry)[:3]}", dry)
            )
        for i, pl in enumerate(unit.layout.placements):
            bad = frozenset(t for t in pl.tiles(gd) if not terrain.can_build(t))
            if bad:
                out.append(
                    Violation("terrain.unbuildable", f"#{i} {pl.name} on unbuildable tiles", bad)
                )
    return out


# ---- anchoring ----------------------------------------------------------------------------

POSES = tuple(Pose(d, m) for m in (False, True) for d in CARDINALS)


def shore_tiles(terrain: Terrain) -> list[Tile]:
    """Buildable land tiles with a water tile among their four neighbours."""
    out = []
    for w in terrain.water:
        for d in CARDINALS:
            t = w.neighbor(d)
            if terrain.can_build(t):
                out.append(t)
    return sorted(set(out))


def anchor(
    name: str,
    unit: Unit,
    gd: GameData,
    terrain: Terrain,
    near: tuple[float, float],
    *,
    blocked: frozenset[Tile] = frozenset(),
    margin: int = 1,
) -> PlacedUnit:
    """The plant placed on the shore tile nearest ``near`` where it fits (see the
    module docstring); ``blocked`` = tiles other units hold or keep clear. Raises
    :class:`Infeasible` when no shore fits."""
    what = f"the {unit.meta['power']['boilers']}-boiler plant"
    return shore_anchor(name, unit, gd, terrain, near, blocked=blocked, margin=margin, what=what)


def _lead(i: Interface) -> set[Tile]:
    """Tiles in front of a port that must stay buildable (an item port's ``space``,
    the tile outside a fluid connection; a power port none)."""
    if i.kind == "item":
        assert i.space is not None
        d = i.direction if i.role == "output" else i.direction.opposite
        return {i.tile.neighbor(d, k) for k in range(1, i.space.upstream + 1)}
    if i.kind == "fluid":
        return {i.tile.neighbor(i.direction)}
    return set()


def shore_anchor(
    name: str,
    unit: Unit,
    gd: GameData,
    terrain: Terrain,
    near: tuple[float, float],
    *,
    blocked: frozenset[Tile] = frozenset(),
    margin: int = 1,
    what: str | None = None,
) -> PlacedUnit:
    """Any unit with an offshore pump (``meta["pump_placement"]``; the water north in
    its own frame) placed on the shore tile nearest ``near`` where, in one of the eight
    poses, the pump's water tiles (:func:`water_tiles`) are all water, the rest of the
    footprint is buildable, off the ore and off ``blocked`` with a ``margin`` ring, and
    the tiles in front of its ports are buildable and free. Shared by the steam plant
    and the water source (plan-phase10 10D, ``fgen.gen.water``)."""
    shapes = []
    for pose in POSES:
        w = PlacedUnit(name, unit, Tile(0, 0), pose).world()
        q = w.layout.placements[unit.meta["pump_placement"]]
        tiles = w.layout.tiles(gd)
        ring = {t.neighbor(d) for t in tiles for d in CARDINALS} - tiles if margin else set()
        lead: set[Tile] = set()
        for wi in w.interfaces:
            lead |= _lead(wi)
        shapes.append(
            (
                pose,
                q.position.floor(),
                tiles,
                frozenset(ring),
                frozenset(lead),
                water_tiles(gd, q.name, q.position, q.direction),
            )
        )
    resources = frozenset(terrain.resources)
    shores = sorted(
        shore_tiles(terrain),
        key=lambda t: ((t.x + 0.5 - near[0]) ** 2 + (t.y + 0.5 - near[1]) ** 2, t.x, t.y),
    )
    for s in shores:
        for pose, pt, tiles, ring, lead, wet in shapes:
            dx, dy = s.x - pt.x, s.y - pt.y

            def sh(ts: frozenset[Tile], dx: int = dx, dy: int = dy) -> Iterable[Tile]:
                return (Tile(t.x + dx, t.y + dy) for t in ts)

            if not all(t in terrain.water for t in sh(wet)):
                continue
            if not all(
                terrain.can_build(t) and t not in resources and t not in blocked for t in sh(tiles)
            ):
                continue
            if any(t in blocked for t in sh(ring)):
                continue
            if not all(terrain.can_build(t) and t not in blocked for t in sh(lead)):
                continue
            meta = dict(unit.meta)
            meta["anchor"] = {
                "shore": [s.x, s.y],
                "near": [round(near[0], 1), round(near[1], 1)],
                "pose": [pose.rotation.name, pose.mirror],
                "distance": round(math.hypot(s.x + 0.5 - near[0], s.y + 0.5 - near[1]), 1),
            }
            return PlacedUnit(
                name, Unit(unit.layout, unit.interfaces, meta, unit.groups), Tile(dx, dy), pose
            )
    raise Infeasible(
        f"no shore in the snapshot fits {what or name} ({len(shores)} shore tiles tried)",
        ["a larger snapshot / clearing area that reaches water"],
    )


def predict(unit: Unit, gd: GameData, rs: RuntimeState = NO_RESEARCH) -> dict[str, Any]:
    """The plant's capacity and its fuel use at the demanded power and at full burn
    (research does not change boilers or engines)."""
    m = unit.meta["power"]
    return {
        "throughput": 0.0,
        "power_w": m["capacity_w"],
        "demand_w": m["demand_w"],
        "fuel_per_s_at_demand": m["fuel_per_s_at_demand"],
        "fuel_per_s_full": m["fuel_per_s_full"],
    }


__all__ = [
    "FAMILY",
    "SteamPowerParams",
    "anchor",
    "fuel_per_s",
    "generate",
    "invariants",
    "numbers",
    "peak_power_w",
    "predict",
    "shore_anchor",
    "site_demand_w",
    "water_per_s",
    "water_tiles",
]
