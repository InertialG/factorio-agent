"""Flag shown units with an underground exit that no entrance pairs with (nearest piece ahead)."""

import json
import re
import sys
from pathlib import Path

from unit_density import seed

UG = seed()["ug"]
STEP = {"N": (0, -1), "E": (1, 0), "S": (0, 1), "W": (-1, 0)}
for path in sys.argv[1:]:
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
            (int(x), int(y)): (k, d)
            for x, y, k, d, _ in re.findall(r"\((\d+), (\d+)\)([A-Z])([NESW]):(\w*)", leg)
        }
        picked = set()
        for (x, y), (k, d) in ps.items():
            if k != "I":
                continue
            for j in range(1, UG + 1):
                t = ((x + j * STEP[d][0]) % P, y + j * STEP[d][1])
                q = ps.get(t)
                if q and q[0] in "IO" and q[1] in (d, "NESW"[("NESW".index(d) + 2) % 4]):
                    if q == ("O", d):
                        picked.add(t)
                    break
        bad = [t for t, (k, d) in ps.items() if k == "O" and t not in picked]
        if bad:
            print(
                path.split("/")[-1],
                f"P={P} H={H} n={h['furnaces']} {h['status']} orphan exits {bad}",
            )
