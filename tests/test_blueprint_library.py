"""plan-phase9 F1: every solution kept (the solver's side record, the portfolio's
reports) and the blueprint library (dedup, sources, show / ls / rerank)."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from fgen.blueprint import codec
from fgen.blueprint import library as blib
from fgen.cli import main
from fgen.gen import direct_chain as dc
from fgen.gen import portfolio
from fgen.gen.solver_time_sweep import placement_sha
from fgen.gen.sweep import blueprint_sha
from fgen.solve import cpsat
from fgen.solve.period import CycleSpec, Stage, check_period

AM1 = "assembling-machine-1"
SMOKE = Path(__file__).resolve().parents[1] / "config" / "variants" / "circuit-smoke.json"
needs_ortools = pytest.mark.skipif(not cpsat.available(), reason=cpsat.INSTALL_HINT)
# wall-clock counters (milliseconds of building and solving): the only ones a rerun may change
WALL = {"cp_build_ms", "cp_solve_ms"}


def spec(a: int = 3, b: int = 2, **kw) -> CycleSpec:
    return CycleSpec((Stage("electronic-circuit", AM1, b), Stage("copper-cable", AM1, a)), **kw)


def placements(per) -> list:
    return sorted((q.name, q.position.x, q.position.y, str(q.direction)) for q in per.placements)


def counts(res) -> tuple:
    st = res.stats
    nodes = {k: v for k, v in st.nodes.items() if k not in WALL}
    return nodes, dict(st.pruned), st.variables.get("budget_spent_ms"), st.proven


@needs_ortools
@pytest.mark.parametrize("prove", [False, True], ids=["anytime", "prove"])
def test_keeping_every_candidate_changes_no_search(gd, prove):
    """The cap only cuts the returned list: with three kept or all of them, the same best
    period (placements and blueprint hash), the same first three, the same deterministic
    time and counts; the side record is not a candidate and every period in it is
    valid."""
    sp = replace(spec(), extra_inserters=("long-handed-inserter",))
    # the proof runs to its end (about 13 s each; a 6 s box stops it on the wall clock,
    # whose models are not reproducible, plan-phase9 C2); the anytime box is
    # deterministic
    box = 60 if prove else 6
    three = cpsat.solve(sp, gd, time_limit=box, candidates=3, prove=prove)
    every = cpsat.solve(sp, gd, time_limit=box, prove=prove)
    for r in (three, every):  # the wall clock stopped no model (else a rerun may differ)
        assert not r.stats.nodes.get("cp_wall_capped"), r.stats.summary()
    assert three.best is not None and every.best is not None
    assert placements(three.best) == placements(every.best)
    assert placement_sha(three.best) == placement_sha(every.best)
    assert [placements(p) for p in three.periods] == [placements(p) for p in every.periods[:3]]
    assert len(three.periods) == min(3, len(every.periods))
    assert counts(three) == counts(every)
    assert [placements(p) for p in three.seen] == [placements(p) for p in every.seen]
    assert all(check_period(p, gd) == [] for p in every.periods + every.seen)
    kept = {id(p) for p in every.periods}
    assert not any(id(p) in kept for p in every.seen)


@needs_ortools
def test_the_proof_driver_records_its_first_periods(gd):
    """The fixed-width first periods the proof driver used only for their status are
    kept on the side (the kept candidate is the objective model's period)."""
    res = cpsat.solve(spec(), gd, time_limit=30, prove=True)
    assert res.best is not None and res.stats.proven
    assert res.seen and all(p.area >= res.best.area for p in res.seen)


@needs_ortools
@pytest.mark.parametrize("slots", [1, 2])
def test_portfolio_members_report_their_periods(gd, slots):
    """Every period a member's driver accepts reaches the parent with the report (forked
    or in process); the winner is the same either way."""
    p = dc.DirectChainParams(target_rate=2.0, backend="cpsat", time_limit=4.0)
    dc._SOLVED.clear()  # a memoised member solves nothing and so reports nothing
    out = portfolio.run(p, gd, n_slots=slots)
    assert out.winner is not None
    oks = [r for r in out.members if r.status == "ok"]
    assert oks and all(r.seen for r in oks)
    assert all(check_period(q, gd) == [] for r in out.members for q in r.seen)
    assert placement_sha(out.winner.period) in {placement_sha(q) for q in out.winner.seen}
    # the library's view: every member's solves (from the memo) and its reports
    items = dc.portfolio_items(out, dc.resolve_backend(p), gd)
    assert {"candidate", "reported"} <= {it[3] for it in items}


def test_table_candidates_stay_three(gd):
    """The unit's solver meta lists the first three candidates (the tables' column),
    whatever the solver kept."""
    unit = dc.generate(dc.DirectChainParams(target_rate=2.0), gd)
    assert len(unit.meta["period"]["candidates"]) <= dc.TABLE_CANDIDATES


def test_generate_offers_nothing_outside_a_scope(gd):
    assert blib.active() is None
    dc.generate(dc.DirectChainParams(target_rate=2.0), gd)  # no scope: nothing built


def _sol(sha: str, **kw) -> blib.Solution:
    base = dict(
        blueprint="0abc",
        family="direct-chain",
        params={"recipe": "r", "target_rate": 1.0},
        metrics={"area": 10, "machines": 2, "poles": 1, "inserters": 3, "cost": 5.0, "kinds": 2},
    )
    base.update(kw)
    return blib.Solution(sha, **base)  # type: ignore[arg-type]


def test_library_dedups_by_sha_and_appends_sources(tmp_path):
    lib = blib.Library(tmp_path)
    a = blib.Group("v1", "s1", [_sol("s1", chosen=True), _sol("s2", origin="candidate")])
    b = blib.Group("v2", "s1", [_sol("s1", chosen=True)])
    assert lib.add([a, b], "t.jsonl") == {"new": 2, "sources": 3, "periods": 0}
    lib.save()
    again = blib.Library(tmp_path)
    assert again.add([a, b], "t.jsonl") == {
        "new": 0,
        "sources": 0,
        "periods": 0,
    }  # a re-run adds nothing
    again.save()
    rows = [json.loads(x) for x in (tmp_path / "index.jsonl").read_text().splitlines()]
    assert [r["sha"] for r in rows] == ["s1", "s2"]
    s1 = rows[0]
    assert [s["name"] for s in s1["sources"]] == ["v1", "v2"]
    assert all(s["winner"] for s in s1["sources"])
    assert sorted(p.name for p in (tmp_path / "direct-chain").iterdir()) == ["s1.txt", "s2.txt"]
    assert again.set_measured("s2", {"throughput": 1.0, "machine_detail": [1]}, "m.jsonl")
    assert again.entries["s2"]["measured"] == {"table": "m.jsonl", "throughput": 1.0}


def test_rerank_orders_one_question_without_solving(tmp_path, monkeypatch):
    lib = blib.Library(tmp_path)
    cheap = _sol("a", metrics={"area": 20, "poles": 1, "inserters": 1, "cost": 1.0})
    small = _sol("b", metrics={"area": 10, "poles": 1, "inserters": 1, "cost": 9.0})
    blind = _sol("c", metrics={"area": 5, "poles": 1, "inserters": 1, "cost": None})
    other = _sol("d", params={"recipe": "r", "target_rate": 2.0})
    lib.add([blib.Group("x", None, [cheap, small, blind, other])], "t")
    monkeypatch.setattr(cpsat, "solve", lambda *a, **k: pytest.fail("rerank solved"))
    by = lib.rerank("cheap")
    assert [e["sha"] for _, e in by[("direct-chain", "r", 1.0)]] == ["a", "b", "c"]  # None last
    assert [e["sha"] for _, e in lib.rerank("compact")[("direct-chain", "r", 1.0)]] == [
        "c",
        "b",
        "a",
    ]
    assert list(by) == [("direct-chain", "r", 1.0), ("direct-chain", "r", 2.0)]


def test_compare_writes_every_row_and_is_idempotent(tmp_path, monkeypatch, capsys):
    """The exhaustive smoke set: every feasible row's unit is in the library (the same
    blueprint once, with a source per row), the table says how many each row added, a
    second run adds nothing, ``show`` gives the blueprint back under its sha."""
    lib = tmp_path / "lib"
    monkeypatch.setenv("FGEN_LIBRARY", str(lib))
    out = tmp_path / "compare"
    assert main(["compare", str(SMOKE), "--procs", "1", "--out-dir", str(out)]) == 0
    rows = [json.loads(x) for x in (out / "circuit-smoke.jsonl").read_text().splitlines()]
    oks = [r for r in rows if r["status"] == "ok"]
    index = [json.loads(x) for x in (lib / "index.jsonl").read_text().splitlines()]
    shas = {e["sha"] for e in index}
    assert {r["blueprint_sha"] for r in oks} <= shas
    assert len(index) >= len({r["blueprint_sha"] for r in oks})
    assert all(r["library"] >= 1 for r in oks)
    srcs = sum(len(e["sources"]) for e in index)
    assert srcs >= len(oks)
    md = (out / "circuit-smoke.md").read_text()
    assert "in library" in md
    assert main(["compare", str(SMOKE), "--procs", "1", "--out-dir", str(out)]) == 0
    again = [json.loads(x) for x in (lib / "index.jsonl").read_text().splitlines()]
    assert len(again) == len(index) and sum(len(e["sources"]) for e in again) == srcs
    capsys.readouterr()
    sha = oks[0]["blueprint_sha"]
    assert main(["blueprint", "show", sha[:8]]) == 0
    text = capsys.readouterr().out.strip().splitlines()
    assert blib.string_sha(text[-1]) == sha
    assert codec.decode(text[-1])["blueprint"]["entities"]
    assert main(["blueprint", "ls", "--recipe", "electronic-circuit"]) == 0
    assert main(["blueprint", "rerank", "--rank", "cheap"]) == 0
    assert main(["compare", str(SMOKE), "--procs", "1", "--out-dir", str(out), "--no-library"]) == 0


def test_sweep_writes_the_library_with_its_rows(tmp_path, monkeypatch, gd):
    lib = tmp_path / "lib"
    monkeypatch.setenv("FGEN_LIBRARY", str(lib))
    assert main(["sweep", "smelting", "--out-dir", str(tmp_path)]) == 0
    index = [json.loads(x) for x in (lib / "index.jsonl").read_text().splitlines()]
    assert index and all(e["family"] == "smelting" for e in index)
    assert all(e["sources"][0]["table"].endswith("smelting_row.jsonl") for e in index)


def test_unit_sha_is_the_tables(gd):
    unit = dc.generate(dc.DirectChainParams(target_rate=2.0), gd)
    s = blib.blueprint_string(unit, gd)
    assert blib.string_sha(s) == blueprint_sha(unit, gd)
    m = blib.unit_metrics(unit, gd)
    assert m["machines"] == 5 and m["area"] == unit.layout.size(gd)[0] * unit.layout.size(gd)[1]
