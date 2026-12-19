import json
import sys
from pathlib import Path

from fgen.sim.server import HeadlessServer

c = json.loads(Path(sys.argv[1], "conn.json").read_text())
srv = HeadlessServer.attach(c["port"], "fgen")
code = "local S = game.surfaces[1]; local F = game.forces.player\n" + Path(sys.argv[2]).read_text()
n, step = int(sys.argv[3]), int(sys.argv[4])
prev = {}
arrivals = {}
for _i in range(n):
    d = json.loads(srv.rcon.lua(code))
    for X, o in d.items():
        if X == "tick":
            continue
        for k, t in o.items():
            key = f"{X}.{k}"
            cur = t if isinstance(t, str) else f"{t['state']}@{t.get('at')}"
            if prev.get(key) != cur:
                arrivals.setdefault(key, []).append((d["tick"], cur))
                prev[key] = cur
    srv.wait_ticks(step)
for k, v in sorted(arrivals.items()):
    stops = [c for _, c in v if c.startswith("wait_station")]
    print(k, "arrivals", len(stops), "| last", v[-4:])
