import json
import sys
from pathlib import Path

from fgen.sim.server import HeadlessServer

srv = HeadlessServer(workdir=Path(sys.argv[1]), detach=True, lock=False)
srv.start()
Path(sys.argv[1], "conn.json").write_text(json.dumps({"port": srv.port, "pid": srv.pid}))
print(srv.port, srv.pid, srv.tick())
