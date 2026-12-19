import json
import sys
from pathlib import Path

from fgen.sim.server import HeadlessServer

c = json.loads(Path(sys.argv[1], "conn.json").read_text())
srv = HeadlessServer.attach(c["port"], "fgen")
code = Path(sys.argv[2]).read_text()
pre = "local S = game.surfaces[1]; local F = game.forces.player\n"
out = srv.rcon.lua(pre + code)
print(out)
if len(sys.argv) > 3:
    srv.wait_ticks(int(sys.argv[3]))
    print("tick", srv.tick())
