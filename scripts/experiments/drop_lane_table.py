# ruff: noqa: E501
"""Summaries of the drop-lane probe (``drop_lane_probe.py``; VERIFY 41).

``cd fgen-kernel && uv run python <this file> PROBE.jsonl [PROBE2.jsonl ...]`` prints, per file:

* ``sat``: machine-fed rows; supply = sum over droppers of min(machine crafts/s from the seed, the
  output inserter's chest rate from ``flow_rules.json``), rho = supply / lane capacity, the lane's
  throughput, and its shortfall against min(supply, capacity);
* ``row`` / ``thin`` / ``merge`` / ``jct``: chest-fed and junction rigs (the throughput only);
* ``pick``: pickers along a full belt, the first pickers take the near lane; the rates of the
  pickers past the point where the near lane is used up are the far-lane rates;
* the count check: placed items by hand decrements against the rule ``flow_probe.py`` uses.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
_argv = sys.argv
sys.argv = [sys.argv[0]]
import drop_lane_probe as dlp  # noqa: E402

sys.argv = _argv

from fgen.data.loader import load_seed  # noqa: E402
from fgen.gen import throughput as tp  # noqa: E402

RULES = json.loads((Path(__file__).with_name("flow_rules.json")).read_text())


def main(paths: list[str]) -> int:
    gd = load_seed()
    cap = tp.belt_lane_capacity(gd, "transport-belt")
    out = []
    for path in paths:
        rows = [json.loads(line) for line in Path(path).read_text().splitlines()]
        allr = [r for r in rows if r["half"] == "all"]
        bonus = allr[0]["bonus"]
        hand = 1 + bonus
        rig = {r["rig"]: r for r in allr if "sink_per_s" in r}
        ins = {}
        for r in allr:
            if "k" in r:
                ins.setdefault(r["rig"], []).append(r)
        halves = {(r["rig"], r["half"]): r["sink_per_s"] for r in rows if "sink_per_s" in r}
        # recipes the seed lacks (firearm-magazine): the rate of droppers of that kind that never
        # waited for space (their machine is the limit)
        seen: dict[tuple, float] = {}
        for key, spec in dlp.SWEEP.items():
            main_, side = spec if isinstance(spec, tuple) else (spec, [])
            for rep in ("r1", "r2"):
                ps = ins.get(f"sat_{key}_{rep}", [])
                k = 0
                for d in [*main_, *side]:
                    grp = ps[k : k + d[3]]
                    k += d[3]
                    if grp and all(p["wait_space"] == 0 for p in grp):
                        seen[d] = max(seen.get(d, 0.0), sum(p["per_s"] for p in grp))

        def crafts(m: str, rec: str, d: tuple, seen: dict = seen) -> float:
            try:
                return tp.crafts_per_second(gd, rec, m)
            except KeyError:
                return seen[d]

        print(f"== {path} (hand {hand})")
        for key, spec in dlp.SWEEP.items():
            main_, side = spec if isinstance(spec, tuple) else (spec, [])
            supply = 0.0
            for d in [*main_, *side]:
                m, rec, oname, outs = d
                t = RULES["inserter_items_per_s"][oname]["chest"]
                irate = outs * (t.get(str(hand)) or hand * t["1"])
                supply += min(crafts(m, rec, d), irate)
            for rep in ("r1", "r2"):
                name = f"sat_{key}_{rep}"
                if name not in rig:
                    continue
                T = rig[name]["sink_per_s"]
                want = min(supply, cap)
                last = ins[name][len(main_) - 1] if not side else None
                h1, h2 = halves.get((name, "1")), halves.get((name, "2"))
                line = {"file": Path(path).name, "rig": name, "hand": hand, "supply": round(supply, 4), "rho": round(supply / cap, 4),
                        "throughput": T, "share_of_cap": round(T / cap, 4), "short": round((want - T) / cap, 4),
                        "halves": [h1, h2], "last_wait": last["wait_space"] if last else None}  # fmt: skip
                out.append(line)
                print(
                    f"  {name:22} rho {supply / cap:.3f} T {T:.3f} ({T / cap:.3f} of cap) short {100 * (want - T) / cap:5.2f}% halves {h1} {h2}"
                )
        for name, r in rig.items():
            if name.startswith(("row", "thin", "merge", "jct")):
                print(f"  {name:22} T {r['sink_per_s']:.3f}")
                out.append(
                    {
                        "file": Path(path).name,
                        "rig": name,
                        "hand": hand,
                        "throughput": r["sink_per_s"],
                    }
                )
        for name, ps in ins.items():
            if not name.startswith("pick"):
                continue
            rates = [p["per_s"] for p in ps]
            print(f"  {name:22} " + " ".join(f"{x:.3f}" for x in rates))
            out.append(
                {
                    "file": Path(path).name,
                    "rig": name,
                    "hand": hand,
                    "pickers": rates,
                    "kind": ps[0]["kind"],
                }
            )
        diff = [
            (p["rig"], p["k"], p["per_s"], p["per_s_fp_rule"])
            for ps in ins.values()
            for p in ps
            if abs(p["per_s"] - p["per_s_fp_rule"]) > 0.01
        ]
        print(
            f"  count rule: {len(diff)} probes where flow_probe's rule differs from hand decrements; first {diff[:4]}"
        )
    if "-o" in sys.argv:
        Path(sys.argv[sys.argv.index("-o") + 1]).write_text(
            "".join(json.dumps(x) + "\n" for x in out)
        )
    return 0


if __name__ == "__main__":
    sys.exit(main([a for a in sys.argv[1:] if a.endswith(".jsonl") and "summary" not in a]))
