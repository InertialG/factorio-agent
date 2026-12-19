"""Experiment 28 step 7: judge a submission of the gear task without booking it and print,
for each machine, what it made and how many inserters stand above and below it.
``cd fgen-kernel && uv run --extra solver python <this file> SUBMISSION.json``"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import strip_build as sb

from fgen import judge
from fgen.data.loader import load_seed
from fgen.sim.server import HeadlessServer

gd = load_seed()
T = Path(__file__).resolve().parents[2] / "docs/experiments/28-gear"
task = judge.Task.load(T)
raw = json.loads(Path(sys.argv[1]).read_text())
sub = judge.Submission.from_json(raw)
ins = [tuple(e["position"]) for e in raw["entities"] if e["name"] == "inserter"]
with HeadlessServer() as srv:
    res = judge.run(task, sub, srv, gd)
    made = srv.rcon.lua_json(sb.MADE)
print(res["rate"], res["area"])
ys = sorted({f["y"] for f in made})
for f in sorted(made, key=lambda f: (f["y"], f["x"])):
    near = [(x, y) for x, y in ins if abs(x - f["x"]) <= 1 and abs(y - f["y"]) == 2]
    up = sum(1 for x, y in near if y < f["y"])
    dn = len(near) - up
    print(
        f"  x={f['x']:5.1f} y={f['y']:5.1f} made={f['made']:5d} above={up} below={dn} {f['status']}"
    )
