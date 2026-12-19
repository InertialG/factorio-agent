"""One outlet for a mining unit (holo 2026-11-11): the belt rows merge into one belt.

A :mod:`fgen.gen.mining_patch` unit has one output per belt row, wherever the patch
puts it. Here every row runs on to a line past the unit, turns, and joins the one
before it through a splitter (two belts in, one out: both lanes stay filled)::

    row 0  ->>>>>>>>>>>>>>>>v      (rows flow east: the merged belt runs south)
                            v
    row 1  ->>>>>>>>>>>>>>>vv
                           SS      splitter: both belts in, the east one out
                            v
    row 2  ->>>>>>>>>>>>>>>vv
                           SS
                            v  ->  the outlet: one port, a whole belt

The unit's item interfaces become that one port: what a whole belt carries or what
the rows give, whichever is less. It is an on-demand port with that as its limit: the
drills behind a full belt wait, so whoever takes less than the patch gives is served
(a fixed rate would be refused where it side-loads onto one lane of a consumer). No
chests here: the buffer is a unit of its own (:mod:`fgen.gen.buffer`) that the site
links to this port.

:func:`cover_params` are the mining parameters this goes with: drills apart by what
their search area allows, and no drill on a sliver of ore -- each needs a share of its
search area on the patch and ore for a stated time (an edge drill over three thin
tiles runs dry in minutes and then just stands there).
"""

from __future__ import annotations

import math
from dataclasses import replace
from typing import Any

from fgen.data.schema import GameData
from fgen.gen.base import Infeasible
from fgen.gen.junction import splitter_for_belt
from fgen.gen.mining_patch import MiningPatchParams
from fgen.geom import belt as beltgeom
from fgen.geom import footprint, mining
from fgen.geom.vec import Direction, Tile
from fgen.layout import belt_run
from fgen.layout.model import Interface, Layout, Placement, PortSpace, RateProfile, Unit
from fgen.route.belt import plain_belt
from fgen.terrain.model import Terrain

LANES = ("left", "right")


def cover_params(
    gd: GameData,
    resource: str,
    *,
    share: float = 0.25,
    last_s: float = 7200.0,
    **over: Any,
) -> MiningPatchParams:
    """Loose mining parameters for ``resource``: gaps of ``"cover"``; a drill needs
    ``share`` of its search area on the patch and the ore to run ``last_s`` seconds."""
    p = MiningPatchParams(resource=resource, drill_gap="cover", row_gap="cover", **over)
    c = footprint.center_for_tile_anchor(gd, p.drill, Tile(0, 0), Direction.N)
    area = len(mining.search_tiles(gd, p.drill, c))
    rate = mining.drill_rate(gd, p.drill, resource)
    return replace(
        p,
        min_ore_tiles_per_drill=max(1, math.ceil(share * area)),
        min_ore_amount_per_drill=math.ceil(rate * last_s),
    )


def with_outlet(unit: Unit, gd: GameData, terrain: Terrain, max_shift: int = 12) -> Unit:
    """``unit`` with its rows merged into one output (module docstring)."""
    outs = [
        (k, i) for k, i in enumerate(unit.interfaces) if i.kind == "item" and i.role == "output"
    ]
    if not outs:
        raise Infeasible("the mining unit has no output")
    d = outs[0][1].direction
    if any(i.direction != d for _, i in outs):
        raise Infeasible("the rows of the mining unit do not flow the same way")
    side = d.rotate_cw()  # the merged belt's flow: to the right of the rows
    off, soff = d.tile_offset(), side.tile_offset()

    def along(t: Tile) -> int:
        return t.x * off.x + t.y * off.y

    def across(t: Tile) -> int:
        return t.x * soff.x + t.y * soff.y

    def at(a: int, c: int) -> Tile:
        return Tile(a * off.x + c * soff.x, a * off.y + c * soff.y)

    belt = plain_belt(gd, str(outs[0][1].entity))
    sp = splitter_for_belt(gd, belt)
    material = str(outs[0][1].material)
    rows = sorted((i for _, i in outs), key=lambda i: across(i.tile))
    base_tiles = unit.layout.tiles(gd)
    edge = max(along(t) for t in base_tiles)
    last: Exception | None = None
    for shift in range(max_shift + 1):
        turn, trunk = edge + 1 + shift, edge + 2 + shift  # where later rows turn; the merged belt
        ps: list[Placement] = []
        splits: set[int] = set()
        for j, i in enumerate(rows):
            c = across(i.tile)
            stop = trunk if j == 0 else turn
            ps += [Placement(belt, at(a, c).center(), d) for a in range(along(i.tile) + 1, stop)]
            if j > 0:
                ps.append(Placement(belt, at(turn, c).center(), side))
                two = [at(turn, c + 1), at(trunk, c + 1)]
                anchor = Tile(min(t.x for t in two), min(t.y for t in two))
                ps.append(
                    Placement(sp, footprint.center_for_tile_anchor(gd, sp, anchor, side), side)
                )
                splits.add(c + 1)
        c0, c1 = across(rows[0].tile), across(rows[-1].tile)
        end = c1 + 2 if len(rows) > 1 else c1 + 1
        ps += [
            Placement(belt, at(trunk, c).center(), side)
            for c in range(c0, end + 1)
            if c not in splits
        ]
        new = Layout(ps)
        tiles = new.tiles(gd)
        if len(tiles) != sum(len(q.tiles(gd)) for q in ps):
            last = Infeasible("two rows end too close to merge")
            break
        bad = [t for t in tiles if not terrain.can_build(t) or t in base_tiles]
        if bad:
            last = Infeasible(f"no room for the merged belt at {bad[0]}")
            continue
        total = sum(i.fixed_rate() or 0.0 for i in rows)
        rate = min(total, beltgeom.items_per_second(gd, belt))
        full = Layout(unit.layout.placements + ps)
        port_tile = at(trunk, end)
        if len(rows) == 1:  # no merge: the lanes are the row's own
            lanes = {ln: rate * (rows[0].lane_rate(ln) or 0.0) / (total or 1.0) for ln in LANES}
        else:  # the splitters fill both lanes alike
            lanes = dict.fromkeys(LANES, rate / len(LANES))
        port = Interface(
            "item",
            material,
            port_tile,
            side,
            "both",
            None,
            "output",
            [
                f"{material} on both lanes, up to {rate:g}/s ({len(rows)} rows give "
                f"{total:g}/s; the drills behind a full belt wait)"
            ],
            rate_profile=RateProfile.on_demand(rate, lanes),  # type: ignore[arg-type]
            entity=belt,
            space=PortSpace.item("direct"),
            buffer_items=beltgeom.run_items(
                gd, belt_run.run_tiles(full, gd, port_tile, "output"), "both"
            ),
        )
        keep = [i for i in unit.interfaces if not (i.kind == "item" and i.role == "output")]
        meta: dict[str, Any] = dict(unit.meta)
        meta["outlet"] = {"rows": len(rows), "rows_rate": total, "rate": rate, "shift": shift}
        return replace(unit, layout=full, interfaces=[port, *keep], meta=meta, groups=())
    assert last is not None
    raise Infeasible(f"no room for the outlet past the unit: {last.reason}")


def is_outlet(unit: Unit) -> bool:
    """``unit`` is a mining unit whose rows leave by one port (:func:`with_outlet`)."""
    return "outlet" in unit.meta


__all__ = ["cover_params", "is_outlet", "with_outlet"]
