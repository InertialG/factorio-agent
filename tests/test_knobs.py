"""plan-phase9 F2: the two outside knobs -- task-level constraints (area budget, machine
cap, allowed entities, ore budget) and the objective (``rank: "rate"`` with the rate
sweep's summary) -- and the default (nothing set) unchanged.

Every solve here is the exhaustive backend (seconds) or a stand-in result; no CP-SAT
model is built. Expected numbers come from the seed data or from an unconstrained run
of the same code, never typed in."""

from __future__ import annotations

import json
import math
from dataclasses import asdict, replace
from fractions import Fraction
from pathlib import Path

import pytest

from fgen.blueprint import library as blib
from fgen.cli import main, parse_budget
from fgen.compare import runner
from fgen.compare.families import SiteParams, params_json, registry
from fgen.compare.variants import VariantSet
from fgen.gen import direct_chain as dc
from fgen.gen import portfolio
from fgen.gen.base import CONSTRAINT, OVER_BUDGET, Infeasible
from fgen.geom import footprint
from fgen.site import decide
from fgen.solve import cycle
from fgen.terrain.model import Terrain

REPO = Path(__file__).resolve().parents[1]
CIRCUIT = dc.DirectChainParams(target_rate=2.0, backend="exhaustive", time_limit=30.0)
RED = dc.DirectChainParams(recipe="automation-science-pack", target_rate=1.0, backend="cpsat")
GREEN = dc.DirectChainParams(
    recipe="logistic-science-pack",
    target_rate=0.5,
    backend="cpsat",
    belt_inputs=("electronic-circuit",),
)
KNOBS = ("max_area", "max_period_area", "max_machines", "allowed_entities")


def _needs_cpsat(p: dc.DirectChainParams) -> None:
    from fgen.solve import cpsat

    if p.backend == "cpsat" and not cpsat.available():
        pytest.skip("plans() of a CP-SAT chain checks that OR-Tools is installed")


# ---- default unchanged -------------------------------------------------------------


def test_params_json_leaves_the_knobs_out_at_their_defaults():
    d = dc.params_json(CIRCUIT)
    assert not set(KNOBS) & set(d)
    full = asdict(CIRCUIT)
    for k in (*dc.SELECTION_DEFAULTS, *dc.KNOB_DEFAULTS):
        full.pop(k)
    assert d == full  # the bytes of every table written before F2
    assert all(k in dc.LEGACY for k in KNOBS)
    set_ = dc.params_json(replace(CIRCUIT, max_area=100, allowed_entities=("inserter",)))
    assert set_["max_area"] == 100 and set_["allowed_entities"] == ("inserter",)
    site = SiteParams("automation-science-pack", 1.0, ("iron-ore",))
    assert "ore_budget" not in params_json(site)
    assert params_json(replace(site, ore_budget={"iron-ore": 2.0}))["ore_budget"] == {
        "iron-ore": 2.0
    }


@pytest.mark.parametrize("p", [CIRCUIT, RED, GREEN], ids=["circuit", "red", "green"])
def test_no_constraint_filters_nothing(gd, p):
    _needs_cpsat(p)
    options = list(enumerate(dc.plans(p, gd)))
    kept, lines = dc.constrain(p, gd, options)
    assert kept == options and lines == []
    assert dc.palette(p, gd) == dc.palette(replace(p, allowed_entities=()), gd)


def test_portfolio_members_unchanged_by_default(gd):
    _needs_cpsat(RED)
    ms, fails = portfolio.members(RED, gd)
    # the same construction without the constraint step (task A / E1)
    want = []
    for i, pl in enumerate(dc.plans(RED, gd)):
        if dc._capacity_problems(pl, RED, gd):
            continue
        for name, sp, _ in portfolio.level_covers(pl.spec, gd):
            want.append((i, name, sp))
    assert [(m.plan, m.level, m.pl.spec) for m in ms] == want
    assert not any(CONSTRAINT in line for _, line in fails)


# ---- machine cap -------------------------------------------------------------------


def test_machine_cap_filters_types_not_plans(gd):
    _needs_cpsat(RED)
    before = dc.plans(RED, gd)
    p = replace(RED, max_machines=12)
    options = list(enumerate(dc.plans(p, gd)))
    assert [pl for _, pl in options] == before  # plans() is untouched: order and output
    kept, lines = dc.constrain(p, gd, options)
    assert kept == [(i, pl) for i, pl in options if dc.unit_machines(pl) <= 12]
    assert {i for i, _ in lines} == {i for i, pl in options if dc.unit_machines(pl) > 12}
    assert all(CONSTRAINT in line and "max_machines=12" in line for _, line in lines)
    names = {dc.type_name(pl) for _, pl in kept}
    assert any(n.startswith("1:10 x1") for n in names) and any(
        n.startswith("1:5 x2") for n in names
    )


def test_machine_cap_in_the_portfolio_members(gd):
    _needs_cpsat(RED)
    ms, fails = portfolio.members(replace(RED, max_machines=11), gd)
    assert ms and all(m.machines <= 11 for m in ms)
    assert any(CONSTRAINT in line for _, line in fails)


def test_machine_cap_ruling_out_everything_is_a_constraint_row(gd):
    with pytest.raises(Infeasible) as e:
        dc.generate(replace(CIRCUIT, max_machines=4), gd, suggest=False)
    assert runner.classify("Infeasible", e.value.reason)["kind"] == "constraint"


# ---- area budget -------------------------------------------------------------------


def _machine_tiles(gd, pl):
    return pl.periods * sum(
        st.count * math.prod(footprint.size(gd, st.machine)) for st in pl.spec.stages
    )


def test_area_budget_below_the_machines_footprint_is_decided_before_solving(gd, monkeypatch):
    options = list(enumerate(dc.plans(CIRCUIT, gd)))
    least = min(_machine_tiles(gd, pl) for _, pl in options)
    p = replace(CIRCUIT, max_area=least)
    kept, lines = dc.constrain(p, gd, options)
    assert kept == [(i, pl) for i, pl in options if _machine_tiles(gd, pl) <= least]
    assert all("its machines alone cover" in ln for _, ln in lines)
    # below every footprint: no solve at all
    monkeypatch.setattr(dc, "solve_period", lambda *a, **k: pytest.fail("solved"))
    with pytest.raises(Infeasible) as e:
        dc.generate(replace(CIRCUIT, max_area=least - 1), gd, suggest=False)
    assert runner.classify("Infeasible", e.value.reason)["kind"] == "constraint"
    per = min(_machine_tiles(gd, pl) // pl.periods for _, pl in options)
    assert not dc.constrain(replace(CIRCUIT, max_period_area=per - 1), gd, options)[0]
    assert dc.constrain(replace(CIRCUIT, max_period_area=per), gd, options)[0]


def test_area_budget_below_the_solver_floor_is_decided_before_solving(gd, monkeypatch):
    """plan-phase10 10E (9-knobs §8 todo 2): a type whose smallest period the CP-SAT
    solve searches (its own size bound, static) already exceeds the budget gets no
    member and a ``constraint`` line; the floor is never above a period the solver
    found (the knobs table's rows), and only the CP-SAT solve uses it."""
    _needs_cpsat(GREEN)
    rows = [json.loads(x) for x in (REPO / "compare/knobs-green-rate.jsonl").open()]
    for r in rows:  # every solved period in the table is at or above its type's floor
        if r["status"] != "ok":
            continue
        p = replace(GREEN, target_rate=r["params"]["target_rate"])
        pl = next(pl for pl in dc.plans(p, gd) if dc.type_name(pl) == r["period"]["type"])
        lo = dc.solver_period_floor(pl.spec, gd)
        assert lo is not None and _machine_tiles(gd, pl) // pl.periods <= lo
        assert lo <= r["period"]["area"]
    p = replace(GREEN, target_rate=1.0)
    options = list(enumerate(dc.plans(p, gd)))
    floors = {i: dc.solver_period_floor(pl.spec, gd) * pl.periods for i, pl in options}
    budget = sorted(set(floors.values()))[1]  # rules some types out, keeps others
    kept, lines = dc.constrain(replace(p, max_area=budget), gd, options)
    assert [i for i, _ in kept] == [i for i, _ in options if floors[i] <= budget]
    floor_lines = [ln for _, ln in lines if "the solver's smallest period" in ln]
    assert floor_lines and all(  # the footprint line first where it already decides
        "its machines alone cover" in ln for _, ln in lines if ln not in floor_lines
    )
    assert all(runner.classify("Infeasible", ln)["kind"] == "constraint" for _, ln in lines)
    # below every floor: no member, no solve
    monkeypatch.setattr(dc, "solve_period", lambda *a, **k: pytest.fail("solved"))
    low = replace(p, max_area=min(floors.values()) - 1)
    assert not dc.constrain(low, gd, options)[0]
    assert not portfolio.members(low, gd)[0]
    with pytest.raises(Infeasible) as e:
        dc.generate(low, gd, suggest=False)
    assert runner.classify("Infeasible", e.value.reason)["kind"] == "constraint"
    # the exhaustive search has other sizes: no floor there
    assert dc.floor_reasons(replace(CIRCUIT, max_area=1), dc.plans(CIRCUIT, gd)[0], gd) == []


def test_area_budget_keeps_the_unconstrained_answer_when_it_fits(gd):
    free = dc.generate(CIRCUIT, gd, suggest=False)
    area = free.meta["period"]["area"] * free.meta["periods"]
    at = dc.generate(replace(CIRCUIT, max_area=area), gd, suggest=False)
    assert at.layout == free.layout
    assert at.meta["period"]["area_budget"]["binding"] is False
    per = dc.generate(replace(CIRCUIT, max_period_area=free.meta["period"]["area"]), gd)
    assert per.layout == free.layout


def test_area_budget_below_a_proven_minimum_is_a_constraint(gd):
    free = dc.generate(CIRCUIT, gd, suggest=False)
    area = free.meta["period"]["area"] * free.meta["periods"]
    with pytest.raises(Infeasible) as e:
        dc.generate(replace(CIRCUIT, max_area=area - 1), gd, suggest=False)
    assert "proven" in e.value.reason and f"max_area={area - 1}" in e.value.reason
    f = runner.classify("Infeasible", e.value.reason)
    assert f["kind"] == "constraint"


def _stand_in(gd, proven: bool, extra_area: int):
    """The real 3:2 period, and a copy widened by ``extra_area`` columns put first."""
    pl = dc.plans(CIRCUIT, gd)[0]
    real = dc.solve_period(pl.spec, gd, 1, CIRCUIT.time_limit, "exhaustive").best
    assert real is not None
    big = replace(real, width=real.width + extra_area)
    stats = cycle.SolveStats()
    stats.proven = proven
    return pl, real, big, stats


def test_area_budget_picks_a_seen_period_that_fits(gd, monkeypatch):
    pl, real, big, stats = _stand_in(gd, proven=False, extra_area=5)
    res = cycle.SolveResult([big], stats, seen=[real])
    monkeypatch.setattr(dc, "solve_period", lambda *a, **k: res)
    p = replace(CIRCUIT, max_area=real.area)
    per, info = dc.period_for(pl, p, gd)
    assert per is real
    assert info["area_budget"] == {
        "budget": {"max_area": real.area},
        "best_area": big.area,
        "periods_seen": 2,
        "chosen_area": real.area,
        "binding": True,
        "fitting": 1,
    }


def test_area_budget_unproven_is_over_budget(gd, monkeypatch):
    pl, real, big, stats = _stand_in(gd, proven=False, extra_area=5)
    res = cycle.SolveResult([big], stats)
    monkeypatch.setattr(dc, "solve_period", lambda *a, **k: res)
    with pytest.raises(Infeasible) as e:
        dc.period_for(pl, replace(CIRCUIT, max_area=real.area), gd)
    assert OVER_BUDGET in e.value.reason and CONSTRAINT not in e.value.reason
    assert runner.classify("Infeasible", e.value.reason)["kind"] == "over-budget"
    # proven, but under a preset whose first term is not the area: still unproven
    stats.proven = True
    cheap = replace(CIRCUIT, backend="cpsat", preset="cheap", max_area=real.area)
    with pytest.raises(Infeasible, match="over budget"):
        dc.period_for(pl, cheap, gd)
    with pytest.raises(Infeasible, match="task constraint"):
        dc.period_for(pl, replace(cheap, preset="compact"), gd)


def test_area_budget_on_the_baseline(gd):
    p = replace(CIRCUIT, layout="baseline")
    free = dc.generate(p, gd, suggest=False)
    area = free.meta["period"]["area"] * free.meta["periods"]
    assert dc.generate(replace(p, max_area=area), gd).layout == free.layout
    with pytest.raises(Infeasible, match="hand-written period"):
        dc.generate(replace(p, max_area=area - 1), gd, suggest=False)


# ---- allowed entities --------------------------------------------------------------


def test_allowed_entities_narrow_the_full_palette(gd):
    full = dc.palette(replace(CIRCUIT, backend="cpsat", palette="full"), gd)
    allowed = (full["inserters"][-1], full["inserters"][0], full["poles"][0], full["belts"][0])
    p = replace(CIRCUIT, backend="cpsat", palette="full", allowed_entities=allowed)
    got = dc.palette(p, gd)
    for k in ("inserters", "poles", "belts", "undergrounds"):
        assert got[k] == tuple(n for n in full[k] if n in allowed)  # a filter, order kept
    assert got["undergrounds"] == ()


def test_allowed_entities_primary_left_out(gd):
    full = dc.palette(replace(CIRCUIT, backend="cpsat", palette="full"), gd)
    others = [n for n in full["inserters"] if n != CIRCUIT.inserter]
    p = replace(
        CIRCUIT,
        backend="cpsat",
        palette="full",
        allowed_entities=(*others, full["poles"][0], full["belts"][0]),
    )
    got = dc.palette(p, gd)["inserters"]
    assert CIRCUIT.inserter not in got and got == tuple(sorted(others))  # as `exclude` does


def test_allowed_entities_on_the_given_palette_and_levels(gd):
    _needs_cpsat(GREEN)
    pal = dc.palette(GREEN, gd)
    keep = (*pal["inserters"], *pal["poles"], *pal["belts"])  # no undergrounds
    p = replace(GREEN, allowed_entities=keep)
    pl = dc.plans(p, gd)[0]
    assert pl.spec.undergrounds == ()
    names = [n for n, _, _ in portfolio.level_covers(pl.spec, gd)]
    assert "no-underground" not in names  # merged into full: the same spec (E1 levels)
    covers = dict((n, c) for n, _, c in portfolio.level_covers(pl.spec, gd))
    assert "no-underground" in covers["full"]
    given = replace(CIRCUIT, extra_inserters=("long-handed-inserter",))
    q = replace(given, allowed_entities=("long-handed-inserter", given.pole, given.belt))
    assert dc.palette(q, gd)["inserters"] == ("long-handed-inserter",)


def test_allowed_entities_failures(gd):
    with pytest.raises(Infeasible) as e:
        dc.plans(replace(CIRCUIT, allowed_entities=(CIRCUIT.pole, CIRCUIT.belt)), gd)
    assert CONSTRAINT in e.value.reason and "inserters" in e.value.reason
    with pytest.raises(Infeasible) as e:
        dc.plans(replace(CIRCUIT, allowed_entities=("fast-inserterr",)), gd)
    assert CONSTRAINT not in e.value.reason and e.value.suggestions
    assert runner.classify("Infeasible", e.value.reason)["kind"] == "rejected"
    machine = CIRCUIT.machine  # a machine is not a palette entity
    with pytest.raises(Infeasible, match="are not"):
        dc.plans(replace(CIRCUIT, allowed_entities=(machine,)), gd)
    with pytest.raises(Infeasible, match="positive integer"):
        dc.plans(replace(CIRCUIT, max_area=0), gd)


# ---- failure kinds -----------------------------------------------------------------


def test_classify_markers_and_order():
    c = f"a: {CONSTRAINT} max_machines=3: needs 5 machines"
    o = f"b: {OVER_BUDGET} max_area=9: none of the 2 periods fits; timed out"
    assert runner.classify("Infeasible", c)["kind"] == "constraint"
    assert runner.classify("Infeasible", o)["kind"] == "over-budget"  # the marker, not "timed out"
    proven = "c: solver found no 5-machine period (no period within the search bounds; x)"
    timed = "d: solver found no 5-machine period (timed out; x)"
    assert runner.classify("Infeasible", f"{c} | {proven}")["kind"] == "constraint"
    assert runner.classify("Infeasible", f"{c} | {timed}")["kind"] == "time-box"
    assert runner.classify("Infeasible", f"{c} | {o}")["kind"] == "over-budget"
    assert runner.classify("Infeasible", proven)["kind"] == "proven"  # unchanged
    assert runner.KIND_ORDER.index("over-budget") < runner.KIND_ORDER.index("constraint")


# ---- the rate objective ------------------------------------------------------------


def _row(variant, rate, status="ok", kind=None, tp=None, machines=5, **params):
    r = {
        "variant": variant,
        "family": "direct-chain",
        "params": {"recipe": "x", "target_rate": rate, **params},
        "inputs": {},
        "overrides": {"target_rate": rate, **params},
        "status": status,
    }
    if status == "ok":
        r["predicted"] = {
            "throughput": rate if tp is None else tp,
            "area": 10,
            "machines": machines,
        }
    else:
        r["failure"] = {"kind": kind, "parts": [kind]}
    return r


def test_rank_rate_takes_the_largest_rate():
    rows = [_row("a", 1.0), _row("b", 2.0, machines=9), _row("c", 2.0, machines=7)]
    assert [r["variant"] for r in runner.rank(rows, "rate")] == ["c", "b", "a"]
    assert runner.rank_key(rows[0], "rate")[0] == -1.0


def test_frontier():
    rows = [
        _row("m1", 1.0, max_machines=6),
        _row("m2", 2.0, max_machines=6),
        _row("m3", 3.0, "infeasible", "constraint", max_machines=6),
        _row("a1", 1.0, max_area=50),
        _row("a2", 2.0, "infeasible", "over-budget", max_area=50),
        _row("a3", 3.0, max_area=50),  # larger feasible after a failure: not monotone
        _row("t1", 1.0, max_area=99),
        _row("t2", 2.0, max_area=99, tp=2.4),
        _row("n1", 1.0, "infeasible", "proven", max_area=1),
        _row("n2", 2.0, "infeasible", "proven", max_area=1),
        _row("solo", 1.0, max_area=7),  # one rate: no group
    ]
    fr = {g["group"]: g for g in runner.frontier(rows)}
    assert set(fr) == {"max_machines=6", "max_area=50", "max_area=99", "max_area=1"}
    m = fr["max_machines=6"]
    assert (m["max_feasible"], m["variant"], m["bound"], m["monotone"]) == (
        2.0,
        "m2",
        "exact",
        True,
    )
    assert m["above"] == [
        {"value": 3.0, "variant": "m3", "status": "infeasible", "kind": "constraint"}
    ]
    a = fr["max_area=50"]
    assert (a["max_feasible"], a["bound"], a["monotone"]) == (3.0, "largest tried", False)
    t = fr["max_area=99"]
    assert (t["max_feasible"], t["throughput"], t["bound"]) == (2.0, 2.4, "largest tried")
    n = fr["max_area=1"]
    assert (n["max_feasible"], n["bound"]) == (None, "none feasible")
    rows[2]["failure"]["kind"] = "time-box"
    assert {g["group"]: g for g in runner.frontier(rows)}["max_machines=6"][
        "bound"
    ] == "lower bound"


# ---- variant files -----------------------------------------------------------------


def _vfile(tmp_path, base, **extra):
    d = {"name": "t", "family": "direct-chain", "base": base, "variants": [{"name": "a"}]}
    d.update(extra)
    f = tmp_path / "t.json"
    f.write_text(json.dumps(d))
    return f


@pytest.mark.parametrize(
    "bad",
    [
        {"max_area": -1},
        {"max_area": 2.5},
        {"max_machines": True},
        {"max_period_area": "100"},
        {"allowed_entities": "inserter"},
        {"allowed_entities": ["inserter", 3]},
    ],
)
def test_variant_file_rejects_bad_constraint_values(tmp_path, bad):
    with pytest.raises(ValueError):
        VariantSet.load(_vfile(tmp_path, {"recipe": "electronic-circuit", **bad}))
    assert main(["compare", str(_vfile(tmp_path, bad)), "--out-dir", str(tmp_path)]) == 1


def test_variant_file_fields(tmp_path):
    ok = {"max_area": 100, "max_machines": 5, "allowed_entities": ["inserter"]}
    vs = VariantSet.load(_vfile(tmp_path, ok, rank="rate", library_rerank=True))
    (m,) = vs.members()
    assert m.params.allowed_entities == ("inserter",) and vs.library_rerank
    assert vs.to_json()["library_rerank"] is True
    with pytest.raises(ValueError, match="library_rerank"):
        VariantSet.load(_vfile(tmp_path, {}, library_rerank="yes"))
    site = {
        "name": "s",
        "family": "site",
        "base": {"product": "automation-science-pack", "rate": 1, "resources": ["iron-ore"]},
        "variants": [{"name": "a", "params": {"ore_budget": {"iron-ore": -1}}}],
    }
    f = tmp_path / "s.json"
    f.write_text(json.dumps(site))
    with pytest.raises(ValueError, match="ore_budget"):
        VariantSet.load(f)


def test_the_knobs_variant_files_load():
    files = sorted((REPO / "config" / "variants").glob("knobs-*.json"))
    assert len(files) >= 2
    for f in files:
        vs = VariantSet.load(f)
        assert vs.members()


# ---- ore budget (site layer) -------------------------------------------------------


def _amount(gd, recipe, item):
    return Fraction(dict(gd.recipe(recipe).ingredients)[item]).limit_denominator()


def _made(gd, recipe, item):
    return Fraction(dict(gd.recipe(recipe).results)[item]).limit_denominator()


def test_ore_demand_from_the_recipes(gd):
    red = "automation-science-pack"
    got = decide.ore_demand(gd, red, 1.0, ("iron-ore", "copper-ore"))
    gear = _amount(gd, red, "iron-gear-wheel") / _made(gd, red, red)
    iron_per_gear = _amount(gd, "iron-gear-wheel", "iron-plate") / _made(
        gd, "iron-gear-wheel", "iron-gear-wheel"
    )
    ore_per_plate = _amount(gd, "iron-plate", "iron-ore") / _made(gd, "iron-plate", "iron-plate")
    copper = _amount(gd, red, "copper-plate") / _made(gd, red, red)
    cu_ore = _amount(gd, "copper-plate", "copper-ore") / _made(gd, "copper-plate", "copper-plate")
    assert got == {"iron-ore": gear * iron_per_gear * ore_per_plate, "copper-ore": copper * cu_ore}
    two = decide.ore_demand(gd, red, 2.0, ("iron-ore", "copper-ore"))
    assert two == {k: 2 * v for k, v in got.items()}  # linear in the rate
    # a resource without a mine is a fixture: no demand on it
    assert set(decide.ore_demand(gd, red, 1.0, ("iron-ore",))) == {"iron-ore"}


def test_ore_budget_verdict(gd):
    red = "automation-science-pack"
    res = ("iron-ore", "copper-ore")
    per = decide.ore_demand(gd, red, 1.0, res)
    enough = {k: float(v) for k, v in per.items()}
    v = decide.ore_budget(gd, red, 1.0, res, enough)
    assert v["ok"] and v["unused_budget"] == []
    decide.require_ore_budget(v)  # no raise
    short = {"iron-ore": float(per["iron-ore"]) / 2, "stone": 1.0}
    v = decide.ore_budget(gd, red, 1.0, res, short)
    assert not v["ok"] and v["binding"] == "iron-ore" and v["unused_budget"] == ["stone"]
    assert v["max_rate"] == pytest.approx(0.5)
    assert "budget" not in v["resources"]["copper-ore"]  # no budget: unlimited
    if v["chain_at_max_rate"] and "error" not in v["chain_at_max_rate"]:
        assert v["chain_at_max_rate"]["rate"] >= 0.5 - 1e-9
    with pytest.raises(Infeasible) as e:
        decide.require_ore_budget(v)
    assert CONSTRAINT in e.value.reason and "0.5/s" in e.value.reason
    assert runner.classify("Infeasible", e.value.reason)["kind"] == "constraint"


def test_site_member_over_its_ore_budget_is_refused_before_planning(gd):
    vs = VariantSet(
        "s",
        "site",
        base={"product": "automation-science-pack", "rate": 1.0, "resources": ["iron-ore"]},
    )
    fam = registry()["site"]
    from fgen.compare.variants import _member

    m = _member(fam, "tight", vs.base, {"ore_budget": {"iron-ore": 0.1}}, "")
    row, built = runner.build_row(gd, vs, m)  # no terrain given: planning would raise
    assert built is None and row["status"] == "infeasible"
    assert row["failure"]["kind"] == "constraint" and "ore budget" in row["reason"]


def test_question_file_goal(gd):
    budget = parse_budget("iron-ore=5, copper-ore=2.5")
    assert budget == {"iron-ore": 5.0, "copper-ore": 2.5}
    with pytest.raises(ValueError):
        parse_budget("iron-ore")
    verdict = decide.ore_budget(gd, "automation-science-pack", 1.0, ("iron-ore",), budget)
    q = decide.questions(gd, Terrain(frozenset()), {}, 60.0, goal={"verdict": verdict})
    assert q["goal"]["verdict"]["ok"] is verdict["ok"]
    assert "goal" not in decide.questions(gd, Terrain(frozenset()), {}, 60.0)


# ---- the smoke table, the library re-rank ------------------------------------------


def test_knobs_smoke_table_and_rerank(tmp_path, capsys):
    src = REPO / "config" / "variants" / "knobs-smoke.json"
    lib = tmp_path / "lib"
    args = ["compare", str(src), "--procs", "1", "--out-dir", str(tmp_path), "--library", str(lib)]
    assert main(args) == 0
    rows = {
        r["variant"]: r
        for r in map(json.loads, (tmp_path / "knobs-smoke.jsonl").read_text().splitlines())
    }
    kinds = {r["failure"]["kind"] for r in rows.values() if r.get("failure")}
    assert kinds == {"constraint", "rejected"}
    assert rows["area-133"]["blueprint_sha"] == rows["unconstrained"]["blueprint_sha"]
    for n in ("area-120", "area-40", "machines-4", "allowed-no-fast"):
        assert rows[n]["failure"]["kind"] == "constraint", n
    assert rows["allowed-typo"]["failure"]["kind"] == "rejected"
    md = (tmp_path / "knobs-smoke.md").read_text()
    assert "## Largest feasible rate" in md and "| exact | yes |" in md
    assert "## Re-rank old solutions vs re-solve" in md and "no earlier solution" in md
    # a second run: the library now holds the first run's solutions -> "same unit"
    assert main(args) == 0
    md = (tmp_path / "knobs-smoke.md").read_text()
    assert "same unit" in md
    capsys.readouterr()
    # rerank: no solving, the constraints filter, rate across rates
    assert main(["blueprint", "rerank", "--rank", "rate", "--library", str(lib)]) == 0
    out = capsys.readouterr().out
    assert "electronic-circuit *" in out
    one = rows["max_machines=6;target_rate=1.0"]["blueprint_sha"]
    two = rows["unconstrained"]["blueprint_sha"]
    assert out.index(two) < out.index(one)  # the larger rate first
    assert (
        main(
            [
                "blueprint",
                "rerank",
                "--rank",
                "fewest",
                "--max-machines",
                "3",
                "--library",
                str(lib),
            ]
        )
        == 0
    )
    out = capsys.readouterr().out
    assert one in out and two not in out and "excluded" in out
    pal = dc.palette(CIRCUIT, registry_gd())
    assert (
        main(
            [
                "blueprint",
                "rerank",
                "--rank",
                "fewest",
                "--allowed",
                ",".join(n for n in (*pal["poles"], *pal["belts"])),
                "--library",
                str(lib),
            ]
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "no solution meets the constraints" in out


def registry_gd():
    from fgen.data.loader import load_seed

    return load_seed()


def test_library_constraints_unit(tmp_path, gd):
    unit = dc.generate(CIRCUIT, gd, suggest=False)
    sol = blib.from_unit(
        unit,
        gd,
        family="direct-chain",
        params=dc.params_json(CIRCUIT),
        periods=1,
        period_metrics={"area": unit.meta["period"]["area"]},
    )
    lib = blib.Library(tmp_path)
    lib.add([blib.Group("x", sol.sha, [sol])], "t")
    e = lib.entries[sol.sha]
    area = unit.meta["period"]["area"]
    assert blib.unit_area(e) == area
    assert lib.violations(e, blib.Constraints(max_area=area)) == []
    assert lib.violations(e, blib.Constraints(max_area=area - 1))
    assert lib.violations(e, blib.Constraints(max_machines=e["metrics"]["machines"] - 1))
    names = lib.entities(e)
    pal_names = {n for n in names if gd.entity(n).type in dc.PALETTE_TYPES}
    assert lib.violations(e, blib.Constraints(allowed=tuple(pal_names)), gd) == []
    assert lib.violations(e, blib.Constraints(allowed=tuple(sorted(pal_names))[1:]), gd)
    with pytest.raises(ValueError):
        lib.violations(e, blib.Constraints(allowed=("x",)))
    assert blib.Constraints.of({"max_area": 5, "allowed_entities": ["a"]}) == blib.Constraints(
        5, None, ("a",)
    )
    # no constraint: the F1 rerank, unchanged
    assert lib.rerank("fewest") == lib.rerank("fewest", constraints=blib.Constraints())
