# ruff: noqa: E501
"""Fit the one number of model v2 (``drop_lane_capacity``) on batch A and the ledger table,
never on batch B. ``cd fgen-kernel && uv run --extra solver python <this file> EXAM``."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import flow_model_v2 as fm
import flow_table
from fgen.judge import Submission, Task

from fgen.data.loader import load_seed

exam = Path(sys.argv[1])
gd = load_seed()
fit = []  # (task, rate, submission dict, measured)
for line in (exam / "predictions-A-v1.jsonl").read_text().splitlines():
    p = json.loads(line)
    if p["hazards"]:
        continue
    meas = json.loads((exam / f"probes/{p['id']}-w18000.json").read_text())["result"]["rate"]
    fit.append(
        (
            p["task"],
            p["rate"],
            json.loads((exam / f"layouts/{p['id']}.json").read_text()),
            meas,
            p["id"],
        )
    )
table = [json.loads(x) for x in (exam.parent / "table-ledgers.jsonl").read_text().splitlines()]
for r in table:
    if "measured" not in r or r["file"] == "submission-belt-only.json" or r["measured"] <= 0:
        continue
    td = Path(r["task"].replace("~", str(Path.home())))
    f = flow_table.find(td, r["file"])
    if f:
        fit.append((str(td), r["target"], json.loads(f.read_text()), r["measured"], r["file"]))
print(len(fit), "fit layouts")
for theta in (1.0, 0.995, 0.99, 0.985, 0.98, 0.97, 0.95, 0.9):
    fm.RULES["drop_lane_capacity"] = theta
    errs = []
    for td, rate, d, meas, _id in fit:
        res = fm.Flow(Task.load(td, rate), Submission.from_json(d), gd).solve()
        errs.append((res["rate"] - meas) / rate)
    hit = sum(abs(e) <= 0.01 for e in errs)
    print(
        f"theta {theta}: hits(1%) {hit}/{len(errs)}  mean err {100 * sum(errs) / len(errs):+.3f}%  mean abs {100 * sum(map(abs, errs)) / len(errs):.3f}%  under(<-1%) {sum(e < -0.01 for e in errs)}"
    )
