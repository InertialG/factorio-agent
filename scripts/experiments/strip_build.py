"""Experiment 28: tile a unit printed by ``unit_density.py --show`` into a strip, patch
its ends, and run it through the judge of ``fgen-kernel``.

``cd fgen-kernel && uv run --extra solver python <this file> UNIT.txt K SPEC.json
[--draw]``

``UNIT.txt``: the JSON line, the grid and the ``lanes:`` line of one window.  ``SPEC.json``:
``{"task": DIR, "machine": NAME, "recipe": NAME or null, "remove": [[x, y], ...],
"add": [{"name": ..., "tile": [x, y], "direction": "E", "type": "input"}, ...],
"inputs": [...], "outputs": [...], "power": [x, y], "warmup": ticks, "mirror": bool}``;
with ``"auto": {"items": {LETTER: ITEM}, "product": LETTER}`` the ends and the ports are
made by :func:`auto_ends` instead
(``mirror``: the patched strip and its mirror image side by side, ports doubled); tiles are those
of the tiled strip before patching (period k starts at x = k * P).  ``--draw`` prints the
patched strip and stops.
"""

from __future__ import annotations

import dataclasses
import json
import re
import sys
from pathlib import Path

from fgen import judge
from fgen.data.loader import load_seed
from fgen.geom.vec import Direction, Tile, Vec2
from fgen.layout.model import Layout, Placement
from fgen.sim import lua
from fgen.sim.server import HeadlessServer
from fgen.solve import smelting as sm

DIR = {"N": Direction.N, "E": Direction.E, "S": Direction.S, "W": Direction.W}
STEP = {"N": (0, -1), "E": (1, 0), "S": (0, 1), "W": (-1, 0)}
LEFT = {"N": "W", "W": "S", "S": "E", "E": "N"}
RIGHT = {v: k for k, v in LEFT.items()}


def parse(path: Path):
    return parse_lines(path.read_text().splitlines())


def parse_lines(lines):
    head = json.loads(next(ln for ln in lines if ln.startswith("{")))
    grid = [ln[3:] for ln in lines if ln.startswith("   ") and not ln.startswith("   lanes")]
    legend = re.findall(
        r"\((\d+), (\d+)\)([A-Z])([NESW]):(\w*)", next(ln for ln in lines if "lanes:" in ln)
    )
    return head["P"], head["H"], grid, [(int(x), int(y), k, d, ln) for x, y, k, d, ln in legend]


def cells(P, H, grid, legend, K):
    """tile -> description, for K periods."""
    out: dict[tuple[int, int], dict] = {}
    for k in range(K):
        o = k * P
        for y in range(H):
            for x in range(P):
                ch = grid[y][x]
                if ch == "o":
                    out[o + x, y] = {"name": "small-electric-pole"}
                elif ch in "8642abce":
                    i = "8642abce".index(ch)
                    out[o + x, y] = {
                        "name": "inserter" if i < 4 else "long-handed-inserter",
                        "move": "NESW"[i % 4],
                        "reach": 1 if i < 4 else 2,
                    }
        for x, y, kind, d, ln in legend:
            if kind == "M":
                out[o + x, y] = {"name": "MACHINE"}
            elif kind == "B":
                out[o + x, y] = {"name": "transport-belt", "direction": d, "lanes": ln}
            elif kind in "IO":
                out[o + x, y] = {
                    "name": "underground-belt",
                    "direction": d,
                    "type": "input" if kind == "I" else "output",
                    "lanes": ln,
                }
            elif kind in "ST":
                side = LEFT[d] if kind == "S" else RIGHT[d]
                out[o + x, y] = {
                    "name": "splitter",
                    "direction": d,
                    "other": (o + x + STEP[side][0], y + STEP[side][1]),
                    "lanes": ln,
                }
    return out


def auto_ends(P, H, grid, legend, K, items, product, pure=False, F=1, wired=True):
    """K body periods, ended where their lines cross the two outer seams.

    A crossing is read off the periodic unit: a piece on the seam column that flows
    across it on the surface, or an underground pair whose tunnel passes under it.  A
    line that flows in and brings an input gets an input port, a line that flows out and
    carries the product an output port; the port is the crossing belt itself, or a belt
    added outside it (after the tunnel's missing partner, placed where the next period
    would have it).  Crossings of other lines are left as dead ends, an unpaired
    underground piece there becoming a plain belt.  Lines may change rows inside the
    period: only the seam is looked at.  ``items`` maps lane letters to item names.
    ``F`` is the machine's side: a machine may stick out past the last seam.  Inserters
    and machines of the two end periods that no pole reaches (their pole stood where an
    end piece now is, or belongs to a machine that is not there) are left out; in the
    periods between nothing is removed, so a unit whose own power fails is still refused.
    Inserters with nothing to pick from or drop on are left out as well.
    Returns (cells, inputs, outputs, power tile)."""
    UG = load_seed().entity("underground-belt").max_distance
    unit = {(x, y): (kind, d, ln) for x, y, kind, d, ln in legend if kind != "M"}
    cs = cells(P, H, grid, legend, K)
    W = K * P

    def partner_gap(x, y, d):  # tiles from an underground piece to its partner ahead
        for j in range(1, UG + 1):
            q = unit.get(((x + j * STEP[d][0]) % P, y))
            if q and q[0] in "IO" and q[1] in "EW":
                return j
        raise SystemExit(f"underground piece at ({x}, {y}) has no partner")

    # crossings of a seam: (y, d, ln, x before the seam, x after it, tiles between, tunnel?)
    cross = []
    for (x, y), (kind, d, ln) in unit.items():
        if d not in "EW" or kind in "XY":
            continue
        s = STEP[d][0]
        if kind == "I":
            j = partner_gap(x, y, d)
            if not 0 <= x + j * s < P:
                cross.append((y, d, ln, x, (x + j * s) % P, j, True))
        elif x == (P - 1 if d == "E" else 0):
            cross.append((y, d, ln, x, (x + s) % P, 1, False))
    added: dict[tuple[int, int], dict] = {}
    ends = []  # (tile, d, ln, side, role)
    own = set()  # the body's last pieces of the lines that get a port

    solid = set()  # every tile something of the body stands on
    for (x, y), c in cs.items():
        size = F if c["name"] == "MACHINE" else 1
        solid |= {(x + i, y + j) for i in range(size) for j in range(size)}
        if "other" in c:
            solid.add(c["other"])

    # tiles in front of the body's belts, underground exits and splitters that the body
    # itself does not cover: a dead end there would feed whatever end piece stood on it
    fed = {}
    for (x, y), c in cs.items():
        if c["name"] == "transport-belt" or c.get("type") == "output" or "other" in c:
            dx, dy = STEP[c["direction"]]
            for sx, sy in [(x, y)] + ([c["other"]] if "other" in c else []):
                if (sx + dx, sy + dy) not in solid:
                    fed[sx + dx, sy + dy] = (sx, sy)

    def put(t, c):
        if t in solid or t in added:
            raise SystemExit(f"end piece at {t} lands on something")
        added[t] = c

    def roles(d, ln):
        brings = ln[0] == ln[1] and ln[0] in items if pure else any(ch in items for ch in ln)
        return brings, product in ln

    # a side with both an input and an output: the judge's fixtures need the two ports
    # on different edges, so the output is led round the corner to the top or the bottom
    shared = {
        side
        for side in ("left", "right")
        if {
            (side == "left") == (d == "E")
            for _, d, ln, *_ in cross
            if roles(d, ln)[0 if (side == "left") == (d == "E") else 1]
        }
        == {True, False}
    }
    for y, d, ln, xa, xb, gap, tunnel in cross:
        brings = ln[0] == ln[1] and ln[0] in items if pure else any(ch in items for ch in ln)
        carries = product in ln
        s = STEP[d][0]
        for side in ("left", "right"):
            inflow = (side == "left") == (d == "E")
            # the body's own piece at this seam, and where the missing one would stand
            if inflow:
                mine = (xb + (0 if side == "left" else W - P), y)
                gone = (mine[0] - s * gap, y)
            else:
                mine = (xa + (W - P if side == "right" else 0), y)
                gone = (mine[0] + s * gap, y)
            wanted = brings if inflow else carries
            if not wanted:
                if tunnel:  # an unpaired piece would be re-paired by the game: left out
                    del cs[mine]  # (a plain belt in its place would feed what is ahead)
                    solid.discard(mine)
                    fed = {t: src for t, src in fed.items() if src != mine}
                continue
            own.add(mine)
            if tunnel:
                put(
                    gone,
                    {
                        "name": "underground-belt",
                        "direction": d,
                        "type": "input" if inflow else "output",
                        "lanes": ln,
                    },
                )
                port = (gone[0] - s if inflow else gone[0] + s, y)
                put(port, {"name": "transport-belt", "direction": d, "lanes": ln})
            elif cs[mine] == {"name": "transport-belt", "direction": d, "lanes": ln} and (
                inflow or side not in shared
            ):
                port = mine  # a plain belt along the line can be the port itself
            else:
                port = gone
                put(port, {"name": "transport-belt", "direction": d, "lanes": ln})
            ends.append((port, d, ln, side, "in" if inflow else "out"))
    # poles of the neighbouring periods that the body's edge relies on
    reach = int(load_seed().entity("small-electric-pole").supply_area_distance)
    near = [
        (o + x, y)
        for o in (-P, W)
        for y in range(H)
        for x in range(P)
        if grid[y][x] == "o" and -reach <= o + x < W + F - 1 + reach
    ]
    body_right = max(x + (F if c["name"] == "MACHINE" else 1) - 1 for (x, _), c in cs.items())
    # on a shared side the inputs run a few columns further out than everything else
    # (the judge's fixtures of an input and of a turned output need room at the corner)
    left_edge = min([0] + [t[0] for t in list(added) + near]) - 4 * ("left" in shared)
    right_edge = max([body_right] + [t[0] for t in list(added) + near]) + 4 * ("right" in shared)
    ins_, outs = [], []
    fed_in = set()  # sides whose input was led in from the top or the bottom

    def free(t):
        return t not in solid and t not in added and t not in fed

    for (x, y), d, ln, side, role in sorted(ends, key=lambda e: e[4]):  # inputs first
        edge = left_edge if side == "left" else right_edge
        step = -1 if side == "left" else 1
        if role == "out" and side in shared and side not in fed_in:
            # turns in a column of its own inside the inputs' edge: the nearest one from
            # which the way to the top or to the bottom is free
            def clear(t, me=(x, y)):  # free, and no dead end of another line points at it
                return t not in solid and t not in added and fed.get(t, me) == me

            found = None
            for col in range(x, edge, step):
                lead = [(fx, y) for fx in range(x + step, col + step, step)]
                if not all(clear(t) for t in lead):
                    break
                for turn, rows in (("N", range(y - 1, -1, -1)), ("S", range(y + 1, H))):
                    if all(clear((col, r)) for r in rows):
                        found = (col, lead, turn, list(rows), None)
                        break
                if found:
                    break
            if not found:  # under the rows in the way, to a row outside the strip
                tunnels = {
                    t[0]
                    for t, c in added.items()
                    if c["name"] == "underground-belt" and c["direction"] in "NS"
                }
                for col in range(x, edge, step):
                    lead = [(fx, y) for fx in range(x + step, col + step, step)]
                    if not all(clear(t) for t in lead):
                        break
                    for turn, near_row, far_row in (("N", y - 1, -1), ("S", y + 1, H)):
                        if (
                            col not in tunnels
                            and 0 <= near_row < H
                            and clear((col, near_row))
                            and abs(far_row - near_row) <= UG
                        ):
                            found = (col, lead, turn, [], (near_row, far_row))
                            break
                    if found:
                        break
            if not found:
                raise SystemExit(f"output at ({x}, {y}): no free way round the corner")
            col, lead, turn, rows, tunnel_rows = found
            for t in lead:
                put(t, {"name": "transport-belt", "direction": d, "lanes": ln})
            added[col, y]["direction"] = turn
            for r in rows:
                put((col, r), {"name": "transport-belt", "direction": turn, "lanes": ln})
            last = rows[-1] if rows else y
            if tunnel_rows:
                near_row, far_row = tunnel_rows
                for r, kind in ((near_row, "input"), (far_row, "output")):
                    piece = {"name": "underground-belt", "direction": turn, "type": kind}
                    put((col, r), {**piece, "lanes": ln})
                last = far_row + STEP[turn][1]
                put((col, last), {"name": "transport-belt", "direction": turn, "lanes": ln})
            outs.append({"tile": [col, last], "direction": turn})
            continue
        straight = [(fx, y) for fx in range(x + step, edge + step, step)]
        if role == "in":
            lanes = {
                k: items[ch] for k, ch in zip(("left", "right"), ln, strict=True) if ch in items
            }
            behind = {**{t: cs[t] for t in solid if t in cs}, **added}.get((x + step, y), {})
            if not all(free(t) for t in straight) and behind.get("direction") != d:
                # another line's end stands on the row (a tunnel surfacing under the
                # input's way out): the input comes down or up its port's own column
                # instead, and that side's outputs keep the row
                for turn, rows in (
                    ("S", list(range(y - 1, -1, -1)) or [-1]),
                    ("N", list(range(y + 1, H)) or [H]),
                ):
                    if all(free((x, r)) for r in rows):
                        for r in rows:
                            put((x, r), {"name": "transport-belt", "direction": turn, "lanes": ln})
                        ins_.append({"tile": [x, rows[-1]], "direction": turn, "lanes": lanes})
                        fed_in.add(side)
                        break
                else:
                    raise SystemExit(f"input at ({x}, {y}): no free way in")
                continue
        for t in straight:
            put(t, {"name": "transport-belt", "direction": d, "lanes": ln})
        if role == "in":
            ins_.append({"tile": [edge, y], "direction": d, "lanes": lanes})
        else:
            outs.append({"tile": [edge, y], "direction": d})
    ghost = {}
    for (x, y), c in cells(P, H, grid, legend, K + 2).items():
        size = F if c["name"] == "MACHINE" else 1
        for i in range(size):
            for j in range(size):
                ghost[x - P + i, y + j] = c
        if "other" in c:
            ghost[c["other"][0] - P, c["other"][1]] = c

    def periodic(t):  # the end piece is what the next period has on its tile
        key = ("name", "direction", "type")
        return t in added and t in ghost and all(added[t].get(k) == ghost[t].get(k) for k in key)

    def stands(t):
        return t in solid or periodic(t)

    for t in added:  # a dead end that feeds an end piece the body does not have
        if t in fed and fed[t] not in own and not periodic(t):
            raise SystemExit(f"dead end at {fed[t]} feeds the end piece at {t}")
    cs.update(added)
    for t in near:
        if t not in cs and t not in solid:
            cs[t] = {"name": "small-electric-pole"}
    # an inserter of an end period whose pickup or drop tile is empty (its machine or belt
    # belongs to the period that is not there) would move items over the bare ground
    # (or onto an end piece that is not what the next period has there: an iron inserter
    # feeding the missing period's machine would drop its plates on an output belt)
    for (x, y), c in list(cs.items()):
        if c["name"].endswith("inserter"):
            dx, dy = STEP[c["move"]]
            r = c["reach"]
            if not stands((x - r * dx, y - r * dy)) or not stands((x + r * dx, y + r * dy)):
                del cs[x, y]
    poles = [t for t, c in cs.items() if c["name"] == "small-electric-pole"]
    for (x, y), c in list(cs.items()):
        size = F if c["name"] == "MACHINE" else 1
        if not ((c["name"] == "MACHINE" and wired) or c["name"].endswith("inserter")):
            continue
        lit = any(
            x - reach <= px <= x + size - 1 + reach and y - reach <= py <= y + size - 1 + reach
            for px, py in poles
        )
        if not lit and not P <= x < W - P:
            del cs[x, y]
    power = min(t for t, c in cs.items() if c["name"] == "small-electric-pole")
    return cs, ins_, outs, list(power)


def placements(gd, cs, machine, recipe):
    ps = []
    for (x, y), c in sorted(cs.items()):
        n = c["name"]
        if n == "MACHINE":
            q = sm._put(gd, machine, Tile(x, y))
            ps.append(
                Placement(q.name, q.position, q.direction, {"recipe": recipe}) if recipe else q
            )
        elif n.endswith("inserter"):
            dx, dy = STEP[c["move"]]
            r = c["reach"]
            d = sm._facing(
                gd, n, Tile(x - r * dx, y - r * dy), Tile(x + r * dx, y + r * dy), Tile(x, y)
            )
            ps.append(sm._put(gd, n, Tile(x, y), d))
        elif n == "splitter":
            ox, oy = c["other"]
            ps.append(
                Placement(
                    "splitter",
                    Vec2((x + ox) / 2 + 0.5, (y + oy) / 2 + 0.5),
                    DIR[c["direction"]],
                    dict(c.get("extra", {})),
                )
            )
        elif n == "underground-belt":
            q = sm._put(gd, n, Tile(x, y), DIR[c["direction"]])
            ps.append(Placement(q.name, q.position, q.direction, {"type": c["type"]}))
        else:
            ps.append(sm._put(gd, n, Tile(x, y), DIR[c.get("direction", "N")]))
    return ps


def draw(gd, cs, machine):
    box = gd.entity(machine).collision_box
    F = round(box[1][0] - box[0][0] + 0.6)
    g: dict[tuple[int, int], str] = {}
    for (x, y), c in cs.items():
        n = c["name"]
        if n == "MACHINE":
            for dx in range(F):
                for dy in range(F):
                    g[x + dx, y + dy] = "#"
        elif n.endswith("pole"):
            g[x, y] = "o"
        elif n.endswith("inserter"):
            g[x, y] = ("8642" if c["reach"] == 1 else "abce")["NESW".index(c["move"])]
        elif n == "transport-belt":
            g[x, y] = "^>v<"["NESW".index(c["direction"])]
        elif n == "underground-belt":
            g[x, y] = ("NRDL" if c["type"] == "input" else "nrdl")["NESW".index(c["direction"])]
        elif n == "splitter":
            g[x, y] = "%"
            g[c["other"]] = "+"
    xs = [x for x, _ in g]
    ys = [y for _, y in g]
    print("x from", min(xs), "to", max(xs), "; y from", min(ys), "to", max(ys))
    print("     " + "".join(str(x % 10) for x in range(min(xs), max(xs) + 1)))
    for y in range(min(ys), max(ys) + 1):
        print(f"{y:4d} " + "".join(g.get((x, y), ".") for x in range(min(xs), max(xs) + 1)))


MADE = (
    lua.PRELUDE
    + "local out = {}\n"
    + "local names = {} for k, v in pairs(defines.entity_status) do names[v] = k end\n"
    + "for _, e in pairs(S.find_entities_filtered{type={'assembling-machine', 'furnace'}}) do\n"
    + "  out[#out + 1] = {x=e.position.x, y=e.position.y, made=e.products_finished, "
    + "status=names[e.status]}\nend\n"
    + lua.emit("out")
)


def main() -> None:
    unit, K, spec = Path(sys.argv[1]), int(sys.argv[2]), json.loads(Path(sys.argv[3]).read_text())
    out = run(parse(unit), K, spec, "--draw" in sys.argv)
    if out is None:
        return
    res, made, top = out
    keep = ("ok", "problems", "rate", "samples", "by_item", "width", "height", "area")
    print(json.dumps({k: res.get(k) for k in keep if k in res}))
    P = parse(unit)[0]
    if "auto" in spec and made:  # machines of the inner periods, against full rate
        inner = [f for f in made if P <= f["x"] < (K - 1) * P]
        good = sum(1 for f in inner if f["made"] >= 0.97 * top)
        print(f"inner machines at full rate: {good} of {len(inner)} (full = {top} made)")
    for f in sorted(made, key=lambda f: (f["y"], f["x"])):
        print(f"  x={f['x']:6.1f} y={f['y']:5.1f} made={f['made']:6d} {f['status']}")


def run(unit, K, spec, draw_only=False, quiet=False):
    """Build K periods of a parsed unit as ``spec`` says and measure it.  Returns the
    judge's result, the machines (position, products made, status) and the number a
    machine at full rate would have made; None after ``draw_only``."""
    spec = dict(spec)
    gd = load_seed()
    P, H, grid, legend = unit
    cs = cells(P, H, grid, legend, K)
    if "auto" in spec:
        cs, spec["inputs"], spec["outputs"], spec["power"] = auto_ends(
            P,
            H,
            grid,
            legend,
            K,
            spec["auto"]["items"],
            spec["auto"]["product"],
            spec["auto"].get("pure", False),
            round(gd.entity(spec["machine"]).collision_box[1][0] * 2 + 0.6),
            gd.entity(spec["machine"]).energy_source.type == "electric",
        )
    for x, y in spec.get("remove", []):
        cs.pop((x, y), None)
    for a in spec.get("add", []):
        c = {k: v for k, v in a.items() if k != "tile"}
        if "other" in c:
            c["other"] = tuple(c["other"])
        cs[tuple(a["tile"])] = c
    ports_in, ports_out = list(spec["inputs"]), list(spec["outputs"])
    if spec.get("mirror"):  # add the mirror image to the west, then shift everything east
        box = gd.entity(spec["machine"]).collision_box
        F = round(box[1][0] - box[0][0] + 0.6)
        flip = {"E": "W", "W": "E", "N": "N", "S": "S"}
        wd = max(x + (F if c["name"] == "MACHINE" else 1) for (x, _), c in cs.items())
        both: dict[tuple[int, int], dict] = {}
        for (x, y), c in cs.items():
            both[x + wd, y] = {
                **c,
                **({"other": (c["other"][0] + wd, c["other"][1])} if "other" in c else {}),
            }
            m = dict(c)
            for key in ("direction", "move"):
                if key in m:
                    m[key] = flip[m[key]]
            if "other" in m:
                m["other"] = (wd - 1 - m["other"][0], m["other"][1])
            both[wd - (F if c["name"] == "MACHINE" else 1) - x, y] = m
        cs = both

        def twin(p):
            q = dict(p)
            q["tile"] = [wd - 1 - p["tile"][0], p["tile"][1]]
            q["direction"] = flip[p["direction"]]
            if "lanes" in p:
                q["lanes"] = {"left": p["lanes"].get("right"), "right": p["lanes"].get("left")}
                q["lanes"] = {k: v for k, v in q["lanes"].items() if v}
            return q

        def east(p):
            return {**p, "tile": [p["tile"][0] + wd, p["tile"][1]]}

        ports_in = [east(p) for p in ports_in] + [twin(p) for p in ports_in]
        ports_out = [east(p) for p in ports_out] + [twin(p) for p in ports_out]
        spec["power"] = [spec["power"][0] + wd, spec["power"][1]]
    if draw_only:
        draw(gd, cs, spec["machine"])
        return None
    ps = placements(gd, cs, spec["machine"], spec.get("recipe"))

    def port(p):
        q = {"tile": p["tile"], "direction": int(DIR[p["direction"]])}
        if "item" in p:
            q["item"] = p["item"]
        if "lanes" in p:
            q["lanes"] = p["lanes"]
        return q

    base = judge.Submission(Layout(ps), (), (), None)
    sub = judge.Submission.from_json(
        {
            "entities": base.to_json()["entities"],
            "inputs": [port(p) for p in ports_in],
            "outputs": [port(p) for p in ports_out],
            "power": spec["power"],
        }
    )
    task = judge.Task.load(Path(spec["task"]))
    if "warmup" in spec:
        task = dataclasses.replace(task, warmup_ticks=spec["warmup"])
    if "samples" in spec:
        task = dataclasses.replace(task, samples=spec["samples"])
    if "rate" in spec:
        task = dataclasses.replace(task, rate=spec["rate"])
    if "auto" in spec:  # the unit is under test, not the task's port rule
        task = dataclasses.replace(task, port_cap=False, belt_cap=False)
    same = Layout.same_as

    def same_as(self, other, gd):  # say what differs when the game built something else
        ok = same(self, other, gd)
        if not ok:

            def key(q):
                return (
                    q.name,
                    q.position.x,
                    q.position.y,
                    int(q.direction),
                    str(sorted((k, v) for k, v in q.extra.items() if (k, v) != ("type", "input"))),
                )

            a, b = {key(q) for q in self.placements}, {key(q) for q in other.placements}
            print("in the game only:", sorted(a - b)[:12])
            print("submitted only:", sorted(b - a)[:12], flush=True)
        return ok

    Layout.same_as = same_as
    try:
        static = judge.check(task, sub, gd)
        if not quiet:
            print("static:", static, flush=True)
        with HeadlessServer() as srv:
            res = judge.run(task, sub, srv, gd)
            made = srv.rcon.lua_json(MADE) if res.get("rate") is not None else []
    finally:
        Layout.same_as = same
    top = max((f["made"] for f in made), default=0)
    if spec.get("recipe"):  # against the recipe's own rate over the whole run
        from fgen.gen import throughput as tp

        ticks = task.warmup_ticks + task.samples * task.sample_ticks
        per = tp.machine_rate(gd, spec["recipe"], spec["machine"])
        top = max(top, round(per * ticks / gd.constant("ticks_per_second")))
    return res, made, top


if __name__ == "__main__":
    main()
