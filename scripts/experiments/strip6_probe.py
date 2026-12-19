"""Experiment 28, step 2: the height-6 unit of ``unit_density.py`` (8 x 6, six furnaces,
inserters on underground ends; the version after the drop-lane rule was measured) tiled N
times and run in the game.

Runs against the judge of the ``fgen-kernel`` checkout (it is not on this branch):
``cd fgen-kernel && uv run --extra solver python <this file> [N] [variant]``.
The outlets are not pure and there is no head: this measures the body and the two
mechanisms the unit relies on, nothing else.  Prints the judge's result and what every
furnace made.
"""

from __future__ import annotations

import dataclasses
import json
import sys
from pathlib import Path

from fgen import judge
from fgen.data.loader import load_seed
from fgen.geom.vec import Direction, Tile
from fgen.layout.model import Layout, Placement
from fgen.sim import lua
from fgen.sim.server import HeadlessServer
from fgen.solve import smelting as sm

N_, E, S, W = Direction.N, Direction.E, Direction.S, Direction.W
ORE, COAL = "iron-ore", "coal"


def build(gd, n: int, variant: str = "plain"):
    """Top belt flows west, bottom belt east, so that a drop from the side (far lane) and
    a drop along the belt (the belt's right lane, measured) both land on the ore lane."""
    ps: list[Placement] = []

    def put(name, x, y, d=N_, **extra):
        q = sm._put(gd, name, Tile(x, y), d)
        ps.append(Placement(q.name, q.position, q.direction, dict(extra)) if extra else q)

    def ins(x, y, d):  # d = the way the item moves
        dx, dy = {N_: (0, -1), E: (1, 0), S: (0, 1), W: (-1, 0)}[d]
        put(
            "inserter",
            x,
            y,
            sm._facing(gd, "inserter", Tile(x - dx, y - dy), Tile(x + dx, y + dy), Tile(x, y)),
        )

    def ug(x, y, d, kind):
        put("underground-belt", x, y, d, type=kind)

    for k in range(n):
        o = 2 + 8 * k
        last = k == n - 1
        # row 0: belt west
        ins(o, 0, E)
        put("stone-furnace", o + 1, 0)
        ins(o + 3, 0, E)
        ug(o + 4, 0, W, "input")
        put("transport-belt", o + 5, 0, W)
        put("transport-belt", o + 6, 0, W)
        if last:
            put("transport-belt", o + 7, 0, W)
        else:
            ug(o + 7, 0, W, "output")
        # row 1
        put("small-electric-pole", o, 1)
        put("small-electric-pole", o + 3, 1)
        ins(o + 4, 1, S)
        ins(o + 5, 1, N_)
        ins(o + 6, 1, N_)
        ins(o + 7, 1, S)
        # rows 2-3
        for u in (0, 2, 4, 6):
            put("stone-furnace", o + u, 2)
        # row 4
        ins(o, 4, N_)
        ins(o + 1, 4, S)
        ins(o + 2, 4, S)
        ins(o + 3, 4, N_)
        put("small-electric-pole", o + 4, 4)
        put("stone-furnace", o + 5, 4)
        put("small-electric-pole", o + 7, 4)
        # row 5: belt east
        if k == 0:
            put("transport-belt", o, 5, E)
        else:
            ug(o, 5, E, "output")
        put("transport-belt", o + 1, 5, E)
        put("transport-belt", o + 2, 5, E)
        ug(o + 3, 5, E, "input")
        ins(o + 4, 5, E)
        ins(o + 7, 5, E)
    r = 2 + 8 * n
    ug(1, 0, W, "output")
    put("transport-belt", 0, 0, W)
    put("small-electric-pole", 1, 4)
    put("transport-belt", 0, 5, E)
    put("transport-belt", 1, 5, E)
    put("transport-belt", r, 0, W)
    put("transport-belt", r + 1, 0, W)
    put("small-electric-pole", r, 1)
    ug(r, 5, E, "output")
    put("transport-belt", r + 1, 5, E)
    two = {"left": COAL, "right": ORE}
    return judge.Submission(
        Layout(ps),
        (judge.InPort(Tile(r + 1, 0), W, two), judge.InPort(Tile(0, 5), E, two)),
        (judge.OutPort(Tile(0, 0), W), judge.OutPort(Tile(r + 1, 5), E)),
        Tile(2, 1),
    )


FURNACES = (
    lua.PRELUDE
    + "local out = {}\n"
    + "local names = {} for k, v in pairs(defines.entity_status) do names[v] = k end\n"
    + "for _, e in pairs(S.find_entities_filtered{name='stone-furnace'}) do\n"
    + "  out[#out + 1] = {x=e.position.x, y=e.position.y, made=e.products_finished, "
    + "status=names[e.status], res=e.get_output_inventory().get_item_count(), "
    + "src=e.get_inventory(defines.inventory.crafter_input).get_item_count(), "
    + "fuel=e.get_fuel_inventory().get_item_count()}\nend\n"
    + lua.emit("out")
)


def main() -> None:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 8
    gd = load_seed()
    task = judge.Task.load(Path("tasks/smelting/1"))
    task = dataclasses.replace(
        task,
        rate=0.3125 * 6 * n,
        warmup_ticks=int(sys.argv[2]) if len(sys.argv) > 2 else 7200,
        sample_ticks=3600,
        samples=4,
    )
    sub = build(gd, n, sys.argv[3] if len(sys.argv) > 3 else "plain")
    with HeadlessServer() as srv:
        res = judge.run(task, sub, srv, gd)
        fur = (
            srv.rcon.lua_json(FURNACES)
            if not res.get("problems") or res.get("rate") is not None
            else []
        )
    keep = (
        "ok",
        "problems",
        "rate",
        "samples",
        "rates",
        "by_item",
        "width",
        "height",
        "area",
        "bbox",
    )
    print(json.dumps({k: res.get(k) for k in keep if k in res}))
    xs = sorted({f["x"] for f in fur})
    x0 = min(xs) if xs else 0
    for f in sorted(fur, key=lambda f: (f["y"], f["x"])):
        print(
            f"  x={f['x'] - x0:5.1f} y={f['y']:6.1f} made={f['made']:5d} out={f['res']:3d} "
            f"src={f['src']:2d} fuel={f['fuel']:2d} {f['status']}"
        )


if __name__ == "__main__":
    main()
