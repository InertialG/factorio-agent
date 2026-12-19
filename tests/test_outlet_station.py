"""plan-phase15 §2.1, offline: an outlet station -- the product (mined, smelted or a
chain's) is not consumed where it is made; it leaves through anchor units whose outputs
are all spare, and a later station takes it from those ports (``supplies``). Off by
default (``StationSpec.outlet`` is None: the plan it was). No server."""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from fgen.data.runtime import RuntimeState
from fgen.gen import anchor as an
from fgen.gen import buffer as bf
from fgen.gen import mining_outlet as mo
from fgen.gen import site_sweep as ss
from fgen.gen.base import Infeasible
from fgen.gen.smelting_row import SmeltingRowParams
from fgen.geom.vec import Tile
from fgen.terrain.model import Terrain
from fgen.world import god, request
from fgen.world.state import World, WorldError, record_from_layout

from .test_power import red_fake, red_terrain  # noqa: F401  (fixture)

PLATE, ORE, FUEL = "iron-plate", "iron-ore", "coal"


def outlet(gd, product, rate, ports, **kw):
    terrain, pt = red_terrain()
    spec = ss.StationSpec(product, rate, pt, 300, outlet=ss.OutletSpec(ports), **kw)
    return ss.station_plan(gd, terrain, spec)


def fixtures(plan) -> list[str]:
    return [n for n, u in plan.free if "fixture" in u.meta]


def spare_rows(site, name):
    return [r for r in god.unit_ports(site, name) if r.get("spare")]


def test_a_smelted_product_leaves_through_spare_ports_and_nothing_consumes_it(gd):
    plan = outlet(gd, PLATE, 1.0, 2, power="steam")
    free = dict(plan.free)
    # the mine, the row, the plant with its coal -- and no chain, no sink, no labs
    assert {u.name for u in plan.fixed} == {"iron-mine", "power", "coal-mine"}
    assert set(free) == {"iron-row", "iron-anchor", "coal-split"}
    assert fixtures(plan) == [] and ss.TOP_NAME not in free
    anchor = free["iron-anchor"]
    assert an.is_anchor(anchor) and an.spare_ports(anchor) == [1, 2]
    assert anchor.meta["params"]["shares"] == [] and anchor.meta["params"]["reserve"] == 1.0
    # the row is sized to the outlet's rate, the mine to the row
    row_out = ss._output_of(free["iron-row"], PLATE)[1]
    assert row_out.fixed_rate() >= 1.0
    (sup,) = [s for s in plan.supplies if s["material"] == ORE]
    assert sup["wanted"] == pytest.approx(1.0) and sup["rate"] >= sup["wanted"]
    site, conn, log = ss.plan_and_connect(plan, gd)
    assert conn.ok and conn.violations == [] and len(log) == 1
    assert all(a["ok"] for a in ss.allocation(site, gd, RuntimeState()))
    # the record's rows: every output spare, each free up to the whole rate
    rows = spare_rows(site, "iron-anchor")
    assert [r["port"] for r in rows] == ["iron-anchor#1", "iron-anchor#2"]
    assert all(r["free"] == 1.0 and r["linked_to"] is None and r["link"] is None for r in rows)
    # the site's row is made like any station's (no top chain to look for)
    row, _ = ss.plan_row("outlet", site, gd, placement=log)
    assert row["connection"]["violations"] == []


def test_one_port_is_an_anchor_of_two_belts_and_no_splitter(gd):
    plan = outlet(gd, PLATE, 1.0, 1)
    anchor = dict(plan.free)["iron-anchor"]
    assert an.spare_ports(anchor) == [1]
    names = [p.name for p in anchor.layout.placements]
    assert len(names) == 2 and all(gd.entity(n).type == "transport-belt" for n in names)
    inp, out = anchor.interfaces
    assert inp.role == "input" and out.role == "output" and inp.tile != out.tile
    # fixture power (a measurement's station): the power fixture is the only fixture
    assert fixtures(plan) == ["power"]
    _site, conn, _ = ss.plan_and_connect(plan, gd)
    assert conn.ok and conn.violations == []


def test_a_rate_above_one_row_is_split_into_rows_each_with_its_ports(gd):
    cap = ss.row_max_rate(SmeltingRowParams(recipe=PLATE), gd)
    rate = 1.5 * cap
    plan = outlet(gd, PLATE, rate, 3, power="steam")
    free = dict(plan.free)
    rows = sorted(n for n in free if n.startswith("iron-row"))
    anchors = sorted(n for n in free if n.startswith("iron-anchor"))
    assert len(rows) == math.ceil(rate / cap) == 2 and len(anchors) == 2
    # the three ports are packed onto the two rows; each row makes its ports' shares
    spare = sorted(len(an.spare_ports(free[a])) for a in anchors)
    assert spare == [1, 2]
    reserves = sorted(free[a].meta["params"]["reserve"] for a in anchors)
    assert reserves == pytest.approx([rate / 3, 2 * rate / 3])
    made = sum(ss._output_of(free[r], PLATE)[1].fixed_rate() for r in rows)
    assert made >= rate - 1e-9
    assert all(ss._output_of(free[r], PLATE)[1].fixed_rate() <= cap + 1e-9 for r in rows)
    # each row is one more consumer of the ore: one mine, a splitter between
    assert [u.name for u in plan.fixed if u.name.startswith("iron-mine")] == ["iron-mine"]
    assert any(n.startswith("iron-split") for n in free)
    # fewer ports than rows: refused, saying how many
    with pytest.raises(Infeasible, match="ports >= 2") as err:
        outlet(gd, PLATE, rate, 1, power="steam")
    assert err.value.suggestions == ["outlet ports: 2"]


def test_a_mined_product_and_the_fuel_the_plant_also_burns(gd):
    plan = outlet(gd, ORE, 1.0, 1, power="steam")
    assert {u.name for u in plan.fixed} == {"iron-mine", "power", "coal-mine"}
    assert [n for n, _ in plan.free] == ["iron-anchor"] and fixtures(plan) == []
    # the fuel: one mine for the plant and the outlet, one anchor -- the plant's output
    # first (it draws first), then the spare ports
    plan = outlet(gd, FUEL, 1.0, 2, power="steam")
    assert {u.name for u in plan.fixed} == {"power", "coal-mine"}
    (name,) = [n for n, _ in plan.free]
    anchor = dict(plan.free)[name]
    assert name == "coal-anchor" and an.spare_ports(anchor) == [2, 3]
    (burn,) = anchor.meta["params"]["shares"]
    assert burn > 0 and anchor.meta["params"]["priority"] == 0
    (sup,) = plan.supplies
    assert sup["wanted"] == pytest.approx(1.0 + burn) and sup["rate"] >= sup["wanted"]
    site, conn, _ = ss.plan_and_connect(plan, gd)
    assert conn.ok and conn.violations == []
    assert [r["free"] for r in spare_rows(site, "coal-anchor")] == [1.0, 1.0]


def test_the_whole_patch_and_a_buffer_go_with_an_outlet(gd):
    # the whole patch: the ports promise all the outlet gives, not only the rate asked
    plan = outlet(gd, ORE, 1.0, 2, power="steam", mines={ORE: ss.MineSpec()})
    mine = next(u for u in plan.fixed if u.name == "iron-mine").unit
    limit = ss.port_rate(ss._one_output(mine)[1])
    anchor = dict(plan.free)["iron-anchor"]
    assert mo.is_outlet(mine) and limit > 1.0
    assert an.spare_ports(anchor) == [1, 2] and anchor.meta["params"]["reserve"] == limit
    # a buffer on the product stands between its producer and the outlet's anchor
    plan = outlet(gd, PLATE, 1.0, 2, power="steam", buffers={PLATE: bf.BufferSpec()})
    free = dict(plan.free)
    assert bf.is_buffer(free["iron-row-buffer"]) and fixtures(plan) == []
    ends = {(str(ln.src), str(ln.dst)) for ln in plan.links}
    assert ("iron-row#2", "iron-row-buffer#0") in ends
    assert ("iron-row-buffer#1", "iron-anchor#0") in ends
    _site, conn, _ = ss.plan_and_connect(plan, gd)
    assert conn.ok and conn.violations == []


def test_a_chain_product_has_an_outlet_too(gd, red_fake):  # noqa: F811
    pack = ss.RED_RECIPE  # a chain's product (the fake chain has its two plates)
    plan = outlet(gd, pack, 1.0, 2, power="steam")
    free = dict(plan.free)
    assert fixtures(plan) == [] and ss.TOP_NAME not in free
    assert pack in free and an.spare_ports(free[f"{pack}-anchor"]) == [1, 2]
    assert {"iron-row", "copper-row"} <= set(free)
    (ln,) = [ln for ln in plan.links if ln.dst.unit == f"{pack}-anchor"]
    assert ln.src.unit == pack
    site, conn, _ = ss.plan_and_connect(plan, gd)
    assert conn.ok and conn.violations == []
    assert [r["free"] for r in spare_rows(site, f"{pack}-anchor")] == [1.0, 1.0]


def test_a_second_station_takes_the_product_from_the_outlet_ports(gd, red_fake, tmp_path: Path):  # noqa: F811
    terrain, pt = red_terrain()
    spec1 = ss.StationSpec(PLATE, 3.0, pt, 300, power="steam", outlet=ss.OutletSpec(2))
    site1, conn1, _ = ss.plan_and_connect(ss.station_plan(gd, terrain, spec1), gd)
    w = World("w", tmp_path)
    w.path.mkdir(parents=True)
    world = site1.world("iron-anchor")
    w.write_record(
        record_from_layout(
            "plates.iron-anchor",
            an.FAMILY,
            world.layout,
            Tile(0, 0),
            ports=god.unit_ports(site1, "iron-anchor", lambda n: f"plates.{n}"),
            params=world.meta.get("params"),
        )
    )
    # either port is a supply; what it gives is on demand, up to the whole rate
    for k in (1, 2):
        got = god.resolve_supplies(w, {PLATE: f"plates.iron-anchor#{k}"})
        pu, kk = got[PLATE]
        assert pu.unit.interfaces[kk].on_demand()
        assert ss.port_rate(pu.unit.interfaces[kk]) == pytest.approx(3.0)
    with pytest.raises(WorldError, match="not an output"):
        god.resolve_supplies(w, {PLATE: "plates.iron-anchor#0"})
    built = conn1.site_layout(site1).tiles(gd)
    terrain2 = Terrain(terrain.buildable, terrain.resources, terrain.water, frozenset(built))
    pt2 = {k: v for k, v in pt.items() if k != ORE}
    spec2 = ss.StationSpec(ss.RED_RECIPE, 0.5, pt2, 300, power="steam", external=got)
    plan2 = ss.station_plan(gd, terrain2, spec2)
    assert any(u.name == "plates.iron-anchor" for u in plan2.fixed)
    assert not any(n.startswith("iron-row") for n, _ in plan2.free)
    (s,) = [s for s in plan2.supplies if s.get("external")]
    assert s["external"] == f"plates.iron-anchor#{kk}" and s["rate"] >= s["wanted"] > 0
    site2, conn2, _ = ss.plan_and_connect(plan2, gd)
    assert conn2.ok and conn2.violations == []
    new = {
        t
        for u in site2.units
        if u.name != "plates.iron-anchor"
        for t in site2.world(u.name).layout.tiles(gd)
    } | conn2.layout.tiles(gd)
    assert not (new & built)  # nothing new on the first station


def test_two_rows_burning_a_supplied_fuel_share_the_port_through_one_splitter(gd, tmp_path: Path):
    """World delta, request 004: a plate outlet above one row's rate with its furnace
    coal from a deployed port. Each row is a consumer of the fuel; the port is linked
    once, to a splitter that feeds both rows -- not once per row as each asks."""
    terrain, pt = red_terrain()
    plan1 = outlet(gd, FUEL, 2.0, 1, power="steam")
    site1, conn1, _ = ss.plan_and_connect(plan1, gd)
    w = World("w", tmp_path)
    w.path.mkdir(parents=True)
    world = site1.world("coal-anchor")
    w.write_record(
        record_from_layout(
            "plant.coal-anchor",
            an.FAMILY,
            world.layout,
            Tile(0, 0),
            ports=god.unit_ports(site1, "coal-anchor", lambda n: f"plant.{n}"),
            params=world.meta.get("params"),
        )
    )
    (k,) = an.spare_ports(dict(plan1.free)["coal-anchor"])
    got = god.resolve_supplies(w, {FUEL: f"plant.coal-anchor#{k}"})
    pu, kk = got[FUEL]
    built = conn1.site_layout(site1).tiles(gd)
    terrain2 = Terrain(terrain.buildable, terrain.resources, terrain.water, frozenset(built))
    cap = ss.row_max_rate(SmeltingRowParams(recipe=PLATE), gd)
    pt2 = {r: v for r, v in pt.items() if r != FUEL}
    spec2 = ss.StationSpec(PLATE, 1.5 * cap, pt2, 300, outlet=ss.OutletSpec(2), external=got)
    plan2 = ss.station_plan(gd, terrain2, spec2)
    rows = sorted(n for n, _ in plan2.free if n.startswith("iron-row"))
    assert len(rows) == 2
    from_port = [ln for ln in plan2.links if ln.src.unit == pu.name and ln.src.iface == kk]
    assert [ln.dst.unit for ln in from_port] == ["coal-split"]
    fed = sorted(ln.dst.unit for ln in plan2.links if ln.src.unit == "coal-split")
    assert fed == rows
    (s,) = [x for x in plan2.supplies if x.get("external")]
    burns = sum(
        i.min_rate() or i.fixed_rate() or 0.0
        for n, u in plan2.free
        if n in rows
        for i in u.interfaces
        if i.role == "input" and i.material == FUEL
    )
    assert s["wanted"] == pytest.approx(burns) and burns > 0


def test_outlets_nobody_would_build_are_refused(gd):
    with pytest.raises(ValueError, match="ports"):
        ss.OutletSpec(0)
    with pytest.raises(ValueError, match="ports"):
        ss.OutletSpec(1.5)  # type: ignore[arg-type]
    terrain, pt = red_terrain()

    def plan(product, **kw):
        spec = ss.StationSpec(product, 1.0, pt, 300, outlet=ss.OutletSpec(1), **kw)
        return ss.station_plan(gd, terrain, spec)

    with pytest.raises(Infeasible, match="fluid"):
        plan("water")
    with pytest.raises(Infeasible, match="cannot make stone"):
        plan("stone")  # mined, but the station has no patch of it
    with pytest.raises(Infeasible, match="its anchor is the outlet's"):
        plan(PLATE, anchors={PLATE: an.AnchorSpec(1, 1.0)})
    with pytest.raises(Infeasible, match="no consumer here"):
        plan(PLATE, consumer=lambda *_: None)
    with pytest.raises(Infeasible, match="headroom"):
        plan(PLATE, headroom=0.1)
    anchor = dict(plan(PLATE).free)["iron-anchor"]  # the port a supply would name
    with pytest.raises(Infeasible, match="comes from a deployed unit"):
        plan(PLATE, external={PLATE: (ss.PlacedUnit("x.iron-anchor", anchor), 1)})


def test_a_request_spec_carries_the_outlet(gd):
    from fgen.cli import site_demand

    kw = request._station_kwargs({"product": PLATE, "rate": 2.0, "outlet": {"ports": 3}})
    assert kw["outlet"] == {"ports": 3} and kw["product"] == PLATE
    assert request._station_kwargs({"product": PLATE, "outlet": 2})["outlet"] == {"ports": 2}
    assert "outlet" not in request._station_kwargs({})
    # what a site record keeps of the spec
    spec = god._spec_json(PLATE, 2.0, None, None, 150, 45, 7200.0, None, "plates", None, None, None)
    assert "outlet" not in spec
    spec = god._spec_json(
        PLATE,
        2.0,
        None,
        None,
        150,
        45,
        7200.0,
        None,
        "plates",
        None,
        None,
        None,
        outlet={"ports": 3},
    )
    assert spec["outlet"] == {"ports": 3}
    # the demand of a mined product is its resource (only an outlet station asks this)
    with pytest.raises(ValueError, match="no site family"):
        site_demand(gd, ORE, 2.0)
    demand, _ = site_demand(gd, ORE, 2.0, mined=True)
    assert demand[ORE] == pytest.approx(2.0)
    demand, _ = site_demand(gd, PLATE, 2.0, mined=True)
    assert demand == site_demand(gd, PLATE, 2.0)[0] and demand[ORE] == pytest.approx(2.0)
