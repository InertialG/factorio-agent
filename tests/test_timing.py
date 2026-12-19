"""plan-phase14 §3.0: the span recorder."""

from __future__ import annotations

import pytest

from fgen import timing


def test_spans_are_recorded_only_inside_collect_and_summed_by_name():
    with timing.span("lost"):
        pass
    with timing.collect() as rows:
        with timing.span("a", attempt=0), timing.span("b"):
            pass
        with timing.span("a", attempt=1) as r:
            r["note"] = "x"
        with pytest.raises(ValueError), timing.span("a", attempt=2):
            raise ValueError
    assert [r["name"] for r in rows] == ["b", "a", "a", "a"]
    assert rows[2]["note"] == "x" and rows[3]["error"] == "ValueError"
    assert set(timing.totals(rows)) == {"a", "b"}
    with timing.span("after"):
        pass
    assert len(rows) == 4


def test_solve_cache_keeps_a_period_across_processes(tmp_path, gd, monkeypatch):
    """plan-phase14 §3.4: inside ``solve_cache`` a solved period is written once and
    read back instead of solved (the per-process memo emptied stands for a new process)."""
    from fgen.gen import direct_chain as dc
    from fgen.solve import cpsat, cycle

    p = dc.DirectChainParams(recipe="automation-science-pack", target_rate=0.5)
    dc._SOLVED.clear()
    first = dc.generate(p, gd)
    assert dc._SOLVED and not list(tmp_path.iterdir())  # off by default: nothing written
    dc._SOLVED.clear()
    with dc.solve_cache(tmp_path):
        dc.generate(p, gd)
        files = sorted(tmp_path.iterdir())
        assert files
        dc._SOLVED.clear()

        def never(*a, **k):
            raise AssertionError("solved again")

        monkeypatch.setattr(cycle, "solve", never)
        monkeypatch.setattr(cpsat, "solve", never)
        again = dc.generate(p, gd)
    assert sorted(tmp_path.iterdir()) == files
    assert again.layout.placements == first.layout.placements
