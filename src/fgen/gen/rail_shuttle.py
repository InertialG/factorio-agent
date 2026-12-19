"""A straight north-south shuttle line (plan-phase16, milestone 2): one track, a train
stop at each dead end, a double-headed train (locomotive, wagons, locomotive facing
back) that runs between them by schedule -- no curves, loops or signals.

Laid out in world coordinates (the layout's origin is the world's): the player picks
the line (``x``, the two stop rows) the way ``near`` picks a research centre's spot.
Which end loads is ``load``; the other unloads. Both stations work from the east side
of the track (``SIDE``), which is where the stops are not, at the wagons' rows::

        x-1 x  x+1 x+2 x+3
    n-1  =  =   S   S   .      north stop (northbound trains stop on the east side)
    n    =  =   S   S   .
    ...  =  =   .   .   P
    n+7  =  =   i   v   .      wagon 1 rows: an inserter per row, the belt beside it
    ...  =  =   i   v   P
    n+19 =  =   i   v   .      (unload: belt flows S, its last tile is the output port)
    ...  =  =   .   .   P      poles every ``pole_step`` rows the whole length
    s-20 =  =   i   ^   .      (load: belt flows N, its first tile is the input port)
    ...  =  =   i   ^   P
    s-8  =  =   i   ^   .
    s-1  S  S   =   =          south stop: west of the track (southbound trains)

Geometry from the game data (VERIFY §32): a straight rail is 2x2 on odd centres; cars
couple ``joint_distance + connection_distance`` apart; a train stopped at a stop has
its lead car's centre the car's selection half-length behind the stop; a wagon is one
pitch less one tile long, so it has ``pitch - 1`` rows for inserters. Stops stand two
tiles off the track centre. The rolling stock and the schedule are not in the layout:
:mod:`fgen.world.rail` places them after the build.

``power_to``: a tile near a pole of the grid the line joins; a chain of poles runs east/west
along a row, then north/south, to within wire reach
of it, from the line's pole nearest it (the last wire is made in game after the build).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from fgen.data.schema import GameData
from fgen.gen.base import Infeasible
from fgen.geom import inserter as ins
from fgen.geom.vec import Direction, Tile, Vec2
from fgen.layout.model import Interface, Layout, Placement, PortSpace, RateProfile, Unit

FAMILY = "rail/shuttle"
RAIL = "straight-rail"
STOP = "train-stop"
LOCO = "locomotive"
WAGON = "cargo-wagon"
STOP_OFFSET = 2  # a stop's centre is two tiles off the track's centre (VERIFY §32)


@dataclass(frozen=True)
class ShuttleParams:
    x: int  # the track's centre column (odd)
    north: int  # the north stop's row (odd); northbound trains stop here
    south: int  # the south stop's row (odd); southbound trains stop here
    wagons: int = 2
    material: str = "iron-ore"
    load: str = "south"  # the end that loads; the other unloads
    inserter: str = "inserter"
    belt: str = "transport-belt"
    pole: str = "small-electric-pole"
    pole_step: int = 5
    power_to: tuple[int, int] | None = None
    names: tuple[str, str] = ("north", "south")  # the stops' names (north, south)
    fuel: str = "coal"  # the locomotives' start-up fuel (one stack each)
    # "ns": the line as drawn above, in world coordinates. "ew" (2026-11-12, world
    # epsilon's areas are not on one column): the same line built in a frame where
    # ``x`` / ``north`` / ``south`` are the world's ``y`` / ``-east`` / ``-west`` and then
    # turned a quarter clockwise (frame north = world east, frame east = world south);
    # :func:`frame_params` makes such params from world numbers.
    axis: str = "ns"


def frame_params(
    y: int, west: int, east: int, *, load: str = "west", power_to=None, names=None, **kw
) -> ShuttleParams:
    """An east-west line on row ``y`` between the stops at columns ``west`` and ``east``
    (odd), loading at ``load`` ("west" or "east"): the frame params ``generate`` turns.
    ``power_to`` is a world tile; ``names`` are (east, west)."""
    if load not in ("west", "east"):
        raise Infeasible(f"load: 'west' or 'east', not {load!r}")
    pt = None if power_to is None else (int(power_to[1]), -int(power_to[0]))
    extra = {"names": tuple(names)} if names is not None else {}
    return ShuttleParams(
        x=y,
        north=-east,
        south=-west,
        load="north" if load == "east" else "south",
        power_to=pt,
        axis="ew",
        **extra,
        **kw,
    )


def to_world(obj, p: ShuttleParams):
    """A frame layout, unit or position in world coordinates (identity for "ns")."""
    if p.axis == "ns":
        return obj
    if isinstance(obj, Vec2):
        return obj.rotate(Direction.E)
    from fgen.layout import transform

    return transform.rotate(obj, Direction.E)


def to_frame(obj, p: ShuttleParams):
    """The inverse of :func:`to_world`."""
    if p.axis == "ns":
        return obj
    from fgen.layout import transform

    return transform.rotate(obj, Direction.W)


def world_direction(name: str, p: ShuttleParams) -> str:
    """A frame direction name ("north" / "south") in the world."""
    if p.axis == "ns":
        return name
    return {"north": "east", "south": "west"}[name]


def _half_len(gd: GameData, name: str) -> float:
    sb = gd.entities[name].selection_box
    assert sb is not None, f"{name}: no selection box in the seed"
    return max(-sb[0][1], sb[1][1])


def pitch(gd: GameData) -> int:
    w = gd.entities[WAGON]
    return round((w.joint_distance or 0) + (w.connection_distance or 0))


def car_centres(p: ShuttleParams, gd: GameData, end: str) -> list[int]:
    """Centres (rows) of the cars of a train stopped at ``end``, lead locomotive first:
    locomotive, wagons, the back locomotive."""
    lead = round(_half_len(gd, LOCO))
    step = pitch(gd)
    n = p.wagons + 2
    if end == "north":  # northbound: the train lies south of the stop
        return [p.north + lead + step * k for k in range(n)]
    return [p.south - lead - step * k for k in range(n)]


def wagon_rows(p: ShuttleParams, gd: GameData, end: str) -> list[int]:
    """Tile rows alongside the wagons of a train stopped at ``end`` (``pitch - 1`` per
    wagon, centred on the wagon)."""
    step = pitch(gd)
    rows: list[int] = []
    for c in car_centres(p, gd, end)[1:-1]:
        rows.extend(range(c - (step - 1) // 2, c + step // 2))
    return sorted(rows)


def _inserter_facing(gd: GameData, name: str, src: Tile, at: Vec2) -> Direction:
    for d in (Direction.N, Direction.E, Direction.S, Direction.W):
        if ins.pickup_tile(gd, name, at, d) == src:
            return d
    raise Infeasible(f"{name}: no direction picks up from {src} at {at}")


def generate(p: ShuttleParams, gd: GameData) -> Unit:
    """The line in world coordinates (see ``ShuttleParams.axis``)."""
    if p.axis not in ("ns", "ew"):
        raise Infeasible(f"axis: 'ns' or 'ew', not {p.axis!r}")
    return to_world(generate_frame(p, gd), p)


def generate_frame(p: ShuttleParams, gd: GameData) -> Unit:
    """The line drawn north-south (the module docstring), before ``to_world``."""
    if p.x % 2 == 0 or p.north % 2 == 0 or p.south % 2 == 0:
        raise Infeasible("rail centres are odd: x, north and south must be odd")
    if p.load not in ("north", "south"):
        raise Infeasible(f"load: 'north' or 'south', not {p.load!r}")
    lead = round(_half_len(gd, LOCO))
    span = car_centres(p, gd, "north")[-1] + lead  # the train's tail at the north stop
    if span > p.south - lead - 1:
        raise Infeasible(f"the line {p.north}..{p.south} is shorter than one train")
    pl: list[Placement] = []
    # track: 2x2 straight rails on odd centres from a car's length past each stop
    y0 = p.north - 2 * ((lead + 1) // 2) - 2
    y1 = p.south + 2 * ((lead + 1) // 2) + 2
    for y in range(y0, y1 + 1, 2):
        pl.append(Placement(RAIL, Vec2(p.x, y), Direction.N))
    north_name, south_name = p.names
    pl.append(
        Placement(STOP, Vec2(p.x + STOP_OFFSET, p.north), Direction.N, {"station": north_name})
    )
    pl.append(
        Placement(STOP, Vec2(p.x - STOP_OFFSET, p.south), Direction.S, {"station": south_name})
    )
    ix, bx, px = p.x + 1, p.x + 2, p.x + 3  # inserter, belt, pole columns (tiles)
    ifaces: list[Interface] = []
    terminals: list[Tile] = []
    for end in ("north", "south"):
        rows = wagon_rows(p, gd, end)
        r0, r1 = rows[0], rows[-1]
        loading = end == p.load
        for r in rows:
            at = Vec2(ix + 0.5, r + 0.5)
            src = Tile(bx, r) if loading else Tile(p.x, r)
            pl.append(Placement(p.inserter, at, _inserter_facing(gd, p.inserter, src, at)))
        flow = Direction.N if loading else Direction.S
        for r in range(r0, r1 + 1):
            pl.append(Placement(p.belt, Vec2(bx + 0.5, r + 0.5), flow))
        # load: in at the south end flowing north (the north end is a dead end, a
        # terminal); unload: out at the south end
        port = Tile(bx, r1)
        if loading:
            terminals.append(Tile(bx, r0))
        n_ins = len(rows)
        cap = n_ins * _inserter_rate(gd, p.inserter)
        if loading:
            ifaces.append(
                Interface(
                    "item",
                    p.material,
                    port,
                    flow,
                    "both",
                    cap,
                    "input",
                    [f"{n_ins} inserters into the wagons at the {end} stop"],
                    entity=p.belt,
                    space=PortSpace.item("direct"),
                )
            )
        else:
            ifaces.append(
                Interface(
                    "item",
                    p.material,
                    port,
                    flow,
                    "both",
                    None,
                    "output",
                    [f"{n_ins} inserters out of the wagons at the {end} stop"],
                    rate_profile=RateProfile.on_demand(cap),
                    entity=p.belt,
                    space=PortSpace.item("direct"),
                )
            )
    # poles: one column the whole length, every ``pole_step`` rows
    reach = float(gd.entities[p.pole].maximum_wire_distance or 0)
    if p.pole_step > reach:
        raise Infeasible(f"pole_step {p.pole_step} > wire reach {reach:g}")
    pole_rows = list(range(y0, y1 + 1, p.pole_step))
    for r in pole_rows:
        pl.append(Placement(p.pole, Vec2(px + 0.5, r + 0.5), Direction.N))
    power = Tile(px, pole_rows[0])
    if p.power_to is not None:
        to = Tile(*p.power_to)
        near = min(pole_rows, key=lambda r: (abs(r - to.y), r))  # the line's pole nearest
        power = _chain(pl, p, gd, Tile(px, near), to, reach)
    ifaces.append(
        Interface(
            "power",
            None,
            power,
            Direction.N,
            None,
            None,
            "input",
            ["the line's pole chain"],
            entity=p.pole,
        )
    )
    meta = {
        "family": FAMILY,
        "params": {
            "x": p.x,
            "north": p.north,
            "south": p.south,
            "wagons": p.wagons,
            "material": p.material,
            "load": p.load,
            "names": list(p.names),
            **({"axis": p.axis} if p.axis != "ns" else {}),
        },
        "cars": {e: car_centres(p, gd, e) for e in ("north", "south")},
        "belt_terminals": terminals,
    }
    return Unit(Layout(pl), ifaces, meta)


def _chain(
    pl: list[Placement],
    p: ShuttleParams,
    gd: GameData,
    start: Tile,
    to: Tile,
    reach: float,
    free: set[Tile] | frozenset[Tile] | None = None,
) -> Tile:
    """Poles from ``start`` east/west along its row, then north/south, until one is
    within ``reach`` of ``to``; returns the last pole's tile. ``free`` (plan-phase20, a
    routed line's terminal: the world's free tiles): a pole only stands on one of them
    -- world epsilon act 24's chain ended on the park plant's boiler."""
    step = math.floor(reach)
    cur = start
    taken = {pp.position.floor() for pp in pl}
    if free is not None:
        return _chain_free(pl, p, start, to, reach, taken, free)

    def far(t: Tile) -> float:
        return math.hypot(t.x - to.x, t.y - to.y)

    for _ in range(200):
        if far(cur) <= reach - 1:
            return cur
        dx, dy = to.x - cur.x, to.y - cur.y
        # the last step stops short: just within reach of ``to``, not on top of it
        keep = math.floor(reach - 1)
        if abs(dx) > keep or (abs(dx) > 0 and abs(dy) <= keep):
            go = max(1, min(step, abs(dx) - keep)) if abs(dx) > keep else abs(dx)
            nxt = Tile(cur.x + (go if dx > 0 else -go), cur.y)
        else:
            go = max(1, min(step, abs(dy) - keep))
            nxt = Tile(cur.x, cur.y + (go if dy > 0 else -go))
        while nxt in taken or (free is not None and nxt not in free):
            # step back towards the last pole, off another entity
            nxt = Tile(
                nxt.x - (1 if nxt.x > cur.x else -1 if nxt.x < cur.x else 0),
                nxt.y - (1 if nxt.y > cur.y else -1 if nxt.y < cur.y else 0),
            )
            if nxt == cur:
                raise Infeasible(f"no free tile for a pole between {cur} and {to}")
        pl.append(Placement(p.pole, Vec2(nxt.x + 0.5, nxt.y + 0.5), Direction.N))
        taken.add(nxt)
        cur = nxt
    raise Infeasible(f"no pole chain from {start} to {to}")


def _chain_free(
    pl: list[Placement],
    p: ShuttleParams,
    start: Tile,
    to: Tile,
    reach: float,
    taken: set[Tile],
    free: set[Tile] | frozenset[Tile],
) -> Tile:
    """Greedy chain over the world's free tiles: each next pole is the free tile within
    wire reach of the last one that is nearest ``to`` (and nearer than the last one)."""
    cur = start
    r = math.floor(reach)

    def far(t: Tile) -> float:
        return math.hypot(t.x - to.x, t.y - to.y)

    for _ in range(400):
        if far(cur) <= reach - 1:
            return cur
        best = None
        for dx in range(-r, r + 1):
            for dy in range(-r, r + 1):
                t = Tile(cur.x + dx, cur.y + dy)
                if math.hypot(dx, dy) > reach - 0.5 or t in taken or t not in free:
                    continue
                if far(t) < far(cur) - 0.5 and (best is None or far(t) < far(best)):
                    best = t
        if best is None:
            raise Infeasible(f"no free tile for a pole from {cur} towards {to}")
        pl.append(Placement(p.pole, Vec2(best.x + 0.5, best.y + 0.5), Direction.N))
        taken.add(best)
        cur = best
    raise Infeasible(f"no pole chain from {start} to {to}")


def _inserter_rate(gd: GameData, name: str) -> float:
    """Items/s one inserter moves between a belt and a wagon (the rough swing estimate,
    VERIFY §32: not measured for wagons)."""
    from fgen.gen import throughput as tp

    return tp.inserter_throughput_estimate(gd, name)


__all__ = [
    "FAMILY",
    "ShuttleParams",
    "car_centres",
    "frame_params",
    "generate",
    "generate_frame",
    "pitch",
    "to_frame",
    "to_world",
    "wagon_rows",
    "world_direction",
]
