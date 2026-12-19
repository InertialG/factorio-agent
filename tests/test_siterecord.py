"""plan-phase14 §3.1: site records -- our own stored form of a planned site."""

from __future__ import annotations

import json
from fractions import Fraction
from pathlib import Path

import pytest

from fgen.blueprint import objjson
from fgen.blueprint import siterecord as sr
from fgen.geom.vec import Direction, Tile, Vec2
from fgen.layout.model import MinRate, PlacedUnit, Placement, Pose
from fgen.route.connect import connect
from fgen.site.build import SitePlan, plan_and_connect
from fgen.site.model import Endpoint, Link

from .route_helpers import belt_line, flat, ore_and_coal_input


def _site(gd):
    ore = PlacedUnit("ore", belt_line(gd, 4, role="output", material="iron-ore", rate=5.0))
    coal = belt_line(gd, 4, role="output", material="coal", rate=0.5, lane="left")
    plan = SitePlan(
        flat(-40, -40, 60, 40),
        fixed=[ore],
        free=[("coal", coal), ("row", ore_and_coal_input(gd))],
        links=[
            Link(Endpoint("ore", 0), Endpoint("row", 0), "ore"),
            Link(Endpoint("coal", 0), Endpoint("row", 1), "coal"),
        ],
    )
    return plan, *plan_and_connect(plan, gd)


def test_objects_round_trip_through_json():
    x = {
        "p": Placement("transport-belt", Vec2(0.5, 1.5), Direction.E, {"recipe": "x"}),
        "t": (1, (2, 3)),
        "tile": Tile(3, -4),
        "pose": Pose(Direction.S, True),
        "req": (MinRate(0.5),),
        "f": Fraction(3, 7),
        "s": frozenset({"a", "b"}),
        "d": {Tile(1, 2): "x", 3: [None, True]},
    }
    wire = json.loads(json.dumps(objjson.encode(x)))
    assert objjson.decode(wire) == x
    with pytest.raises(objjson.NotEncodable):
        objjson.encode({"f": lambda: 0})
    assert objjson.scrub({"keep": (1, 2), "drop": print, "in": {"a": print, "b": 1}}) == {
        "keep": (1, 2),
        "in": {"b": 1},
    }
    with pytest.raises(ValueError, match="not a class of this package"):
        objjson.decode({"$": "os:system"})


def test_a_record_rebuilds_the_site_and_its_routes(tmp_path: Path, gd):
    plan, site, conn, log = _site(gd)
    rec = sr.build(site, conn, gd, ok=True, product="iron-plate", rate=1.0, log=log, world="t")
    f = sr.write(rec, {"by": "test"}, tmp_path)
    assert json.loads(f.read_text())["entities"] == len(sr.layout_of(site, conn).placements)
    back = sr.load(rec.sha[:6], tmp_path)
    again = back.site(plan.terrain)
    assert [(u.name, u.origin, u.pose) for u in again.units] == [
        (u.name, u.origin, u.pose) for u in site.units
    ]
    for u in site.units:
        assert again.world(u.name).layout.placements == site.world(u.name).layout.placements
        assert again.world(u.name).interfaces == site.world(u.name).interfaces
    assert back.links == site.links and back.conn.layout.placements == conn.layout.placements
    assert [r.link for r in back.conn.routes] == [r.link for r in conn.routes]
    # the identity is the layout's: the rebuilt record hashes to its own name, and the
    # same site routed again is the same record
    assert sr.sha_of(sr.layout_of(again, back.conn), gd, "iron-plate") == rec.sha
    assert connect(again, gd).layout.placements == conn.layout.placements
    assert sr.blueprint(back, gd).startswith("0")


def test_the_index_lists_a_record_once_and_collects_its_sources(tmp_path: Path, gd):
    _, site, conn, log = _site(gd)
    rec = sr.build(site, conn, gd, ok=True, product="iron-plate", rate=1.0, log=log)
    sr.write(rec, {"world": "a"}, tmp_path)
    sr.write(rec, {"world": "b"}, tmp_path)
    sr.write(rec, {"world": "b"}, tmp_path)
    (row,) = sr.listing(tmp_path)
    assert row["sha"] == rec.sha and row["sources"] == [{"world": "a"}, {"world": "b"}]
    assert len(list((tmp_path / sr.PLAN_DIR).iterdir())) == 2
    with pytest.raises(sr.RecordError, match="no site record"):
        sr.load("zzzz", tmp_path)


def test_an_external_end_is_kept_but_not_part_of_what_is_built(tmp_path: Path, gd):
    _, site, conn, _log = _site(gd)
    full = sr.build(site, conn, gd, ok=True, product="iron-plate", rate=1.0)
    rec = sr.build(site, conn, gd, ok=True, product="iron-plate", rate=1.0, external={"ore"})
    assert rec.sha != full.sha and rec.summary["external"] == ["ore"]
    assert rec.summary["entities"] == full.summary["entities"] - 4
    assert [u.name for u in rec.units] == [u.name for u in site.units]
