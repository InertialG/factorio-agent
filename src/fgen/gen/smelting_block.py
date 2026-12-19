"""Smelting block (holo 2026-11-11): two furnace rows facing each other over one output
belt, the feed belts outside, the plates leaving through a chest buffer.

Canonical frame (flow east; rows from the inserter reach and the furnace footprint,
here a 1-tile inserter and a 2x2 furnace)::

      .>>>>>>>>>      feed belt (ore left lane, fuel right lane)
      ^iPi.iPi.       input inserters, poles in the free columns
      ^FFFFFFFF
      ^FFFFFFFF       furnaces
      ^iPi.iPi.       output inserters
    >S^>>>>>>>>>>…    one belt in, a splitter, the output belt (both lanes: each row
     Sv i.i.i.i.      drops on its far lane) on to the buffer
      vFFFFFFFF
      vFFFFFFFF
      vi.i.i.i.
      .>>>>>>>>>

The input contract is the single smelting row's (one belt, ore lane and fuel lane, port
group ``feed``), so a block stands wherever a row stood. The two rows share the middle
band: its poles serve both output-inserter rows, three pole rows in all with the small
pole (chosen by cover, not written down). With ``buffer=True`` the output belt ends in
a :mod:`fgen.gen.buffer` bank and the unit's output is the buffer's.
"""

from __future__ import annotations

import itertools
from dataclasses import asdict, dataclass, replace
from typing import Any

from fgen.data.schema import GameData
from fgen.gen import buffer as bf
from fgen.gen import throughput as tp
from fgen.gen.base import Infeasible
from fgen.gen.junction import splitter_for_belt
from fgen.gen.smelting_row import FEED, OUT, SmeltingRowParams, _check_names, _plan
from fgen.geom import belt as beltgeom
from fgen.geom import footprint, inserter, pole
from fgen.geom.vec import Direction, Tile
from fgen.layout import transform as tf
from fgen.layout.model import (
    Compressed,
    Interface,
    LaneMaterial,
    Layout,
    MinRate,
    Placement,
    PortGroup,
    PortSpace,
    Predicate,
    RateProfile,
    Unit,
)
from fgen.layout.validate import validate_unit
from fgen.terrain.model import Terrain

FAMILY = "smelting-block"
E, N, S = Direction.E, Direction.N, Direction.S


@dataclass(frozen=True)
class SmeltingBlockParams:
    recipe: str = "iron-plate"
    furnace: str = "stone-furnace"
    target_rate: float = 5.0  # products per second, both rows together
    belt: str = "transport-belt"
    inserter: str = "inserter"
    pole: str = "small-electric-pole"
    fuel: str = "coal"
    buffer: bool = True  # the plates leave through a chest buffer
    buffer_inserter: str | None = None  # None: ``inserter``
    chest: str = "iron-chest"
    bar: int | None = None

    def row(self) -> SmeltingRowParams:
        return SmeltingRowParams(
            recipe=self.recipe,
            furnace=self.furnace,
            target_rate=self.target_rate,
            belt=self.belt,
            inserter=self.inserter,
            pole=self.pole,
            sides=2,
            fuel_lane=True,
            fuel=self.fuel,
        )


def _poles(
    gd: GameData, name: str, consumers: list[Tile], free: dict[int, list[int]]
) -> list[Placement]:
    """Fewest poles over the candidate rows (``free``: row -> free columns) that supply
    every consumer tile and form one network: every set of rows, fewest rows first, each
    consumer served from the nearest chosen row that reaches it, a sweep along each row
    (a pole as far on as still covers the first unserved consumer)."""
    c0 = footprint.center_for_tile_anchor(gd, name, Tile(0, 0))
    sx0, sy0, sx1, sy1 = pole.supply_range(gd, name, c0)
    wire = pole.wire_distance(gd, name, name)

    def sweep(y: int, xs: list[int]) -> list[int] | None:
        left = sorted(xs)
        cols = sorted(free[y])
        out: list[int] = []
        while left:
            first = left[0]
            cands = [
                c for c in cols if c + sx0 <= first <= c + sx1 and (not out or c - out[-1] <= wire)
            ]
            if not cands:
                return None
            c = cands[-1]
            out.append(c)
            left = [x for x in left if not c + sx0 <= x <= c + sx1]
        return out

    def connected(ps: list[Placement]) -> bool:
        seen, todo = {0}, [0]
        while todo:
            a = todo.pop()
            for b in range(len(ps)):
                if b not in seen and pole.wire_reaches(
                    gd, name, ps[a].position, name, ps[b].position
                ):
                    seen.add(b)
                    todo.append(b)
        return len(seen) == len(ps)

    best: list[Placement] | None = None
    rows = sorted(free)
    for k in range(1, len(rows) + 1):
        for chosen in itertools.combinations(rows, k):
            by_row: dict[int, list[int]] = {y: [] for y in chosen}
            ok = True
            for t in consumers:
                reach = [y for y in chosen if y + sy0 <= t.y <= y + sy1]
                if not reach:
                    ok = False
                    break
                by_row[min(reach, key=lambda y: abs(y - t.y))].append(t.x)
            if not ok:
                continue
            ps: list[Placement] = []
            for y, xs in by_row.items():
                cols = sweep(y, xs)
                if cols is None:
                    ok = False
                    break
                ps += [
                    Placement(name, footprint.center_for_tile_anchor(gd, name, Tile(c, y)))
                    for c in cols
                ]
            if ok and ps and connected(ps) and (best is None or len(ps) < len(best)):
                best = ps
        if best is not None:
            return best
    raise Infeasible(f"cannot supply every inserter with {name} in the inserter rows")


def generate(p: SmeltingBlockParams, gd: GameData) -> Unit:
    rp = p.row()
    _check_names(rp, gd)
    plan = _plan(rp, gd)
    if plan.problems:
        raise Infeasible("; ".join(plan.problems))
    fw, fh = footprint.size(gd, p.furnace, N)
    pu, dr = inserter.reach_offsets(gd, p.inserter)
    if pu.x != 0 or dr.x != 0 or not pu.y < 0 < dr.y:
        raise Infeasible(f"{p.inserter} does not move items straight across its tile")
    sp = splitter_for_belt(gd, p.belt)
    sw, sh = footprint.size(gd, sp, E)
    if sh != 2:
        raise Infeasible(f"{sp} is not two belts wide")
    # rows, north half then mirrored about the output belt
    y_feed = 0
    y_in = y_feed - pu.y
    y_furn = y_in + dr.y
    y_out_ins = y_furn + fh - 1 - pu.y
    y_mid = y_out_ins + dr.y

    def south(y: int) -> int:
        return 2 * y_mid - y

    n = plan.per_side
    length = n * fw
    col = (fw - 1) // 2
    ps: list[Placement] = []

    def put(name: str, x: int, y: int, d: Direction, **extra: Any) -> None:
        ps.append(
            Placement(name, footprint.center_for_tile_anchor(gd, name, Tile(x, y), d), d, extra)
        )

    # head: one belt in, the splitter, a riser to each feed row
    x_riser = -1
    x_split = x_riser - sw
    x_port = x_split - 1
    put(p.belt, x_port, y_mid, E)
    put(sp, x_split, y_mid, E)
    for y in range(y_feed + 1, y_mid + 1):  # the splitter's upper half feeds the north riser
        put(p.belt, x_riser, y, N)
    for y in range(y_mid + 1, south(y_feed)):  # its lower half the south riser
        put(p.belt, x_riser, y, S)
    for y in (y_feed, south(y_feed)):
        for x in range(x_riser, length):
            put(p.belt, x, y, E)
    inserters: list[Tile] = []
    for k in range(n):
        x0 = k * fw
        put(p.furnace, x0, y_furn, N)
        put(p.furnace, x0, south(y_furn + fh - 1), N)
        for y, d in ((y_in, N), (y_out_ins, N), (south(y_out_ins), S), (south(y_in), S)):
            put(p.inserter, x0 + col, y, d)
            inserters.append(Tile(x0 + col, y))
    for x in range(length):
        put(p.belt, x, y_mid, E)
    taken = {t.x for t in inserters}
    free = {
        y: [x for x in range(length) if x not in taken]
        for y in (y_in, y_out_ins, south(y_out_ins), south(y_in))
    }
    poles = _poles(gd, p.pole, inserters, free)
    ps += poles

    product, _ = tp.main_product(gd, p.recipe)
    side_rate = plan.per_side * plan.rate
    lane_n = beltgeom.drop_lane(E, S)  # the north row's arms move south onto the belt
    lane_s = beltgeom.drop_lane(E, N)
    feed_rate = plan.total * plan.ingredient_rate
    need_ore = p.target_rate * plan.ingredient_rate / plan.rate
    need_fuel = p.target_rate * plan.fuel_rate / plan.rate
    feed_req: list[Predicate] = [LaneMaterial("left", plan.ingredient)]
    if plan.burner:
        feed_req.append(LaneMaterial("right", p.fuel))
    port = Tile(x_port, y_mid)
    ifaces = [
        Interface(
            "item",
            plan.ingredient,
            port,
            E,
            "left",
            feed_rate,
            "input",
            [f"{plan.ingredient} on the left lane, {feed_rate:g}/s for both rows"],
            requires=(MinRate(need_ore), Compressed()),
            rate_profile=RateProfile.fixed(feed_rate, {"left": feed_rate}),
            entity=p.belt,
            port_group=FEED,
            space=PortSpace.item("both"),
            buffer_items=beltgeom.run_items(gd, 1, "left"),  # the tile before the splitter
        ),
        Interface(
            "item",
            p.fuel if plan.burner else None,
            port,
            E,
            "right",
            plan.total * plan.fuel_rate,
            "input",
            [f"{p.fuel} on the right lane, at least {plan.total * plan.fuel_rate:g}/s"],
            requires=(MinRate(need_fuel),) if plan.burner else (),
            rate_profile=RateProfile.fixed(
                plan.total * plan.fuel_rate, {"right": plan.total * plan.fuel_rate}
            ),
            entity=p.belt,
            port_group=FEED,
            space=PortSpace.item("both"),
            buffer_items=beltgeom.run_items(gd, 1, "right"),
        ),
        Interface(
            "item",
            product,
            Tile(length - 1, y_mid),
            E,
            "both",
            2 * side_rate,
            "output",
            [f"{product}: each row on its far lane, {side_rate:g}/s a lane"],
            rate_profile=RateProfile.fixed(2 * side_rate, {lane_n: side_rate, lane_s: side_rate}),
            entity=p.belt,
            port_group=OUT,
            space=PortSpace.item("direct"),
            buffer_items=beltgeom.run_items(gd, length, "both"),
        ),
    ]
    first = min(poles, key=lambda q: (q.position.x, q.position.y))
    ifaces.append(
        Interface(
            "power",
            None,
            first.position.floor(),
            E,
            None,
            None,
            "input",
            [f"connect a {p.pole}-compatible wire to this pole"],
            entity=p.pole,
            position=first.position,
        )
    )
    meta: dict[str, Any] = {
        "belt_terminals": [Tile(length - 1, y_feed), Tile(length - 1, south(y_feed))],
    }
    unit = Unit(Layout(ps), ifaces, meta, (PortGroup(FEED, tuple(feed_req)), PortGroup(OUT)))
    if p.buffer:
        bp = bf.BufferParams(
            product,
            2 * side_rate,
            belt=p.belt,
            inserter=p.buffer_inserter or p.inserter,
            chest=p.chest,
            pole=p.pole,
            bar=p.bar,
        )
        unit = bf.attach(unit, 2, bf.generate(bp, gd), gd)
        # wire the bank's poles to the rows' and keep one power port for the block
        lo, hi = unit.layout.bounds(gd)
        ground = Terrain.from_resources({}, area=(lo.translate(-3, -3), hi.translate(3, 3)))
        out = unit.interfaces[2]
        lead = frozenset(out.tile.neighbor(out.direction, k) for k in range(1, 4))
        more = bf.join_poles(unit.layout, gd, ground, p.pole, lead)
        unit = replace(
            unit,
            layout=Layout(unit.layout.placements + more),
            interfaces=unit.interfaces[:-1],
        )
    lo, _ = unit.layout.bounds(gd)
    unit = tf.translate(unit, -lo.x, -lo.y)
    unit = replace(
        unit,
        meta={
            **unit.meta,
            "family": FAMILY,
            "params": asdict(p),
            "recipe": p.recipe,
            "machine": p.furnace,
            "fuel": p.fuel if plan.burner else None,
            "target_rate": p.target_rate,
            "machines_per_side": plan.per_side,
            "icon": product,
        },
    )
    bad = validate_unit(unit, gd)
    if bad:
        detail = "; ".join(f"{v.code}: {v.message}" for v in bad[:5])
        raise Infeasible(f"generated block violates invariants: {detail}")
    return unit


__all__ = ["FAMILY", "SmeltingBlockParams", "generate"]
