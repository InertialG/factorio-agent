"""Lab-block rigs on a disposable flat instance (record ../23-lab-matrix.md).

uv run python docs/experiments/23-lab-matrix/run.py OUT.json [TICKS] [SPEED]
"""

import itertools
import json
import os
import sys
from pathlib import Path

from fgen.data.loader import load_seed
from fgen.sim import lua
from fgen.sim.server import HeadlessServer

HERE = Path(__file__).parent
PRE = "local S = game.surfaces[1]\n"
BASE = [
    "automation-science-pack",
    "logistic-science-pack",
    "military-science-pack",
    "chemical-science-pack",
    "production-science-pack",
    "utility-science-pack",
    "space-science-pack",
]


def techs(shapes):
    """One technology per (pack count, unit time) from the data dump, base packs only."""
    dump = json.loads(Path(os.environ["FACTORIO_DATA_DUMP"]).read_text())
    out = {}
    for name, t in sorted(dump["technology"].items()):
        u = t.get("unit") or {}
        packs = [i[0] for i in u.get("ingredients", [])]
        key = (len(packs), u.get("time"))
        ok = key in shapes and set(packs) <= set(BASE) and "count" in u
        # the longest of each shape: it must not finish during the run
        if ok and (key not in out or u["count"] > out[key][3]):
            out[key] = (name, packs, u["time"], u["count"])
    return [out[s][:3] for s in shapes]


def main():
    out_path = Path(sys.argv[1])
    ticks = int(sys.argv[2]) if len(sys.argv) > 2 else 36000
    speed = float(sys.argv[3]) if len(sys.argv) > 3 else 8.0
    gd = load_seed()
    tps = gd.constant("ticks_per_second")
    variants = [("two-way", 1, 1), ("two-way", 1, 3), ("one-way", 1, 1), ("one-way", 3, 3)]
    rigs = []
    grid = itertools.product([5, 9], variants, techs([(6, 60), (4, 15), (2, 15)]), [0.0, 2.5])
    for n, (size, (var, k, ke), (tech, packs, t), mod) in enumerate(grid):
        rigs.append(
            {
                "force": f"r{n}",
                "N": size,
                "variant": var,
                "k": k,
                "ke": ke,
                "tech": tech,
                "packs": packs,
                "time": t,
                "mod": mod,
                "inserter": "fast-inserter",
                "ox": 64 * (n % 8),
                "oy": 64 * (n // 8),
            }
        )
    with HeadlessServer(lock=False) as srv:
        srv.rcon.lua(lua.generate_chunks((256, 192), 14))
        build = (HERE / "build.lua").read_text()
        for r in rigs:
            r.update(json.loads(srv.rcon.lua(f"{PRE}local ARG = {lua.lit(r)}\n{build}")))
        srv.set_speed(speed)
        sample = PRE + (HERE / "sample.lua").read_text()
        t0 = srv.tick()
        series = []
        while True:
            d = json.loads(srv.rcon.lua(sample))
            series.append(d)
            if d["tick"] - t0 >= ticks:
                break
            srv.wait_until_tick(d["tick"] + 120, timeout=600)
    half = next(s for s in series if s["tick"] - t0 >= ticks / 2)
    last = series[-1]
    rows = []
    for r in rigs:
        f = r["force"]
        labs = r["N"] ** 2
        ideal = labs * (1 + r["mod"]) / r["time"]
        rate = (
            (last["rigs"][f]["used"] - half["rigs"][f]["used"])
            * tps
            / (last["tick"] - half["tick"])
        )
        warm = next((s["tick"] - t0 for s in series if s["rigs"][f]["working"] >= 0.9 * labs), None)
        rows.append(
            {
                **{
                    k: r[k] for k in ("N", "variant", "k", "ke", "tech", "time", "mod", "inserters")
                },
                "packs": len(r["packs"]),
                "labs": labs,
                "ideal_per_s": round(ideal, 4),
                "rate_per_s": round(rate, 4),
                "fraction": round(rate / ideal, 3),
                "working_end": last["rigs"][f]["working"],
                "warm_ticks": warm,
            }
        )
    out_path.write_text(json.dumps({"ticks": ticks, "rows": rows}, indent=1))
    for r in rows:
        print(r)


if __name__ == "__main__":
    main()
