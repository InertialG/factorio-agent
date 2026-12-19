"""Generator family ``anchor/water``: an offshore pump on the shore as an anchored unit
(plan-phase10 task 10D, ``docs/experiments/10-multi.md`` §1.3).

The site's water source: one offshore pump facing the water (north in the unit's own
frame), its output connection the unit's one fluid output port. What it pumps is read
off the game data: the ``fluid`` of the tiles whose collision mask has the layer the
pump's buildability rule asks for (every water tile of 2.1.23 pumps ``water``); how
much is ``pumping_speed x ticks_per_second``. The pump takes no power in 2.x (its
``energy_source`` is ``void``), so the unit has no power port.

Anchoring is the steam plant's shore rule (:func:`fgen.gen.power.shore_anchor`, shared,
not copied): the pump's water tiles all water, the unit and the tile outside its port on
free buildable land, the shore tile nearest a given point wins.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from fgen.data.runtime import NO_RESEARCH, RuntimeState
from fgen.data.schema import GameData
from fgen.gen import power as pw
from fgen.gen.base import Infeasible
from fgen.geom.vec import Direction, Tile
from fgen.layout.model import Interface, Layout, PlacedUnit, Placement, RateProfile, Unit
from fgen.layout.validate import Violation, validate_unit
from fgen.terrain.model import Terrain

FAMILY = "anchor/water"
N = Direction.N


@dataclass(frozen=True)
class WaterSourceParams:
    pump: str = "offshore-pump"


def pumped_fluid(gd: GameData, pump: str = "offshore-pump") -> str:
    """The fluid ``pump`` pumps: the ``fluid`` of the tiles carrying the collision layer
    its buildability rule requires (one fluid, or :class:`Infeasible`)."""
    layers = {
        layer
        for r in gd.entity(pump).tile_buildability_rules
        for layer in r.required
        if layer != "ground_tile"
    }
    fluids = {t.fluid for t in gd.tiles.values() if t.fluid and set(t.layers) & layers}
    if len(fluids) != 1:
        raise Infeasible(f"{pump}: the tiles it stands by pump {sorted(fluids) or 'nothing'}")
    (f,) = fluids
    return str(f)


def pumpable(gd: GameData, material: str) -> bool:
    """``material`` comes out of an offshore pump of the data (any entity of type
    ``offshore-pump`` whose shore tiles carry it)."""
    for n, e in sorted(gd.entities.items()):
        if e.type == "offshore-pump" and e.tile_buildability_rules:
            try:
                if pumped_fluid(gd, n) == material:
                    return True
            except Infeasible:
                continue
    return False


def generate(p: WaterSourceParams, gd: GameData) -> Unit:
    """One pump at the origin facing north (the water), its output port facing south."""
    e = gd.entity(p.pump)
    if e.fluid_box is None or not e.fluid_box.pipe_connections or e.pumping_speed is None:
        raise Infeasible(f"{p.pump} has no output connection or pumping_speed in the data")
    fluid = pumped_fluid(gd, p.pump)
    tps = float(gd.constant("ticks_per_second"))
    rate = e.pumping_speed * tps
    pos = Tile(0, 0).center()
    ((tile, d),) = pw._conns(gd, p.pump, pos, N, "fluid_box")
    port = Interface(
        "fluid",
        fluid,
        tile,
        d,
        None,
        rate,
        "output",
        [f"{p.pump}: {rate:g} {fluid}/s ({e.pumping_speed:g} per tick)"],
        rate_profile=RateProfile.fixed(rate),
        entity=p.pump,  # the entity whose connection the port is
        temperature=gd.fluids[fluid].default_temperature,
        segment_extent=1,
        buffer_items=e.fluid_box.volume,
    )
    meta = {
        "family": FAMILY,
        "params": asdict(p),
        "icon": p.pump,
        "pump_placement": 0,
        "fluids": {0: fluid},
        "water": {"fluid": fluid, "rate": rate},
    }
    unit = Unit(Layout([Placement(p.pump, pos, N)]), [port], meta)
    bad = invariants(unit, gd)
    if bad:
        raise Infeasible(f"water source breaks invariants: {[v.code for v in bad]}")
    return unit


def invariants(unit: Unit, gd: GameData, terrain: Terrain | None = None) -> list[Violation]:
    """``validate_unit``; on a terrain also the pump's water tiles are water and its
    own tile buildable (the steam plant's check, :func:`fgen.gen.power.invariants`)."""
    out = validate_unit(unit, gd)
    if terrain is not None:
        q = unit.layout.placements[unit.meta["pump_placement"]]
        dry = pw.water_tiles(gd, q.name, q.position, q.direction) - terrain.water
        if dry:
            out.append(
                Violation("water.no_water", f"{q.name} needs water at {sorted(dry)[:3]}", dry)
            )
        bad = frozenset(t for t in q.tiles(gd) if not terrain.can_build(t))
        if bad:
            out.append(Violation("terrain.unbuildable", f"{q.name} on unbuildable tiles", bad))
    return out


def anchor(
    name: str,
    unit: Unit,
    gd: GameData,
    terrain: Terrain,
    near: tuple[float, float],
    *,
    blocked: frozenset[Tile] = frozenset(),
) -> PlacedUnit:
    """The pump on the shore tile nearest ``near`` where it fits
    (:func:`fgen.gen.power.shore_anchor`)."""
    return pw.shore_anchor(
        name, unit, gd, terrain, near, blocked=blocked, what=f"the {unit.meta['icon']}"
    )


def predict(unit: Unit, gd: GameData, rs: RuntimeState = NO_RESEARCH) -> dict[str, Any]:
    """What the pump delivers (research does not change it)."""
    return {"throughput": unit.meta["water"]["rate"]}


__all__ = [
    "FAMILY",
    "WaterSourceParams",
    "anchor",
    "generate",
    "invariants",
    "predict",
    "pumpable",
    "pumped_fluid",
]
