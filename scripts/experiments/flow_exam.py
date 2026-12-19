# ruff: noqa: E501
"""Blind exam of the flow model on layouts nobody has measured.

``cd fgen-kernel && uv run --extra solver python <this file> CMD ...`` (EXAM = the exam directory
``docs/experiments/29-flow-model/exam1``):

* ``pool EXAM``   unmeasured layouts: the natural ones (files on disk whose layout is on no ledger and
  has no result) and seeded mutants of measured layouts (drop an inserter, downgrade inserters, drop a
  machine, swap one machine's recipe); runs the frozen model on each and writes ``pool.jsonl`` (no game).
* ``select EXAM`` draws batches A and B from the pool with a seeded, stratified rule (model output
  allowed, game output not): ``selection.json``.
* ``predict EXAM BATCH [--model v1|v2|v3|v4] [--draft]`` writes ``predictions-BATCH-MODEL.jsonl``: rate,
  hazard flags, per-entity ranges (v4 also the fixed point's convergence and the uneven-split flags).
  Refuses when the model files differ from the tag it claims; ``--draft`` (only before the tag
  exists: predictions on seen batches while the model is being built) records the files' hashes
  instead, which ``check_frozen`` later compares with the tag.
* ``select-c EXAM`` draws batch C the same way from what A and B left (seed + 2);
  ``select-d EXAM`` draws batch D from what A, B and C left (seed + 4), after v4 was frozen.
* ``run EXAM BATCH [--short]`` refuses unless the predictions of that batch are committed in HEAD; then judges
  every layout twice (the judge's own warm-up; a long warm-up) with ``flow_probe.py``; ``--short`` only
  the first.
* ``score EXAM BATCH [--model v1|v2]`` reads predictions and probes only (never the model).

Everything the score needs about the prediction is in the predictions file.
"""

from __future__ import annotations

import copy
import hashlib
import json
import random
import subprocess
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import flow_model as fm  # noqa: E402
from fgen.judge import Submission, Task, check, layout_sha  # noqa: E402

from fgen.data.loader import load_seed  # noqa: E402

SEED = 20261201
REPO = Path.home() / "factorio-agent"
LOCAL = Path.home() / "fgen-kernel"
INSERTERS = ("inserter", "fast-inserter", "long-handed-inserter")
MODEL_FILES = {
    "v1": ("scripts/experiments/flow_model.py", "scripts/experiments/flow_rules.json"),
    "v2": ("scripts/experiments/flow_model_v2.py", "scripts/experiments/flow_rules_v2.json"),
    "v3": ("scripts/experiments/flow_model_v3.py", "scripts/experiments/flow_rules_v3.json"),
    "v4": ("scripts/experiments/flow_model_v4.py", "scripts/experiments/flow_rules_v4.json"),
}
TAGS = {"v1": "flow-model-v1", "v2": "flow-model-v2", "v3": "flow-model-v3", "v4": "flow-model-v4"}


def key_of(x: float, y: float) -> str:
    return f"{x},{y}"


def measured_shas() -> set[str]:
    out: set[str] = set()
    for led in list(LOCAL.glob("tasks/*/*/ledger.jsonl")) + list(
        (REPO / "docs/experiments").glob("**/ledger.jsonl")
    ):
        for line in led.read_text().splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("layout_sha") and r.get("kind") in ("judge", "flow-probe"):
                out.add(r["layout_sha"])
    for f in list(LOCAL.glob("tasks/**/*.result.json")) + list(
        (REPO / "docs/experiments").glob("**/*.result.json")
    ):
        try:
            out.add(json.loads(f.read_text())["layout_sha"])
        except (ValueError, KeyError):
            continue
    return out


def task_dir_of(path: Path) -> Path | None:
    s = str(path)
    for root in (LOCAL, REPO):
        try:
            rel = path.relative_to(root)
        except ValueError:
            continue
        if rel.parts[0] == "tasks":
            return root / "/".join(rel.parts[:3])
        if "28-gear" in rel.parts:
            return REPO / "docs/experiments/28-gear"
    del s
    return None


def rung_for(task_dir: Path, sub: Submission, gd: Any) -> float | None:
    t0 = Task.load(task_dir)
    for r in sorted(t0.ladder, reverse=True):
        t = Task.load(task_dir, r)
        if not check(t, sub, gd):
            return r
    return None


def mutate(
    d: dict[str, Any], task: Task, gd: Any, rng: random.Random, op: str
) -> dict[str, Any] | None:
    sub = Submission.from_json(d)
    f = fm.Flow(task, sub, gd)
    es = d["entities"]
    ins = [i for i, e in enumerate(es) if e["name"] in INSERTERS]
    machines = [i for i, e in enumerate(es) if "assembling-machine" in e["name"]]
    out = copy.deepcopy(d)
    oe = out["entities"]
    if op == "drop_inserter" and ins:
        k = rng.choice(ins)
        out["entities"] = [e for i, e in enumerate(oe) if i != k]
    elif op == "downgrade":
        fast = [i for i in ins if es[i]["name"] == "fast-inserter"]
        if not fast:
            return None
        for k in rng.sample(fast, min(len(fast), rng.randint(1, 3))):
            oe[k]["name"] = "inserter"
    elif op == "drop_machine" and machines:
        k = rng.choice(machines)
        gone = {k}
        for i in ins:
            a, b = f.ends(f.ps[i])
            if (a and a[0] == "m" and a[1] == k) or (b and b[0] == "m" and b[1] == k):
                gone.add(i)
        out["entities"] = [e for i, e in enumerate(oe) if i not in gone]
    elif op == "swap_recipe" and machines:
        k = rng.choice(machines)
        cur = oe[k].get("extra", {}).get("recipe")
        alts = [r for r in task.recipes if r != cur]
        if not alts:
            return None
        oe[k].setdefault("extra", {})["recipe"] = rng.choice(alts)
    else:
        return None
    return out


def cmd_pool(exam: Path) -> None:
    gd = load_seed()
    exam.mkdir(parents=True, exist_ok=True)
    (exam / "layouts").mkdir(exist_ok=True)
    seen_sha = measured_shas()
    rng = random.Random(SEED)
    rows: list[dict[str, Any]] = []
    bases: list[tuple[Path, Path, float]] = []
    # natural: every submission file on disk whose layout nobody measured
    for root in (LOCAL / "tasks", REPO / "docs/experiments"):
        for f in sorted(root.glob("**/*.json")):
            if any(
                s in f.name
                for s in (".result", "probe-", "page-", "compare-", "layout-", "submission-belt")
            ):
                continue
            if "29-flow-model" in str(f):
                continue
            try:
                d = json.loads(f.read_text())
            except ValueError:
                continue
            if not (isinstance(d, dict) and {"entities", "inputs", "outputs"} <= set(d)):
                continue
            td = task_dir_of(f)
            if td is None or not (td / "task.json").exists():
                continue
            try:
                sub = Submission.from_json(d)
                sha = layout_sha(sub)
            except Exception:
                continue
            if "smelting" in str(td) or "mining" in str(td):
                continue
            rate = rung_for(td, sub, gd)
            if rate is None:
                continue
            bases.append((f, td, rate))
            if sha not in seen_sha and not any(
                x in str(f) for x in ("28-gear/model-check", "28-gear/shape-check")
            ):  # read in the game by other scripts
                seen_sha.add(sha)
                rows.append(
                    {
                        "id": f"nat-{sha[:8]}",
                        "kind": "natural",
                        "src": str(f),
                        "task": str(td),
                        "rate": rate,
                        "sha": sha,
                        "layout": d,
                    }
                )
    natural = len(rows)
    # mutants of every measured base
    ops = ["drop_inserter", "downgrade", "drop_machine", "swap_recipe", "swap_recipe"]
    for f, td, rate in bases:
        d = json.loads(f.read_text())
        task = Task.load(td, rate)
        for _n in range(6):
            op = rng.choice(ops)
            try:
                m = mutate(d, task, gd, rng, op)
                if m is None:
                    continue
                sub = Submission.from_json(m)
                sha = layout_sha(sub)
                if sha in seen_sha or check(task, sub, gd):
                    continue
                seen_sha.add(sha)
                rows.append(
                    {
                        "id": f"mut-{sha[:8]}",
                        "kind": "mutant",
                        "op": op,
                        "src": str(f),
                        "task": str(td),
                        "rate": rate,
                        "sha": sha,
                        "layout": m,
                    }
                )
            except Exception:
                continue
    # run the frozen model on all of them
    out = []
    for r in rows:
        td = Path(r["task"])
        try:
            task = Task.load(td, r["rate"])
            sub = Submission.from_json(r["layout"])
            res = fm.Flow(task, sub, gd).solve()
        except Exception as e:
            continue_msg = str(e)[:60]
            del continue_msg
            continue
        if "rate" not in res or "u" not in res:
            continue
        lp, haz = res["rate"], res["hazards"]
        out.append(
            {k: v for k, v in r.items() if k != "layout"}
            | {
                "lp": round(lp, 4),
                "hazards": len(haz),
                "tight": bool(0.95 * r["rate"] <= lp <= 1.03 * r["rate"]),
                "unmodelled": len(res["unmodelled"]),
                "n_entities": len(r["layout"]["entities"]),
            }
        )
        (exam / "layouts" / f"{r['id']}.json").write_text(json.dumps(r["layout"]))
    (exam / "pool.jsonl").write_text("".join(json.dumps(x) + "\n" for x in out))
    print(
        f"pool: {len(out)} (natural {sum(x['kind'] == 'natural' for x in out)}); hazard-flagged {sum(x['hazards'] > 0 for x in out)}; tight {sum(x['tight'] for x in out)}; of {len(rows)} built, natural {natural}"
    )


def cmd_select(exam: Path) -> None:
    pool = [json.loads(line) for line in (exam / "pool.jsonl").read_text().splitlines()]
    rng = random.Random(SEED + 1)
    per_task: dict[str, int] = {}
    chosen: dict[str, list[str]] = {"A": [], "B": []}
    taken: set[str] = set()

    def draw(batch: str, cands: list[dict[str, Any]], n: int, cap: int) -> None:
        cands = [c for c in cands if c["id"] not in taken]
        rng.shuffle(cands)
        got = 0
        for c in cands:
            key = f"{batch}:{c['task']}"
            if got >= n:
                break
            if per_task.get(key, 0) >= cap:
                continue
            per_task[key] = per_task.get(key, 0) + 1
            chosen[batch].append(c["id"])
            taken.add(c["id"])
            got += 1

    nat = [c for c in pool if c["kind"] == "natural"]
    mut = [c for c in pool if c["kind"] == "mutant"]
    # batch A: all natural ones, hazard-flagged mutants, tight mutants, the rest random
    draw("A", nat, 99, 99)
    draw("A", [c for c in mut if c["hazards"] > 0], 7, 4)
    draw(
        "A", [c for c in mut if c["op"] == "swap_recipe" and c["hazards"] == 0], 4, 2
    )  # clog-prone, unflagged
    draw("A", [c for c in mut if c["tight"] and c["hazards"] == 0], 9, 3)
    draw("A", [c for c in mut if c["hazards"] == 0 and not c["tight"]], 6, 2)
    draw("B", [c for c in mut if c["hazards"] > 0], 6, 4)
    draw("B", [c for c in mut if c["op"] == "swap_recipe" and c["hazards"] == 0], 4, 2)
    draw("B", [c for c in mut if c["tight"] and c["hazards"] == 0], 8, 3)
    draw("B", [c for c in mut if c["hazards"] == 0 and not c["tight"]], 4, 2)
    sel = {"seed": SEED, "A": chosen["A"], "B": chosen["B"]}
    (exam / "selection.json").write_text(json.dumps(sel, indent=1))
    by = {c["id"]: c for c in pool}
    for b in "AB":
        rows = [by[i] for i in chosen[b]]
        print(
            b,
            len(rows),
            "hazard-flagged",
            sum(r["hazards"] > 0 for r in rows),
            "tight",
            sum(r["tight"] for r in rows),
            "natural",
            sum(r["kind"] == "natural" for r in rows),
        )


def cmd_select_c(exam: Path, batch: str = "C", seed_off: int = 2) -> None:
    """batch C (2026-12-02, after v3 was frozen): drawn like B from what A and B left, with its own
    seed; the near-full stratum is larger because that band is what C is meant to test.
    Batch D (2026-12-02, after v4 was frozen): the same strata from what A, B and C left, seed + 4."""
    pool = [json.loads(line) for line in (exam / "pool.jsonl").read_text().splitlines()]
    sel = json.loads((exam / "selection.json").read_text())
    if batch in sel:
        raise SystemExit(f"batch {batch} already drawn")
    taken = {i for b in ("A", "B", "C", "D") if b in sel and b != batch for i in sel[b]}
    rng = random.Random(SEED + seed_off)
    per_task: dict[str, int] = {}
    chosen: list[str] = []

    def draw(cands: list[dict[str, Any]], n: int, cap: int) -> None:
        cands = [c for c in cands if c["id"] not in taken]
        rng.shuffle(cands)
        got = 0
        for c in cands:
            if got >= n:
                break
            if per_task.get(c["task"], 0) >= cap:
                continue
            per_task[c["task"]] = per_task.get(c["task"], 0) + 1
            chosen.append(c["id"])
            taken.add(c["id"])
            got += 1

    mut = [c for c in pool if c["kind"] == "mutant"]
    draw([c for c in mut if c["hazards"] > 0], 4, 4)
    draw([c for c in mut if c["op"] == "swap_recipe" and c["hazards"] == 0], 4, 2)
    draw([c for c in mut if c["lp"] >= 0.99 * c["rate"] and c["hazards"] == 0], 12, 6)
    draw([c for c in mut if c["tight"] and c["hazards"] == 0], 6, 8)
    draw([c for c in mut if c["hazards"] == 0 and not c["tight"]], 4, 9)
    sel[batch] = chosen
    sel[f"{batch}_seed"] = SEED + seed_off
    (exam / "selection.json").write_text(json.dumps(sel, indent=1))
    by = {c["id"]: c for c in pool}
    rows = [by[i] for i in chosen]
    print(
        batch,
        len(rows),
        "hazard",
        sum(r["hazards"] > 0 for r in rows),
        "near-full",
        sum(r["lp"] >= 0.99 * r["rate"] for r in rows),
        "tight",
        sum(r["tight"] for r in rows),
    )


def model_state(which: str) -> dict[str, str]:
    h = {}
    for f in MODEL_FILES[which]:
        h[f] = hashlib.sha256((REPO / f).read_bytes()).hexdigest()[:16]
    return h


def check_frozen(which: str, draft: bool = False) -> str:
    tag = TAGS[which]
    exists = (
        subprocess.run(
            ["git", "-C", str(REPO), "rev-parse", "-q", "--verify", f"refs/tags/{tag}"],
            capture_output=True,
        ).returncode
        == 0
    )
    if draft:
        if exists:
            raise SystemExit(f"tag {tag} exists: predict against it, not as a draft")
        return "draft " + json.dumps(model_state(which), sort_keys=True)
    for f in MODEL_FILES[which]:
        want = subprocess.run(
            ["git", "-C", str(REPO), "show", f"{tag}:{f}"], capture_output=True, check=True
        ).stdout
        if want != (REPO / f).read_bytes():
            raise SystemExit(f"{f} differs from tag {tag}: the model is not the frozen one")
    return subprocess.run(
        ["git", "-C", str(REPO), "rev-parse", tag], capture_output=True, text=True, check=True
    ).stdout.strip()


def cmd_predict(exam: Path, batch: str, which: str, draft: bool = False) -> None:
    tag_sha = check_frozen(which, draft)
    fm = __import__("flow_model" if which == "v1" else f"flow_model_{which}")
    gd = load_seed()
    sel = json.loads((exam / "selection.json").read_text())
    pool = {
        json.loads(line)["id"]: json.loads(line)
        for line in (exam / "pool.jsonl").read_text().splitlines()
    }
    out = []
    for i in sel[batch]:
        r = pool[i]
        task = Task.load(r["task"], r["rate"])
        sub = Submission.from_json(json.loads((exam / "layouts" / f"{i}.json").read_text()))
        f = fm.Flow(task, sub, gd)
        res = f.solve(ranges=True)
        mach, ins = {}, {}
        for k, q in f.machines.items():
            lo, hi = res["machine_range"][k]
            mach[key_of(q.position.x, q.position.y)] = [
                lo,
                hi,
                res["machines"][k],
                res["machine_cap"][k],
            ]
        for k, (lo, hi) in res["inserter_range"].items():
            q = f.ps[k]
            ins[key_of(q.position.x, q.position.y)] = [
                lo,
                hi,
                sum(res["inserters"].get(k, {}).values()),
            ]
        out.append(
            {
                "id": i,
                "task": r["task"],
                "rate": r["rate"],
                "sha": r["sha"],
                "model": which,
                "tag_sha": tag_sha,
                "lp_rate": res["rate"],
                "predicted_rate": 0.0 if res["hazards"] else res["rate"],
                "hazards": res["hazards"],
                "unmodelled": len(res["unmodelled"]),
                "machines": mach,
                "inserters": ins,
            }
            | (
                {
                    "model_state": model_state(which),
                    "fixed_point": res["fixed_point"],
                    "split_unsure": [
                        {
                            "machine": key_of(
                                f.ps[s["machine"]].position.x, f.ps[s["machine"]].position.y
                            ),
                            "inserters": [
                                key_of(f.ps[k].position.x, f.ps[k].position.y)
                                for k in s["inserters"]
                            ],
                            "min_diff": s["min_diff"],
                            "output": s["output"],
                        }
                        for s in res["split_unsure"]
                    ],
                }
                if "fixed_point" in res
                else {}
            )
        )
        print(i, round(res["rate"], 3), "haz" if res["hazards"] else "", flush=True)
    (exam / f"predictions-{batch}-{which}.jsonl").write_text(
        "".join(json.dumps(x, default=str) + "\n" for x in out)
    )


def committed(path: Path) -> bool:
    rel = str(path.relative_to(REPO))
    st = subprocess.run(
        ["git", "-C", str(REPO), "status", "--porcelain", "--", rel], capture_output=True, text=True
    ).stdout
    tracked = (
        subprocess.run(
            ["git", "-C", str(REPO), "ls-files", "--error-unmatch", rel], capture_output=True
        ).returncode
        == 0
    )
    return tracked and not st.strip()


def cmd_run(exam: Path, batch: str, which: str, short: bool = False) -> None:
    pred = exam / f"predictions-{batch}-{which}.jsonl"
    if not committed(pred):
        raise SystemExit(
            f"{pred.name} is not committed: no game run before the prediction is on record"
        )
    check_frozen(which)
    (exam / "probes").mkdir(exist_ok=True)
    for line in pred.read_text().splitlines():
        p = json.loads(line)
        for tag, warm in (("w18000", None),) if short else (("w18000", None), ("w108000", 108000)):
            out = exam / "probes" / f"{p['id']}-{tag}.json"
            if out.exists():
                continue
            cmd = [
                str(LOCAL / "bin/capped.sh"),
                "uv",
                "run",
                "python",
                str(HERE / "flow_probe.py"),
                p["task"],
                str(exam / "layouts" / f"{p['id']}.json"),
                "--rate",
                str(p["rate"]),
                "-o",
                str(out),
            ]
            if warm:
                cmd[-2:-2] = ["--warmup", str(warm)]
            subprocess.run(cmd, cwd=LOCAL, timeout=900, check=False, capture_output=True)
            print(p["id"], tag, "done" if out.exists() else "FAILED", flush=True)


def within(meas: float, lo: float, hi: float, tol: float) -> bool:
    return lo - tol <= meas <= hi + tol


def cmd_score(exam: Path, batch: str, which: str) -> None:
    rows = []
    ent = {"machines": [0, 0], "inserters": [0, 0]}
    for line in (exam / f"predictions-{batch}-{which}.jsonl").read_text().splitlines():
        p = json.loads(line)
        pj = exam / "probes" / f"{p['id']}-w18000.json"
        sj = exam / "probes" / f"{p['id']}-w108000.json"
        row: dict[str, Any] = {
            "id": p["id"],
            "target": p["rate"],
            "pred": p["predicted_rate"],
            "lp": p["lp_rate"],
            "hazard": bool(p["hazards"]),
        }
        if not pj.exists():
            row["verdict"] = "undecided"
            row["why"] = "no probe"
            rows.append(row)
            continue
        r = json.loads(pj.read_text())["result"]
        if "rate" not in r:
            row.update(verdict="undecided", why="; ".join(r.get("problems", []))[:80])
            rows.append(row)
            continue
        meas = r["rate"]
        row["meas"] = meas
        err = (p["predicted_rate"] - meas) / p["rate"]
        row["err"] = err
        row["judge_ok"] = r.get("ok")
        row["pred_pass"] = p["predicted_rate"] >= 0.99 * p["rate"]
        row["meas_pass"] = meas >= 0.99 * p["rate"]
        row["clog"] = meas <= 0.1 * p["lp_rate"]
        if p["unmodelled"]:
            row["verdict"] = "abstain"
        else:
            row["verdict"] = "hit" if abs(err) <= 0.01 else "miss"
        row["loose_hit"] = abs(err) <= 0.03
        if sj.exists() and not row["hazard"]:
            s = json.loads(sj.read_text())
            T = s["window_ticks"] / 60
            mw = ml = 0
            for m in s["machines"]:
                k = key_of(m["x"], m["y"])
                if k in p["machines"]:
                    lo, hi, _mod, cap = p["machines"][k]
                    ent["machines"][1] += 1
                    ok = within(m["crafts"] / T, lo, hi, max(0.03 * cap, 0.01))
                    ent["machines"][0] += ok
                    mw += ok
                    ml += 1
            iw = il = 0
            for i in s["inserters"]:
                k = key_of(i["x"], i["y"])
                if k in p["inserters"]:
                    lo, hi, _m = p["inserters"][k]
                    mv = i["moved"] if isinstance(i["moved"], dict) else {}
                    ent["inserters"][1] += 1
                    ok = within(sum(mv.values()) / T, lo, hi, max(0.03 * (hi or 1), 0.02))
                    ent["inserters"][0] += ok
                    iw += ok
                    il += 1
            row["machines_in"] = f"{mw}/{ml}"
            row["inserters_in"] = f"{iw}/{il}"
            row["steady_rate"] = s["result"].get("rate")
        rows.append(row)
    (exam / f"score-{batch}-{which}.json").write_text(
        json.dumps({"rows": rows, "entities": ent}, indent=1, default=str)
    )
    cnt = {k: sum(r["verdict"] == k for r in rows) for k in ("hit", "miss", "abstain", "undecided")}
    dec = [r for r in rows if "meas" in r]
    cm = {
        "TP": sum(r["pred_pass"] and r["meas_pass"] for r in dec),
        "FP": sum(r["pred_pass"] and not r["meas_pass"] for r in dec),
        "FN": sum(not r["pred_pass"] and r["meas_pass"] for r in dec),
        "TN": sum(not r["pred_pass"] and not r["meas_pass"] for r in dec),
    }
    hz = {
        "flagged_clogged": sum(r["hazard"] and r["clog"] for r in dec),
        "flagged_not_clogged": sum(r["hazard"] and not r["clog"] for r in dec),
        "unflagged_clogged": sum(not r["hazard"] and r["clog"] for r in dec),
        "unflagged_ok": sum(not r["hazard"] and not r["clog"] for r in dec),
    }
    print(
        json.dumps(
            {
                "verdicts": cnt,
                "loose_hits_3pct": sum(r.get("loose_hit", False) for r in dec),
                "n": len(dec),
                "pass_fail": cm,
                "hazard": hz,
                "entities_in_range": ent,
            }
        )
    )
    for r in rows:
        print(
            f"{r['id']:14} tgt {r['target']:6} pred {r['pred']:8.3f} meas {r.get('meas', float('nan')):8.3f} err {100 * r.get('err', 0):6.2f}% {r['verdict']:9} {'HAZ' if r['hazard'] else '   '} {'CLOG' if r.get('clog') else '    '} M {r.get('machines_in', '-')} I {r.get('inserters_in', '-')}"
        )


def main(argv: list[str]) -> int:
    cmd, exam = argv[0], Path(argv[1])
    which = argv[argv.index("--model") + 1] if "--model" in argv else "v1"
    if cmd == "pool":
        cmd_pool(exam)
    elif cmd == "select":
        cmd_select(exam)
    elif cmd == "predict":
        cmd_predict(exam, argv[2], which, "--draft" in argv)
    elif cmd == "select-c":
        cmd_select_c(exam)
    elif cmd == "select-d":
        cmd_select_c(exam, "D", 4)
    elif cmd == "run":
        cmd_run(exam, argv[2], which, "--short" in argv)
    elif cmd == "score":
        cmd_score(exam, argv[2], which)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
