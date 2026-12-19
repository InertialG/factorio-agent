"""Experiment 28 step 7: solve one row stack of the gear task with every inserter's rate
set by hand instead of the seed estimate.  ``cd fgen-kernel && uv run --extra solver
python <this file> RATE STACK WIDTH...``; submissions go to ``/tmp``."""

import dataclasses
import json
import sys
from pathlib import Path

from fgen.data.loader import load_seed
from fgen.solve import circuit_strata as cs
from fgen.solve import rowstack as rs

T = str(Path(__file__).resolve().parents[2] / "docs/experiments/28-gear")
gd = load_seed()
cap, stack = float(sys.argv[1]), sys.argv[2]
n = cs.Numbers.of(T, gd, 15)
print("model caps", n.cap, file=sys.stderr)
n = dataclasses.replace(n, cap={k: cap for k in n.cap})
for w in map(int, sys.argv[3:]):
    st, plan = rs.solve(n, gd, stack, w, rs.belt_plans(n, T, gd)[0], det_time=40)
    print(cap, stack, w, st)
    if plan is not None:
        print(cs.render(plan, n))
        print("CHECK", cs.check(plan, n, gd, T))
        out = Path(f"/tmp/cap{cap}-{stack}-{w}.json")
        out.write_text(json.dumps(cs.submission(plan, n, gd)))
