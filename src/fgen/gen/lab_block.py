"""A square block of labs fed from two edges (plan: the science park, holo 2026-11-12;
the comparison behind the shape is ``docs/experiments/23-lab-matrix.md``): labs one gap
tile apart, every gap full of inserters that pass packs east and south, belts along the
west and the north edge only. Any pack that is on an edge belt reaches every lab, so the
block researches whatever combination of its packs is delivered.

``side`` = 2, N-oriented (labs ``L``, ``i`` inserters, ``P`` poles, belts by arrow)::

    y=-3  . . . < < < < < < S        north far belt (one pack), fed from the north at its head
    y=-2  . . . < < < < < < < < <    north near belt (two packs, one per lane), a T at its head
    y=-1  . . P i i l P i i l P      per lab: inserters on the near belt, a long one on the far
    y=0   ^ ^ i L L L i L L L .
    y=1   ^ ^ i L L L i L L L .      gaps: three inserters each, picking W (dropping E) ...
    y=2   ^ ^ l L L L i L L L .
    y=3   ^ ^ P i i i P i i i P      ... and picking N (dropping S); poles on the crossings
    ...
          far near
          (west belts flow N from their heads south of the block; the same shapes)

A near belt carries two packs, one on each lane: two feeder belts meet its head tile from
both sides (a side-loaded belt fills the lane on that side). With one pack it is fed
straight. A far belt carries one pack, side-loaded at its head; long-handed inserters
reach it over the near belt. So an edge takes three packs and the block six, dealt in
order: near belts first (west, north, west, north), then the far belts (west, north).

Sizing: ``side`` given, or the smallest square holding ``min_labs`` (what the caller
computed from the rate, as for :mod:`fgen.gen.lab_bank`). The ports' rates are what the
block's labs eat on the hungriest technology (``unit_time_s``, the amounts); whether
the inserters carry that across the block is not modelled here -- the record above has
the measured fractions (fixture feed), the world's rehearsal the real ones.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass

from fgen.data.schema import GameData
from fgen.gen import lab_bank as lb
from fgen.gen import power as pw
from fgen.gen import throughput as tp
from fgen.gen.base import Infeasible
from fgen.geom import belt as beltgeom
from fgen.geom import footprint, inserter
from fgen.geom.vec import Direction, Tile
from fgen.layout.model import (
    Interface,
    Layout,
    MinRate,
    Placement,
    PortGroup,
    PortSpace,
    RateProfile,
    Unit,
)

FEED = "block"
EDGES = 2  # west and north
NEAR_PACKS = 2  # a belt's lanes
_EPS = 1e-9


@dataclass(frozen=True)
class LabBlockParams:
    """Field names shared with :class:`fgen.gen.lab_bank.LabBankParams` mean the same
    (the world's sizing code handles both)."""

    rate: float  # packs/s of each pack the block must take
    unit_time_s: float
    pack: str = "automation-science-pack"
    amount: int = 1
    lab: str = "lab"
    inserter: str = "fast-inserter"
    long_inserter: str = "long-handed-inserter"
    belt: str = "transport-belt"
    pole: str = "medium-electric-pole"
    min_labs: int = 1
    extra: tuple[tuple[str, int], ...] = ()
    feed: str = FEED
    side: int = 0  # labs per side; 0 = the smallest square holding ``min_labs``
    # packs/s one lab eats, all packs together, on the technology that eats most (the
    # caller's, from the technologies; bounds the power). 0 = every pack at the shortest
    # unit time at once, which no technology does
    intake_per_lab: float = 0.0


def max_packs() -> int:
    """Packs a block takes: per edge a near belt's two lanes and a far belt."""
    return EDGES * (NEAR_PACKS + 1)


def side_of(p: LabBlockParams, gd: GameData) -> int:
    need = lb.labs_needed(p, gd)  # type: ignore[arg-type]
    if p.side:
        if p.side**2 < need:
            raise Infeasible(
                f"side {p.side} is {p.side**2} labs, the rate needs {need}",
                [f"side={math.ceil(math.sqrt(need))}"],
            )
        return int(p.side)
    return max(1, math.ceil(math.sqrt(need) - _EPS))


def deal(packs: list[str]) -> dict[str, list[str]]:
    """Which belt carries which pack: ``w_near``, ``n_near`` (up to two each), ``w_far``,
    ``n_far`` (one each)."""
    out: dict[str, list[str]] = {"w_near": [], "n_near": [], "w_far": [], "n_far": []}
    order = ["w_near", "n_near", "w_near", "n_near", "w_far", "n_far"]
    for name, belt in zip(packs, order, strict=False):
        out[belt].append(name)
    return out


def generate(p: LabBlockParams, gd: GameData) -> Unit:
    lab = gd.entity(p.lab)
    packs = [(p.pack, p.amount), *p.extra]
    names = [n for n, _ in packs]
    if len(set(names)) != len(names):
        raise Infeasible("a pack is listed twice")
    for name, amount in packs:
        if name not in lab.inputs:
            raise Infeasible(f"{p.lab} does not take {name}")
        if amount <= 0:
            raise Infeasible(f"amount of {name} must be positive, got {amount!r}")
    if len(packs) > max_packs():
        raise Infeasible(f"a lab block takes at most {max_packs()} packs, got {len(packs)}")
    for name, kind in (
        (p.inserter, "inserter"),
        (p.long_inserter, "inserter"),
        (p.belt, "transport-belt"),
        (p.pole, "electric-pole"),
    ):
        if gd.entity(name).type != kind:
            raise Infeasible(f"{name!r} is not a {kind}")
    lw, lh = footprint.size(gd, p.lab, Direction.N)
    pu, dr = inserter.reach_offsets(gd, p.inserter)
    lpu, ldr = inserter.reach_offsets(gd, p.long_inserter)
    if (pu.x, dr.x, pu.y, dr.y) != (0, 0, -1, 1) or lw != lh:
        raise Infeasible("this family assumes a square lab and a one-tile inserter")
    if (lpu.x, ldr.x) != (0, 0) or not lpu.y < pu.y or ldr.y > lw:
        raise Infeasible(f"{p.long_inserter} does not reach over a belt into the lab")
    n = side_of(p, gd)
    pitch = lw + 1
    end = n * pitch  # the row / column just past the last gap
    near, far = pu.y - 1, lpu.y - 1  # belt offsets from the block's edge (negative)
    dealt = deal(names)
    placements: list[Placement] = []

    def put(name: str, x: int, y: int, d: Direction, *, swap: bool = False) -> None:
        """``swap``: the same thing mirrored on the diagonal (the north edge from the west)."""
        if swap:
            x, y = y, x
            d = {
                Direction.N: Direction.W,
                Direction.W: Direction.N,
                Direction.E: Direction.S,
                Direction.S: Direction.E,
            }[d]
        placements.append(
            Placement(name, footprint.center_for_tile_anchor(gd, name, Tile(x, y), d), d)
        )

    for i in range(n):
        for j in range(n):
            put(p.lab, i * pitch, j * pitch, Direction.N)
    for i in range(n + 1):
        for j in range(n + 1):
            put(p.pole, i * pitch - 1, j * pitch - 1, Direction.N)
    for a in range(n - 1):  # the gap after lab ``a`` of every row / column
        for b in range(n):
            for s in range(lw):
                put(p.inserter, a * pitch + lw, b * pitch + s, Direction.W)
                put(p.inserter, b * pitch + s, a * pitch + lw, Direction.N)

    ports: dict[str, tuple[Tile, Direction, str, int]] = {}  # pack -> tile, flow, lane, run
    terminals: list[Tile] = []

    def at(x: int, y: int, d: Direction, swap: bool) -> tuple[Tile, Direction]:
        if not swap:
            return Tile(x, y), d
        flip = {Direction.N: Direction.W, Direction.E: Direction.S, Direction.W: Direction.N}
        return Tile(y, x), flip[d]

    for swap, near_packs, far_packs in (
        (False, dealt["w_near"], dealt["w_far"]),
        (True, dealt["n_near"], dealt["n_far"]),
    ):
        if not near_packs:
            continue
        # written for the west edge: belts flow N from heads south of the block
        head = end + 1
        for y in range(head + 1):
            put(p.belt, near, y, Direction.N, swap=swap)
        terminals.append(at(near, 0, Direction.N, swap)[0])
        if len(near_packs) == 1:  # fed straight: both lanes
            put(p.belt, near, head + 1, Direction.N, swap=swap)
            t, d = at(near, head + 1, Direction.N, swap)
            ports[near_packs[0]] = (t, d, "both", head + 2)
        else:  # a T: each feeder side-loads its lane
            for name, dx, d0 in (
                (near_packs[0], -1, Direction.E),
                (near_packs[1], 1, Direction.W),
            ):
                put(p.belt, near + dx, head, d0, swap=swap)
                put(p.belt, near + 2 * dx, head, d0, swap=swap)
                t, d = at(near + 2 * dx, head, d0, swap)
                ports[name] = (t, d, "lane", head + 3)
        if far_packs:
            fhead = end - 1
            for y in range(fhead + 1):
                put(p.belt, far, y, Direction.N, swap=swap)
            terminals.append(at(far, 0, Direction.N, swap)[0])
            put(p.belt, far - 1, fhead, Direction.E, swap=swap)
            put(p.belt, far - 2, fhead, Direction.E, swap=swap)
            t, d = at(far - 2, fhead, Direction.E, swap)
            ports[far_packs[0]] = (t, d, "lane", fhead + 3)
        for b in range(n):
            for s in range(lw):
                long = bool(far_packs) and s == lw - 1
                put(
                    p.long_inserter if long else p.inserter,
                    -1,
                    b * pitch + s,
                    Direction.W,
                    swap=swap,
                )

    per = {
        name: amount * float(lab.researching_speed or 0.0) / float(p.unit_time_s)
        for name, amount in packs
    }
    labs = n * n
    belt_cap = beltgeom.items_per_second(gd, p.belt)
    ifaces: list[Interface] = []
    groups: list[PortGroup] = []
    capacities: dict[str, float] = {}
    for k, (name, amount) in enumerate(packs):
        tile, flow, lane, run = ports[name]
        cap = labs * per[name]
        share = belt_cap if lane == "both" else belt_cap * beltgeom.lane_share(gd, "left")
        cap = min(cap, share)  # the belt (or its lane) is the limit on a hungry technology
        capacities[name] = cap
        group = lb.FEED if k == 0 else f"{lb.FEED}-{name}"
        groups.append(PortGroup(group))
        ifaces.append(
            Interface(
                "item",
                name,
                tile,
                flow,
                "both",
                cap,
                "input",
                [
                    f"{p.belt} enters with {name} on either lane; {labs} {p.lab} in a block "
                    f"eat up to {cap:g}/s on a {p.unit_time_s:g} s / {amount}-pack technology"
                ],
                requires=(MinRate(p.rate * amount / p.amount),),
                rate_profile=RateProfile.fixed(cap),
                entity=p.belt,
                port_group=group,
                space=PortSpace.item("both"),
                # the validator's run: every tile from the port to the belt's end, both lanes
                buffer_items=beltgeom.run_items(gd, run, "both"),
            )
        )
    first = min(
        (q for q in placements if q.name == p.pole), key=lambda q: (q.position.x, q.position.y)
    )
    ifaces.append(
        Interface(
            "power",
            None,
            first.position.floor(),
            Direction.E,
            None,
            None,
            "input",
            [f"connect a {p.pole}-compatible wire to this pole"],
            entity=p.pole,
            position=first.position,
        )
    )
    unit = Unit(
        Layout(placements),
        ifaces,
        {
            "family": lb.FAMILY,
            "params": asdict(p),
            "labs": labs,
            "side": n,
            "per_lab_rate": per[p.pack],
            "capacity": capacities[p.pack],
            "capacities": capacities,
            "packs": names,
            "belts": dealt,
            "icon": p.pack,
            "belt_terminals": terminals,
            "feed": FEED,
            "chain_len": None,
            "chains": None,
        },
        tuple(groups),
    )
    intake = labs * p.intake_per_lab if p.intake_per_lab > 0 else sum(capacities.values())
    unit.meta[pw.POWER_BOUND] = power_bound_w(gd, unit, intake, n)
    unit.meta["power"] = {"demand_w": pw.site_demand_w(gd, [unit])}
    return unit


def power_bound_w(gd: GameData, unit: Unit, intake: float, side: int) -> float:
    """An upper bound on the block's draw, tighter than every inserter swinging without
    pause (7x7: 20 MW by that count, 5 coal/s for a plant that would idle): a pack is
    moved once in from a belt and at most ``2 (side - 1)`` times lab to lab before it
    is eaten, so the inserters make at most ``intake x (2 side - 1)`` swings a second,
    ``intake`` = packs/s the labs eat on the hungriest technology. Labs at their
    ``energy_usage``, inserters at their drain plus that share of their swinging draw.
    Research-speed bonuses raise the intake and are not modelled (as in the bank)."""
    labs = swing = drain = cycles = 0.0
    for q in unit.layout.placements:
        e = gd.entity(q.name)
        if e.type == "inserter":
            d = (
                pw.parse_energy(e.energy_source.drain)
                if e.energy_source and e.energy_source.drain
                else 0.0
            )
            drain += d
            swing += pw.peak_power_w(gd, q.name) - d
            cycles += tp.inserter_throughput_estimate(gd, q.name)
        else:
            labs += pw.peak_power_w(gd, q.name)
    duty = min(1.0, intake * (2 * side - 1) / cycles) if cycles else 0.0
    return labs + drain + duty * swing


__all__ = ["FEED", "LabBlockParams", "deal", "generate", "max_packs", "side_of"]
