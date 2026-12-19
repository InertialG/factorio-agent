"""plan-phase13 §2.1, offline: anchor units (``fgen.gen.anchor``), a station that puts
one on a material, the record rows a deployed anchor keeps, a second station that takes
the material from the deployed anchor's spare port as a fixed end, and the demand walk
that stops at externally supplied materials. No server."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fgen.data.runtime import RuntimeState
from fgen.gen import anchor as an
from fgen.gen import site_sweep as ss
from fgen.geom.vec import Direction, Tile
from fgen.layout.model import Interface, MinRate, RateProfile
from fgen.site.build import ContractUnmet, require_supply
from fgen.site.place import port_tiles
from fgen.terrain.model import Terrain
from fgen.world import god
from fgen.world.state import World, WorldError, record_from_layout

from .test_power import red_fake, red_terrain  # noqa: F401  (fixture)

PACK = "automation-science-pack"
E = Direction.E


def producer(rate: float = 3.0) -> Interface:
    return Interface(
        "item",
        "iron-plate",
        Tile(0, 0),
        E,
        "both",
        rate,
        "output",
        [],
        rate_profile=RateProfile.fixed(rate),
        entity="transport-belt",
    )


def test_anchor_unit_geometry_and_contracts(gd):
    u = an.anchor_unit(gd, "iron-plate", producer(), (1.0, 0.5), spare=2, reserve=1.0, priority=0)
    names = [p.name for p in u.layout.placements]
    assert names.count("splitter") == 3 and names.count("transport-belt") == 7
    inp, *outs = u.interfaces
    assert inp.role == "input" and inp.rate == pytest.approx(2.5) and MinRate(2.5) in inp.requires
    # taps alternate sides, two tiles apart; the trunk's end is the last output
    assert [o.tile for o in outs] == [Tile(2, 1), Tile(4, -1), Tile(6, 1), Tile(6, 0)]
    assert all(o.direction == E and o.role == "output" for o in outs)
    assert [o.rate for o in outs] == [1.0, 0.5, 1.0, 1.0]  # spares promise the reserve
    assert an.spare_ports(u) == [3, 4] and an.is_anchor(u)
    first = next(p for p in u.layout.placements if p.name == "splitter")
    assert first.extra == {"output_priority": "right"}  # stage 0's tap is south = right
    # every port's lead tiles are off the unit's own tiles
    own = u.layout.tiles(gd)
    for i in u.interfaces:
        assert not (set(port_tiles(i)) & own), i.tile
    assert an.predict(u, gd, RuntimeState())["throughput"] > 0
    with pytest.raises(ValueError):
        an.anchor_unit(gd, "iron-plate", producer(), (1.0,), spare=0)
    with pytest.raises(ValueError):
        an.anchor_unit(gd, "iron-plate", producer(), (), spare=0)
    # one spare output alone (an outlet station's only port): two belts, no splitter
    one = an.anchor_unit(gd, "iron-plate", producer(), (), spare=1, reserve=1.0)
    assert [p.name for p in one.layout.placements] == ["transport-belt"] * 2
    assert an.spare_ports(one) == [1] and one.interfaces[1].tile == Tile(1, 0)
    with pytest.raises(ValueError):
        an.anchor_unit(gd, "iron-plate", producer(), (1.0,), spare=1, priority=1)
    with pytest.raises(ValueError):
        an.AnchorSpec(spare=-1)


def anchored_red(gd, terrain, pt, rate: float, reserve: float):
    spec = ss.StationSpec(
        ss.RED_RECIPE,
        rate,
        pt,
        300,
        power="steam",
        anchors={"iron-plate": an.AnchorSpec(spare=1, reserve=reserve)},
    )
    plan = ss.station_plan(gd, terrain, spec)
    return spec, plan


def anchored_site(gd):
    """The anchored red station planned and routed, with its plan checks asserted."""
    terrain, pt = red_terrain()
    _spec, plan = anchored_red(gd, terrain, pt, 1.0, 0.5)
    free = dict(plan.free)
    anchor = free["iron-anchor"]
    assert an.is_anchor(anchor) and an.spare_ports(anchor) == [2]
    # the red chain asks 2.0 iron/s (red_fake); the row and the anchor carry 0.5 more
    assert anchor.interfaces[0].rate == pytest.approx(2.5)
    row = free["iron-row"]
    out = next(i for i in row.interfaces if i.role == "output")
    assert (out.fixed_rate() or 0) >= 2.5
    links = {(ln.src.unit, ln.src.iface, ln.dst.unit, ln.dst.iface) for ln in plan.links}
    assert (
        "iron-row",
        next(k for k, i in enumerate(row.interfaces) if i.role == "output"),
        "iron-anchor",
        0,
    ) in links
    assert ("iron-anchor", 1, ss.TOP_NAME, 1) in links
    assert not any(ln.src == ("iron-anchor", 2) for ln in plan.links)
    assert "iron-anchor.iron-plate" not in free  # no sink fixture on the spare port
    site, conn, _ = ss.plan_and_connect(plan, gd)
    assert conn.violations == [] and all(c["ok"] is not False for c in conn.checks)
    assert all("anchor" not in r["port"] for r in ss.ports(site))  # no counter for it
    assert ss.shared(site)
    return site


def test_station_anchor_sizes_the_producer_and_leaves_the_spare_port_free(gd, red_fake):  # noqa: F811
    assert anchored_site(gd) is not None


def test_anchor_ports_rows_and_record_unit_round_trip(gd, red_fake):  # noqa: F811
    site = anchored_site(gd)
    rows = god.unit_ports(site, "iron-anchor")
    by_port = {r["port"]: r for r in rows}
    assert by_port["iron-anchor#0"]["role"] == "input" and by_port["iron-anchor#0"]["entity"]
    assert by_port["iron-anchor#1"]["linked_to"] == f"{ss.TOP_NAME}#1"
    spare = by_port["iron-anchor#2"]
    assert spare["spare"] is True and spare["free"] == 0.5 and spare["linked_to"] is None
    assert spare["link"] is None and spare["approach"] == "direct" and spare["upstream"] >= 1
    world = site.world("iron-anchor")
    assert spare["tile"] == [world.interfaces[2].tile.x, world.interfaces[2].tile.y]
    rec = record_from_layout(
        "red.iron-anchor",
        an.FAMILY,
        world.layout,
        Tile(0, 0),
        ports=rows,
        params=world.meta.get("params"),
    )
    pu = god.record_unit(rec)
    assert pu.name == "red.iron-anchor" and pu.unit.meta["anchor"] is True
    tiles = [i.tile for i in pu.unit.interfaces]
    assert tiles == [world.interfaces[k].tile for k in range(3)]
    # a spare port is on demand up to what is free: taking less is never refused
    assert pu.unit.interfaces[2].on_demand()
    assert ss.port_rate(pu.unit.interfaces[2]) == pytest.approx(0.5)
    assert pu.unit.layout.tiles(gd) == world.layout.tiles(gd)
    # a record without port entities cannot be a supply end
    old = record_from_layout(
        "x",
        an.FAMILY,
        world.layout,
        Tile(0, 0),
        ports=[{k: v for k, v in r.items() if k != "entity"} for r in rows],
    )
    with pytest.raises(WorldError, match="predates"):
        god.record_unit(old)


def test_second_station_takes_the_material_from_the_deployed_anchor(gd, red_fake):  # noqa: F811
    terrain, pt = red_terrain()
    _spec1, plan1 = anchored_red(gd, terrain, pt, 1.0, 2.0)
    site1, conn1, _ = ss.plan_and_connect(plan1, gd)
    rows = god.unit_ports(site1, "iron-anchor")
    world = site1.world("iron-anchor")
    rec = record_from_layout("red.iron-anchor", an.FAMILY, world.layout, Tile(0, 0), ports=rows)
    pu = god.record_unit(rec)
    # the world after the first station: its entities are occupied tiles of the snapshot
    built = conn1.site_layout(site1).tiles(gd)
    terrain2 = Terrain(terrain.buildable, terrain.resources, terrain.water, frozenset(built))
    pt2 = {k: v for k, v in pt.items() if k != "iron-ore"}  # no iron mine this time
    spec2 = ss.StationSpec(
        ss.RED_RECIPE,
        0.5,  # asks 1.0 iron/s of the 2.0 reserve
        pt2,
        300,
        power="steam",
        external={"iron-plate": (pu, 2)},
    )
    counts = ss.demand_counts(spec2, gd)
    assert "iron-ore" not in counts and counts["iron-plate"] == 1
    plan2 = ss.station_plan(gd, terrain2, spec2)
    assert any(u.name == "red.iron-anchor" for u in plan2.fixed)
    assert not any(n.startswith("iron-row") for n, _ in plan2.free)
    (ln,) = [ln for ln in plan2.links if ln.src.unit == "red.iron-anchor"]
    assert ln.src.iface == 2 and ln.dst.unit == ss.TOP_NAME
    (s,) = [s for s in plan2.supplies if s.get("external")]
    assert s["rate"] == pytest.approx(2.0) and s["wanted"] == pytest.approx(1.0)
    site2, conn2, _ = ss.plan_and_connect(plan2, gd)
    assert conn2.violations == []
    new_tiles = {
        t
        for u in site2.units
        if u.name != "red.iron-anchor"
        for t in site2.world(u.name).layout.tiles(gd)
    } | conn2.layout.tiles(gd)
    assert not (new_tiles & built)  # nothing new on the first station
    pred = ss.predict(site2, gd, RuntimeState())
    assert pred[f"{ss.TOP_NAME}#1"] == pytest.approx(1.0)
    # the site's row: a deployed supply end is no mine (2026-11-11: this raised)
    row, _ = ss.plan_row("second", site2, gd)
    assert "red.iron-anchor" not in row["anchors"] and "copper-mine" in row["anchors"]
    # more than the reserve: refused before placement, naming the deployed port
    spec3 = ss.StationSpec(ss.RED_RECIPE, 1.5, pt2, 300, power="steam", external=spec2.external)
    plan3 = ss.station_plan(gd, terrain2, spec3)
    with pytest.raises(ContractUnmet) as exc:
        require_supply(plan3)
    assert "deployed" in " ".join(exc.value.suggestions)


def test_resolve_supplies_checks_the_record_and_its_port(gd, red_fake, tmp_path: Path):  # noqa: F811
    terrain, pt = red_terrain()
    _spec, plan = anchored_red(gd, terrain, pt, 1.0, 0.5)
    site, _conn, _ = ss.plan_and_connect(plan, gd)
    rows = god.unit_ports(site, "iron-anchor")
    world = site.world("iron-anchor")
    w = World("w", tmp_path)
    w.path.mkdir(parents=True)
    w.write_record(
        record_from_layout("red.iron-anchor", an.FAMILY, world.layout, Tile(0, 0), ports=rows)
    )
    got = god.resolve_supplies(w, {"iron-plate": "red.iron-anchor#2"})
    pu, k = got["iron-plate"]
    assert pu.name == "red.iron-anchor" and ss.port_rate(pu.unit.interfaces[k]) == 0.5
    with pytest.raises(WorldError, match="not an output of copper-plate"):
        god.resolve_supplies(w, {"copper-plate": "red.iron-anchor#2"})
    with pytest.raises(WorldError, match="already linked"):  # a consumer output
        god.resolve_supplies(w, {"iron-plate": "red.iron-anchor#1"})
    with pytest.raises(WorldError, match="no record"):
        god.resolve_supplies(w, {"iron-plate": "green.iron-anchor#2"})
    with pytest.raises(WorldError, match="RECORD#PORT"):
        god.resolve_supplies(w, {"iron-plate": "red.iron-anchor"})
    rec = json.loads((w.units_dir / "red.iron-anchor.json").read_text())
    for r in rec["meta"]["ports"]:
        if r["port"].endswith("#2"):  # rows name the site's unit, not the record
            r["linked_to"] = "green.science#1"
    (w.units_dir / "red.iron-anchor.json").write_text(json.dumps(rec))
    with pytest.raises(WorldError, match="already linked"):
        god.resolve_supplies(w, {"iron-plate": "red.iron-anchor#2"})


def test_site_demand_stops_at_supplied_materials(gd):
    from fgen.cli import site_demand

    full, _ = site_demand(gd, PACK, 1.0)
    cut, _ = site_demand(gd, PACK, 1.0, stop=frozenset({"iron-plate"}))
    assert full["iron-ore"] > 0 and "iron-ore" not in cut
    assert cut["copper-ore"] == pytest.approx(full["copper-ore"])
