"""Experiment 28: run a downloaded reference blueprint through the judge of ``fgen-kernel``.

``cd fgen-kernel && uv run --extra solver python <this file> BLUEPRINT.json PORTS.json``

``PORTS.json``: ``{"inputs": [{"tile": [x, y], "direction": 8, "item": "iron-ore"}, ...],
"outputs": [...], "power": [x, y]}`` in tiles from the top-left corner of the blueprint's
bounding box.  The blueprint is only parsed as JSON.  The judge itself is not changed,
but its static check "a port is a transport belt" is skipped for this run (the reference
designs put ports on a splitter and on an underground piece); everything else, the
fixtures and the counting, is the judge's.
"""

from __future__ import annotations

import dataclasses
import json
import math
import sys
from pathlib import Path

from fgen import judge
from fgen.data.loader import load_seed
from fgen.sim import lua
from fgen.sim.server import HeadlessServer

FURNACES = (
    lua.PRELUDE
    + "local out = {}\n"
    + "local names = {} for k, v in pairs(defines.entity_status) do names[v] = k end\n"
    + "for _, e in pairs(S.find_entities_filtered{name='stone-furnace'}) do\n"
    + "  out[#out + 1] = {x=e.position.x, y=e.position.y, made=e.products_finished, "
    + "status=names[e.status]}\nend\n"
    + lua.emit("out")
)


def submission(bp_path: Path, ports: dict) -> judge.Submission:
    d = json.loads(bp_path.read_text())
    bp = d.get("blueprint", d)
    gd = load_seed()
    ents = []
    for e in bp["entities"]:
        extra = {}
        if "type" in e:
            extra["type"] = e["type"]
        if "output_priority" in e:
            extra["output_priority"] = e["output_priority"]
        if "input_priority" in e:
            extra["input_priority"] = e["input_priority"]
        if "filter" in e:
            extra["filter"] = {"name": e["filter"]["name"]}
        if e.get("mirror"):
            extra["mirror"] = True
        ents.append(
            {
                "name": e["name"],
                "position": [e["position"]["x"], e["position"]["y"]],
                "direction": e.get("direction", 0),
                "extra": extra,
            }
        )
    raw = judge.Submission.from_json({"entities": ents, "inputs": [], "outputs": []})
    lo, _hi = raw.layout.bounds(gd)
    for e in ents:
        e["position"] = [e["position"][0] - lo.x, e["position"][1] - lo.y]
    return judge.Submission.from_json({"entities": ents, **ports})


def main() -> None:
    bp_path, ports_path = Path(sys.argv[1]), Path(sys.argv[2])
    warm = int(sys.argv[3]) if len(sys.argv) > 3 else 18000
    gd = load_seed()
    sub = submission(bp_path, json.loads(ports_path.read_text()))
    task = judge.Task.load(Path("tasks/smelting/2"))
    task = dataclasses.replace(task, warmup_ticks=warm)
    real_check = judge.check

    def check(task, sub, gd):
        return [m for m in real_check(task, sub, gd) if "no transport belt on that tile" not in m]

    judge.check = check
    print("static:", real_check(task, sub, gd), flush=True)
    with HeadlessServer() as srv:
        res = judge.run(task, sub, srv, gd)
        fur = srv.rcon.lua_json(FURNACES) if res.get("rate") is not None else []
    keep = ("ok", "problems", "rate", "samples", "by_item", "width", "height", "area")
    print(json.dumps({k: res.get(k) for k in keep if k in res}))
    made = sorted(f["made"] for f in fur)
    if made:
        print(
            "furnaces:",
            len(made),
            "made min/median/max:",
            made[0],
            made[len(made) // 2],
            made[-1],
            "not working at the end:",
            sum(1 for f in fur if f["status"] != "working"),
            "expected per furnace:",
            math.floor((warm + task.sample_ticks * task.samples) / 192),
        )


if __name__ == "__main__":
    main()
