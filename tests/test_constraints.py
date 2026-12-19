"""plan-phase10 10A: the area budget in the solver's model, and the rate as the objective
(``maximize_rate``); the default path (no budget, no maximize_rate) unchanged.

The CP-SAT cases use the given palette's 2:1 x1 circuit period (three machines, a
second or so per model) and small boxes; expected numbers come from an unbounded run of
the same code or from the seed data, never typed in."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from fgen.compare import runner
from fgen.compare.table import max_rate_md
from fgen.compare.variants import VariantSet
from fgen.gen import direct_chain as dc
from fgen.gen import max_rate
from fgen.gen.base import CONSTRAINT, OVER_BUDGET, Infeasible
from fgen.gen.throughput import machine_rate
from fgen.solve import cpsat, cycle

REPO = Path(__file__).resolve().parents[1]
needs_ortools = pytest.mark.skipif(not cpsat.available(), reason=cpsat.INSTALL_HINT)
SMALL = dc.DirectChainParams(target_rate=1.0, backend="cpsat", palette="given", time_limit=20.0)
EXH = dc.DirectChainParams(target_rate=2.0, backend="exhaustive", time_limit=30.0)


def _fingerprint(res: cycle.SolveResult) -> tuple:
    """Everything deterministic about a solve: the periods (size, placements), the
    deterministic time, the model and prune counts, the proof flags."""
    st = res.stats
    return (
        [(p.width, p.height, sorted(map(repr, p.placements))) for p in res.periods],
        [(p.width, p.height) for p in res.seen],
        st.nodes.get("cp_det_ms"),
        st.nodes.get("cp_models"),
        sorted(st.pruned.items()),
        st.proven,
        st.unproven_infeasible,
        st.variables.get("budget_spent_ms"),
    )


def _small_plan(gd):
    pl = dc.plans(SMALL, gd)[0]
    assert pl.spec.machines() == 3 and pl.periods == 1
    return pl


# ---- default unchanged (plan-phase9 §7) --------------------------------------------


@needs_ortools
def test_no_bound_is_the_unchanged_driver(gd):
    """``max_area=None`` and not passing it are the same call: same periods, same
    deterministic time, same counts (the anytime driver with its staged palette)."""
    spec = dc.plans(replace(SMALL, palette="full"), gd)[0].spec
    a = cpsat.solve(spec, gd, time_limit=3.0)
    b = cpsat.solve(spec, gd, time_limit=3.0, max_area=None)
    assert _fingerprint(a) == _fingerprint(b)


def test_memo_key_and_solver_call_without_a_budget(gd, monkeypatch):
    pl = dc.plans(EXH, gd)[0]
    p = replace(EXH, backend="cpsat")
    key = (pl.spec, id(gd), 1, p.time_limit, "cpsat", p.preset, p.prove)
    assert dc._memo_key(pl.spec, gd, 1, p.time_limit, "cpsat", p.preset, p.prove) == key
    assert dc.period_cap(pl, p) is None
    calls = []
    real = dc.solve_period(pl.spec, gd, 1, EXH.time_limit, "exhaustive")

    def fake(spec, gd_, **kw):
        calls.append(kw)
        return real

    monkeypatch.setattr(cpsat, "solve", fake)
    dc._SOLVED.clear()
    per, info = dc.period_for(pl, p, gd)
    assert per is real.best and "area_budget" not in info
    assert calls and all("max_area" not in kw for kw in calls)  # the call as before
    assert key in dc._SOLVED
    dc._SOLVED.clear()


def test_period_cap_from_the_budgets(gd, monkeypatch):
    p = replace(EXH, backend="cpsat")
    pls = dc.plans(EXH, gd)
    two = next(pl for pl in pls if pl.periods == 2)
    assert dc.period_cap(two, replace(p, max_area=201)) == 100
    assert dc.period_cap(two, replace(p, max_area=201, max_period_area=90)) == 90
    assert dc.period_cap(two, replace(p, max_period_area=90)) == 90
    assert dc.period_cap(two, replace(EXH, max_area=201)) is None  # exhaustive: F2 filter
    assert dc.period_cap(two, replace(p, max_area=201, layout="baseline")) is None
    calls = []
    real = dc.solve_period(two.spec, gd, 1, EXH.time_limit, "exhaustive")

    def fake(spec, gd_, **kw):
        calls.append(kw)
        return real

    monkeypatch.setattr(cpsat, "solve", fake)
    dc._SOLVED.clear()
    big = real.best.area * two.periods
    dc.period_for(two, replace(p, max_area=big), gd)
    assert calls[0]["max_area"] == real.best.area
    key = dc._memo_key(two.spec, gd, 1, p.time_limit, "cpsat", p.preset, p.prove, real.best.area)
    assert key in dc._SOLVED and key[-1] == ("max_area", real.best.area)
    dc._SOLVED.clear()


def test_solve_period_bound_needs_cpsat(gd):
    pl = dc.plans(EXH, gd)[0]
    with pytest.raises(ValueError, match="CP-SAT"):
        dc.solve_period(pl.spec, gd, 1, 1.0, "exhaustive", max_area=100)


# ---- the bound in the model ---------------------------------------------------------


@needs_ortools
@pytest.mark.parametrize("preset", ["compact", "cheap"])
def test_bound_in_the_model(gd, preset):
    """Below the period's minimum: proven infeasible (also under ``cheap``, which never
    closes without a bound); at the minimum: a period within it."""
    pl = _small_plan(gd)
    proved = cpsat.solve(pl.spec, gd, time_limit=SMALL.time_limit, prove=True)
    least = proved.best.area  # the proof driver's minimum, the same code
    under = cpsat.solve(pl.spec, gd, time_limit=SMALL.time_limit, max_area=least - 1, preset=preset)
    assert under.best is None and under.stats.proven
    at = cpsat.solve(pl.spec, gd, time_limit=SMALL.time_limit, max_area=least, preset=preset)
    assert at.best is not None
    assert all(p.area <= least for p in at.periods)
    # the proof driver with the bound
    pu = cpsat.solve(pl.spec, gd, time_limit=SMALL.time_limit, prove=True, max_area=least - 1)
    assert pu.best is None and pu.stats.proven


@needs_ortools
def test_generate_with_the_budget_in_the_model(gd):
    pl = _small_plan(gd)
    least = cpsat.solve(pl.spec, gd, time_limit=SMALL.time_limit, prove=True).best.area
    p = replace(SMALL, max_area=least, members=(f"{dc.type_name(pl)} full",))
    dc._SOLVED.clear()
    unit = dc.generate(p, gd, suggest=False)
    ab = unit.meta["period"]["area_budget"]
    assert unit.meta["period"]["area"] <= least
    assert ab["in_model"] == {"period_cap": least} and "binding" not in ab
    with pytest.raises(Infeasible) as e:
        dc.generate(replace(p, max_area=least - 1), gd, suggest=False)
    assert CONSTRAINT in e.value.reason and "proven: no 3-machine period" in e.value.reason
    assert runner.classify("Infeasible", e.value.reason)["kind"] == "constraint"
    dc._SOLVED.clear()


def test_no_period_within_the_box_is_over_budget(gd, monkeypatch):
    pl = dc.plans(EXH, gd)[0]
    st = cycle.SolveStats()
    st.timed_out, st.unproven_infeasible = True, True
    monkeypatch.setattr(dc, "solve_period", lambda *a, **k: cycle.SolveResult([], st))
    p = replace(EXH, backend="cpsat", max_area=120)
    with pytest.raises(Infeasible) as e:
        dc.period_for(pl, p, gd)
    assert OVER_BUDGET in e.value.reason and "at most 120 tiles" in e.value.reason
    assert runner.classify("Infeasible", e.value.reason)["kind"] == "over-budget"
    st.proven = True
    with pytest.raises(Infeasible, match="task constraint: max_area=120: proven"):
        dc.period_for(pl, p, gd)


# ---- the rate as the objective ------------------------------------------------------


def test_candidates_from_the_data(gd):
    p = replace(EXH, maximize_rate=True, max_machines=10, target_rate=0.1)
    one = machine_rate(gd, p.recipe, p.machine)
    got = max_rate.candidates(p, gd)
    rates = [r for r, _ in got]
    assert rates == sorted(set(rates), reverse=True)
    # every type of plans() within the cap, k copies: k * period machines <= 10
    want = set()
    for pl in dc.plans(replace(p, maximize_rate=False, target_rate=one), gd):
        k = 1
        while k * pl.spec.machines() <= 10:
            want.add(round(k * pl.rate, 6))
            k += 1
    assert set(rates) == want
    # above the largest candidate every type is beyond the cap (decided before solving)
    top = rates[0]
    above = replace(p, maximize_rate=False, target_rate=top + one / 2)
    kept, _ = dc.constrain(above, gd, list(enumerate(dc.plans(above, gd))))
    assert kept == []
    # the floor
    assert all(r >= 2 for r, _ in max_rate.candidates(replace(p, target_rate=2.0), gd))


def test_maximize_rate_needs_a_unit_limit(gd):
    for p in (
        replace(EXH, maximize_rate=True),
        replace(EXH, maximize_rate=True, max_period_area=200),
    ):
        with pytest.raises(Infeasible) as e:
            dc.generate(p, gd, suggest=False)
        assert runner.classify("Infeasible", e.value.reason)["kind"] == "rejected"
    with pytest.raises(Infeasible) as e:
        dc.generate(replace(EXH, maximize_rate=True, max_machines=2), gd, suggest=False)
    assert runner.classify("Infeasible", e.value.reason)["kind"] == "constraint"


def test_maximize_rate_exact(gd):
    p = replace(EXH, palette="given", prove=True, maximize_rate=True, max_machines=6)
    p = replace(p, target_rate=0.5)
    unit = dc.generate(p, gd, suggest=False)
    mr = unit.meta["max_rate"]
    top = max_rate.candidates(p, gd)[0][0]
    assert mr["rate"] == top and mr["bound"] == "exact"
    assert mr["tried"][0]["status"] == "ok" and len(mr["tried"]) == 1
    same = dc.generate(replace(p, maximize_rate=False, target_rate=top), gd, suggest=False)
    assert same.layout == unit.layout  # the try is an ordinary generation at that rate
    assert unit.meta["params"] == dc.params_json(p)


def test_maximize_rate_bound_kinds(gd, monkeypatch):
    p = replace(EXH, maximize_rate=True, max_machines=10, target_rate=0.5)
    cands = [r for r, _ in max_rate.candidates(p, gd)]
    real = dc.generate
    outcomes = {cands[0]: "timed out", cands[1]: f"{CONSTRAINT} nope"}

    def fake(q, gd_, suggest=True):
        if q.target_rate in outcomes:
            raise Infeasible(f"x: {outcomes[q.target_rate]}")
        return real(replace(q, target_rate=cands[-1]), gd_, suggest=suggest)

    monkeypatch.setattr(dc, "generate", fake)
    unit = max_rate.generate(p, gd)
    mr = unit.meta["max_rate"]
    assert mr["rate"] == cands[2] and mr["bound"] == "lower bound"
    assert [t["kind"] for t in mr["tried"][:2]] == ["time-box", "constraint"]
    outcomes[cands[0]] = f"{CONSTRAINT} nope"
    assert max_rate.generate(p, gd).meta["max_rate"]["bound"] == "exact"
    outcomes.update({c: "timed out" for c in cands})
    with pytest.raises(Infeasible) as e:
        max_rate.generate(p, gd)
    assert runner.classify("Infeasible", e.value.reason)["kind"] == "time-box"
    assert e.value.reason.count("rate ") == len(cands)


def test_maximize_rate_row_table_and_library_params(gd, tmp_path):
    vs = {
        "name": "mr",
        "family": "direct-chain",
        "base": {"recipe": "electronic-circuit", "target_rate": 0.5, "backend": "exhaustive"},
        "variants": [{"name": "m6", "params": {"maximize_rate": True, "max_machines": 6}}],
        "rank": "rate",
    }
    path = tmp_path / "mr.json"
    path.write_text(json.dumps(vs))
    vset = VariantSet.load(path)
    rows, _ = runner.run(gd, vset)
    row = rows[0]
    assert row["status"] == "ok" and row["max_rate"]["bound"] == "exact"
    assert row["params"]["maximize_rate"] is True
    sp = runner.solution_params(row)
    assert "maximize_rate" not in sp and sp["target_rate"] == row["max_rate"]["rate"]
    md = "\n".join(max_rate_md(rows))
    assert "## Maximized rate" in md and "| exact |" in md
    bad = {**vs, "variants": [{"name": "x", "params": {"maximize_rate": "yes"}}]}
    path.write_text(json.dumps(bad))
    with pytest.raises(ValueError, match="maximize_rate"):
        VariantSet.load(path)


def test_max_rate_variant_file_loads():
    vset = VariantSet.load(REPO / "config" / "variants" / "max-rate-circuit.json")
    ms = vset.members()
    assert ms and all(m.params.maximize_rate for m in ms)
    assert vset.rank == "rate"
