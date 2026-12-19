"""Generator family: a storage tank that takes a byproduct (plan-phase18 milestone 4).

A recipe with several fluid products (advanced oil processing: heavy oil, light oil,
petroleum gas) stops when any of its outputs has nowhere to go. A station that wants
only one of them gives each other one a tank: one storage tank whose first west-facing
connection is the input port (on demand), the other connections idle but carrying the
same fluid so no other pipe joins them. Not a fixture: nothing empties it -- it fills in
``capacity / rate`` seconds (the tank's ``fluid_box.volume``; 25000 units of light oil
at a refinery's 4.5/s is about an hour and a half), and then the recipe stops; a later
station can take the fluid from it (holo 2026-11-11: fluid interface = tank + pipes)."""

from __future__ import annotations

from fgen.data.schema import GameData
from fgen.geom import fluid as fluidgeom
from fgen.geom import footprint
from fgen.geom.vec import Direction, Tile
from fgen.layout.model import Interface, Layout, Placement, RateProfile, Unit

FAMILY = "tank/byproduct"
TANK = "storage-tank"


def generate(gd: GameData, fluid: str, tank: str = TANK) -> Unit:
    c = footprint.center_for_tile_anchor(gd, tank, Tile(0, 0))
    ports = fluidgeom.connection_points(gd, tank, c, Direction.N)
    west = [(t, d) for t, d in ports if d == Direction.W]
    if not west:
        raise ValueError(f"{tank} has no west-facing connection")
    t, d = west[0]
    e = gd.entity(tank)
    volume = e.fluid_box.volume if e.fluid_box is not None else None
    iface = Interface(
        "fluid",
        fluid,
        t,
        d,
        None,
        None,
        "input",
        [f"{tank} keeps the byproduct {fluid} ({volume} units) until it is full"],
        rate_profile=RateProfile.on_demand(),
        entity=tank,
        temperature=gd.fluids[fluid].default_temperature if fluid in gd.fluids else None,
        segment_extent=max(footprint.size(gd, tank)),
    )
    meta = {"family": FAMILY, "fluids": {0: fluid}, "params": {"fluid": fluid, "volume": volume}}
    return Unit(Layout([Placement(tank, c)]), [iface], meta)


def is_byproduct(gd: GameData, unit: Unit, material: str) -> bool:
    """``material`` is a product of the unit's recipe other than its main one."""
    recipe = unit.meta.get("recipe")
    if not recipe or recipe not in gd.recipes:
        return False
    results = gd.recipe(str(recipe)).results
    return any(n == material for n, _ in results[1:]) and results[0][0] != material


__all__ = ["FAMILY", "TANK", "generate", "is_byproduct"]
