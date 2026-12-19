"""Chest buffer (holo 2026-11-11): the storage end of an item interface.

The three early-game interfaces pair a store with a carrier: solids -- chest and belt,
fluids -- tank and pipe, power -- accumulator and pole. This is the first: a belt runs
past a row of inserters into chests, a second row of inserters empties the chests onto
the output belt. What is upstream and what is downstream meet only in the chests: each
side runs at its own rate, the stock is the difference, and the stock (an integer the
game reports per tick) is what tells whether supply meets demand.

Canonical frame (flow east, bank south of the input belt; rows from the inserter's
reach, here a 1-tile inserter)::

    y=0  >>>>>>>     input belt, dead end; input port at its first tile
    y=1  ii.ii.i     inserters (belt -> chest)
    y=2  CCPCCPC     chests, a pole every few columns
    y=3  ii.ii.i     inserters (chest -> belt)
    y=4  >>>>>>>     output belt; output port at its last tile, far lane only

``flow="-"`` runs the output belt back west (port at its first column) -- the outlet
then sits beside the inlet. Sized by rate: ``stacks = ceil(rate / inserter rate)``. The
output is an on-demand port (whatever downstream takes, up to ``rate``, while the
chests hold stock). With ``sides=1`` it is one lane (inserters drop on the far lane),
so ``rate`` is at most a lane's. ``grow_to`` (two-sided only) keeps the ground past the
output end that the stacks of a larger rate would take.
The column pattern comes from the pole's supply range and wire reach.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import asdict, dataclass, replace
from typing import Any, Literal

from fgen.data.runtime import NO_RESEARCH, RuntimeState
from fgen.data.schema import GameData
from fgen.gen import throughput as tp
from fgen.gen.base import Infeasible
from fgen.geom import belt as beltgeom
from fgen.geom import footprint, inserter, pole
from fgen.geom.vec import Direction, Tile
from fgen.layout import transform as tf
from fgen.layout.model import Interface, Layout, Placement, PortSpace, RateProfile, Unit
from fgen.layout.validate import validate_unit

FAMILY = "buffer/chest"
_EPS = 1e-9
FLOW = Direction.E
FACING = Direction.N  # inserters pick up from the north, drop to the south


@dataclass(frozen=True)
class BufferParams:
    material: str
    rate: float  # items/s through the buffer (sizes the inserter stacks)
    belt: str = "transport-belt"
    inserter: str = "inserter"
    chest: str = "iron-chest"
    pole: str = "small-electric-pole"
    bar: int | None = None  # chest slots left usable (None: all): how much is hoarded
    flow: Literal["+", "-"] = "+"  # output belt runs on (+) or back beside the inlet (-)
    stacks: int | None = None  # override the count ``rate`` asks for (at least that)
    # 1: one bank, the output on one lane (at most a lane's rate). 2: a bank each side of
    # the output belt, the input split between them -- a whole belt in, a whole belt out
    sides: int = 1
    # room to grow (holo 2026-11-11): the rate the buffer may later be widened to. The
    # ground the extra stacks would take, past the output end, is kept as the unit's
    # reserve (``meta["reserve"]``): free at placement, other units stay off it, only
    # the buffer's own output belt crosses it. None: no reserve
    grow_to: float | None = None


@dataclass(frozen=True)
class BufferSpec:
    """A buffer on a material's way out of its producer in a station
    (``StationSpec.buffers``, holo 2026-11-11): for what stands in a settled place and
    is going to grow -- a whole patch's mine, a smelting block -- not for every link.
    ``grow_to``: the rate the ground past the output is kept for (``"belt"``: what one
    belt carries; None: no reserve); ``bar``: chest slots left usable."""

    grow_to: float | str | None = "belt"
    bar: int | None = None

    def __post_init__(self) -> None:
        g = self.grow_to
        if not (g is None or g == "belt" or (isinstance(g, int | float) and g > 0)):
            raise ValueError(f'buffer grow_to {g!r}: a rate, "belt" or null')


def buffer_unit(gd: GameData, material: str, producer: Interface, spec: BufferSpec) -> Unit:
    """The two-sided buffer that takes everything ``producer`` (an output port: its belt
    tier and rate) gives."""
    if producer.entity is None:
        raise ValueError("producer port names no belt entity")
    rp = producer.rate_profile
    rate = producer.fixed_rate() or (rp.limit if rp is not None else None)
    if not rate:
        raise Infeasible(f"a buffer of {material} needs its producer's rate")
    belt = producer.entity
    cap = beltgeom.items_per_second(gd, belt)
    grow = cap if spec.grow_to == "belt" else spec.grow_to
    if grow is not None and float(grow) <= rate + _EPS:
        grow = None  # already that large: nothing to keep
    p = BufferParams(material, rate, belt=belt, sides=2, bar=spec.bar, grow_to=grow)  # type: ignore[arg-type]
    return generate(p, gd)


def chest_area(unit: Unit) -> tuple[Tile, Tile]:
    """The box around a (placed) buffer's chests: nothing else of the site holds a chest
    inside it, so the items in the chests of this box are the buffer's stock."""
    name = unit.meta["params"]["chest"]
    ts = [p.position.floor() for p in unit.layout.placements if p.name == name]
    return (
        Tile(min(t.x for t in ts), min(t.y for t in ts)),
        Tile(max(t.x for t in ts), max(t.y for t in ts)),
    )


def is_buffer(unit: Unit) -> bool:
    return unit.meta.get("family") == FAMILY


def predict(unit: Unit, gd: GameData, rs: RuntimeState = NO_RESEARCH) -> dict[str, Any]:
    """What passes through under ``rs``: its stacks' inserters, at most the belt."""
    p = unit.meta["params"]
    arms = unit.meta["buffer"]["stacks"] * tp.inserter_throughput_estimate(gd, p["inserter"], rs)
    belt = beltgeom.items_per_second(gd, p["belt"]) / (1 if p["sides"] == 2 else 2)
    return {"throughput": min(arms, belt), "limits": {"inserters": arms, "belt": belt}}


def stacks_needed(p: BufferParams, gd: GameData, rs: RuntimeState = NO_RESEARCH) -> int:
    return max(1, math.ceil(p.rate / tp.inserter_throughput_estimate(gd, p.inserter, rs) - _EPS))


def _columns(p: BufferParams, gd: GameData, n: int) -> tuple[list[int], list[int]]:
    """Columns of the stacks and of the poles: as many stacks each side of a pole as
    its supply reaches along the row, poles within wire reach of each other."""
    c0 = footprint.center_for_tile_anchor(gd, p.pole, Tile(0, 0))
    sx0, _, sx1, _ = pole.supply_range(gd, p.pole, c0)
    left, right = -sx0, sx1
    if left < 1 and right < 1:
        raise Infeasible(f"{p.pole} supplies no tile beside itself")
    stacks: list[int] = []
    poles: list[int] = []
    x = 0
    while len(stacks) < n:
        take = min(left, n - len(stacks))
        stacks += range(x, x + take)
        x += take
        poles.append(x)
        x += 1
        take = min(right, n - len(stacks))
        stacks += range(x, x + take)
        x += take
    for a, b in itertools.pairwise(poles):
        if not pole.wire_reaches(
            gd,
            p.pole,
            footprint.center_for_tile_anchor(gd, p.pole, Tile(a, 0)),
            p.pole,
            footprint.center_for_tile_anchor(gd, p.pole, Tile(b, 0)),
        ):
            raise Infeasible(f"{p.pole} poles {b - a} tiles apart are out of wire reach")
    return stacks, poles


def generate(p: BufferParams, gd: GameData) -> Unit:
    if p.sides == 2:
        return _double(p, gd)
    if p.sides != 1:
        raise Infeasible(f"sides={p.sides} not supported", ["sides=1", "sides=2"])
    return _single(p, gd)


def _double(p: BufferParams, gd: GameData) -> Unit:
    """A bank each side of the output belt (module docstring of the single bank, twice,
    mirrored about the output row)::

          .>>>>>     input belt of the north bank
          ^ii.ii
          ^ccPcc
          ^ii.ii
        >S^>>>>>>    one belt in, a splitter, the output belt: both lanes filled
         Svii.ii
          vccPcc
          vii.ii
          .>>>>>     input belt of the south bank
    """
    from fgen.gen.junction import splitter_for_belt

    if p.flow != "+":
        raise Infeasible("a two-sided buffer's output runs on (flow='+')")
    half = replace(p, sides=1, rate=p.rate / 2, stacks=None, grow_to=None)
    belt_cap = beltgeom.items_per_second(gd, p.belt)
    if p.rate > belt_cap + _EPS:
        raise Infeasible(f"{p.rate:g}/s through one {p.belt}, which carries {belt_cap:g}/s")
    one = _single(half, gd)  # checks the names; its rows and columns are the bank's
    n = max(stacks_needed(half, gd), math.ceil((p.stacks or 0) / 2))
    cols, pole_cols = _columns(p, gd, n)
    grown = 0  # columns the buffer would have at ``grow_to``
    if p.grow_to is not None:
        if p.grow_to > belt_cap + _EPS:
            raise Infeasible(f"grow_to={p.grow_to:g}/s is more than one {p.belt} carries")
        big = _columns(p, gd, max(n, stacks_needed(replace(half, rate=p.grow_to / 2), gd)))
        grown = max(big[0] + big[1]) + 1
    pu, dr = inserter.reach_offsets(gd, p.inserter)
    y_in = 0
    y_i1 = y_in - pu.y
    y_chest = y_i1 + dr.y
    y_i2 = y_chest - pu.y
    y_mid = y_i2 + dr.y

    def south(y: int) -> int:
        return 2 * y_mid - y

    sp = splitter_for_belt(gd, p.belt)
    sw, sh = footprint.size(gd, sp, FLOW)
    if sh != 2:
        raise Infeasible(f"{sp} is not two belts wide")
    ps: list[Placement] = []

    def put(name: str, x: int, y: int, d: Direction, **extra: Any) -> None:
        ps.append(
            Placement(name, footprint.center_for_tile_anchor(gd, name, Tile(x, y), d), d, extra)
        )

    x_riser = -1
    x_split = x_riser - sw
    x_port = x_split - 1
    last = max(cols)
    put(p.belt, x_port, y_mid, FLOW)
    put(sp, x_split, y_mid, FLOW)
    for y in range(y_in + 1, y_mid + 1):
        put(p.belt, x_riser, y, Direction.N)
    for y in range(y_mid + 1, south(y_in)):
        put(p.belt, x_riser, y, Direction.S)
    for y in (y_in, south(y_in)):
        for x in range(x_riser, last + 1):
            put(p.belt, x, y, FLOW)
    bar = {"bar": p.bar} if p.bar is not None else {}
    for x in cols:
        for y, d in ((y_i1, Direction.N), (y_i2, Direction.N)):
            put(p.inserter, x, y, d)
            put(p.inserter, x, south(y), Direction.S)
        put(p.chest, x, y_chest, FACING, **bar)
        put(p.chest, x, south(y_chest), FACING, **bar)
    for x in pole_cols:
        put(p.pole, x, y_chest, FACING)
        put(p.pole, x, south(y_chest), FACING)
    width = max(cols + pole_cols) + 1
    for x in range(width):
        put(p.belt, x, y_mid, FLOW)
    chest = gd.entity(p.chest)
    slots = p.bar if p.bar is not None else int(chest.inventory_size or 0)
    first_pole = footprint.center_for_tile_anchor(gd, p.pole, Tile(pole_cols[0], y_chest))
    lanes = {"left": p.rate / 2, "right": p.rate / 2}
    ifaces = [
        Interface(
            "item",
            p.material,
            Tile(x_port, y_mid),
            FLOW,
            "both",
            p.rate,
            "input",
            [f"{p.material} on either lane; the belts end in the banks and may stand full"],
            entity=p.belt,
            space=PortSpace.item("direct"),
            buffer_items=beltgeom.run_items(gd, 1, "both"),  # the tile before the splitter
        ),
        Interface(
            "item",
            p.material,
            Tile(width - 1, y_mid),
            FLOW,
            "both",
            None,
            "output",
            [
                f"{p.material} on both lanes (a bank each), up to {p.rate:g}/s while the "
                "chests hold stock; downstream may stop the belt"
            ],
            rate_profile=RateProfile.on_demand(p.rate, lanes),  # type: ignore[arg-type]
            entity=p.belt,
            space=PortSpace.item("direct"),
            buffer_items=beltgeom.run_items(gd, width, "both"),
        ),
        Interface(
            "power",
            None,
            first_pole.floor(),
            FLOW,
            None,
            None,
            "input",
            [f"connect a {p.pole}-compatible wire to this pole"],
            entity=p.pole,
            position=first_pole,
        ),
    ]
    meta = {
        "family": FAMILY,
        "params": asdict(p),
        "icon": p.material,
        "belt_terminals": [Tile(last, y_in), Tile(last, south(y_in))],
        "buffer": {
            "material": p.material,
            "stacks": 2 * n,
            "slots": slots * 2 * n,
            "inserter_rate": one.meta["buffer"]["inserter_rate"],
        },
    }
    if grown > width:
        meta["reserve"] = [
            Tile(x, y) for x in range(width, grown) for y in range(y_in, south(y_in) + 1)
        ]
    unit = tf.normalize(Unit(Layout(ps), ifaces, meta), gd)
    bad = validate_unit(unit, gd)
    if bad:
        detail = "; ".join(f"{v.code}: {v.message}" for v in bad[:5])
        raise Infeasible(f"generated buffer violates invariants: {detail}")
    return unit


def chest_tiles(unit: Unit, gd: GameData) -> list[Tile]:
    """The chests of a (placed) buffer unit: what to read its stock from."""
    return sorted(
        p.position.floor() for p in unit.layout.placements if gd.entity(p.name).type == "container"
    )


def _single(p: BufferParams, gd: GameData) -> Unit:
    for name, type_ in (
        (p.belt, "transport-belt"),
        (p.inserter, "inserter"),
        (p.pole, "electric-pole"),
    ):
        e = gd.entities.get(name)
        if e is None or e.type != type_:
            raise Infeasible(f"{name!r} is not a {type_}")
    chest = gd.entities.get(p.chest)
    if chest is None or chest.type != "container":
        raise Infeasible(f"{p.chest!r} is not a container")
    if not p.rate > 0:
        raise Infeasible("rate must be positive")
    if gd.entity(p.inserter).is_burner:
        raise Infeasible("burner inserters taking from a chest would never receive fuel")
    sizes = {footprint.size(gd, n, FACING) for n in (p.belt, p.inserter, p.chest, p.pole)}
    if sizes != {(1, 1)}:
        raise Infeasible("this family assumes 1x1 belts, inserters, chests and poles")
    pu, dr = inserter.reach_offsets(gd, p.inserter)
    if pu.x != 0 or dr.x != 0 or not pu.y < 0 < dr.y:
        raise Infeasible(f"{p.inserter} does not move items straight across its tile")
    lane_cap = tp.belt_lane_capacity(gd, p.belt)
    if p.rate > lane_cap + _EPS:
        raise Infeasible(
            f"{p.rate:g}/s leaves on one lane of {p.belt}, which carries {lane_cap:g}/s",
            [f"rate={lane_cap:g}", "a faster belt"],
        )
    if p.grow_to is not None and p.sides != 2:
        raise Infeasible("grow_to reserves ground past a two-sided buffer's output", ["sides=2"])
    if p.bar is not None and not 0 < p.bar <= int(chest.inventory_size or 0):
        raise Infeasible(f"bar={p.bar}: {p.chest} has {chest.inventory_size} slots")
    n = max(stacks_needed(p, gd), p.stacks or 0)
    cols, pole_cols = _columns(p, gd, n)
    width = max(cols + pole_cols) + 1
    y_in = 0
    y_i1 = y_in - pu.y
    y_chest = y_i1 + dr.y
    y_i2 = y_chest - pu.y
    y_out = y_i2 + dr.y
    out_flow = FLOW if p.flow == "+" else FLOW.opposite
    ps: list[Placement] = []

    def put(name: str, x: int, y: int, d: Direction = FACING, **extra: Any) -> None:
        ps.append(
            Placement(name, footprint.center_for_tile_anchor(gd, name, Tile(x, y), d), d, extra)
        )

    last_in = max(cols)  # the input belt ends at the last stack
    for x in range(last_in + 1):
        put(p.belt, x, y_in, FLOW)
    bar = {"bar": p.bar} if p.bar is not None else {}
    for x in cols:
        put(p.inserter, x, y_i1)
        put(p.chest, x, y_chest, FACING, **bar)
        put(p.inserter, x, y_i2)
    for x in pole_cols:
        put(p.pole, x, y_chest)
    out_xs = range(min(cols), width) if p.flow == "+" else range(max(cols), -1, -1)
    for x in out_xs:
        put(p.belt, x, y_out, out_flow)
    out_tile = Tile(out_xs[-1], y_out)
    lane = beltgeom.drop_lane(out_flow, FACING.opposite)  # arms move south onto the belt
    slots = p.bar if p.bar is not None else int(chest.inventory_size or 0)
    first_pole = footprint.center_for_tile_anchor(gd, p.pole, Tile(pole_cols[0], y_chest))
    ifaces = [
        Interface(
            "item",
            p.material,
            Tile(0, y_in),
            FLOW,
            "both",
            p.rate,
            "input",
            [f"{p.material} on either lane; the belt ends in the buffer and may stand full"],
            entity=p.belt,
            space=PortSpace.item("direct"),
            buffer_items=beltgeom.run_items(gd, last_in + 1, "both"),
        ),
        Interface(
            "item",
            p.material,
            out_tile,
            out_flow,
            lane,
            None,
            "output",
            [
                f"{p.material} on the {lane} (far) lane only, up to {p.rate:g}/s while the "
                "chests hold stock; downstream may stop the belt"
            ],
            rate_profile=RateProfile.on_demand(p.rate, {lane: p.rate}),
            entity=p.belt,
            space=PortSpace.item("direct"),
            buffer_items=beltgeom.run_items(gd, len(out_xs), lane),
        ),
        Interface(
            "power",
            None,
            first_pole.floor(),
            FLOW,
            None,
            None,
            "input",
            [f"connect a {p.pole}-compatible wire to this pole"],
            entity=p.pole,
            position=first_pole,
        ),
    ]
    meta = {
        "family": FAMILY,
        "params": asdict(p),
        "icon": p.material,
        "belt_terminals": [Tile(last_in, y_in)],
        "buffer": {
            "material": p.material,
            "stacks": n,
            "slots": slots * n,
            "inserter_rate": tp.inserter_throughput_estimate(gd, p.inserter),
        },
    }
    unit = Unit(Layout(ps), ifaces, meta)
    bad = validate_unit(unit, gd)
    if bad:
        detail = "; ".join(f"{v.code}: {v.message}" for v in bad[:5])
        raise Infeasible(f"generated buffer violates invariants: {detail}")
    return unit


def attach(
    unit: Unit,
    port: int,
    buf: Unit,
    gd: GameData,
    *,
    side: Literal["right", "left"] = "right",
    lead: int = 0,
) -> Unit:
    """``unit`` with ``buf`` built onto its item output ``port``: the buffer's input belt
    continues the port's belt (``lead`` plain belt tiles between), its bank on the
    ``side`` of the flow. The port becomes the buffer's output (same index); the
    buffer's power port is appended; ``meta['buffers']`` lists the buffers attached."""
    out = unit.interfaces[port]
    if out.kind != "item" or out.role != "output" or out.entity is None:
        raise ValueError(f"interface {port} is not an item output")
    b = buf if side == "right" else tf.mirror_y(buf)
    # the rotation taking the canonical east flow onto the port's flow
    turn = {
        Direction.E: None,
        Direction.S: Direction.E,
        Direction.W: Direction.S,
        Direction.N: Direction.W,
    }[out.direction]
    if turn is not None:
        b = tf.rotate(b, turn)
    b_in = next(i for i in b.interfaces if i.role == "input" and i.kind == "item")
    if b_in.direction != out.direction:
        raise ValueError(f"buffer turned to {b_in.direction}, the port flows {out.direction}")
    start = out.tile.neighbor(out.direction, 1 + lead)
    b = tf.translate(b, start.x - b_in.tile.x, start.y - b_in.tile.y)
    from fgen.route.belt import plain_belt

    belt = plain_belt(gd, out.entity)
    leads = [
        Placement(belt, out.tile.neighbor(out.direction, k).center(), out.direction)
        for k in range(1, lead + 1)
    ]
    b_out = next(i for i in b.interfaces if i.role == "output")
    b_pow = next(i for i in b.interfaces if i.kind == "power")
    ifaces = list(unit.interfaces)
    ifaces[port] = b_out
    ifaces.append(b_pow)
    meta = dict(unit.meta)
    meta["belt_terminals"] = [*meta.get("belt_terminals", []), *b.meta["belt_terminals"]]
    meta["buffers"] = [*meta.get("buffers", []), {"port": port, **b.meta["buffer"]}]
    return Unit(
        Layout(unit.layout.placements + leads + b.layout.placements),
        ifaces,
        meta,
        unit.groups,
    )


def join_poles(
    layout: Layout,
    gd: GameData,
    terrain: Any,
    pole_name: str,
    keep_clear: frozenset[Tile] = frozenset(),
) -> list[Placement]:
    """Poles that wire the layout's pole networks into one (a composed unit: the
    banks' poles and the unit's are apart): chains of ``pole_name`` over free tiles
    (``route.power.chain``), the closest pair of networks first."""
    from fgen.route.grid import RouteGrid
    from fgen.route.power import chain

    added: list[Placement] = []
    while True:
        ps = [q for q in layout.placements if gd.entity(q.name).type == "electric-pole"] + added
        comp = list(range(len(ps)))
        for a in range(len(ps)):
            for b in range(a):
                if comp[a] != comp[b] and pole.wire_reaches(
                    gd, ps[a].name, ps[a].position, ps[b].name, ps[b].position
                ):
                    old, new = comp[a], comp[b]
                    comp = [new if c == old else c for c in comp]
        if len(set(comp)) <= 1:
            return added
        main = comp[0]
        a, b = min(
            ((a, b) for a in range(len(ps)) for b in range(len(ps)) if comp[a] == main != comp[b]),
            key=lambda ab: ps[ab[0]].position.distance(ps[ab[1]].position),
        )
        grid = RouteGrid.build(gd, terrain, [("unit", Layout(layout.placements + added), {})])
        grid.blocked |= set(keep_clear)
        more = chain(
            grid, pole_name, (ps[a].name, ps[a].position), (ps[b].name, ps[b].position), "join"
        )
        if not more:
            raise Infeasible("pole networks in wire reach yet apart")
        added += more


__all__ = [
    "FAMILY",
    "BufferParams",
    "attach",
    "chest_tiles",
    "generate",
    "join_poles",
    "stacks_needed",
]
