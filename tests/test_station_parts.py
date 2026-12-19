"""holo 2026-11-11, offline: a station whose mines take the whole patch
(``StationSpec.mines``) and whose smelting is a double-row block (``StationSpec.blocks``):
what is built, what the contracts and the prediction make of it, what is refused. Both
are off by default (the plan it was: ``test_station_buffers``). No server."""

from __future__ import annotations

import pytest

from fgen.data.runtime import RuntimeState
from fgen.gen import anchor as an
from fgen.gen import buffer as bf
from fgen.gen import mining_outlet as mo
from fgen.gen import site_sweep as ss
from fgen.gen import smelting_block as sb
from fgen.gen.base import Infeasible
from fgen.geom import belt as beltgeom
from fgen.geom.vec import Tile
from fgen.terrain import paint
from fgen.terrain.model import Terrain, patches
from fgen.world import request

from .test_power import red_fake, red_terrain  # noqa: F401  (fixture)


def station(gd, **kw):
    terrain, pt = red_terrain()
    spec = ss.StationSpec(ss.RED_RECIPE, 1.0, pt, 300, power="steam", **kw)
    plan = ss.station_plan(gd, terrain, spec)
    return plan, ss.plan_and_connect(plan, gd)


def _drills(unit, gd) -> int:
    return sum(1 for p in unit.layout.placements if gd.entity(p.name).type == "mining-drill")


def test_a_whole_patch_mine_is_not_cut_to_its_consumers(gd, red_fake):  # noqa: F811
    old_plan, _ = station(gd)
    plan, (site, conn, log) = station(gd, mines={"iron-ore": ss.MineSpec(spare=0)})
    assert conn.ok and conn.violations == [] and len(log) == 1
    assert "iron-anchor" not in dict(plan.free)  # spare=0: the mine feeds its one consumer
    old = next(u for u in old_plan.fixed if u.name == "iron-mine").unit
    new = site.placed("iron-mine").unit
    assert mo.is_outlet(new) and not mo.is_outlet(old)
    assert _drills(new, gd) > _drills(old, gd)
    (out,) = [i for i in new.interfaces if i.kind == "item"]
    cap = beltgeom.items_per_second(gd, "transport-belt")
    # one port, on demand, as much as the rows give (at most a belt): more than asked
    sup = next(s for s in plan.supplies if s["unit"] == "iron-mine")
    assert out.on_demand() and sup["rate"] == out.rate_profile.limit <= cap
    assert sup["rate"] > sup["wanted"] > 0
    # the copper mine is the mine it was (the coal mine grew: the plant powers more drills)
    a = next(u for u in old_plan.fixed if u.name == "copper-mine").unit
    assert site.placed("copper-mine").unit.layout.placements == a.layout.placements
    assert not mo.is_outlet(site.placed("coal-mine").unit)
    # the prediction: the row gets what it asks, the mine is busy for that much only
    rs = RuntimeState()
    assert all(a["ok"] for a in ss.allocation(site, gd, rs))
    flow = ss.predict(site, gd, rs)
    assert flow["iron-mine#0"] == pytest.approx(sup["wanted"], rel=0.05)
    row = next(r for r in ss.ports(site) if r["port"] == "iron-mine#0")
    assert row["on_demand"] and row["limit"] == sup["rate"] and row["initial"] is None


def test_the_whole_patch_outlet_is_the_one_nearest_the_middle_of_the_patches(gd):
    terrain, pt = red_terrain()
    spec = ss.StationSpec(ss.RED_RECIPE, 1.0, pt, 300)
    units = ss.patch_mines(gd, terrain, pt["iron-ore"], ss.MineSpec(), window_s=300)
    assert len(units) == 4  # axis x flow
    cx, cy = spec.centre()

    def far(u):
        i = ss._one_output(u)[1]
        return abs(i.tile.x - cx) + abs(i.tile.y - cy)

    def rate(u):
        return ss.port_rate(ss._one_output(u)[1])

    best = max(rate(u) for u in units)
    # the outlet's place decides among the variants that give nearly as much as the best
    picked = ss.patch_mine(units, 1.0, (cx, cy))
    kept = [u for u in units if rate(u) >= 0.9 * best]
    assert rate(picked) >= 0.9 * best and far(picked) == min(far(u) for u in kept)
    assert rate(ss.patch_mine(units, 1.0, (cx, cy), keep=1.0)) == best
    assert far(ss.patch_mine(units, 1.0, (cx, cy), keep=0.0)) == min(far(u) for u in units)
    # asked more than any variant gives: the largest (the plan is then refused as short)
    most = max(ss.port_rate(ss._one_output(u)[1]) for u in units)
    assert ss.port_rate(ss._one_output(ss.patch_mine(units, 99.0, (cx, cy)))[1]) == most
    # a pinned variant
    (one,) = ss.patch_mines(
        gd, terrain, pt["iron-ore"], ss.MineSpec(axis="y", flow="-"), window_s=300
    )
    assert one.meta["params"]["axis"] == "y" and one.meta["params"]["flow"] == "-"
    with pytest.raises(Infeasible, match="no whole-patch mine"):
        ss.patch_mine([], 1.0, (cx, cy), "iron-ore")
    for bad in ({"share": 0}, {"axis": "z"}, {"flow": "east"}, {"spare": -1}, {"keep": 2}):
        with pytest.raises(ValueError):
            ss.MineSpec(**bad)


def test_a_block_stands_where_a_row_stood(gd, red_fake):  # noqa: F811
    old_plan, (old_site, _, _) = station(gd)
    plan, (site, conn, log) = station(gd, blocks=("iron-plate",))
    assert conn.ok and conn.violations == [] and len(log) == 1
    free = dict(plan.free)
    assert "iron-row" not in free and "copper-row" in free
    block, row = free["iron-block"], dict(old_plan.free)["iron-row"]
    assert block.meta["family"] == sb.FAMILY and "buffers" not in block.meta

    # the same feed contract, the same plates, both lanes of one belt
    def ins(u):
        return [
            (i.material, i.lane, i.min_rate())
            for i in u.interfaces
            if i.role == "input" and i.kind == "item"
        ]

    assert ins(block) == ins(row)
    (out,) = [i for i in block.interfaces if i.role == "output"]
    assert out.material == "iron-plate" and out.lane == "both"
    assert out.fixed_rate() >= 2.0  # the red chain's iron

    def links(p):
        smelter = {"iron-row", "iron-block"}
        return sorted(
            (ln.label, ln.dst.unit) for ln in p.links if not smelter & {ln.src.unit, ln.dst.unit}
        )

    assert links(plan) == links(old_plan)
    rs = RuntimeState()
    assert all(a["ok"] for a in ss.allocation(site, gd, rs))
    fl, old_fl = ss.flows(site, gd, rs), ss.flows(old_site, gd, rs)
    assert fl["iron-block"]["actual"] == pytest.approx(old_fl["iron-row"]["actual"])


def test_a_whole_patch_behind_a_buffer_and_an_anchor_promises_the_rest(gd, red_fake):  # noqa: F811
    """The shape the parts are for: mine (whole patch) -> buffer -> anchor; the spare
    port's contract is everything this station leaves."""
    plan, (site, conn, _) = station(
        gd,
        mines={"iron-ore": ss.MineSpec()},  # spare=1: the anchor comes with the mine
        buffers={"iron-ore": bf.BufferSpec()},
        blocks=("iron-plate",),
    )
    assert conn.ok and conn.violations == []
    free = dict(plan.free)
    sup = next(s for s in plan.supplies if s["unit"] == "iron-mine")
    buf, anchor = free["iron-mine-buffer"], free["iron-anchor"]
    assert buf.meta["params"]["rate"] == sup["rate"]
    assert anchor.meta["params"]["reserve"] == pytest.approx(sup["rate"] - sup["wanted"])
    (k,) = an.spare_ports(anchor)
    assert anchor.interfaces[k].fixed_rate() == pytest.approx(sup["rate"] - sup["wanted"])
    chain = [(ln.src.unit, ln.dst.unit) for ln in plan.links if ln.label.startswith("iron-ore")]
    assert chain == [
        ("iron-mine", "iron-mine-buffer"),
        ("iron-mine-buffer", "iron-anchor"),
        ("iron-anchor", "iron-block"),
    ]
    assert all(a["ok"] for a in ss.allocation(site, gd, RuntimeState()))
    # an anchor asked by name keeps its ports; the reserve is still all that is left
    plan2, _ = station(
        gd, mines={"iron-ore": ss.MineSpec()}, anchors={"iron-ore": an.AnchorSpec(spare=2)}
    )
    a2 = dict(plan2.free)["iron-anchor"]
    assert len(an.spare_ports(a2)) == 2
    assert a2.meta["params"]["reserve"] == pytest.approx(sup["rate"] - sup["wanted"])


def test_parts_that_would_not_be_built_are_refused(gd, red_fake):  # noqa: F811
    terrain, pt = red_terrain()
    res = dict(terrain.resources)
    res.update(paint.to_resources(paint.rectangle(-70, 40, 10, 10, 3000), "stone"))
    terrain = Terrain.from_resources(res, area=(Tile(-90, -90), Tile(80, 70)))
    pt = {**pt, "stone": patches(terrain, "stone")[0]}

    def plan(**kw):
        return ss.station_plan(gd, terrain, ss.StationSpec(ss.RED_RECIPE, 1.0, pt, 300, **kw))

    with pytest.raises(Infeasible, match="mines: iron-plate is not mined"):
        plan(mines={"iron-plate": ss.MineSpec()})
    with pytest.raises(Infeasible, match="blocks: iron-ore is not smelted"):
        plan(blocks=("iron-ore",))
    with pytest.raises(Infeasible, match="mines: this station asks no stone"):
        plan(mines={"stone": ss.MineSpec()})  # a patch nobody here takes from


def test_a_request_spec_carries_mines_and_blocks(gd):
    kw = request._station_kwargs(
        {"product": "automation-science-pack", "mines": ["iron-ore"], "blocks": ["iron-plate"]}
    )
    assert kw["mines"] == {"iron-ore": {}} and kw["blocks"] == ["iron-plate"]
    kw = request._station_kwargs({"mines": {"coal": {"axis": "x"}, "iron-ore": None}})
    assert kw["mines"] == {"coal": {"axis": "x"}, "iron-ore": {}}
    assert "mines" not in request._station_kwargs({}) and "blocks" not in request._station_kwargs(
        {}
    )


def test_the_question_file_says_who_mines_a_candidate_and_which_ports_are_spare(tmp_path):
    """Scaffold request 013: occupancy from the world's records."""
    from fgen.geom.vec import Direction, Vec2
    from fgen.layout.model import Placement
    from fgen.world import god
    from fgen.world.state import UnitRecord, World

    w = World("w", tmp_path)
    drill = [Placement("electric-mining-drill", Vec2(x + 0.5, 5.5), Direction.N) for x in (1, 5)]
    out_row = {"port": "iron-mine#0", "role": "output", "material": "iron-ore"}
    w.write_record(
        UnitRecord(
            "a.iron-mine",
            ss.MINING_FAMILY,
            drill,
            {
                "params": {"drill": "electric-mining-drill"},
                "ports": [{**out_row, "on_demand": True, "limit": 9.0, "initial": None}],
            },
        )
    )
    w.write_record(
        UnitRecord(
            "a.iron-anchor",
            an.FAMILY,
            [],
            {
                "ports": [
                    {"port": "iron-anchor#1", "role": "output", "material": "iron-ore",
                     "linked_to": "a.iron-block#0", "initial": 2.0},
                    {"port": "iron-anchor#2", "role": "output", "material": "iron-ore",
                     "spare": True, "free": 7.0, "linked_to": None, "tile": [3, 9]},
                ]
            },
        )
    )  # fmt: skip
    q = {
        "patches": {
            "iron-ore": {
                "candidates": [
                    {"id": "iron-ore@(0,0)", "bounds": [[0, 0], [10, 10]]},
                    {"id": "iron-ore@(50,0)", "bounds": [[50, 0], [60, 10]]},
                ]
            },
            "copper-ore": {"candidates": [{"id": "copper-ore@(0,0)", "bounds": [[0, 0], [9, 9]]}]},
        }
    }
    god.deployed_facts(w, q)
    near, far = q["patches"]["iron-ore"]["candidates"]
    assert near["mined_by"] == [
        {"record": "a.iron-mine", "drills": 2, "gives": 9.0, "whole_patch": True}
    ]
    assert "mined_by" not in far and "mined_by" not in q["patches"]["copper-ore"]["candidates"][0]
    assert q["spare_ports"]["ports"] == [
        {"material": "iron-ore", "port": "a.iron-anchor#2", "free": 7.0, "tile": [3, 9]}
    ]
    empty: dict = {"patches": {}}
    god.deployed_facts(World("none", tmp_path), empty)
    assert empty == {"patches": {}}  # no records: the file it was


def test_the_planning_rectangle_takes_in_the_ports_a_station_is_supplied_from():
    """2026-11-11: a station with every material supplied has no patch; its supply ports
    lay outside the snapshot and no link reached them."""
    from types import SimpleNamespace

    from fgen.sim.site_measure import work_area

    snap = SimpleNamespace(water={Tile(100, 0), Tile(-300, 5)})
    ports = (Tile(20, 0), Tile(-40, 30))
    work, shore, _ = work_area(snap, {}, margin=10, water=True, water_near="coal", also=ports)
    assert shore == Tile(100, 0)  # the water nearest the ports' middle
    assert work == (Tile(-50, -10), Tile(110, 40))
    with pytest.raises(RuntimeError, match="no patch and no supply port"):
        work_area(snap, {}, margin=10)


def test_mined_by_lists_a_deployed_oil_field(tmp_path):
    """plan-phase18: the question file's ``mined_by`` knew mines only, so the wells the
    plastic outpost pumps read as free; a field taking every well of a candidate is
    the field whole."""
    from fgen.geom.vec import Vec2
    from fgen.layout.model import Layout, Placement
    from fgen.world import god
    from fgen.world.state import World, record_from_layout

    w = World("w", tmp_path)
    w.write_world({"name": "w"})
    lay = Layout([Placement("pumpjack", Vec2(1.5, 1.5)), Placement("pumpjack", Vec2(7.5, 1.5))])
    row = {"role": "output", "material": "crude-oil", "initial": 10.0, "port": "f#0"}
    w.write_record(
        record_from_layout(
            "p.crude-oil-field",
            "anchor/oil-field",
            lay,
            Tile(0, 0),
            params={"drill": "pumpjack"},
            ports=[row],
        )
    )

    def cand(n):
        return {"id": "x", "bounds": [[0, 0], [9, 3]], "tiles": n}

    q = {"patches": {"crude-oil": {"candidates": [cand(2), cand(3)]}}}
    god.deployed_facts(w, q)
    two, three = q["patches"]["crude-oil"]["candidates"]
    assert two["mined_by"][0]["drills"] == 2 and two["mined_by"][0]["whole_patch"] is True
    assert three["mined_by"][0]["whole_patch"] is False
