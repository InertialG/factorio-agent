"""Experiment 28: judge a submission against any task directory without booking it (no
ledger line), and print each machine's output.

``cd fgen-kernel && uv run --extra solver python <this file> TASK_DIR SUBMISSION.json``
prints one JSON line (rate, ok, area, machines) and then the machines."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import strip_build as sb

from fgen import judge
from fgen.data.loader import load_seed
from fgen.sim.server import HeadlessServer

gd = load_seed()
task = judge.Task.load(Path(sys.argv[1]))
sub = judge.Submission.from_json(json.loads(Path(sys.argv[2]).read_text()))
bad = judge.check(task, sub, gd)
if bad:
    print(json.dumps({"static": bad}))
    raise SystemExit(1)
with HeadlessServer() as srv:
    res = judge.run(task, sub, srv, gd)
    made = srv.rcon.lua_json(sb.MADE) if res.get("rate") is not None else []
keep = ("ok", "rate", "target", "samples", "width", "height", "area", "problems")
print(json.dumps({**{k: res.get(k) for k in keep if k in res}, "machines": len(made)}))
for f in sorted(made, key=lambda f: (f["y"], f["x"])):
    print(f"  x={f['x']:5.1f} y={f['y']:5.1f} made={f['made']:5d} {f['status']}")
