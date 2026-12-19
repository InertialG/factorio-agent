"""plan-phase9 F3: the minimal unit kept (periods on disk, re-tiled to any ``k``) and the
rate-matched retrieval (``k = ceil(rate / period rate)`` within ``k_max``)."""

from __future__ import annotations

import json
import math
from dataclasses import replace

import pytest

from fgen.blueprint import library as blib
from fgen.cli import main
from fgen.gen import direct_chain as dc
from fgen.gen.base import Infeasible
from fgen.gen.sweep import blueprint_sha
from fgen.layout.validate import validate_unit
from fgen.solve.period import check_period, period_from_json, period_json


@pytest.fixture(scope="module")
def solved(gd):
    """The circuit chain at 2/s and 4/s with their periods, collected as a table does."""
    with blib.collecting():
        u2 = dc.generate(dc.DirectChainParams(target_rate=2.0), gd)
        g2 = blib.claim("r2", blueprint_sha(u2, gd))
        u4 = dc.generate(dc.DirectChainParams(target_rate=4.0), gd)
        g4 = blib.claim("r4", blueprint_sha(u4, gd))
    assert g2 is not None and g4 is not None
    return (u2, g2), (u4, g4)


def test_period_json_round_trips(gd):
    p = dc.resolve_backend(dc.DirectChainParams(target_rate=2.0))
    pl = dc.plans(p, gd)[0]
    per, _ = dc.period_for(pl, p, gd)
    back = period_from_json(json.loads(json.dumps(period_json(per), sort_keys=True)))
    assert back.placements == per.placements
    assert back.belts == per.belts and back.pipes == per.pipes and back.spec == per.spec
    assert back.stage_of == per.stage_of and back.fluid_of == per.fluid_of
    assert back.meta["metrics"] == per.meta["metrics"]
    assert not check_period(back, gd)


def test_every_solution_carries_its_period(solved):
    for _, g in solved:
        assert g.solutions and all(s.period is not None for s in g.solutions)
        for s in g.solutions:
            r = s.period
            assert r.family == "direct-chain" and r.recipe == "electronic-circuit"
            assert r.rate > 0 and r.outputs == {"electronic-circuit": r.rate}
            assert r.k_max is None or r.k_max >= s.periods
            assert r.metrics["area"] * s.periods == s.metrics["area"]
            if s.periods == 1:  # a one-copy unit and its period share the sha
                assert r.sha == s.sha


def test_library_links_units_to_periods_and_retiles_them(tmp_path, gd, solved):
    (_, g2), (_, g4) = solved
    lib = blib.Library(tmp_path)
    c = lib.add([g2, g4], "t.jsonl")
    lib.save()
    assert c["periods"] >= 1 and (tmp_path / "periods.jsonl").exists()
    again = blib.Library(tmp_path)
    assert again.add([g2, g4], "t.jsonl") == {"new": 0, "sources": 0, "periods": 0}
    assert len(again.periods) == len(lib.periods)
    for e in again.entries.values():
        pe = again.periods[e["period_sha"]]
        assert {"k": e["periods"], "sha": e["sha"], "rate": e["rate"]} in pe["units"]
        assert (tmp_path / "period" / f"{pe['sha']}.json").exists()
        # the same k again: the very blueprint the table has
        unit = dc.retile(again.period_data(pe), e["periods"], pe["params"], gd, e["rate"])
        assert blueprint_sha(unit, gd) == e["sha"]
        m = blib.unit_metrics(unit, gd)
        t = blib.tiled_metrics(pe, e["periods"])
        assert {k: v for k, v in m.items() if k != "cost"} == {
            k: v for k, v in t.items() if k != "cost"
        }
        assert math.isclose(m["cost"], t["cost"], abs_tol=1e-5)
    # the winners' period, shared by 2/s and 4/s when the solver found the same one
    shared = [pe for pe in again.periods.values() if len({u["k"] for u in pe["units"]}) > 1]
    assert shared, "the 2/s and 4/s runs share no period"
    ks = sorted({u["k"] for u in shared[0]["units"]})
    assert ks[1] == 2 * ks[0]


def test_retile_to_another_k_is_valid(tmp_path, gd, solved):
    (_, g2), _ = solved
    lib = blib.Library(tmp_path)
    lib.add([g2], "t.jsonl")
    pe = next(pe for pe in lib.periods.values() if pe["k_max"] and pe["k_max"] >= 2)
    k = blib.k_for(pe, 2 * pe["rate"])
    assert k == 2
    unit = dc.retile(lib.period_data(pe), k, pe["params"], gd)
    assert not validate_unit(unit, gd)
    assert blib.unit_metrics(unit, gd)["machines"] == pe["metrics"]["machines"] * 2
    assert unit.layout.size(gd)[0] == 2 * period_from_json(lib.period_data(pe)["period"]).width
    with pytest.raises(Infeasible, match="overload"):
        dc.retile(lib.period_data(pe), pe["k_max"] + 1, pe["params"], gd)


def _pe(sha: str, rate: float, k_max: int | None, **metrics) -> dict:
    m = {"area": 10, "machines": 2, "poles": 1, "inserters": 3, "cost": 5.0, "kinds": 2}
    m.update(metrics)
    return {
        "sha": sha,
        "family": "direct-chain",
        "recipe": "r",
        "type": "t",
        "level": "full",
        "preset": "compact",
        "rate": rate,
        "k_max": k_max,
        "inputs": {},
        "outputs": {"r": rate},
        "metrics": m,
        "period_metrics": None,
        "params": {"recipe": "r"},
        "entities": ["transport-belt"],
        "units": [],
        "date": "2026-11-07",
        "sources": [],
    }


def test_match_periods_computes_k_within_k_max(tmp_path, monkeypatch):
    lib = blib.Library(tmp_path)
    lib.periods = {
        "a": _pe("a", 1.0, 3, area=10),  # 3/s needs 3 copies: fits exactly
        "b": _pe("b", 2.0, 1, area=25),  # 3/s needs 2: over its lane
        "c": _pe("c", 1.5, None, area=12),  # 3/s needs 2, no belt load
        "d": _pe("d", 4.0, 5, area=40, cost=None),  # one copy; cost unknown ranks last
    }
    from fgen.solve import cpsat

    monkeypatch.setattr(cpsat, "solve", lambda *a, **k: pytest.fail("matching solved"))
    rows = lib.match_periods(3.0, preset="compact")
    assert [(pe["sha"], k) for _, k, _, pe in rows] == [("c", 2), ("a", 3), ("d", 1)]
    assert [m["area"] for _, _, m, _ in rows] == [24, 30, 40]
    assert rows[0][2]["kinds"] == 2 and rows[0][2]["machines"] == 4
    assert blib.k_for(_pe("x", 2.0, None), 4.0) == 2  # exact multiples do not round up
    assert blib.k_for(_pe("x", 2.0, None), 4.0000001) == 3
    assert blib.k_for(_pe("x", 2.0, None), 0.5) == 1
    # constraints apply to the k copies
    c = blib.Constraints(max_area=29)
    rows = lib.match_periods(3.0, preset="compact", constraints=c)
    assert [pe["sha"] for *_, pe in rows] == ["c"]
    assert lib.excluded == {("direct-chain", "r", 3.0): 2}
    # no rate: one copy each, by sha
    assert [(pe["sha"], k) for _, k, _, pe in lib.match_periods(None)] == [
        ("a", None),
        ("b", None),
        ("c", None),
        ("d", None),
    ]


def test_commands_list_and_tile_without_solving(tmp_path, monkeypatch, capsys, gd, solved):
    (_, g2), (_, g4) = solved
    lib = tmp_path / "lib"
    monkeypatch.setenv("FGEN_LIBRARY", str(lib))
    blib.write_groups(lib, [g2, g4], "t.jsonl")
    from fgen.solve import cpsat

    monkeypatch.setattr(cpsat, "solve", lambda *a, **k: pytest.fail("the command solved"))
    assert main(["blueprint", "periods", "--rate", "3", "--rank", "compact"]) == 0
    out = capsys.readouterr().out
    assert "periods for 3/s" in out and "| 1 |" in out
    psha = next(pe["sha"] for pe in blib.Library(lib).periods.values() if pe["k_max"] >= 2)
    assert main(["blueprint", "tile", psha[:8], "--k", "2"]) == 0
    got = capsys.readouterr()
    text = got.out.strip().splitlines()[-1]
    unit = dc.retile(
        blib.Library(lib).period_data(blib.Library(lib).find_period(psha)),
        2,
        blib.Library(lib).find_period(psha)["params"],
        gd,
    )
    assert blib.string_sha(text) == blueprint_sha(unit, gd)
    assert "x2" in got.err
    assert main(["blueprint", "tile", psha[:8]]) != 0  # neither --rate nor --k
    assert "needs --rate" in capsys.readouterr().err


def test_period_record_params_are_the_entry_params(solved):
    """The record carries the run's parameters (the generator rebuilds them)."""
    (_, g2), _ = solved
    s = g2.solutions[0]
    p = dc.DirectChainParams(
        **{k: tuple(v) if isinstance(v, list) else v for k, v in s.period.params.items()}
    )
    assert replace(p, target_rate=1.0).recipe == "electronic-circuit"
