"""A bank of labs fed from one belt (plan-phase11 item 1), or from two (plan-phase12,
the green leg: a second pack on a second belt): what takes a world station's science
packs in place of the counting sink fixture a measurement uses.

N-oriented, flow east; rows derived from the inserter reach and the lab footprint like
the smelting row's half (here for a 1-tile inserter and a 3x3 lab)::

    y=0  > > > > > > > > >      pack belt: the item port is its first tile, the far end a terminal
    y=1  . i P . i . . i P      an inserter over each lab's middle column, poles in the gaps
    y=2  L L L L L L L L L
    y=3  L L L L L L L L L      labs side by side
    y=4  L L L L L L L L L
    y=5  . i P . i . . i P      (``extra`` pack only) inserters facing S: pick from the south belt
    y=6  > > > > > > > > >      second pack belt, its own item port and terminal

One belt per pack: a mixed belt deadlocks when one pack backs up on its lane while the
labs wait for the other. At most one extra pack: the labs have two free sides.

``feed="chain"`` (plan-phase13 §2.2, VERIFY §24): the labs pass packs along with an
inserter between neighbours and only the head of each chain takes from the belts, so a
head has three free sides -- a third pack comes up a belt on the west (one chain only).
The belts flow west so the west column stays clear of their lead tiles::

    y=0  < < < < < < < < < < <      pack belt (flow W), its port at the east end
    y=1  . i . . . . . i . . .      a belt inserter over each chain's head only
    y=2  L L L . L L L . L L L
    y=3  L L L i L L L . L L L      labs 4 apart; ``i`` at y=3 passes packs east (faces W)
    y=4  L L L . L L L . L L L      two chains of 2 here: no inserter between chains
    y=5  . i . . . . . i . . .      second pack: inserters facing S under each head
    y=6  < < < < < < < < < < <      second pack belt

An inserter takes from a lab only when the next lab holds at most one of that pack and
moves one hand per swing, so a chain carries no more than its first inserter does: the
inserter after the head moves everything the rest of the chain eats (all packs), the
head's belt inserter everything the chain eats of its pack. ``chain_len`` is the
largest chain both allow; past it the tail labs starve completely (VERIFY §24).

Sizing: a lab turns one research unit of ``unit_time_s`` game seconds into progress at
``researching_speed`` and eats ``amount`` packs per unit, so it takes ``amount x
researching_speed / unit_time_s`` packs per second (VERIFY §19); the bank has
``ceil(rate / per_lab)`` labs. The unit time and the amount are the technology's, read
from the game by the deployer (``fgen.world.god``) and passed in: no technology number
lives in code.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass

from fgen.data.runtime import NO_RESEARCH, RuntimeState
from fgen.data.schema import GameData
from fgen.gen import power as pw
from fgen.gen import throughput as tp
from fgen.gen.base import Infeasible
from fgen.gen.smelting_row import _pole_layout as pole_layout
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
from fgen.layout.validate import Violation, validate_unit

FAMILY = "lab-bank"
FEED = "feed"
FLOW = Direction.E
FACING = Direction.N  # inserters face N: pick up from the belt to the north, drop south
_EPS = 1e-9


@dataclass(frozen=True)
class LabBankParams:
    rate: float  # packs/s the bank must take (the station's product rate)
    unit_time_s: float  # research unit time (game seconds) of the technologies it researches
    pack: str = "automation-science-pack"
    amount: int = 1  # packs per research unit
    lab: str = "lab"
    inserter: str = "inserter"
    belt: str = "transport-belt"
    pole: str = "small-electric-pole"
    min_labs: int = 1
    # other packs the same technologies take, ``(name, amount per unit)``, each on its
    # own belt (plan-phase12): the bank's technologies need every pack in the same lab
    extra: tuple[tuple[str, int], ...] = ()
    # plan-phase13 §2.2: "belt" = an inserter from the belt into every lab (above);
    # "chain" = labs pass packs along, only chain heads take from the belts
    feed: str = "belt"


def pack_rates(p: LabBankParams, gd: GameData) -> dict[str, float]:
    """Packs per second one lab eats of each pack (the product's and the extras')."""
    speed = float(gd.entity(p.lab).researching_speed or 0.0)
    out = {p.pack: per_lab_rate(p, gd)}
    for name, amount in p.extra:
        out[name] = amount * speed / float(p.unit_time_s)
    return out


def chain_len(p: LabBankParams, gd: GameData) -> int:
    """Labs one inserter chain keeps busy (VERIFY §24): the head's belt inserter moves
    the chain's whole draw of its pack, the inserter after the head the rest of the
    chain's draw of every pack; each moves at most its chest-to-chest estimate."""
    per = pack_rates(p, gd)
    cap = tp.inserter_throughput_estimate(gd, p.inserter)
    head = min(math.floor(cap / r + _EPS) for r in per.values() if r > 0)
    after = 1 + math.floor(cap / sum(per.values()) + _EPS)
    return max(1, min(head, after))


def per_lab_rate(p: LabBankParams, gd: GameData) -> float:
    """Packs per second one lab eats on a technology of ``unit_time_s`` / ``amount``."""
    e = gd.entity(p.lab)
    if e.type != "lab" or e.researching_speed is None:
        raise Infeasible(f"{p.lab!r} is not a lab with a researching_speed")
    if p.unit_time_s <= 0:
        raise Infeasible(f"unit_time_s must be positive, got {p.unit_time_s!r}")
    if p.amount <= 0:
        raise Infeasible(f"amount must be positive, got {p.amount!r}")
    return p.amount * float(e.researching_speed) / float(p.unit_time_s)


def labs_needed(p: LabBankParams, gd: GameData) -> int:
    if p.rate < 0:
        raise Infeasible(f"rate must be >= 0, got {p.rate!r}")
    return max(int(p.min_labs), math.ceil(p.rate / per_lab_rate(p, gd) - _EPS))


def generate(p: LabBankParams, gd: GameData) -> Unit:
    lab = gd.entity(p.lab)
    if p.pack not in lab.inputs:
        raise Infeasible(f"{p.lab} does not take {p.pack}", [f"pack={n!r}" for n in lab.inputs[:4]])
    if p.feed not in ("belt", "chain"):
        raise Infeasible(f"feed must be belt or chain, got {p.feed!r}")
    if len(p.extra) > (2 if p.feed == "chain" else 1):
        raise Infeasible(
            "a lab bank feeds at most two packs (one belt per free side)"
            if p.feed == "belt"
            else "a chained lab bank feeds at most three packs (three free sides of the head)",
            ["feed='chain'"] if p.feed == "belt" else [],
        )
    for name, amount in p.extra:
        if name not in lab.inputs or name == p.pack:
            raise Infeasible(f"{p.lab} does not take {name} as a second pack")
        if amount <= 0:
            raise Infeasible(f"amount of {name} must be positive, got {amount!r}")
    for name, kind in (
        (p.inserter, "inserter"),
        (p.belt, "transport-belt"),
        (p.pole, "electric-pole"),
    ):
        if gd.entity(name).type != kind:
            raise Infeasible(f"{name!r} is not a {kind}")
    if not gd.entity(p.inserter).is_electric:
        raise Infeasible(f"{p.inserter} is a burner: nothing here would fuel it")
    per_lab = per_lab_rate(p, gd)
    ins_cap = tp.inserter_throughput_estimate(gd, p.inserter)
    if ins_cap + _EPS < per_lab:
        raise Infeasible(
            f"{p.inserter} moves ~{ins_cap:g}/s, a lab eats {per_lab:g}/s",
            [f"inserter={n!r}" for n in gd.entities if gd.entity(n).type == "inserter"][:4],
        )
    n = labs_needed(p, gd)
    lw, _ = footprint.size(gd, p.lab, FACING)
    bw, bh = footprint.size(gd, p.belt, FLOW)
    iw, ih = footprint.size(gd, p.inserter, FACING)
    if (bw, bh, iw, ih) != (1, 1, 1, 1):
        raise Infeasible("this family assumes 1x1 belts and inserters")
    pu, dr = inserter.reach_offsets(gd, p.inserter)
    if pu.x != 0 or dr.x != 0 or not pu.y < 0 < dr.y:
        raise Infeasible(f"{p.inserter} does not move items straight across its tile")

    y_belt = 0
    y_ins = y_belt - pu.y
    y_lab = y_ins + dr.y
    _, lh = footprint.size(gd, p.lab, FACING)
    # the second belt mirrors the first on the labs' south side: inserters face S, so
    # their pickup is -pu and their drop -dr
    y_ins2 = y_lab + lh - 1 + dr.y
    y_belt2 = y_ins2 - pu.y
    col = (lw - 1) // 2
    placements: list[Placement] = []

    def put(name: str, x: int, y: int, d: Direction) -> None:
        placements.append(
            Placement(name, footprint.center_for_tile_anchor(gd, name, Tile(x, y), d), d)
        )

    chain = p.feed == "chain"
    c = chain_len(p, gd) if chain else 1
    if chain and len(p.extra) == 2 and n > c:
        raise Infeasible(
            f"three packs take one chain, {n} labs are more than a {p.inserter} chain of {c}",
            [
                *[f"inserter={q!r}" for q in gd.entities if gd.entity(q).type == "inserter"][:4],
                "a smaller rate",
            ],
        )
    flow = Direction.W if chain else FLOW  # chain: the west column stays clear of leads
    pitch = lw + 1 if chain else lw
    length = n * pitch - (1 if chain else 0)
    heads = [k for k in range(n) if not chain or k % c == 0]
    y_mid = y_lab + lh // 2
    for x in range(length):
        put(p.belt, x, y_belt, flow)
    for k in range(n):
        put(p.lab, k * pitch, y_lab, FACING)
        if k in heads:
            put(p.inserter, k * pitch + col, y_ins, FACING)
        if chain and (k + 1) % c and k + 1 < n:  # not the last of its chain: pass on
            put(p.inserter, k * pitch + lw, y_mid, Direction.W)  # picks W, drops E
    bands = [list(range(y_belt + 1, y_lab))]
    port_tiles = {p.pack: Tile(length - 1 if chain else 0, y_belt)}
    terminals = [Tile(0 if chain else length - 1, y_belt)]
    x_west = -1 - (0 - pu.y)  # the west belt's column: an inserter's reach west of the head
    for j, (name, _amount) in enumerate(p.extra):
        if j == 0:
            for x in range(length):
                put(p.belt, x, y_belt2, flow)
            for k in heads:
                put(p.inserter, k * pitch + col, y_ins2, FACING.opposite)
            bands.append(list(range(y_lab + lh, y_belt2)))
            port_tiles[name] = Tile(length - 1 if chain else 0, y_belt2)
            terminals.append(Tile(0 if chain else length - 1, y_belt2))
        else:  # the third pack (chain only): a belt down the west side of the one head
            for y in range(y_belt, y_lab + lh):
                put(p.belt, x_west, y, Direction.S)
            put(p.inserter, x_west + 1, y_mid, Direction.W)
            port_tiles[name] = Tile(x_west, y_belt)
            terminals.append(Tile(x_west, y_lab + lh - 1))
    occupied: set[Tile] = set()
    for pl in placements:
        occupied |= pl.tiles(gd)
    consumers = [pl.tiles(gd) for pl in placements if gd.entity(pl.name).is_electric]
    poles = pole_layout(gd, p.pole, consumers, occupied, bands, (0, length - 1))
    placements += poles

    capacity = n * per_lab
    belt_cap = beltgeom.items_per_second(gd, p.belt)
    if capacity > belt_cap + _EPS:
        raise Infeasible(f"{n} labs eat {capacity:g}/s, more than a {p.belt} carries")
    speed = float(lab.researching_speed or 0.0)
    capacities = {p.pack: capacity}
    ifaces = [
        Interface(
            "item",
            p.pack,
            port_tiles[p.pack],
            flow,
            "both",
            capacity,
            "input",
            [
                f"{p.belt} enters with {p.pack} on either lane; {n} {p.lab}"
                f" eat up to {capacity:g}/s on a {p.unit_time_s:g} s / {p.amount}-pack technology"
                + (f"; {len(heads)} chain(s) of up to {c}, VERIFY §24" if chain else "")
            ],
            requires=(MinRate(p.rate),),
            rate_profile=RateProfile.fixed(capacity),
            entity=p.belt,
            port_group=FEED,
            space=PortSpace.item("both"),
            buffer_items=beltgeom.run_items(gd, length, "both"),
        )
    ]
    groups = [PortGroup(FEED)]
    for name, amount in p.extra:
        cap_k = n * amount * speed / float(p.unit_time_s)
        if cap_k > belt_cap + _EPS:
            raise Infeasible(f"{n} labs eat {cap_k:g}/s of {name}, more than a {p.belt} carries")
        need_k = p.rate * amount / p.amount
        capacities[name] = cap_k
        group = f"{FEED}-{name}"
        groups.append(PortGroup(group))
        west = port_tiles[name].x < 0
        ifaces.append(
            Interface(
                "item",
                name,
                port_tiles[name],
                Direction.S if west else flow,
                "both",
                cap_k,
                "input",
                [
                    f"{p.belt} enters with {name} on either lane (another pack of the same "
                    f"technologies); {n} {p.lab} eat up to {cap_k:g}/s"
                ],
                requires=(MinRate(need_k),),
                rate_profile=RateProfile.fixed(cap_k),
                entity=p.belt,
                port_group=group,
                space=PortSpace.item("both"),
                buffer_items=beltgeom.run_items(
                    gd, (y_lab + lh - y_belt) if west else length, "both"
                ),
            )
        )
    first = min(poles, key=lambda q: (q.position.x, q.position.y))
    ifaces.append(
        Interface(
            "power",
            None,
            first.position.floor(),
            FLOW,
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
            "family": FAMILY,
            "params": asdict(p),
            "labs": n,
            "per_lab_rate": per_lab,
            "capacity": capacity,
            "capacities": capacities,
            "packs": [p.pack, *(name for name, _ in p.extra)],
            "icon": p.pack,
            "belt_terminals": terminals,
            "feed": p.feed,
            "chain_len": c if chain else None,
            "chains": len(heads) if chain else None,
        },
        tuple(groups),
    )
    unit.meta["power"] = {"demand_w": pw.site_demand_w(gd, [unit])}
    return unit


def invariants(unit: Unit, gd: GameData) -> list[Violation]:
    """The layout's generic invariants plus: every inserter picks from the pack belt (or,
    in a chain, from a lab) and drops into a lab, every lab is fed by at least one."""
    out = validate_unit(unit, gd)
    belts = {
        t
        for q in unit.layout.placements
        if gd.entity(q.name).type == "transport-belt"
        for t in q.tiles(gd)
    }
    labs = [q for q in unit.layout.placements if gd.entity(q.name).type == "lab"]
    lab_tiles = {t for q in labs for t in q.tiles(gd)}
    # a block (``gen.lab_block``) passes packs between labs as a chain does
    chain = unit.meta.get("feed") in ("chain", "block")
    fed = [False] * len(labs)
    for q in unit.layout.placements:
        if gd.entity(q.name).type != "inserter":
            continue
        pick = inserter.pickup_tile(gd, q.name, q.position, q.direction)
        drop = inserter.drop_tile(gd, q.name, q.position, q.direction)
        if pick not in belts and not (chain and pick in lab_tiles):
            out.append(
                Violation(
                    "lab.pickup", f"inserter at {q.position} picks off the belt", frozenset({pick})
                )
            )
        hit = [k for k, lb in enumerate(labs) if drop in lb.tiles(gd)]
        if not hit:
            out.append(
                Violation(
                    "lab.drop", f"inserter at {q.position} drops into no lab", frozenset({drop})
                )
            )
        for k in hit:
            fed[k] = True
    for k, lb in enumerate(labs):
        if not fed[k]:
            out.append(
                Violation("lab.unfed", f"lab at {lb.position} has no inserter", lb.tiles(gd))
            )
    return out


def predict(unit: Unit, gd: GameData, rs: RuntimeState = NO_RESEARCH) -> dict[str, object]:
    """What the bank can take: its labs' rate (research speed bonuses are not modelled)."""
    return {"throughput": float(unit.meta["capacity"]), "labs": unit.meta["labs"]}


class LabBank:
    family = FAMILY

    def generate(self, params: LabBankParams, gd: GameData) -> Unit:
        return generate(params, gd)

    def invariants(self, unit: Unit, gd: GameData) -> list[Violation]:
        return invariants(unit, gd)


__all__ = [
    "FAMILY",
    "LabBank",
    "LabBankParams",
    "chain_len",
    "generate",
    "invariants",
    "labs_needed",
    "per_lab_rate",
    "predict",
]
