"""Anchor units (plan-phase13 §2.1): the transfer point a material leaves a station by.

One belt in, several belts out: a trunk of splitters, each splitter handing one output
to the side (a *tap*) and the rest down the trunk; the last trunk belt is the last
output. The first outputs go to this station's consumers (their planned shares, as the
junction's sides do); the remaining ``spare`` outputs are left unlinked -- the ports a
later station may attach to without touching what already runs (holo's idea 1: new
consumers attach at the anchor, not on a running belt). ``reserve`` items/s is what the
producer is sized to make beyond the consumers' shares, the rate the spare ports can
promise together; a spare port's contract is the whole reserve not yet taken.

Geometry (east-facing frame, ``layout.transform`` turns it like any unit): splitters sit
two tiles apart on the trunk row ``y = 0`` and alternate the side their tap leaves on
(``y = 1`` for even stages, ``y = -1`` for odd), so every tap's lead tiles (the two
straight tiles a direct output port keeps free) are clear of the next splitter. A tap
whose consumer is served first (the steam plant) gets the splitter's ``output_priority``.
No tile here is a world coordinate.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from fgen.data.runtime import NO_RESEARCH, RuntimeState
from fgen.data.schema import GameData
from fgen.geom import belt as beltgeom
from fgen.geom import footprint
from fgen.geom.vec import Direction, Tile
from fgen.layout.model import (
    Interface,
    Layout,
    MinRate,
    Placement,
    PortSpace,
    RateProfile,
    Unit,
)

from .junction import splitter_for_belt

FAMILY = "anchor/splitter"
E = Direction.E
PITCH = 2  # tiles from one splitter to the next: the splitter and one trunk belt


@dataclass(frozen=True)
class AnchorSpec:
    """What a station asks of a material's anchor: ``spare`` unlinked outputs and the
    ``reserve`` items/s its producer makes for them (plan-phase13 §2.1)."""

    spare: int = 1
    reserve: float = 0.0

    def __post_init__(self) -> None:
        if self.spare < 0:
            raise ValueError(f"spare must be >= 0, got {self.spare}")
        if self.reserve < 0:
            raise ValueError(f"reserve must be >= 0, got {self.reserve}")


def _put(gd: GameData, name: str, anchor: Tile, d: Direction = E, **extra: Any) -> Placement:
    return Placement(name, footprint.center_for_tile_anchor(gd, name, anchor, d), d, dict(extra))


def tap_side(stage: int) -> int:
    """Row of stage ``stage``'s tap in the east-facing frame: 1 (south) for even
    stages, -1 (north) for odd."""
    return 1 if stage % 2 == 0 else -1


def anchor_unit(
    gd: GameData,
    material: str,
    producer: Interface,
    shares: tuple[float, ...],
    *,
    spare: int = 1,
    reserve: float = 0.0,
    priority: int | None = None,
) -> Unit:
    """The anchor of ``material`` fed by ``producer`` (an output port: belt tier and lanes
    reused): ``len(shares)`` consumer outputs (planned shares, in output order) then
    ``spare`` unlinked outputs promising ``reserve``; ``priority`` = the consumer output
    that takes what it draws first. Outputs are interfaces 1.. in that order; the last
    output is the trunk's end, every other one a tap. A single output (an outlet station's
    only port, plan-phase15 §2.1) is two belts and no splitter."""
    if spare < 0 or reserve < 0:
        raise ValueError("spare and reserve must be >= 0")
    n_out = len(shares) + spare
    if n_out < 2 and not (n_out == 1 and spare == 1):
        raise ValueError("an anchor needs at least two outputs, or one spare output alone")
    if priority is not None and not 0 <= priority < len(shares):
        raise ValueError(f"priority {priority} is not a consumer output")
    belt = producer.entity
    if belt is None:
        raise ValueError("producer port names no belt entity")
    from fgen.route.belt import plain_belt

    belt = plain_belt(gd, belt)
    sp = splitter_for_belt(gd, belt)
    sw, sh = footprint.size(gd, sp, E)  # 1 along the flow, 2 across
    if (sw, sh) != (1, 2):
        raise ValueError(f"{sp}: expected a 1x2 splitter, got {sw}x{sh}")
    stages = n_out - 1
    ps = [_put(gd, belt, Tile(0, 0))]
    out_tiles: list[Tile] = []
    for j in range(stages):
        x = 1 + PITCH * j
        side = tap_side(j)
        top = 0 if side > 0 else -1  # the splitter covers rows top, top + 1
        extra = {}
        if priority is not None and priority == j:
            extra["output_priority"] = "right" if side > 0 else "left"
        ps.append(_put(gd, sp, Tile(x, top), **extra))
        ps.append(_put(gd, belt, Tile(x + 1, 0)))  # trunk
        ps.append(_put(gd, belt, Tile(x + 1, side)))  # tap
        out_tiles.append(Tile(x + 1, side))
    if stages == 0:
        # one output and no splitter (plan-phase15 §2.1: an outlet's only port): the
        # input belt and one more, so the two ports are two tiles
        ps.append(_put(gd, belt, Tile(1, 0)))
        out_tiles.append(Tile(1, 0))
    else:
        out_tiles.append(Tile(1 + PITCH * (stages - 1) + 1, 0))  # the trunk's end
    total = float(sum(shares)) + float(reserve)
    lane = producer.lane
    plane = {ln: producer.lane_rate(ln) for ln in ("left", "right")}
    given = sum(v for v in plane.values() if v)
    lanes = {ln: v / given for ln, v in plane.items() if v} if given else None

    def profile(rate: float) -> RateProfile:
        return RateProfile.fixed(
            rate, None if lanes is None else {ln: rate * f for ln, f in lanes.items()}
        )

    one = beltgeom.run_items(gd, 1, lane)
    inp = Interface(
        "item",
        material,
        Tile(0, 0),
        E,
        lane,
        total,
        "input",
        [
            f"anchor: {len(shares)} consumer output(s) and {spare} spare; the producer is "
            f"sized to the shares plus a reserve of {reserve:g}/s for the spares"
        ],
        requires=(MinRate(total),),
        entity=belt,
        space=PortSpace.item("direct"),
        buffer_items=one,
    )
    outs = []
    for k, t in enumerate(out_tiles):
        if k < len(shares):
            r = float(shares[k])
            note = f"planned share {r:g}/s of {total:g}/s; overflow goes down the trunk"
        else:
            r = float(reserve)
            note = f"spare: free to a later consumer, up to the reserve of {reserve:g}/s"
        outs.append(
            Interface(
                "item",
                material,
                t,
                E,
                lane,
                r,
                "output",
                [note],
                rate_profile=profile(r),
                entity=belt,
                space=PortSpace.item("direct"),
                buffer_items=one,
            )
        )
    meta = {
        "family": FAMILY,
        "params": {
            "material": material,
            "belt": belt,
            "shares": list(map(float, shares)),
            "spare": int(spare),
            "reserve": float(reserve),
            **({"priority": priority} if priority is not None else {}),
        },
        "spare_ports": list(range(1 + len(shares), 1 + n_out)),  # interface indices
        "belt_terminals": [],
    }
    return Unit(Layout(ps), [inp, *outs], meta)


def spare_ports(unit: Unit) -> list[int]:
    """Interface indices of an anchor's spare outputs (empty for any other unit)."""
    return [int(k) for k in unit.meta.get("spare_ports", [])] if is_anchor(unit) else []


def is_anchor(unit: Unit) -> bool:
    return unit.meta.get("family") == FAMILY


def predict(unit: Unit, gd: GameData, rs: RuntimeState = NO_RESEARCH) -> dict[str, Any]:
    """Capacity of the anchor: the input belt's items per second over the lanes used."""
    inp = next(i for i in unit.interfaces if i.role == "input")
    assert inp.entity is not None
    per_lane = beltgeom.lane_items_per_second(gd, inp.entity)
    n = int(gd.constant("belt_lanes")) if inp.lane == "both" else 1
    return {"throughput": per_lane * n, "limits": {"belt": per_lane * n}}


__all__ = [
    "FAMILY",
    "PITCH",
    "AnchorSpec",
    "anchor_unit",
    "is_anchor",
    "predict",
    "spare_ports",
    "tap_side",
]
