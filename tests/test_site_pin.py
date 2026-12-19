"""plan-phase14 §3.3: planning on top of an earlier plan (pinned units, kept routes)."""

from __future__ import annotations

import pytest

from fgen.blueprint import siterecord as sr
from fgen.layout.model import PlacedUnit
from fgen.route import belt as rbelt
from fgen.site import pin
from fgen.site.build import SitePlan, plan_and_connect
from fgen.site.model import Endpoint, Link

from .route_helpers import belt_line, flat, ore_and_coal_input


def _plan(gd, coal_rate: float = 0.5) -> SitePlan:
    ore = PlacedUnit("ore", belt_line(gd, 4, role="output", material="iron-ore", rate=5.0))
    coal = belt_line(gd, 4, role="output", material="coal", rate=coal_rate, lane="left")
    return SitePlan(
        flat(-40, -40, 60, 40),
        fixed=[ore],
        free=[("coal", coal), ("row", ore_and_coal_input(gd))],
        links=[
            Link(Endpoint("ore", 0), Endpoint("row", 0), "ore"),
            Link(Endpoint("coal", 0), Endpoint("row", 1), "coal"),
        ],
    )


def _sha(site, conn, gd) -> str:
    return sr.sha_of(sr.layout_of(site, conn), gd, "iron-plate")


def test_a_base_with_nothing_released_is_the_same_site_without_placing_or_searching(
    gd, monkeypatch
):
    site, conn, _ = plan_and_connect(_plan(gd), gd)
    plan = _plan(gd)
    rep = pin.apply(plan, site.units, site.links, conn)
    assert rep["pinned"] == ["coal", "ore", "row"] and not plan.free
    assert rep["kept_links"] == ["coal", "ore"] and rep["rerouted"] == []

    def no_search(*a, **k):
        raise AssertionError("a kept route was searched again")

    monkeypatch.setattr(rbelt, "search", no_search)
    again, conn2, _ = plan_and_connect(plan, gd)
    assert _sha(again, conn2, gd) == _sha(site, conn, gd)
    assert conn2.ok and [c["ok"] for c in conn2.checks] == [c["ok"] for c in conn.checks]


def test_a_released_unit_is_placed_again_and_only_its_links_are_routed(gd, monkeypatch):
    site, conn, _ = plan_and_connect(_plan(gd), gd)
    plan = _plan(gd)
    rep = pin.apply(plan, site.units, site.links, conn, release_units=["coal"])
    assert rep["released"] == ["coal"] and [n for n, _ in plan.free] == ["coal"]
    # both links end on the row's one belt: they are routed together
    assert rep["kept_links"] == [] and rep["rerouted"] == ["coal", "ore"]
    again, conn2, _ = plan_and_connect(plan, gd)
    assert again.placed("row").origin == site.placed("row").origin
    assert [u.name for u in again.units] == [u.name for u in site.units]
    assert conn2.ok


def test_a_released_link_is_searched_among_the_kept_ones(gd):
    site, conn, _ = plan_and_connect(_plan(gd), gd)
    plan = _plan(gd)
    rep = pin.apply(plan, site.units, site.links, conn, release_links=["ore"])
    assert not plan.free and rep["rerouted"] == ["coal", "ore"]
    again, conn2, _ = plan_and_connect(plan, gd)
    assert _sha(again, conn2, gd) == _sha(site, conn, gd)  # the search is deterministic


def test_a_unit_that_changed_must_be_released(gd):
    site, conn, _ = plan_and_connect(_plan(gd), gd)
    plan = _plan(gd, coal_rate=0.75)
    with pytest.raises(pin.PinError, match=r"\['coal'\] -- name them in release.units"):
        pin.apply(plan, site.units, site.links, conn)
    rep = pin.apply(plan, site.units, site.links, conn, release_units=["coal"])
    assert rep["released"] == ["coal"] and rep["pinned"] == ["ore", "row"]
    assert plan_and_connect(plan, gd)[1].ok
    with pytest.raises(pin.PinError, match="names no unit"):
        pin.apply(_plan(gd), site.units, site.links, conn, release_units=["nope"])
    with pytest.raises(pin.PinError, match="names no link"):
        pin.apply(_plan(gd), site.units, site.links, conn, release_links=["nope"])


def test_placement_keeps_off_the_tiles_of_kept_routes(gd):
    from fgen.route.connect import LinkRoute
    from fgen.site.build import build

    spot = build(_plan(gd), gd).world("coal").layout
    plan = _plan(gd)
    plan.kept = {"elsewhere": LinkRoute("elsewhere", "item", list(spot.placements))}
    moved = build(plan, gd).world("coal").layout
    assert not (moved.tiles(gd) & spot.tiles(gd))


def test_an_unfinished_base_lets_go_of_the_unit_it_would_have_moved():
    log = [{"skip": {}, "error": "x", "moved": "a"}, {"skip": {"a": 1}, "error": "y", "moved": "b"}]
    assert pin.default_release(False, log) == ["b"]
    assert pin.default_release(True, log) == []
    assert pin.default_release(False, [{"skip": {}, "error": "x", "moved": None}]) == []


def _record(gd, tmp_path, monkeypatch):
    monkeypatch.setenv("FGEN_LIBRARY", str(tmp_path))
    site, conn, log = plan_and_connect(_plan(gd), gd)
    rec = sr.build(
        site, conn, gd, ok=True, product="iron-plate", rate=1.0, log=log, spec={"rate": 1.0}
    )
    sr.write(rec)
    return rec, site


def test_a_request_names_a_record_to_build_or_to_plan_on(gd, tmp_path, monkeypatch):
    from fgen.world.request import from_record
    from fgen.world.state import WorldError

    rec, _ = _record(gd, tmp_path, monkeypatch)
    assert from_record({"product": "x"}) == ({"product": "x"}, {})
    spec, how = from_record({"blueprint": rec.sha[:8], "trigger": True})
    assert spec == {"rate": 1.0, "trigger": True} and how["record"].sha == rec.sha
    spec, how = from_record({"base": rec.sha, "decisions": "d", "release": {"units": ["coal"]}})
    assert spec == {"rate": 1.0, "decisions": "d"}
    assert how["base"].sha == rec.sha and how["release"] == {"units": ["coal"]}
    assert from_record({"base": rec.sha})[1]["release"] is None
    for bad, why in (
        ({"release": {"units": []}}, "goes with `base`"),
        ({"blueprint": rec.sha, "base": rec.sha}, "not both"),
        ({"blueprint": rec.sha, "release": {}}, "goes with `base`"),
        ({"base": rec.sha, "release": {"unit": ["coal"]}}, "`release` is"),
        ({"base": "zzzz"}, "no site record"),
    ):
        with pytest.raises(WorldError, match=why):
            from_record(bad)


def test_a_record_is_checked_against_the_map_before_anything_is_cleared(gd, tmp_path, monkeypatch):
    from dataclasses import replace

    from fgen.world.god import record_fit

    rec, site = _record(gd, tmp_path, monkeypatch)
    assert record_fit(rec, site.terrain, gd) == []
    route_tile = sorted(rec.conn.layout.tiles(gd))[0]
    unit_tile = sorted(site.world("row").layout.tiles(gd))[0]
    taken = replace(site.terrain, occupied=frozenset({route_tile, unit_tile}))
    problems = record_fit(rec, taken, gd)
    assert any("row: 1 tiles not buildable" in p for p in problems)
    assert any("1 route tiles are not free" in p for p in problems)
    # a unit already on the map (an external end) is not built, so not checked
    ext = sr.build(site, rec.conn, gd, ok=True, product="iron-plate", rate=1.0, external={"row"})
    assert not any("row" in p for p in record_fit(ext, taken, gd))


def test_links_that_share_a_label_keep_their_own_routes(gd, monkeypatch):
    def plan():
        p = _plan(gd)
        p.links = [Link(ln.src, ln.dst, "m") for ln in p.links]
        return p

    site, conn, _ = plan_and_connect(plan(), gd)
    again = plan()
    rep = pin.apply(again, site.units, site.links, conn)
    assert rep["kept_links"] == ["m", "m"] and rep["rerouted"] == []
    monkeypatch.setattr(rbelt, "search", None)
    site2, conn2, _ = plan_and_connect(again, gd)
    assert _sha(site2, conn2, gd) == _sha(site, conn, gd)
