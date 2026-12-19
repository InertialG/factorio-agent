"""The flow model against every judged layout on the ledgers: predicted rate (LP, and 0 if
the clog hazard trips) against the rate the judge measured.

``cd fgen-kernel && uv run --extra solver python <this file> OUT.jsonl TASK_DIR... [--gear DIR]``
(``FLOW_MODEL_MODULE=flow_model_v3`` for v3) reads each ``TASK_DIR/ledger.jsonl``, takes the
``judge`` lines whose submission file can be found, solves the model for that layout and
target, and writes one line per layout. No
game is started: the measured rates are the ledger's.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import os

fm = __import__(os.environ.get("FLOW_MODEL_MODULE", "flow_model"))  # flow_model_v3 for v3
from fgen.judge import Rejected, Submission, Task  # noqa: E402

from fgen.data.loader import load_seed  # noqa: E402


def find(task_dir: Path, name: str) -> Path | None:
    p = Path(name)
    for cand in (p, task_dir / p.name, Path.cwd() / p):
        try:
            if cand.is_file():
                return cand
        except OSError:  # an old /root path
            continue
    hits = list(task_dir.rglob(p.name))
    return hits[0] if hits else None


def main(argv: list[str]) -> int:
    out = Path(argv[0])
    gd = load_seed()
    lines = []
    for d in argv[1:]:
        td = Path(d)
        for raw in (td / "ledger.jsonl").read_text().splitlines():
            row = json.loads(raw)
            if row.get("kind") != "judge" or "rate" not in row:
                continue
            f = find(td, row["file"])
            if f is None:
                continue
            try:
                task = Task.load(td, row["target"])
                sub = Submission.from_json(json.loads(f.read_text()))
                flow = fm.Flow(task, sub, gd)
                res = flow.solve()
            except (Rejected, KeyError, ValueError) as e:
                lines.append({"task": str(td), "file": f.name, "skipped": str(e)[:80]})
                continue
            if "rate" not in res:
                continue
            lp, haz = res["rate"], res.get("hazards", [])
            lines.append(
                {
                    "task": str(td).replace(str(Path.home()), "~"),
                    "file": f.name,
                    "target": row["target"],
                    "area": row.get("area"),
                    "measured": row["rate"],
                    "lp": round(lp, 4),
                    "predicted": 0.0 if haz else round(lp, 4),
                    "hazards": len(haz),
                    "unmodelled": len(res.get("unmodelled", [])),
                }
            )
            print(lines[-1], flush=True)
    out.write_text("".join(json.dumps(x) + "\n" for x in lines))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
