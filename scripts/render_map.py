"""Render a world snapshot as a PNG (plan-phase16: holo cannot look at the server).

    uv run python scripts/render_map.py WORLD OUT.png [--area X0,Y0,X1,Y1] [--scale N]

Runs the ``map`` query (config/queries/map.lua) on the latest snapshot -- a throwaway
instance, never the live world -- and draws: water, ore, then entities by type, with a
grid line every 32 tiles (thicker through 0). Pure standard library (zlib PNG)."""

from __future__ import annotations

import argparse
import struct
import sys
import zlib
from pathlib import Path

from fgen.world import query as wq
from fgen.world.state import World

ORE = {
    "iron-ore": (104, 132, 150),
    "copper-ore": (196, 112, 64),
    "coal": (40, 40, 40),
    "stone": (176, 156, 112),
    "uranium-ore": (90, 200, 40),
    "crude-oil": (160, 40, 160),
}
TYPE = {
    "transport-belt": (230, 190, 30),
    "underground-belt": (200, 160, 20),
    "splitter": (255, 220, 60),
    "inserter": (90, 200, 230),
    "electric-pole": (150, 90, 30),
    "furnace": (220, 90, 50),
    "assembling-machine": (60, 120, 220),
    "mining-drill": (40, 160, 160),
    "lab": (220, 120, 220),
    "boiler": (200, 60, 60),
    "generator": (240, 240, 240),
    "offshore-pump": (40, 220, 220),
    "pipe": (120, 120, 200),
    "pipe-to-ground": (120, 120, 200),
    "container": (160, 120, 60),
    "straight-rail": (90, 90, 90),
    "train-stop": (255, 40, 40),
    "locomotive": (255, 130, 0),
    "cargo-wagon": (255, 170, 60),
}
SKIP = {"tree", "simple-entity", "character", "corpse", "item-entity", "fish", "cliff"}
GROUND, WATER, OTHER, GRID, AXIS = (
    (34, 52, 30),
    (30, 70, 140),
    (200, 200, 200),
    (60, 76, 56),
    (100, 116, 96),
)


def png(path: Path, w: int, h: int, px: bytearray) -> None:
    raw = b"".join(b"\x00" + bytes(px[y * w * 3 : (y + 1) * w * 3]) for y in range(h))

    def chunk(tag: bytes, data: bytes) -> bytes:
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("world")
    ap.add_argument("out")
    ap.add_argument("--area", default="-160,-160,160,160")
    ap.add_argument("--scale", type=int, default=3)
    a = ap.parse_args()
    x0, y0, x1, y1 = (int(v) for v in a.area.split(","))
    w = World(a.world)
    q = wq.resolve("map", w)
    area = {"area": [[x0, y0], [x1, y1]]}
    res = wq.run(wq.latest_snapshot(w), [q], area, world=w, max_bytes=1 << 30)
    ans = res.answers[0]
    if ans.error:
        print(f"error: {ans.error}", file=sys.stderr)
        return 1
    m = ans.result
    s = a.scale
    W, H = (x1 - x0) * s, (y1 - y0) * s
    px = bytearray(GROUND * (W * H))

    def fill(tx0: float, ty0: float, tx1: float, ty1: float, c: tuple[int, int, int]) -> None:
        ax0, ay0 = max(0, int((tx0 - x0) * s)), max(0, int((ty0 - y0) * s))
        ax1, ay1 = min(W, round((tx1 - x0) * s)), min(H, round((ty1 - y0) * s))
        row = bytes(c) * max(0, ax1 - ax0)
        for y in range(ay0, ay1):
            i = (y * W + ax0) * 3
            px[i : i + len(row)] = row

    for gx in range((x0 // 32) * 32, x1 + 1, 32):
        fill(gx, y0, gx + 1 / s, y1, AXIS if gx == 0 else GRID)
    for gy in range((y0 // 32) * 32, y1 + 1, 32):
        fill(x0, gy, x1, gy + 1 / s, AXIS if gy == 0 else GRID)
    for x, y in m["water"]:
        fill(x, y, x + 1, y + 1, WATER)
    for name, x, y in m["resources"]:
        fill(x - 0.5, y - 0.5, x + 0.5, y + 0.5, ORE.get(name, OTHER))
    for typ, name, ex0, ey0, ex1, ey1 in m["entities"]:
        if typ in SKIP:
            continue
        c = TYPE.get(name) or TYPE.get(typ) or OTHER
        fill(ex0 + 0.1, ey0 + 0.1, ex1 - 0.1, ey1 - 0.1, c)
    png(Path(a.out), W, H, px)
    print(f"wrote {a.out} ({W}x{H}, area {x0},{y0}..{x1},{y1}, {s} px/tile)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
