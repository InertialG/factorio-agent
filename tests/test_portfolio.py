"""plan-phase9 task A: the portfolio driver (period types x sub-palette levels side by
side, decided cancellation, static pruning, no leftover processes)."""

from __future__ import annotations

import os
from dataclasses import replace

import pytest

from fgen.gen import direct_chain as dc
from fgen.gen import portfolio
from fgen.gen.site_sweep import GREEN_CHAIN
from fgen.gen.solver_time_sweep import placement_sha
from fgen.solve import cpsat

needs_ortools = pytest.mark.skipif(not cpsat.available(), reason=cpsat.INSTALL_HINT)
GREEN = dc.DirectChainParams(
    recipe="logistic-science-pack",
    target_rate=0.5,
    backend="cpsat",
    belt_inputs=("electronic-circuit",),
)
CIRCUIT = dc.DirectChainParams(target_rate=2.0, backend="cpsat", time_limit=4.0)


def no_children() -> bool:
    try:
        os.waitpid(-1, os.WNOHANG)
    except ChildProcessError:
        return True
    return False


def test_slots_cap_the_cores():
    one = cpsat.CORES_PER_MODEL
    assert portfolio.slots(4) == int(4 // one) == 2
    assert portfolio.slots(16) == int(16 // one)
    assert portfolio.slots(1) == 1  # at least one member at a time


def test_levels_from_the_data(gd):
    """Full palette: reach (primary + the inserters with other pickup/drop tiles, the
    primary pole and belt), no undergrounds, full; the given green palette is one level."""
    spec = dc.plans(GREEN, gd)[0].spec
    lv = dict(portfolio.levels(spec, gd))
    assert list(lv) == ["reach", "no-underground", "full"]
    reach = lv["reach"]
    pinned = dc.plans(replace(GREEN_CHAIN, target_rate=0.5), gd)[0].spec
    assert reach.inserters == pinned.inserters  # the tiers GREEN_CHAIN pins by hand
    assert reach.single_tier() and reach == pinned
    assert not lv["no-underground"].undergrounds and lv["no-underground"].extra_belts
    assert lv["full"] == spec
    assert [n for n, _ in portfolio.levels(pinned, gd)] == ["full"]


def test_members_follow_the_plans(gd):
    ms, refused = portfolio.members(GREEN, gd)
    pls = dc.plans(GREEN, gd)
    assert not refused
    assert [m.index for m in ms] == list(range(len(ms)))
    assert sorted({m.plan for m in ms}) == list(range(len(pls)))
    assert all(m.pl.periods == pls[m.plan].periods for m in ms)
    assert [m.level for m in ms[:3]] == ["reach", "no-underground", "full"]


def test_static_refutation(gd):
    spec = dc.plans(replace(CIRCUIT, palette="given"), gd)[0].spec
    assert cpsat.static_refutation(spec, gd) is None
    why = cpsat.static_refutation(spec, gd, max_height=3)
    assert why is not None and "static belt rows" in why


@needs_ortools
def test_same_winner_for_any_slot_count(gd):
    """Each member keeps its own deterministic budget: one slot (in this process) and
    two (forked) give the same members' results and the same winner."""
    outs = [portfolio.run(CIRCUIT, gd, n_slots=n) for n in (1, 2)]
    assert no_children()
    a, b = outs
    assert a.winner is not None and b.winner is not None
    assert a.winner.member.name == b.winner.member.name
    assert placement_sha(a.winner.period) == placement_sha(b.winner.period)
    assert a.winner.key == b.winner.key
    for ra, rb in zip(a.members, b.members, strict=True):
        if ra.status == rb.status == "ok":
            assert ra.key == rb.key
    # the winner's type is the first one with a period; nothing later counts
    won = a.winner.member.plan
    assert all(r.status == "cancelled" for r in a.members if r.member.plan > won), [
        (r.member.name, r.status) for r in a.members
    ]


@needs_ortools
def test_full_member_is_the_sequential_driver(gd):
    """With one level (given tiers) the portfolio's period is the sequential driver's."""
    p = replace(CIRCUIT, palette="given")
    old = portfolio.ENABLED
    try:
        portfolio.ENABLED = False
        dc._SOLVED.clear()
        seq = dc.generate(p, gd)
        portfolio.ENABLED = True
        dc._SOLVED.clear()
        par = dc.generate(p, gd)
    finally:
        portfolio.ENABLED = old
    assert no_children()
    assert seq.layout.placements == par.layout.placements
    pf = par.meta["period"]["portfolio"]
    assert pf["winner"] and pf["first_feasible_s"] is not None
    assert "portfolio" not in seq.meta["period"]


@needs_ortools
def test_deadline_kills_every_member(gd):
    """A wall deadline kills what is still running (process groups): no child is left
    and the outcome says it was capped."""
    dc._SOLVED.clear()
    p = replace(GREEN, time_limit=60.0)
    out = portfolio.run(p, gd, n_slots=3, deadline=0.5)
    assert no_children()
    assert out.wall_capped and out.wall_s < 10
    assert {r.status for r in out.members[:3]} == {"wall_capped"}


def test_cost_scale_ignores_the_selected_levels(gd, monkeypatch):
    """plan-phase10 10E (9-e2 §2.1): with ``levels`` = reach + no-underground (no
    ``full``) the type's cost scale was the first finished member's palette; a later
    member's period with an entity outside it raised ``KeyError`` in ``metrics``. Every
    level is ranked on the type's full spec, whatever is selected or finishes first."""
    from types import SimpleNamespace

    def fake(m, p, gd, report):  # a period placing every entity of the member's palette
        und, _ = cpsat.undominated(m.pl.spec, gd)
        names = cpsat._Ctx(und, gd, 1).palette_names()
        per = SimpleNamespace(placements=[SimpleNamespace(name=n) for n in names], area=10, meta={})
        return ("ok", per, {}), {}

    monkeypatch.setattr(portfolio, "_solve_member", fake)
    monkeypatch.setattr(cpsat, "static_refutation", lambda *a, **k: None)
    p = replace(GREEN, levels=("reach", "no-underground"))
    out = portfolio.run(p, gd, n_slots=1)  # one slot: reach finishes before no-underground
    first = [r for r in out.members if r.member.plan == 0]
    assert [r.member.level for r in first] == ["reach", "no-underground"]
    assert all(r.status == "ok" and r.key is not None for r in first)
    full = portfolio.members(GREEN, gd)[0]
    every = portfolio.run(GREEN, gd, n_slots=1)  # the default path: same scale per type
    keys = {(r.member.plan, r.member.level): r.key for r in every.members}
    assert all(keys[(r.member.plan, r.member.level)] == r.key for r in first)
    assert full[2].level == "full" and full[2].full == full[2].pl.spec
