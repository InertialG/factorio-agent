"""Gear 15/s, the 24 x 13 shape (input belts top and bottom, one shared output belt in the
middle), screened by the frozen flow model v4 before any game run.

``cd fgen-kernel && uv run --extra solver python <this file> CMD``:

* ``screen OUT.jsonl`` builds every candidate of the family (below), runs the judge's rule
  check (no game) and flow model v4 (tag ``flow-model-v4``, not changed here) on each, and
  writes one line per candidate: parameters, rule problems, LP rate, hazards, flags.
* ``show ID [SUB.json]`` prints a candidate as a grid and optionally writes the submission.

Rows (y): 0 input belt, 1 feed row, 2-4 machines, 5 out row, 6 output belt (shared: the top
row's out inserters drop on its south lane, the bottom row's on its north lane), 7 out row,
8-10 machines, 11 feed row, 12 input belt. Eight machines per row, width = 8 x machine size.

The family's knobs: the direction of each input belt and of the output belt; where the poles
stand in each feed row (a pole only reaches its own feed row: the next inserter row is four
rows away); where the poles stand in the two out rows (a pole there reaches both: they are two
rows apart); which feed cells are left empty. Every cell of an inserter row that holds no pole
and is not left empty gets an inserter. Sizes and reaches come from the seed (via
``gear_shapes``), the inserter rates and lane rules from the flow model's rule file.
"""

from __future__ import annotations

import itertools
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import flow_model_v4 as fm
import gear_shapes as gs
from fgen.judge import Submission, Task, check

S, REACH, COVER = gs.S, gs.REACH, gs.COVER
PER_ROW = 8
W = PER_ROW * S
Y = {"in_t": 0, "feed_t": 1, "mach_t": 2, "out_t": 2 + S, "out": 3 + S, "out_b": 4 + S}
Y.update(mach_b=5 + S, feed_b=5 + 2 * S, in_b=6 + 2 * S)


def build(p: dict) -> gs.Grid:
    """p: top / bot / out directions ('E' or 'W'), feed_t / feed_b pole columns,
    out_poles [[col, 't' or 'b'], ...], holes_t / holes_b feed columns left empty."""
    g = gs.Grid()
    # poles first, so the power anchor is a pole in the top feed row
    for c in p["feed_t"]:
        g.pole(c, Y["feed_t"])
    for c in p["feed_b"]:
        g.pole(c, Y["feed_b"])
    outp = {(c, Y["out_t"] if r == "t" else Y["out_b"]) for c, r in p["out_poles"]}
    for c, y in sorted(outp):
        g.pole(c, y)
    for i in range(PER_ROW):
        g.machine(i * S, Y["mach_t"])
        g.machine(i * S, Y["mach_b"])
    for x in range(W):
        if x not in p["feed_t"] and x not in p.get("holes_t", []):
            g.inserter(x, Y["feed_t"], 1)
        if x not in p["feed_b"] and x not in p.get("holes_b", []):
            g.inserter(x, Y["feed_b"], -1)
        if (x, Y["out_t"]) not in outp:
            g.inserter(x, Y["out_t"], 1)
        if (x, Y["out_b"]) not in outp:
            g.inserter(x, Y["out_b"], -1)
        g.belt(x, Y["in_t"], p["top"])
        g.belt(x, Y["in_b"], p["bot"])
        g.belt(x, Y["out"], p["out"])
    item = gs.task["inputs"][0]
    for key, y in (("top", Y["in_t"]), ("bot", Y["in_b"])):
        x = 0 if p[key] == "E" else W - 1
        g.ins.append({"tile": [x, y], "direction": int(gs.D[p[key]]), "item": item})
    x = W - 1 if p["out"] == "E" else 0
    g.outs.append({"tile": [x, Y["out"]], "direction": int(gs.D[p["out"]])})
    return g


def build_mid(p: dict) -> gs.Grid:
    """The 'mid' family: 325's rows (out belt, out row, machines, feed row, input belt in two
    halves, feed row, machines, out row, out belt) without its merge column. The halves meet
    at column c with a gap; the top out belt runs from both ends to c, turns south there and
    goes down column c: under the top machines (underground pair, out row to feed row), over
    the gap, under the bottom machines (feed row to out row), and side-loads onto the bottom
    out belt, which leaves the box. p: c, feed_poles [[col, 't' or 'b'], ...] (a pole in either
    feed row reaches both), out_t / out_b pole columns, out ('E' or 'W': where the bottom out
    belt leaves), holes [[col, 't'|'b'], ...] feed cells left empty."""
    g = gs.Grid()
    c = p["c"]
    A, OT, MT, FT, MID, FB, MB, OB, B = 0, 1, 2, 2 + S, 3 + S, 4 + S, 5 + S, 5 + 2 * S, 6 + 2 * S
    fp = {(x, FT if r == "t" else FB) for x, r in p["feed_poles"]}
    for x, y in sorted(fp):
        g.pole(x, y)
    for x in p["out_t"]:
        g.pole(x, OT)
    for x in p["out_b"]:
        g.pole(x, OB)
    holes = {(x, FT if r == "t" else FB) for x, r in p.get("holes", [])}
    for i in range(PER_ROW):
        g.machine(i * S, MT)
        g.machine(i * S, MB)
    for x in range(W):
        if x == c:
            continue
        for y, dy in ((FT, -1), (FB, 1)):
            if (x, y) not in fp and (x, y) not in holes:
                g.inserter(x, y, dy)
        if x not in p["out_t"]:
            g.inserter(x, OT, -1)
        if x not in p["out_b"]:
            g.inserter(x, OB, 1)
        g.belt(x, A, "E" if x < c else "W")
        g.belt(x, B, p["out"])
        # input halves; each end tile turns south into a feed inserter (a dead end), so it
        # does not side-load onto the column
        if x == c - 1 or x == c + 1:
            g.belt(x, MID, "S")
        else:
            g.belt(x, MID, "E" if x < c else "W")
    g.belt(c, A, "S")
    g.put(c, OT, "U", "S", "input")
    g.put(c, FT, "U", "S", "output")
    g.belt(c, MID, "S")
    g.put(c, FB, "U", "S", "input")
    g.put(c, OB, "U", "S", "output")
    g.belt(c, B, p["out"])
    item = gs.task["inputs"][0]
    g.ins.append({"tile": [0, MID], "direction": int(gs.D["E"]), "item": item})
    g.ins.append({"tile": [W - 1, MID], "direction": int(gs.D["W"]), "item": item})
    x = W - 1 if p["out"] == "E" else 0
    g.outs.append({"tile": [x, B], "direction": int(gs.D[p["out"]])})
    return g


def pole_sets(n: int, skip: int | None = None) -> list[tuple[int, ...]]:
    """Every set of n columns whose supply covers columns 0..W-1 of their row."""
    out = []
    for cs in itertools.combinations([x for x in range(W) if x != skip], n):
        if cs[0] - REACH > 0 or cs[-1] + REACH < W - 1:
            continue
        if all(b - a <= COVER for a, b in itertools.pairwise(cs)):
            out.append(cs)
    return out


TASK_DIR = gs.TASK
task = Task.load(TASK_DIR, None)


def evaluate(p: dict) -> dict:
    g = build_mid(p) if "c" in p else build(p)
    sub = Submission.from_json(json.loads(json.dumps(g.submission())))
    bad = check(task, sub, gs.gd)
    row = {"p": p, "problems": bad}
    if bad:
        return row
    f = fm.Flow(task, sub, gs.gd)
    res = f.solve(ranges=False)
    row.update(
        rate=res["rate"],
        hazards=res["hazards"],
        split_unsure=res.get("split_unsure"),
        fixed_point=res.get("fixed_point"),
    )
    return row


def default_out_poles() -> list[list]:
    """Five poles over both out rows (each one covers both), alternating rows."""
    return [[c, "t" if k % 2 == 0 else "b"] for k, c in enumerate((2, 7, 12, 17, 22))]


def candidates():
    sets5 = pole_sets(5)
    outs = default_out_poles()
    # stage 1: top feed row's pole set, the bottom row mirrored in x so its belt runs the
    # other way; directions over all eight combinations
    for top, bot, out in itertools.product("EW", repeat=3):
        for fs in sets5:
            fb = fs if top == bot else tuple(sorted(W - 1 - c for c in fs))
            yield {
                "top": top,
                "bot": bot,
                "out": out,
                "feed_t": list(fs),
                "feed_b": list(fb),
                "out_poles": outs,
            }


def cmd_screen(out: Path) -> None:
    seen = 0
    with out.open("w") as fh:
        for p in candidates():
            row = evaluate(p)
            seen += 1
            fh.write(json.dumps(row, default=str) + "\n")
            fh.flush()
    print(seen, "candidates", file=sys.stderr)


def main() -> None:
    cmd = sys.argv[1]
    if cmd == "screen":
        cmd_screen(Path(sys.argv[2]))
    elif cmd == "show":
        p = json.loads(sys.argv[2])
        g = build_mid(p) if "c" in p else build(p)
        print(g.draw())
        print(json.dumps(evaluate(p), default=str))
        if len(sys.argv) > 3:
            Path(sys.argv[3]).write_text(json.dumps(g.submission()))
    else:
        raise SystemExit(f"unknown command {cmd}")


if __name__ == "__main__" and sys.argv[1] != "screen-mid":
    main()


def candidates_mid(cs=(10, 11, 12, 13), n_feed=5):
    for c in cs:
        outs = next(iter(pole_sets(5, skip=c)))
        for fs in pole_sets(n_feed, skip=c):
            for rows in itertools.product("tb", repeat=n_feed):
                yield {
                    "c": c,
                    "out": "E",
                    "feed_poles": [[x, r] for x, r in zip(fs, rows, strict=False)],
                    "out_t": list(outs),
                    "out_b": list(outs),
                }


def cmd_screen_mid(out: Path, cs) -> None:
    seen = 0
    with out.open("w") as fh:
        for p in candidates_mid(cs):
            fh.write(json.dumps(evaluate(p), default=str) + "\n")
            fh.flush()
            seen += 1
    print(seen, "candidates", file=sys.stderr)


if __name__ == "__main__" and sys.argv[1] == "screen-mid":
    cmd_screen_mid(Path(sys.argv[2]), [int(x) for x in sys.argv[3].split(",")])
