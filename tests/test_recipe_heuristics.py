"""plan-phase9 E1: members named by period type and level, the chain's facts, the
cross-type rank (unit presets) -- and the default (nothing selected) unchanged.

Every solve here is the exhaustive backend or the hand-written baseline (seconds); no
CP-SAT model is built."""

from __future__ import annotations

import itertools
import json
from dataclasses import asdict, replace
from pathlib import Path

import pytest

from fgen.cli import main
from fgen.compare import runner, table
from fgen.compare.variants import VariantSet
from fgen.gen import direct_chain as dc
from fgen.gen import direct_chain_sweep as dcs
from fgen.gen import portfolio
from fgen.gen import throughput as tp
from fgen.gen.base import Infeasible
from fgen.gen.chain_facts import FORMAT, chain_facts, reach
from fgen.geom import belt as beltgeom
from fgen.solve import cpsat
from fgen.solve import preset as presets

GREEN = dc.DirectChainParams(
    recipe="logistic-science-pack",
    target_rate=0.5,
    backend="cpsat",
    belt_inputs=("electronic-circuit",),
)
RED = dc.DirectChainParams(recipe="automation-science-pack", target_rate=1.0, backend="cpsat")
CIRCUIT = dc.DirectChainParams(target_rate=2.0, backend="exhaustive", time_limit=10.0)


# ---- naming ------------------------------------------------------------------------


@pytest.mark.parametrize("p", [GREEN, RED, CIRCUIT], ids=["green", "red", "circuit"])
def test_type_names_are_unique_and_from_the_plans(gd, p):
    pls = dc.plans(p, gd)
    names = [dc.type_name(pl) for pl in pls]
    assert len(set(names)) == len(names)
    for pl, n in zip(pls, names, strict=True):
        base = f"{dc._tag(pl.spec)} x{pl.periods}"
        assert dc.type_base(pl) == base
        if pl.spec.lane_items:
            assert n == base + " lanes=" + "+".join(pl.spec.lane_items)
        else:
            assert n == base + " direct"


def test_the_task_book_names_exist(gd):
    """The examples of plan-phase9 §10 are bases of these recipes' plans()."""
    assert "1:5 x2" in {dc.type_base(pl) for pl in dc.plans(RED, gd)}
    assert "1:10 x1" in {dc.type_base(pl) for pl in dc.plans(RED, gd)}
    green1 = replace(GREEN, target_rate=1.0)
    assert "1:1:1:6 x2" in {dc.type_base(pl) for pl in dc.plans(green1, gd)}


def test_select_plans(gd):
    pls = dc.plans(GREEN, gd)
    assert dc.select_plans(GREEN, gd) == list(enumerate(pls))
    base = dc.type_base(pls[0])
    by_base = dc.select_plans(replace(GREEN, period_types=(base,)), gd)
    assert [i for i, _ in by_base] == [i for i, pl in enumerate(pls) if dc.type_base(pl) == base]
    assert len(by_base) == 2  # both lane kinds of 1:1:1:6 x1
    one = dc.select_plans(replace(GREEN, period_types=(dc.type_name(pls[1]),)), gd)
    assert one == [(1, pls[1])]
    with pytest.raises(Infeasible, match="not one of plans"):
        dc.select_plans(replace(GREEN, period_types=("1:1:1:99 x1",)), gd)
    with pytest.raises(Infeasible, match="not one of plans"):
        dc.select_plans(replace(GREEN, members=("9:9 x1 reach",)), gd)


def test_bad_level_and_type_rank_are_rejected(gd):
    with pytest.raises(Infeasible, match="level 'wide'"):
        dc.plans(replace(GREEN, levels=("wide",)), gd)
    with pytest.raises(Infeasible, match="level 'wide'"):
        dc.plans(replace(GREEN, members=("1:1:1:6 x1 wide",)), gd)
    with pytest.raises(Infeasible, match="type_rank"):
        dc.plans(replace(GREEN, type_rank="smallest"), gd)
    for ok in ("plans", *presets.UNIT_PRESETS):
        dc.plans(replace(GREEN, type_rank=ok), gd)


# ---- members: the default is the old construction, the fields filter it -----------------


def _old_members(p, gd):
    """portfolio.members as task A wrote it (before E1)."""
    out, failures = [], []
    for i, pl in enumerate(dc.plans(p, gd)):
        problems = dc._capacity_problems(pl, p, gd)
        if problems:
            failures.append((i, f"{dc._tag(pl.spec)}: " + "; ".join(problems)))
            continue
        for name, sp in portfolio.levels(pl.spec, gd):
            out.append(portfolio.Member(len(out), i, name, replace(pl, spec=sp)))
    return out, failures


@pytest.mark.parametrize("p", [GREEN, RED, CIRCUIT], ids=["green", "red", "circuit"])
def test_default_members_unchanged(gd, p):
    assert portfolio.members(p, gd) == _old_members(p, gd)
    # naming every type and every level selects the same members
    every = replace(
        p,
        period_types=tuple(dc.type_name(pl) for pl in dc.plans(p, gd)),
        levels=portfolio.LEVELS,
    )
    assert portfolio.members(every, gd) == _old_members(p, gd)


def test_level_covers(gd):
    spec = dc.plans(GREEN, gd)[0].spec
    lc = portfolio.level_covers(spec, gd)
    assert [(n, s) for n, s, _ in lc] == portfolio.levels(spec, gd)
    assert [c for _, _, c in lc] == [("reach",), ("no-underground",), ("full",)]
    given = dc.plans(CIRCUIT, gd)[0].spec  # exhaustive: the given palette, one level
    (only,) = portfolio.level_covers(given, gd)
    assert only[0] == "full" and set(only[2]) == set(portfolio.LEVELS)


def test_members_filtered(gd):
    pls = dc.plans(GREEN, gd)
    ms, _ = portfolio.members(replace(GREEN, levels=("reach",)), gd)
    assert ms and {m.level for m in ms} == {"reach"}
    assert [m.plan for m in ms] == list(range(len(pls)))  # plans() indices kept
    name = dc.type_name(pls[2])
    ms, _ = portfolio.members(replace(GREEN, members=(f"{name} no-underground",)), gd)
    assert [(m.plan, m.level, m.type_name) for m in ms] == [(2, "no-underground", name)]
    # types and levels intersect; a base names both kinds
    ms, _ = portfolio.members(
        replace(GREEN, period_types=(dc.type_base(pls[0]),), levels=("reach", "full")), gd
    )
    assert [(m.plan, m.level) for m in ms] == [(0, "reach"), (0, "full"), (1, "reach"), (1, "full")]
    # a merged level is selected by any name it covers
    ms, _ = portfolio.members(replace(CIRCUIT, levels=("reach",)), gd)
    assert ms and {m.level for m in ms} == {"full"}
    assert [m.pl.spec for m in ms] == [pl.spec for pl in dc.plans(CIRCUIT, gd)]


def test_capacity_refusals_only_for_selected_types(gd):
    big = dc.DirectChainParams(target_rate=40.0, backend="cpsat", palette="given")
    _, refused = portfolio.members(big, gd)
    assert refused
    first = dc.type_name(dc.plans(big, gd)[0])
    _, one = portfolio.members(replace(big, period_types=(first,)), gd)
    assert [i for i, _ in one] == [0]


# ---- params recorded in rows ---------------------------------------------------------


def test_params_json_leaves_out_the_default_selection(gd):
    p = dc.DirectChainParams()
    d = dc.params_json(p)
    assert set(d) == set(asdict(p)) - set(dc.SELECTION_DEFAULTS) - set(dc.KNOB_DEFAULTS)
    # earlier rows (without the fields) keep matching their measurements
    assert dcs._key(asdict(p)) == dcs._key(d)
    q = replace(p, period_types=("3:2 x1",), type_rank="fewest")
    dq = dc.params_json(q)
    assert dq["period_types"] == ("3:2 x1",) and dq["type_rank"] == "fewest"
    assert "levels" not in dq
    assert dcs._key(asdict(q)) != dcs._key(d)


def test_variant_file_takes_the_selection_fields(tmp_path: Path):
    f = tmp_path / "red.json"
    f.write_text(
        json.dumps(
            {
                "name": "red",
                "family": "direct-chain",
                "base": {"recipe": "automation-science-pack", "target_rate": 1.0},
                "variants": [
                    {"name": "split", "params": {"period_types": ["1:5 x2"], "levels": ["reach"]}},
                    {"name": "exact", "params": {"members": ["1:10 x1 full"]}},
                    {"name": "open", "params": {"type_rank": "fewest"}},
                ],
                "rank": "fewest",
            }
        )
    )
    vs = VariantSet.load(f)
    ms = {m.name: m.params for m in vs.members()}
    assert ms["split"].period_types == ("1:5 x2",) and ms["split"].levels == ("reach",)
    assert ms["exact"].members == ("1:10 x1 full",)
    assert ms["open"].type_rank == "fewest" and ms["open"].period_types == ()
    assert vs.rank == "fewest"


# ---- the sequential driver: selection, cross-type rank, the unit's meta ----------------


def test_sequential_records_type_and_level(gd):
    p = replace(CIRCUIT, layout="baseline")
    u = dc.generate(p, gd)
    assert u.meta["period_type"] == "3:2 x1 direct" and u.meta["level"] == "full"
    assert "type_rank" not in u.meta["period"]
    assert u.meta["params"] == dc.params_json(dc.resolve_backend(p))


def test_sequential_selection(gd):
    base = replace(CIRCUIT, layout="baseline")
    u = dc.generate(replace(base, period_types=("2:1 x2",)), gd)
    assert u.meta["period_type"] == "2:1 x2 direct"
    assert u.meta["period"]["rejected"] == []
    # given palette: every level is the full spec, so naming one keeps it
    u = dc.generate(replace(base, levels=("reach",)), gd)
    assert u.meta["period_type"] == "3:2 x1 direct"


@pytest.mark.skipif(not cpsat.available(), reason=cpsat.INSTALL_HINT)
def test_sequential_cannot_run_sub_palettes(gd):
    """The proof driver solves the full spec only: a selection of leaner levels alone is
    refused before any model."""
    p = dc.DirectChainParams(target_rate=2.0, backend="cpsat", prove=True, levels=("reach",))
    with pytest.raises(Infeasible, match="need the portfolio driver"):
        dc.generate(p, gd, suggest=False)


def _unit_keys(p, gd, preset):
    out = {}
    for pl in dc.plans(p, gd):
        try:
            per, _ = dc.period_for(pl, dc.resolve_backend(p), gd)
        except Infeasible:
            continue
        um = presets.unit_metrics(per, pl.periods, gd, cpsat.palette_scale(pl.spec, gd))
        out[dc.type_name(pl)] = presets.unit_key(preset, um)
    return out


def test_sequential_type_rank_takes_the_smallest_unit_key(gd, monkeypatch):
    base = replace(CIRCUIT, layout="baseline")
    keys = _unit_keys(base, gd, "compact")
    u = dc.generate(replace(base, type_rank="compact"), gd)
    assert u.meta["period_type"] == min(keys, key=lambda n: keys[n])
    assert u.meta["period"]["type_rank"] == "compact"
    # a key that prefers the later type picks it (the plans() order does not decide)
    real = presets.unit_metrics

    def bigger_first(per, k, gd_, sc):
        m = real(per, k, gd_, sc)
        return {**m, "area": -m["area"]}

    monkeypatch.setattr(presets, "unit_metrics", bigger_first)
    u = dc.generate(replace(base, type_rank="compact"), gd)
    assert u.meta["period_type"] == "2:1 x2 direct"
    # the default still takes the first type with a period
    assert dc.generate(base, gd).meta["period_type"] == "3:2 x1 direct"


def test_unit_metrics(gd):
    p = dc.resolve_backend(replace(CIRCUIT, layout="baseline"))
    pl = dc.plans(p, gd)[2]  # 2:1 x2
    per, _ = dc.period_for(pl, p, gd)
    sc = cpsat.palette_scale(pl.spec, gd)
    um = presets.unit_metrics(per, pl.periods, gd, sc)
    m = presets.metrics(per, gd, sc)
    assert um["machines"] == pl.spec.machines() * pl.periods == 6
    assert um["area"] == m["area"] * 2 and um["poles"] == m["poles"] * 2
    assert um["cost"] * sc.scale == m["cost"] * 2 and um["kinds"] == m["kinds"]
    assert presets.UNIT_PRESETS["fewest"][0] == "machines"
    assert all(presets.UNIT_PRESETS[k] == v for k, v in presets.PRESETS.items())
    assert "fewest" not in presets.PRESETS  # the period solver never sees machines


# ---- the portfolio driver under a type_rank (exhaustive members, in process) -----------


def test_portfolio_default_vs_explicit_all(gd):
    a = portfolio.run(CIRCUIT, gd, n_slots=1)
    b = portfolio.run(replace(CIRCUIT, levels=portfolio.LEVELS), gd, n_slots=1)
    assert a.winner is not None and b.winner is not None
    assert a.winner.member == b.winner.member and a.winner.key == b.winner.key
    assert [r.status for r in a.members] == [r.status for r in b.members]
    assert a.failures == b.failures and a.extra == {} and "type_rank" not in a.summary()
    assert all("unit" not in row and "type" not in row for row in a.summary()["members"])


def test_portfolio_type_rank(gd, monkeypatch):
    fewest = portfolio.run(replace(CIRCUIT, type_rank="fewest"), gd, n_slots=1)
    st = [(r.member.type_name, r.status) for r in fewest.members]
    assert st[0] == ("3:2 x1 direct", "ok")
    # the 6-machine types cannot beat a 5-machine unit: decided, not timed
    assert [s for n, s in st if n.startswith("2:1")] == ["cancelled", "cancelled"]
    assert fewest.winner.member.type_name == "3:2 x1 direct"
    assert fewest.summary()["type_rank"] == "fewest"
    assert fewest.summary()["members"][0]["unit"]["machines"] == 5
    # a preset without machines first runs every type and compares the units
    real = presets.unit_metrics

    def bigger_first(per, k, gd_, sc):
        m = real(per, k, gd_, sc)
        return {**m, "area": -m["area"]}

    monkeypatch.setattr(presets, "unit_metrics", bigger_first)
    out = portfolio.run(replace(CIRCUIT, type_rank="compact"), gd, n_slots=1)
    assert not any(r.status == "cancelled" for r in out.members)
    assert out.winner.member.type_name == "2:1 x2 direct"
    # the types without a period are the failure lines (the lane kinds need CP-SAT)
    assert len(out.failures) == 2 and all("CP-SAT" in f for f in out.failures)


# ---- the facts -------------------------------------------------------------------------


def test_chain_facts_circuit(gd):
    p = dc.DirectChainParams(target_rate=2.0, backend="cpsat")
    q = chain_facts(p, gd)
    json.dumps(q)  # serialisable
    assert q["format"] == FORMAT and q["recipe"] == "electronic-circuit"
    pls = dc.plans(p, gd)
    assert [t["type"] for t in q["types"]] == [dc.type_name(pl) for pl in pls]
    assert [t["order"] for t in q["types"]] == list(range(len(pls)))
    t0 = q["types"][0]
    assert t0["machines"] == pls[0].spec.machines() * pls[0].periods
    assert t0["stages"] == [
        {"recipe": "copper-cable", "machines": 3},
        {"recipe": "electronic-circuit", "machines": 2},
    ]
    # shares from the data: rate / one lane of each palette belt
    cu = next(b for b in t0["belts"] if b["material"] == "copper-plate")
    for belt, share in cu["lane_share"].items():
        assert share == pytest.approx(cu["per_s"] / tp.belt_lane_capacity(gd, belt), abs=1e-6)
    (cable,) = t0["intermediates"]
    assert cable["on"] == "machine-to-machine" and cable["lane_share_per_period"] is None
    lane = q["types"][1]
    assert lane["kind"] == "lane" and lane["intermediates"][0]["on"] == "lane"
    assert lane["intermediates"][0]["lane_share_per_period"]
    assert [x["level"] for x in t0["levels"]] == ["reach", "no-underground", "full"]
    assert t0["reach"]["min_reach_without_undergrounds"] == min(
        reach(gd, n) for n in pls[0].spec.inserters
    )
    assert not q["excluded"]
    ins = {i["name"]: i["reach"] for i in q["palette"]["inserters"]}
    assert ins["fast-inserter"] < ins["long-handed-inserter"]
    assert [lv["level"] for lv in q["levels"]] == ["reach", "no-underground", "full"]


def test_chain_facts_exclude_only_for_throughput(gd):
    p = dc.DirectChainParams(target_rate=40.0, backend="cpsat", palette="given")
    q = chain_facts(p, gd, static=False)
    assert q["excluded"]
    fast = beltgeom.items_per_second(gd, p.belt)
    for e in q["excluded"]:
        assert e["reasons"] and all(r.startswith("throughput: ") for r in e["reasons"])
        t = next(t for t in q["types"] if t["type"] == e["type"])
        assert any(b["per_s"] > fast for b in t["belts"])
    kept = {t["type"] for t in q["types"]} - {e["type"] for e in q["excluded"]}
    for t in q["types"]:
        if t["type"] in kept:
            assert all(b["per_s"] <= fast + 1e-9 for b in t["belts"])


def test_chain_facts_static_budget(gd, monkeypatch):
    """plan-phase10 10E (9-blind A5): the static refutation's cost is a count known
    before it runs (belt-row assignments); within the budget the answer is the plain
    static_refutation's, over it the rows above the covered heights are not checked and
    a spec refuted there is ``unproven``, never refuted or excluded."""
    from fgen.gen import chain_facts as cf

    p = dc.DirectChainParams(target_rate=2.0, backend="cpsat", palette="given")
    spec = dc.plans(p, gd)[0].spec
    cost = cf.static_cost(spec, gd)
    assert cost and all(a[1] <= b[1] for a, b in itertools.pairwise(cost))
    assert cost[-1][0] == cf._bounds()["max_height"]
    cf._REFUTED.clear()
    assert cf._refutation(spec, gd) == (cpsat.static_refutation(spec, gd), None)
    # the green question without belt circuits: one lane spec is 5e9 assignments
    green = dc.plans(replace(GREEN, belt_inputs=()), gd)
    big = max((pl.spec for pl in green[:2]), key=lambda s: len(s.lane_items))
    assert cf.static_cost(replace(big, undergrounds=()), gd)[-1][1] > 100 * cf.STATIC_BUDGET
    monkeypatch.setattr(cf, "STATIC_BUDGET", 0)  # no height covered: rows never checked
    why, open_ = cf._refutation(spec, gd)
    assert why is None and open_ and "static budget" in open_
    q = chain_facts(p, gd)
    assert q["static_budget"] == 0 and not q["excluded"]
    t0 = q["types"][0]
    assert all(lv["refuted"] is None and lv.get("unproven") for lv in t0["levels"][:1])
    assert t0["reach"]["unproven"] and not t0["reach"]["decided"]


def test_chain_facts_machine_dimension(gd):
    """plan-phase10 10E (9-blind A7): the question lists every machine that can craft
    the recipe (from the data: its crafting categories), each with its period types'
    machines per period and counts, so ``machine`` is a selectable dimension; the rest of
    the file (one machine's facts) is unchanged."""
    p = dc.DirectChainParams(recipe="logistic-science-pack", target_rate=0.5, backend="cpsat")
    q = chain_facts(p, gd, static=False)
    cats = set(gd.recipe(p.recipe).categories)
    can = sorted(
        n
        for n, e in gd.entities.items()
        if e.type == "assembling-machine" and cats & set(e.crafting_categories or ())
    )
    ms = {m["machine"]: m for m in q["machines"]}
    assert sorted(ms) == can and p.machine in ms
    assert "machine" in q["selection"]
    mine = ms[p.machine]
    assert mine["current"] and [t["type"] for t in mine["types"]] == [t["type"] for t in q["types"]]
    for name, m in ms.items():
        if m.get("error"):
            continue
        pls = dc.plans(replace(p, machine=name), gd)
        assert m["crafting_speed"] == gd.entity(name).crafting_speed
        assert [t["machines_per_period"] for t in m["types"]] == [pl.spec.machines() for pl in pls]
        assert [t["periods"] for t in m["types"]] == [pl.periods for pl in pls]
        assert m["fewest_machines"] == min(pl.spec.machines() * pl.periods for pl in pls)
    # a faster machine needs no more machines for the same rate
    speed = sorted((ms[n] for n in ms if not ms[n].get("error")), key=lambda m: m["crafting_speed"])
    assert speed[0]["fewest_machines"] >= speed[-1]["fewest_machines"]


def test_cli_ask_chain(tmp_path: Path, capsys):
    out = tmp_path / "q.json"
    code = main(
        [
            "ask",
            "chain",
            "--recipe",
            "electronic-circuit",
            "--rate",
            "2",
            "--params",
            '{"backend": "exhaustive"}',
            "--out",
            str(out),
        ]
    )
    assert code == 0
    q = json.loads(out.read_text())
    assert q["format"] == FORMAT and q["params"]["palette"] == "given"
    assert "4 period types" in capsys.readouterr().out
    assert main(["ask", "chain", "--params", '{"nope": 1}', "--out", str(out)]) == 1


# ---- the comparison table ---------------------------------------------------------------


def _row(name, per, pred):
    return {
        "variant": name,
        "family": "direct-chain",
        "status": "ok",
        "wall_s": 1.0,
        "period": per,
        "predicted": pred,
    }


def test_table_ranks_fewest_on_the_unit_and_shows_the_type(gd, tmp_path: Path):
    f = tmp_path / "t.json"
    f.write_text(
        json.dumps(
            {
                "name": "t",
                "family": "direct-chain",
                "base": {},
                "variants": [{"name": "a", "params": {}}],
                "rank": "fewest",
            }
        )
    )
    vs = VariantSet.load(f)
    # a: one 1:10 period (11 machines, 420 tiles); b: two 1:5 periods (12, 280)
    a = _row(
        "a",
        {
            "type": "1:10 x1 lanes=iron-gear-wheel",
            "level": "full",
            "periods": 1,
            "metrics": {"area": 420, "poles": 9, "inserters": 22},
            "unit_metrics": {"machines": 11, "area": 420, "poles": 9, "inserters": 22},
        },
        {"machines": 11, "area": 420},
    )
    b = _row(
        "b",
        {
            "type": "1:5 x2 lanes=iron-gear-wheel",
            "level": "reach",
            "periods": 2,
            "metrics": {"area": 140, "poles": 3, "inserters": 12},
            "unit_metrics": {"machines": 12, "area": 280, "poles": 6, "inserters": 24},
        },
        {"machines": 12, "area": 280},
    )
    assert [r["variant"] for r in runner.rank([b, a], "fewest", "direct-chain")] == ["a", "b"]
    assert [r["variant"] for r in runner.rank([a, b], "compact", "direct-chain")] == ["b", "a"]
    assert runner.rank_key(b, "fewest", "direct-chain") == [12, 280, 6, 24]
    meta = {"winner": "a", "members": 2, "procs": 1}
    runner.finish([a, b], vs, meta)
    md = "\n".join(table.render_md(vs, [a, b], meta, gd))
    assert "type / level" in md
    assert "1:5 x2 lanes=iron-gear-wheel / reach" in md
    assert "unit preset" in md
