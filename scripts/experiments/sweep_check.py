"""Experiment 28: send every unit of a ``unit_density.py --show`` sweep through the game.

``cd fgen-kernel && uv run --extra solver python <this file> SPEC.json SWEEP.txt...``

``SPEC.json`` is a ``strip_build.py`` spec with ``"auto"`` (the ends are made from the
seam).  Each unit is tiled 3 periods long and measured; a machine position of the unit
holds when, in some period, it makes at least ``SHARE`` of what a machine at full rate
makes.  A unit that fails at 3 periods is tried again at 2: the input belt may simply not
carry enough for three, and the period at the upstream end lacks a neighbour.  One JSON
line per unit: ``verdict`` is ``holds``, ``fails`` (with the worst position's share) or
``not built`` (the ends could not be made, or the judge refused the layout).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import strip_build as sb

from fgen.data.loader import load_seed

SHARE = 0.95


def units(path: Path):
    lines = path.read_text().splitlines()
    for i, ln in enumerate(lines):
        if ln.startswith("{") and json.loads(ln).get("furnaces"):
            head = json.loads(ln)
            yield head, lines[i : i + head["H"] + 2]


def check(block, spec, F):
    unit = sb.parse_lines(block)
    P = unit[0]
    anchors = {(x, y) for x, y, kind, _, _ in unit[3] if kind == "M"}
    best = dict.fromkeys(anchors, 0.0)
    runs = []
    for K in (3, 2):
        try:
            res, made, top = sb.run(unit, K, spec, quiet=True)
        except SystemExit as e:
            return {"verdict": "not built", "why": str(e)}
        other = [p for p in res.get("problems", []) if not p.startswith("measured")]
        if other or not made:
            return {"verdict": "not built", "why": "; ".join(other) or "no reading"}
        for f in made:
            a = (round(f["x"] - F / 2) % P, round(f["y"] - F / 2))
            if a in best:
                best[a] = max(best[a], f["made"] / top)
        runs.append({"K": K, "rate": res.get("rate"), "area": res.get("area")})
        if min(best.values()) >= SHARE:
            break
    worst = min(best.values())
    return {
        "verdict": "holds" if worst >= SHARE else "fails",
        "worst": round(worst, 3),
        "shares": {f"{x},{y}": round(v, 3) for (x, y), v in sorted(best.items())},
        "runs": runs,
    }


def main() -> None:
    spec = json.loads(Path(sys.argv[1]).read_text())
    box = load_seed().entity(spec["machine"]).collision_box
    F = round(box[1][0] - box[0][0] + 0.6)
    for path in map(Path, sys.argv[2:]):
        for head, block in units(path):
            out = {
                "file": path.name,
                **{k: head[k] for k in ("P", "H", "status", "furnaces")},
                **check(block, spec, F),
            }
            print(json.dumps(out), flush=True)


if __name__ == "__main__":
    main()
