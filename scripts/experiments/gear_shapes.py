"""Experiment 28 (gear shapes): write the layouts of ``28-gear/shape-predictions.jsonl`` as
judge submissions.

``cd fgen-kernel && uv run --extra solver python <this file> ID [OUT.json]`` prints
the layout as a grid; with ``OUT.json`` it also writes the submission. IDs:

* ``pole-R`` (R = 5, 10, 12, 15): pole rows. One layer ``P 0 I M I 1`` up to a lane of
  gears, two layers ``P 0 I M I 2 I M I 0 P`` above; every machine has a feed inserter on
  each of its columns and out inserters on all but its last column, where the out row's
  pole stands. The width is ``machines * size``.
* ``split-15-325``, ``split-15-338``: ``2 I M I 0 I M I 2`` with the middle input belt
  in two halves fed from opposite ends; the top output belt runs down an extra column at
  the east end (an underground pair passes under the east input port) and side-loads onto
  the bottom one, which leaves the box. The feed rows are two rows apart, so their poles
  (in either feed row, each one in place of a feed inserter) are shared. 338 has a gap
  column where the two halves meet, with a pole on the middle row.

Sizes and reaches come from the seed (machine size, pole supply and wire reach,
underground distance); the recipe and the parts from the task.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

from fgen.data.loader import load_seed
from fgen.geom import footprint
from fgen.geom.vec import Direction, Tile
from fgen.layout.model import Placement
from fgen.solve import smelting as sm

TASK = Path(__file__).resolve().parents[2] / "docs/experiments/28-gear"
gd = load_seed()
task = json.loads((TASK / "task.json").read_text())
PARTS = {gd.entity(p).type: p for p in task["parts"]}
MACHINE, BELT, UG, POLE, INS = (
    PARTS[t]
    for t in (
        "assembling-machine",
        "transport-belt",
        "underground-belt",
        "electric-pole",
        "inserter",
    )
)
S = round(footprint.size(gd, MACHINE, Direction.N)[0])
REACH = math.floor(gd.entity(POLE).supply_area_distance)  # tiles each side of a pole
COVER = 2 * REACH + 1
D = {"N": Direction.N, "E": Direction.E, "S": Direction.S, "W": Direction.W}
CH = {"N": "^", "E": ">", "S": "v", "W": "<"}


class Grid:
    def __init__(self) -> None:
        self.c: dict[tuple[int, int], tuple] = {}
        self.ins: list[dict] = []
        self.outs: list[dict] = []
        self.power: list[int] | None = None

    def put(self, x: int, y: int, *spec) -> None:
        if (x, y) in self.c:
            raise ValueError(f"tile ({x}, {y}) taken by {self.c[x, y]}, wanted {spec}")
        self.c[x, y] = spec

    def machine(self, x: int, y: int) -> None:
        for dx in range(S):
            for dy in range(S):
                self.put(x + dx, y + dy, "#" if dx or dy else "M")

    def belt(self, x: int, y: int, d: str) -> None:
        self.put(x, y, "B", d)

    def inserter(self, x: int, y: int, dy: int) -> None:  # moves items along y by dy
        self.put(x, y, "I", dy)

    def pole(self, x: int, y: int) -> None:
        self.put(x, y, "o")
        if self.power is None:
            self.power = [x, y]

    def draw(self) -> str:
        W = 1 + max(x for x, _ in self.c)
        H = 1 + max(y for _, y in self.c)
        rows = []
        for y in range(H):
            s = ""
            for x in range(W):
                v = self.c.get((x, y))
                if v is None:
                    s += "."
                elif v[0] in "M#":
                    s += "#"
                elif v[0] == "B":
                    s += CH[v[1]]
                elif v[0] == "U":
                    s += ("NRDL" if v[2] == "input" else "nrdl")["NESW".index(v[1])]
                elif v[0] == "I":
                    s += "2" if v[1] > 0 else "8"
                else:
                    s += "o"
            rows.append(f"{y:3d} {s}")
        return f"{W} x {H} = {W * H}\n" + "\n".join(rows)

    def submission(self) -> dict:
        ps: list[Placement] = []
        for (x, y), v in sorted(self.c.items()):
            if v[0] == "M":
                p = Placement(
                    MACHINE,
                    footprint.center_for_tile_anchor(gd, MACHINE, Tile(x, y), Direction.N),
                    Direction.N,
                    {"recipe": task["recipe"]},
                )
            elif v[0] == "B":
                p = sm._put(gd, BELT, Tile(x, y), D[v[1]])
            elif v[0] == "U":
                q = sm._put(gd, UG, Tile(x, y), D[v[1]])
                p = Placement(q.name, q.position, q.direction, {"type": v[2]})
            elif v[0] == "I":
                dy = v[1]
                d = sm._facing(gd, INS, Tile(x, y - dy), Tile(x, y + dy), Tile(x, y))
                p = sm._put(gd, INS, Tile(x, y), d)
            elif v[0] == "o":
                p = sm._put(gd, POLE, Tile(x, y))
            else:
                continue
            ps.append(p)
        return {
            "entities": [
                {
                    "name": q.name,
                    "position": [q.position.x, q.position.y],
                    "direction": int(q.direction),
                    **({"extra": q.extra} if q.extra else {}),
                }
                for q in ps
            ],
            "inputs": self.ins,
            "outputs": self.outs,
            "power": self.power,
        }


def pole_cols(lo: int, hi: int) -> list[int]:
    """Columns of poles whose supply covers columns lo..hi."""
    out, c = [], lo + REACH
    while c - REACH <= hi:
        out.append(min(c, hi))
        c += COVER
    return out


def pole_rows(machines: int, layers: int) -> Grid:
    g = Grid()
    W = machines // layers * S
    # layer k: (input belt row, feed row, machine top row, out row, feed dy, out dy)
    if layers == 1:
        specs = [(1, 2, 3, 3 + S, 1, 1)]
        out_belt, pole_ys = 4 + S, [0]
    else:
        specs = [(1, 2, 3, 3 + S, 1, 1), (7 + 2 * S, 6 + 2 * S, 6 + S, 5 + S, -1, -1)]
        out_belt, pole_ys = 4 + S, [0, 8 + 2 * S]
    for py in pole_ys:
        for c in pole_cols(0, W - 1):
            g.pole(c, py)
    for x in range(W):
        g.belt(x, out_belt, "E")
    g.outs.append({"tile": [W - 1, out_belt], "direction": int(Direction.E)})
    for belt_y, feed_y, top, out_y, fdy, ody in specs:
        for x in range(W):
            g.belt(x, belt_y, "E")
            g.inserter(x, feed_y, fdy)
        g.ins.append(
            {"tile": [0, belt_y], "direction": int(Direction.E), "item": task["inputs"][0]}
        )
        for i in range(machines // layers):
            g.machine(i * S, top)
            for dx in range(S - 1):
                g.inserter(i * S + dx, out_y, ody)
            g.pole(i * S + S - 1, out_y)
    return g


def split(gap: bool) -> Grid:
    """2 I M I 0 I M I 2, 16 machines, middle input in two halves (see the docstring)."""
    g = Grid()
    per_row = 8
    half = per_row // 2 * S  # machine columns per half
    gx = half if gap else None
    left = list(range(0, half))
    right = [x + (1 if gap else 0) for x in range(half, 2 * half)]
    X = right[-1] + 1  # the merge column
    A, OUT_T, TOP, FEED_T, MID, FEED_B, BOT, OUT_B, B = (
        0,
        1,
        2,
        2 + S,
        3 + S,
        4 + S,
        5 + S,
        5 + 2 * S,
        6 + 2 * S,
    )
    # feed-row poles: where they stand, no feed inserter
    if gap:
        g.pole(gx, MID)
        cols = pole_cols(0, gx - REACH - 1) + pole_cols(gx + REACH + 1, X - 1)
    else:
        cols = pole_cols(0, X - 1)
    feed_poles = {(c, FEED_T if k % 2 == 0 else FEED_B) for k, c in enumerate(cols)}
    for x, y in sorted(feed_poles):
        g.pole(x, y)
    for k, xs in enumerate((left, right)):
        for i in range(per_row // 2):
            x0 = xs[i * S]
            g.machine(x0, TOP)
            g.machine(x0, BOT)
            for dx in range(S - 1):
                g.inserter(x0 + dx, OUT_T, -1)
                g.inserter(x0 + dx, OUT_B, 1)
            g.pole(x0 + S - 1, OUT_T)
            g.pole(x0 + S - 1, OUT_B)
        for x in xs:
            for fy, dy in ((FEED_T, -1), (FEED_B, 1)):
                if (x, fy) not in feed_poles:
                    g.inserter(x, fy, dy)
            g.belt(x, MID, "E" if k == 0 else "W")
    # the east half's belt starts at the merge column, where its port is
    g.belt(X, MID, "W")
    item = task["inputs"][0]
    g.ins.append({"tile": [0, MID], "direction": int(Direction.E), "item": item})
    g.ins.append({"tile": [X, MID], "direction": int(Direction.W), "item": item})
    for x in range(X):
        g.belt(x, A, "E")
        g.belt(x, B, "E")
    # top output belt down the merge column, under the east input port
    ug = gd.entity(UG).max_distance
    down_in, down_out = MID - 2, MID + 2
    if down_out - down_in > ug:
        raise ValueError("the underground pair cannot pass the input port")
    for y in range(A, down_in):
        g.belt(X, y, "S")
    g.put(X, down_in, "U", "S", "input")
    g.put(X, down_out, "U", "S", "output")
    for y in range(down_out + 1, B):
        g.belt(X, y, "S")
    g.belt(X, B, "E")  # the top belt side-loads onto the bottom one here
    g.outs.append({"tile": [X, B], "direction": int(Direction.E)})
    return g


def build(ident: str) -> Grid:
    if ident.startswith("pole-"):
        rate = float(ident.split("-")[1])
        machines = {5: 5, 10: 10, 12: 12, 15: 16}[int(rate)]
        return pole_rows(machines, 1 if rate <= 7.5 else 2)
    if ident == "split-15-325":
        return split(gap=False)
    if ident == "split-15-338":
        return split(gap=True)
    raise SystemExit(f"unknown id {ident}")


def main() -> None:
    g = build(sys.argv[1])
    print(g.draw())
    if len(sys.argv) > 2:
        Path(sys.argv[2]).write_text(json.dumps(g.submission()))


if __name__ == "__main__":
    main()
