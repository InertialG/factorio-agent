"""Flag shown units whose idle splitter half faces something that takes items (hole 9).

``uv run python scripts/experiments/idle_halves.py SWEEP.txt...`` (run from this directory
or with it on the path, like ``orphan_exits.py``).

The unit model treats the half of a splitter off the line (legend kinds X, Y) as giving
nothing.  In the game a splitter outputs on both halves; the idle half's output stops only
if nothing in front of it takes items.  What takes items from a splitter half facing ``d``
on the tile ahead (the rules the model already uses for belts, plus the game's):

- belt facing ``d`` (straight on) or a side (side-load / curve): takes;
- underground entrance facing ``d`` (fed from behind): takes;
- underground entrance or exit facing a side (side-load onto the open half): takes
  (the exit case is what the game showed on gear 10x8; the entrance case is the game's
  lane-filter rule, not measured here);
- splitter facing ``d``: takes;
- anything facing ``-d`` (head on), an exit facing ``d`` (its hood is towards the splitter),
  a splitter facing a side (splitters do not side-load), a machine, inserter, pole or
  an empty tile: does not take.

``rule`` is ``side-entrance`` for hits that rest on an entrance taking a side-load.
``same_items`` says whether the hit passes the rule ``unit_density.py`` now enforces: the
piece ahead takes the same lanes straight on (entrance or splitter), or both the half and
the piece ahead carry one item on both lanes.
"""

import json
import re
import sys
from pathlib import Path

STEP = {"N": (0, -1), "E": (1, 0), "S": (0, 1), "W": (-1, 0)}
ORDER = "NESW"


def takes(kind: str, fd: str, d: str) -> str | None:
    """Whether a piece of ``kind`` facing ``fd`` takes items from a half facing ``d``.

    Returns ``"yes"``, ``"side-entrance"`` (takes by the lane-filter rule), or None.
    """
    rel = (ORDER.index(fd) - ORDER.index(d)) % 4  # 0 same, 2 head on, 1/3 side
    if rel == 2:
        return None
    if kind == "B":
        return "yes"
    if kind in "STXY":
        return "yes" if rel == 0 else None
    if kind == "I":
        return "yes" if rel == 0 else "side-entrance"
    if kind == "O":
        return None if rel == 0 else "yes"
    return None


def scan(path: str):
    lines = Path(path).read_text().splitlines()
    for i, ln in enumerate(lines):
        if not ln.startswith("{"):
            continue
        h = json.loads(ln)
        P, H = h["P"], h["H"]
        leg = next((x for x in lines[i + 1 : i + H + 2] if "lanes:" in x), None)
        if not leg:
            continue
        ps = {
            (int(x), int(y)): (k, d, lane)
            for x, y, k, d, lane in re.findall(r"\((\d+), (\d+)\)([A-Z])([NESW]):(\w*)", leg)
        }
        hits = []
        for (x, y), (k, d, lane) in ps.items():
            if k not in "XY":
                continue
            t = ((x + STEP[d][0]) % P, y + STEP[d][1])
            if not 0 <= t[1] < H or t not in ps:
                continue
            fk, fd, flane = ps[t]
            how = takes(fk, fd, d)
            if how:
                same = (fk in "ISTXY" and fd == d and flane == lane) or (
                    lane[0] == lane[1] and flane == lane
                )
                hits.append(
                    {
                        "half": [x, y],
                        "faces": d,
                        "carries": lane,
                        "ahead": [*t],
                        "ahead_piece": f"{fk}{fd}:{flane}",
                        "rule": how,
                        "same_items": same,
                    }
                )
        yield h, hits


def main() -> None:
    for path in sys.argv[1:]:
        for h, hits in scan(path):
            if hits:
                print(
                    json.dumps(
                        {
                            "file": Path(path).name,
                            **{k: h[k] for k in ("P", "H", "status", "furnaces", "bound")},
                            "hits": hits,
                        }
                    )
                )


if __name__ == "__main__":
    main()
