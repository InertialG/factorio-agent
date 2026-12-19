"""Tabulate the pick-density rules of flow model v4 from the VERIFY 42 probe (no game).

``uv run python scripts/experiments/flow_rules_v4_tables.py`` prints the ``pick_density``
block of ``flow_rules_v4.json`` from ``probe-bonus{0,1}.jsonl`` in
``docs/experiments/29-flow-model/pick-density/``:

* per inserter kind and hand size, from the ``poi`` rows (random gaps on the near lane, the far
  lane full of another item; mean of the two replicas, then mean of the ``stop`` and ``mov``
  rows): points ``[rho, total items/s, near share q]`` with rho = near-lane arriving flow / lane
  capacity (rho 0: far lane only; rho 1: near lane full), and for hand 1 also
  ``s = (total - total(0)) / (total(1) - total(0))``;
* from the ``none`` rows (no far lane): ``capture = near items taken / near items arriving``.
"""

from __future__ import annotations

import json
from pathlib import Path

from fgen.data.loader import load_seed
from fgen.gen import throughput as tp

DIR = Path(__file__).resolve().parents[2] / "docs/experiments/29-flow-model/pick-density"
NEAR, FAR = "iron-plate", "copper-plate"


def main() -> None:
    cap = tp.belt_lane_capacity(load_seed(), "transport-belt")
    groups: dict[tuple, list[dict]] = {}
    for b in (0, 1):
        for x in map(json.loads, (DIR / f"probe-bonus{b}.jsonl").read_text().splitlines()):
            if x["half"] != "all" or not x["rig"].startswith("poi_"):
                continue
            cfg = x["rig"].rsplit("_", 2)[-2]
            groups.setdefault((b + 1, x["kind"], x["far"], cfg), []).append(x)

    def mean(xs: list[dict]) -> tuple[float, float, float]:
        n = len(xs)
        rho = sum(x["near_flow"] for x in xs) / n / cap
        near = sum(x["ins"][0]["per_s"].get(NEAR, 0) for x in xs) / n
        tot = sum(x["ins"][0]["total"] for x in xs) / n
        return rho, near, tot

    out: dict[str, dict] = {}
    for hand, kind, far, cfg in sorted(groups):
        if far != "stop":
            continue
        a = mean(groups[(hand, kind, "stop", cfg)])
        b = mean(groups[(hand, kind, "mov", cfg)])
        rho, near, tot = ((a[k] + b[k]) / 2 for k in range(3))
        d = out.setdefault(kind, {}).setdefault(str(hand), {"points": [], "capture": []})
        d["points"].append([round(rho, 4), round(tot, 4), round(near / tot if tot else 0.0, 4)])
        c = mean(groups[(hand, kind, "none", cfg)])
        if 0 < c[0] < 0.999:
            d["capture"].append([round(c[0], 4), round(c[1] / (c[0] * cap), 4)])
    for hs in out.values():
        for hand, d in hs.items():
            d["points"].sort()
            d["capture"].sort()
            t0, t1 = d["points"][0][1], d["points"][-1][1]
            if hand == "1":
                d["s"] = [[p[0], round((p[1] - t0) / (t1 - t0), 4)] for p in d["points"]]
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
