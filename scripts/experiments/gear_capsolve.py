"""Experiment 28 (gear model check): solve one row stack of a gear task at given widths with
every inserter's rate set by hand (rowstack_cap.py with the task and rate as arguments).
``cd fgen-kernel && uv run --extra solver python <this file> TASK_DIR RATE CAP STACK
WIDTH...``; plans go to ``/tmp/gearmodel/runs``."""

import dataclasses
import json
import sys
from pathlib import Path

from fgen.data.loader import load_seed
from fgen.solve import circuit_strata as cs
from fgen.solve import rowstack as rs

gd = load_seed()
task, rate, cap, stack = sys.argv[1], float(sys.argv[2]), float(sys.argv[3]), sys.argv[4]
n = cs.Numbers.of(task, gd, rate)
n = dataclasses.replace(n, cap={k: cap for k in n.cap})
for w in map(int, sys.argv[5:]):
    st, plan = rs.solve(n, gd, stack, w, rs.belt_plans(n, task, gd)[0], det_time=40)
    rec = {"rate": rate, "cap": cap, "stack": stack, "width": w, "status": st}
    print(json.dumps(rec), flush=True)
    if plan is not None:
        out = Path(f"/tmp/gearmodel/runs/cap{cap}-{rate}-{w}.json")
        out.write_text(json.dumps(cs.submission(plan, n, gd)))
