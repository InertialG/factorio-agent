"""plan-phase15 §2.2 / §2.3, offline: a research centre is a lab bank alone whose pack
inputs stay open (no fixture), recorded as free inputs; a station ``deliver`` s its
product into such an input of a deployed unit (the mirror of ``supplies``). Both off by
default (``StationSpec.labs_only`` False, ``deliver`` None: the plan it was). No server."""

from __future__ import annotations

import math
from dataclasses import replace
from pathlib import Path

import pytest

from fgen.data.runtime import RuntimeState
from fgen.gen import anchor as an
from fgen.gen import lab_bank as lb
from fgen.gen import site_sweep as ss
from fgen.gen.base import Infeasible
from fgen.geom.vec import Tile
from fgen.layout.model import Layout, Placement
from fgen.terrain.model import Terrain
from fgen.world import god, request
from fgen.world.state import World, WorldError, record_from_layout

from .test_power import red_fake, red_terrain  # noqa: F401  (fixture)

RED, GREEN = "automation-science-pack", "logistic-science-pack"
PLATE, ORE, FUEL = "iron-plate", "iron-ore", "coal"
NEAR = Tile(-60, 40)
RATE = 0.5


def techs() -> list[god.Tech]:
    """A hand-written technology list: red alone (fast), red + green (slow and slower)."""
    both = ((GREEN, 1), (RED, 1))
    return [
        god.Tech("fast-red", 10, 10.0, 1, (), ((RED, 1),)),
        god.Tech("mid-both", 50, 15.0, 1, (), both),
        god.Tech("slow-both", 50, 30.0, 1, (), both),
    ]


def bank_params(gd, rate: float = RATE, **over) -> lb.LabBankParams:
    return god.centre_lab_params(techs(), rate, (RED, GREEN), gd, **over)


def centre(gd, power: str = "fixture", **kw):
    terrain, pt = red_terrain()
    lp = bank_params(gd)
    spec = ss.StationSpec(
        RED,
        RATE,
        {FUEL: pt[FUEL]} if power == "steam" else {},
        300,
        power=power,
        labs_only=True,
        near=NEAR,
        consumer=lambda g, p, r: lb.generate(lp, g),
        **kw,
    )
    return terrain, pt, ss.station_plan(gd, terrain, spec)


def fixtures(plan) -> list[str]:
    return [n for n, u in plan.free if "fixture" in u.meta]


def write(w: World, site, name: str, station: str, family: str) -> None:
    world = site.world(name)
    w.write_record(
        record_from_layout(
            f"{station}.{name}",
            family,
            world.layout,
            Tile(0, 0),
            ports=god.unit_ports(site, name, lambda n: f"{station}.{n}"),
            params=world.meta.get("params"),
            **god.fixed_end_meta(site, name),
        )
    )


def world_at(tmp_path: Path) -> World:
    w = World("w", tmp_path)
    w.path.mkdir(parents=True, exist_ok=True)
    return w


def test_the_centre_has_labs_for_the_slowest_technology_and_ports_for_the_hungriest(gd):
    lp = bank_params(gd)
    speed = float(gd.entity(lp.lab).researching_speed)
    slow = max(t.unit_time_s for t in techs())
    fast = min(t.unit_time_s for t in techs())
    # as many labs as eat RATE on the technology with the longest unit time ...
    n = math.ceil(RATE / (speed / slow) - 1e-9)
    assert lp.min_labs == n and lb.labs_needed(lp, gd) == n
    # ... generated for the shortest (what its inserters and ports must carry)
    assert lp.unit_time_s == fast and lp.pack == RED and lp.extra == ((GREEN, 1),)
    unit = lb.generate(lp, gd)
    assert unit.meta["labs"] == n
    assert unit.meta["capacities"] == {
        RED: pytest.approx(n * speed / fast),
        GREEN: pytest.approx(n * speed / fast),
    }
    # the station's own sizing (one size, the hungriest) is left as it was: fewer labs
    old = god.lab_params([t for t in techs() if len(t.ingredients) == 2], RATE, GREEN)
    assert lb.labs_needed(old, gd) < n
    # an explicit floor still holds; a pack none of the technologies takes is refused
    assert bank_params(gd, min_labs=n + 3).min_labs == n + 3
    with pytest.raises(WorldError, match="chemical-science-pack"):
        god.centre_lab_params(techs(), RATE, (RED, "chemical-science-pack"), gd)
    with pytest.raises(WorldError, match="no technology"):
        god.centre_lab_params([], RATE, (RED,), gd)


def test_the_centre_researches_every_subset_of_its_packs(gd, monkeypatch):
    asked = []

    def fake(rcon, gd_, pack, packs=None):
        asked.append(tuple(packs))
        return [t for t in techs() if tuple(sorted(n for n, _ in t.ingredients)) == tuple(packs)]

    monkeypatch.setattr(god, "pack_technologies", fake)
    got = god.centre_technologies(None, gd, (GREEN, RED))
    assert asked == [(RED,), (GREEN,), (RED, GREEN)]
    assert [t.name for t in got] == ["fast-red", "mid-both", "slow-both"]


def test_more_packs_than_the_bank_feeds_are_refused_naming_the_request():
    assert god.centre_packs(GREEN, [RED, GREEN], None) == (GREEN, RED)
    three = [RED, GREEN, "chemical-science-pack"]
    # scaffold request 016 is answered by the lab block: the refusal names it
    with pytest.raises(WorldError, match="feed: block"):
        god.centre_packs(RED, three, None)
    assert len(god.centre_packs(RED, three, {"feed": "chain"})) == 3
    four = [*three, "military-science-pack"]
    with pytest.raises(WorldError, match="feed: block"):
        god.centre_packs(RED, four, {"feed": "chain"})
    assert len(god.centre_packs(RED, four, {"feed": "block"})) == 4


@pytest.mark.parametrize("power", ["fixture", "steam"])
def test_a_research_centre_is_the_lab_bank_alone_with_open_inputs(gd, power):
    _, _, plan = centre(gd, power)
    free = dict(plan.free)
    if power == "steam":  # its own plant and the plant's coal; nothing else
        assert {u.name for u in plan.fixed} == {"power", "coal-mine"}
        assert set(free) == {ss.CONSUMER_NAME} and fixtures(plan) == []
        assert [str(ln.dst) for ln in plan.links] == ["power#0"]
    else:  # a measurement's power fixture is the only fixture: no pack source
        assert plan.fixed == [] and fixtures(plan) == ["power"]
    bank = free[ss.CONSUMER_NAME]
    assert bank.meta["family"] == lb.FAMILY and bank.meta["packs"] == [RED, GREEN]
    assert not any(ln.dst.unit == ss.CONSUMER_NAME and ln.label != "power" for ln in plan.links)
    site, conn, log = ss.plan_and_connect(plan, gd)
    assert conn.ok and conn.violations == [] and len(log) == 1
    # it stands where it was asked to (no link to stand by)
    assert site.placed(ss.CONSUMER_NAME).origin == NEAR
    assert all(a["ok"] for a in ss.allocation(site, gd, RuntimeState()))
    row, _ = ss.plan_row("centre", site, gd, placement=log)
    assert row["connection"]["violations"] == []
    # the record's rows: one free input per pack, with what the labs can eat of it
    rows = god.unit_ports(site, ss.CONSUMER_NAME, lambda n: f"centre.{n}")
    assert [(r["port"], r["material"]) for r in rows] == [("labs#0", RED), ("labs#1", GREEN)]
    world = site.world(ss.CONSUMER_NAME)
    for k, r in enumerate(rows):
        assert r["role"] == "input" and r["free"] is True and r["linked_to"] is None
        assert r["link"] is None and r["accepts"] == pytest.approx(
            bank.meta["capacities"][r["material"]]
        )
        assert r["tile"] == [world.interfaces[k].tile.x, world.interfaces[k].tile.y]
        assert r["entity"] and r["approach"] and r["upstream"] >= 1


def test_a_station_with_labs_of_its_own_records_no_free_input(gd, red_fake):  # noqa: F811
    terrain, pt = red_terrain()
    lp = lb.LabBankParams(rate=RATE, unit_time_s=10.0, pack=RED)
    spec = ss.StationSpec(RED, RATE, pt, 300, consumer=lambda g, p, r: lb.generate(lp, g))
    site, _, _ = ss.plan_and_connect(ss.station_plan(gd, terrain, spec), gd)
    rows = god.unit_ports(site, ss.CONSUMER_NAME)
    assert [r["port"] for r in rows] == ["labs#0"] and "free" not in rows[0]
    assert rows[0]["min_rate"] == pytest.approx(RATE)


def deployed_centre(gd, tmp_path: Path, power: str = "fixture"):
    terrain, pt, plan = centre(gd, power)
    site, conn, _ = ss.plan_and_connect(plan, gd)
    w = world_at(tmp_path)
    write(w, site, ss.CONSUMER_NAME, "centre", lb.FAMILY)
    built = conn.site_layout(site).tiles(gd)
    return (
        w,
        Terrain(terrain.buildable, terrain.resources, terrain.water, frozenset(built)),
        pt,
        built,
    )


def test_record_unit_rebuilds_the_open_inputs_and_deliver_resolves_them(gd, tmp_path: Path):
    w, _, _, _ = deployed_centre(gd, tmp_path, "fixture")
    (rec,) = w.records()
    pu = god.record_unit(rec)
    red, green, power = pu.unit.interfaces
    # its pole comes back too (a later site's poles are wired to it) and its belts' ends
    assert power.kind == "power" and gd.entity(power.entity).type == "electric-pole"
    assert len(pu.unit.meta["belt_terminals"]) == 2
    # an open input asks nothing (a station may bring less than the labs can eat) and
    # takes up to what was recorded
    assert (red.role, red.material, green.material) == ("input", RED, GREEN)
    assert red.min_rate() is None and red.rate == pytest.approx(rec.meta["ports"][0]["accepts"])
    got, k = god.resolve_delivery(w, "centre.labs#1", GREEN)
    assert got.name == "centre.labs" and got.unit.interfaces[k].material == GREEN
    with pytest.raises(WorldError, match="not an input of"):
        god.resolve_delivery(w, "centre.labs#1", RED)
    with pytest.raises(WorldError, match="no port #7"):
        god.resolve_delivery(w, "centre.labs#7", RED)
    with pytest.raises(WorldError, match="no record"):
        god.resolve_delivery(w, "nowhere.labs#0", RED)
    with pytest.raises(WorldError, match="RECORD#PORT"):
        god.resolve_delivery(w, "centre.labs", RED)


def test_a_pack_station_delivers_into_the_centre(gd, red_fake, tmp_path: Path):  # noqa: F811
    w, terrain, pt, built = deployed_centre(gd, tmp_path)
    # the question file lists the open inputs (and nothing of the kind without a centre)
    q: dict = {}
    god.deployed_facts(w, q)
    assert [(p["material"], p["port"]) for p in q["free_inputs"]["ports"]] == [
        (RED, "centre.labs#0"),
        (GREEN, "centre.labs#1"),
    ]
    end = god.resolve_delivery(w, "centre.labs#0", RED)
    spec = ss.StationSpec(RED, RATE, pt, 300, power="steam", deliver=end)
    plan = ss.station_plan(gd, terrain, spec)
    free = dict(plan.free)
    # the centre is a fixed end; the station has its chain and no labs, no sink
    assert any(u.name == "centre.labs" for u in plan.fixed)
    assert ss.TOP_NAME in free and ss.CONSUMER_NAME not in free and fixtures(plan) == []
    (ln,) = [ln for ln in plan.links if ln.dst.unit == "centre.labs"]
    assert ln.src.unit == ss.TOP_NAME and ln.dst.iface == end[1]
    site, conn, _ = ss.plan_and_connect(plan, gd)
    assert conn.ok and conn.violations == []
    new = {
        t
        for u in site.units
        if u.name != "centre.labs"
        for t in site.world(u.name).layout.tiles(gd)
    } | conn.layout.tiles(gd)
    assert not (new & built)  # nothing new on the centre
    # after the build: the port is taken, one ledger line, a second delivery is refused
    (line,) = god.link_delivery(w, site, end, lambda n: f"red.{n}", 7)
    assert line["to"] == f"centre.labs#{end[1]}" and line["from"].startswith(f"red.{ss.TOP_NAME}#")
    assert line["rate"] == pytest.approx(RATE) and line["material"] == RED
    rows = {r["material"]: r for r in w.records()[0].meta["ports"]}
    assert rows[RED]["linked_to"] == line["from"] and rows[RED]["free"] is False
    assert rows[RED]["delivered"] == pytest.approx(RATE)
    assert rows[GREEN]["free"] is True and rows[GREEN]["linked_to"] is None
    assert [e["act"] for e in w.ledger()] == ["deploy.link"]
    with pytest.raises(WorldError, match="already fed"):
        god.resolve_delivery(w, "centre.labs#0", RED)
    god.resolve_delivery(w, "centre.labs#1", GREEN)  # the other pack's port is still open
    god.deployed_facts(w, q)
    assert [p["port"] for p in q["free_inputs"]["ports"]] == ["centre.labs#1"]
    # the taken port is rebuilt as before (a fixed end of a later plan keeps its shape)
    assert god.record_unit(w.records()[0]).unit.interfaces[0].min_rate() is None


def test_supplies_and_deliver_go_together(gd, red_fake, tmp_path: Path):  # noqa: F811
    # an outlet station of plates, the centre, then a pack station between the two
    terrain, pt = red_terrain()
    spec1 = ss.StationSpec(PLATE, 3.0, pt, 300, power="steam", outlet=ss.OutletSpec(1))
    site1, conn1, _ = ss.plan_and_connect(ss.station_plan(gd, terrain, spec1), gd)
    w = world_at(tmp_path)
    write(w, site1, "iron-anchor", "plates", an.FAMILY)
    built = conn1.site_layout(site1).tiles(gd)
    terrain2 = Terrain(terrain.buildable, terrain.resources, terrain.water, frozenset(built))
    lp = bank_params(gd)
    spec2 = ss.StationSpec(
        RED,
        RATE,
        {},
        300,
        labs_only=True,
        near=Tile(40, 40),
        consumer=lambda g, p, r: lb.generate(lp, g),
    )
    site2, _, _ = ss.plan_and_connect(ss.station_plan(gd, terrain2, spec2), gd)
    write(w, site2, ss.CONSUMER_NAME, "centre", lb.FAMILY)
    built |= {
        t
        for u in site2.units
        if "fixture" not in u.unit.meta
        for t in site2.world(u.name).layout.tiles(gd)
    }
    terrain3 = Terrain(terrain.buildable, terrain.resources, terrain.water, frozenset(built))
    supplies = god.resolve_supplies(w, {PLATE: "plates.iron-anchor#1"})
    end = god.resolve_delivery(w, "centre.labs#0", RED)
    pt3 = {k: v for k, v in pt.items() if k != ORE}
    spec3 = ss.StationSpec(RED, RATE, pt3, 300, power="steam", external=supplies, deliver=end)
    plan3 = ss.station_plan(gd, terrain3, spec3)
    assert {"plates.iron-anchor", "centre.labs"} <= {u.name for u in plan3.fixed}
    assert not any(n.startswith("iron-row") for n, _ in plan3.free) and fixtures(plan3) == []
    _, conn3, _ = ss.plan_and_connect(plan3, gd)
    assert conn3.ok and conn3.violations == []


def test_a_smelted_product_can_be_delivered_too(gd, tmp_path: Path):
    # a deployed unit with an open plate input (hand-made record: a belt and its port)
    terrain, pt = red_terrain()
    belt = lb.LabBankParams.__dataclass_fields__["belt"].default
    at = Tile(40, 40)
    lay = Layout([Placement(belt, at.center(), 4)])
    w = world_at(tmp_path)
    row = {
        "port": "store#0",
        "role": "input",
        "material": PLATE,
        "lane": "both",
        "kind": "item",
        "tile": [at.x, at.y],
        "direction": 4,
        "entity": belt,
        "approach": "both",
        "upstream": 3,
        "free": True,
        "accepts": 2.0,
        "linked_to": None,
    }
    w.write_record(
        record_from_layout(
            "depot.store", "depot", lay, Tile(0, 0), ports=[row], belt_terminals=[[at.x, at.y]]
        )
    )
    end = god.resolve_delivery(w, "depot.store#0", PLATE)
    terrain2 = Terrain(
        terrain.buildable, terrain.resources, terrain.water, frozenset(lay.tiles(gd))
    )
    spec = ss.StationSpec(PLATE, 1.0, pt, 300, power="steam", deliver=end)
    plan = ss.station_plan(gd, terrain2, spec)
    free = dict(plan.free)
    assert "iron-row" in free and ss.TOP_NAME not in free and fixtures(plan) == []
    (ln,) = [ln for ln in plan.links if ln.dst.unit == "depot.store"]
    assert ln.src.unit == "iron-row"
    # the row is sized to the station's rate (the port itself asks nothing)
    assert ss._output_of(free["iron-row"], PLATE)[1].fixed_rate() >= 1.0
    _, conn, _ = ss.plan_and_connect(plan, gd)
    assert conn.ok and conn.violations == []
    # more than the port accepts: refused before anything is placed
    with pytest.raises(Infeasible, match="accepts 2/s"):
        ss.station_plan(gd, terrain2, replace(spec, rate=2.5))


def test_centres_and_deliveries_nobody_would_build_are_refused(gd, red_fake, tmp_path: Path):  # noqa: F811
    w, terrain, pt, _ = deployed_centre(gd, tmp_path, "fixture")
    end = god.resolve_delivery(w, "centre.labs#0", RED)
    lp = bank_params(gd)

    def bank(g, p, r):
        return lb.generate(lp, g)

    def plan(**kw):
        return ss.station_plan(gd, terrain, ss.StationSpec(RED, RATE, pt, 300, **kw))

    with pytest.raises(Infeasible, match="not to an outlet"):
        plan(deliver=end, outlet=ss.OutletSpec(1))
    with pytest.raises(Infeasible, match="no labs"):
        plan(deliver=end, consumer=bank)
    with pytest.raises(Infeasible, match="no labs and no other pack"):
        plan(deliver=end, co_products={GREEN: RATE})
    with pytest.raises(Infeasible, match="not an input of"):
        ss.station_plan(gd, terrain, ss.StationSpec(GREEN, RATE, pt, 300, deliver=end))
    with pytest.raises(Infeasible, match="accepts"):
        plan(deliver=(end[0], end[1]), headroom=100.0)
    with pytest.raises(Infeasible, match="needs its lab bank"):
        plan(labs_only=True)
    with pytest.raises(Infeasible, match="no anchors"):
        plan(labs_only=True, consumer=bank, anchors={PLATE: an.AnchorSpec(1, 1.0)})
    with pytest.raises(Infeasible, match="no deliver"):
        plan(labs_only=True, consumer=bank, deliver=end)


def test_a_request_spec_carries_the_centre_and_the_delivery(gd, tmp_path: Path):
    kw = request._station_kwargs(
        {"kind": "labs", "packs": [GREEN, RED], "rate": 0.5, "station": "centre", "near": [10, -20]}
    )
    assert kw["kind"] == "labs" and kw["near"] == (10, -20)
    assert kw["product"] == GREEN and kw["packs"] == (RED, GREEN) and kw["station"] == "centre"
    plain = request._station_kwargs({"product": RED})
    assert "kind" not in plain and "near" not in plain and "deliver" not in plain
    with pytest.raises(WorldError, match="near"):
        request._station_kwargs({"kind": "labs", "packs": [RED], "near": 3})
    # `deliver` is resolved against the world's records, like `supplies`
    w, _, _, _ = deployed_centre(gd, tmp_path, "fixture")
    assert request.delivery_of(w, {"product": RED}) == {}
    got = request.delivery_of(w, {"product": GREEN, "deliver": "centre.labs#1"})["deliver"]
    assert got[0].name == "centre.labs" and got[0].unit.interfaces[got[1]].material == GREEN
    with pytest.raises(WorldError, match="not an input of"):
        request.delivery_of(w, {"product": RED, "deliver": "centre.labs#1"})
    # what a site record keeps of the spec
    base = (RED, 0.5, None, None, 150, 45, 7200.0, None, "red", None, None, None)
    spec = god._spec_json(*base)
    assert not {"kind", "near", "deliver"} & set(spec)
    spec = god._spec_json(*base, kind="labs", near=(10, -20))
    assert spec["kind"] == "labs" and spec["near"] == [10, -20]
    assert god._spec_json(*base, deliver=got)["deliver"] == f"centre.labs#{got[1]}"


def test_a_deploy_item_carries_the_specs_own_kind_under_spec(tmp_path: Path):
    """World delta, request 002: a deploy item's ``kind`` is "deploy", so a centre or a
    plant could only be deployed by the sha of an earlier plan. The spec under ``spec``
    keeps its own ``kind``; item-level fields (``trigger``) stay beside it."""
    import json

    w = World("t", tmp_path)
    (w.path / "requests").mkdir(parents=True)
    spec = {"kind": "labs", "packs": [RED], "rate": 0.5, "station": "centre"}
    (w.path / "requests" / "001.json").write_text(
        json.dumps([{"kind": "deploy", "trigger": True, "spec": spec}])
    )
    (item,) = request.load(w, 1).items
    assert item.kind == "deploy" and item.body == {"trigger": True, **spec}
    assert request._station_kwargs(item.body)["kind"] == "labs"
    (w.path / "requests" / "002.json").write_text(json.dumps([{"kind": "deploy", "spec": 3}]))
    with pytest.raises(WorldError, match="one spec"):
        request.load(w, 2)
