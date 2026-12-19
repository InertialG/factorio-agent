"""Plan-phase10 10G, the question-file group (B2 / B14, B3 / B15, B7, B10 and 10D's
"distance to the fluid resource"): offline, on painted terrain."""

from __future__ import annotations

import json

import pytest

from fgen.gen import site_sweep as ss
from fgen.geom.vec import Tile
from fgen.site import decide
from fgen.terrain import paint
from fgen.terrain.model import Terrain, area_tiles

from .test_station import FAKE, fake_chain


def _map(oil_at: int | None = None) -> Terrain:
    res = {}
    res.update(paint.to_resources(paint.rectangle(10, 0, 8, 7, 3000), "iron-ore"))  # small
    res.update(paint.to_resources(paint.rectangle(60, 30, 20, 20, 5000), "iron-ore"))  # rich
    if oil_at is not None:
        for k in range(3):
            res[Tile(oil_at + 4 * k, 0)] = ("crude-oil", 300000)  # one field of three wells
    return Terrain.from_resources(res, margin=50)


def test_the_generators_see_the_patch_neighbourhood_only(gd, monkeypatch):
    """B7: a radius-600 question took 30 minutes because the mining generator rotated
    the whole snapshot (1.4 million tiles) for every try on every candidate. The facts
    are now computed on the patch's box plus the margin the site clears (``NEAR``), and
    they are the same facts."""
    t = _map()
    (_small, rich) = decide.candidates(t, "iron-ore")
    whole = decide.mining_facts(gd, decide.cleared(t), rich, 2.0, 600)
    seen = []
    real = ss.choose_mining

    def spy(gd_, terrain, patch, **kw):  # type: ignore[no-untyped-def]
        seen.append(len(terrain.buildable))
        return real(gd_, terrain, patch, **kw)

    monkeypatch.setattr(ss, "choose_mining", spy)
    f = decide.patch_facts(gd, t, rich, 2.0, 600)
    lo, hi = rich.bounds
    box = (hi.x - lo.x + 1 + 2 * decide.NEAR) * (hi.y - lo.y + 1 + 2 * decide.NEAR)
    assert seen and max(seen) <= box < len(t.buildable)
    assert f["mining_at_demand"] == whole


def test_a_short_default_and_a_far_fluid_field_are_in_the_facts(gd):
    """B10 + 10D: "the default patch supplies 4.5 of the 6/s needed" and "the nearest
    oil field is 658 tiles away, the pipeline extent is 320" were only derivable from the
    question file; now each candidate says what it supplies, how far the nearest field of
    a needed fluid resource is against the extent, and ``default_check`` lists what
    speaks against the default answer."""
    extent = gd.constants["pipeline_extent"]
    t = _map(oil_at=14 + extent + 10)
    q = decide.questions(gd, t, {"iron-ore": 6.0, "crude-oil": 10.0}, 600, product="x")
    small = q["patches"]["iron-ore"]["candidates"][0]
    assert small["id"] == q["patches"]["iron-ore"]["default"]
    assert small["supplies"].startswith("supplies ") and "of the 6/s needed" in small["supplies"]
    assert small["mining_at_demand"]["meets_demand"] is False
    oil = small["fluid_resources"]["crude-oil"]
    assert oil["pipeline_extent"] == extent and oil["exceeds_pipeline_extent"] is True
    assert oil["distance"] >= extent and oil["nearest"].startswith("crude-oil@")
    checks = q["default_check"]
    assert any(c.startswith("iron-ore: default iron-ore@(10,0) supplies") for c in checks)
    assert any("from the nearest crude-oil" in c for c in checks)
    assert "fluid_resources" not in q["patches"]["crude-oil"]["candidates"][0]
    json.dumps(q)


def test_no_candidate_says_so_and_the_radius_to_ask_for(gd):
    """B7: a needed resource with no candidate in the snapshot gave ``candidates: []``
    and ``default: null`` and nothing else; now a note says it and, with the server's
    probe, the radius that holds the nearest one."""
    t = _map()
    q = decide.questions(
        gd,
        t,
        {"iron-ore": 1.0, "crude-oil": 10.0},
        600,
        radius_hints={"crude-oil": {"distance": 512.0, "radius": 600, "searched": 600}},
    )
    note = q["patches"]["crude-oil"]["note"]
    assert note.startswith("no crude-oil candidate") and "--radius 600" in note
    assert q["patches"]["crude-oil"]["default"] is None
    assert any(c.startswith("crude-oil: no crude-oil candidate") for c in q["default_check"])
    bare = decide.questions(gd, t, {"crude-oil": 1.0}, 600)["patches"]["crude-oil"]["note"]
    assert "larger --radius" in bare


@pytest.fixture
def red_chain(gd, monkeypatch):
    def gen(p, gd_, **kw):
        return fake_chain(
            gd_, [("copper-plate", 1.0), ("iron-plate", 2.0)], p.recipe, p.target_rate
        )

    monkeypatch.setattr(ss, "gen_chain", gen)
    ss.register_capacity(FAKE, lambda u, gd_, rs: {"throughput": u.meta["rate"]})
    yield
    ss.CAPACITY.pop(FAKE, None)


def test_the_question_carries_the_planned_station(gd, red_chain):
    """B2 / B14 / B3 / B15: the demand in the question was the recipes' lower bound (red
    1/s: coal 0.557/s against the 1.5/s mine the site lays). The station is now planned
    once on the default patches: each mine's contract, every candidate's facts at that
    contract and the site's window, the chains with their blueprint shas."""
    res = {}
    res.update(paint.to_resources(paint.rectangle(0, 0, 20, 16, 3000), "iron-ore"))
    res.update(paint.to_resources(paint.rectangle(70, 10, 16, 16, 3000), "copper-ore"))
    raw = Terrain.from_resources(res, margin=60)
    params = {"resources": ["copper-ore", "iron-ore"], "power": "fixture", "water": "fixture"}
    planned = decide.plan_facts(gd, raw, ss.RED_RECIPE, 1.0, params)
    assert planned["contracts"] == {
        "copper-ore": pytest.approx(1.0),
        "iron-ore": pytest.approx(2.0),
    }
    assert planned["window_s"] == 600  # families.base_window(): the site's default window
    assert planned["mines"]["iron-ore"]["drills"] >= 4 and "error" not in planned
    # the stand-in chain is no direct chain, so no chain row here (the B4 test has real ones)
    assert planned["chains"] == []
    q = decide.questions(gd, raw, {"iron-ore": 1.5, "copper-ore": 1.0}, 7200, planned=planned)
    iron = q["patches"]["iron-ore"]
    assert iron["demand"] == 1.5 and iron["planned_demand"] == pytest.approx(2.0)
    c = iron["candidates"][0]
    assert c["mining_at_planned"]["demand"] == pytest.approx(2.0)
    assert c["mining_at_planned"]["window_s"] == 600 and c["mining_at_demand"]["window_s"] == 7200
    assert "planned station's contract" in c["supplies"]
    assert q["planned"] is planned and q["default_check"] == []
    assert planned["fluid_networks"] == [] and "water" not in planned  # fixtures: no fluid port
    json.dumps(q)


# ---- 10-fixes3 (plan-phase10 §9 C2 / C4 / C7) ---------------------------------------------------


def test_the_default_radius_grows_to_the_probed_one_in_the_same_run(gd, monkeypatch):
    """C2 (B7's second half): with no oil within the default radius, ``ask site`` probed
    the server for the nearest field, then wrote 'ask again with --radius 500' and
    exited -- a second queue for the server. Now, unless the radius was pinned, the
    snapshot is retaken at the probed radius on the same server."""
    from types import SimpleNamespace

    from fgen import cli

    taken: list[int] = []

    def snapshot(srv, r):  # type: ignore[no-untyped-def]
        taken.append(r)
        return _map(oil_at=400) if r >= 500 else _map()

    monkeypatch.setattr(cli, "_snapshot", snapshot)
    monkeypatch.setattr(
        cli,
        "probe_radius",
        lambda srv, res, r: {"distance": 429.5, "radius": 500, "searched": 600},
    )
    demand = {"iron-ore": 1.0, "crude-oil": 10.0}
    raw, hints, facts = cli.snapshot_for(SimpleNamespace(rcon=None), gd, demand, None)
    assert taken == [cli.DEFAULT_RADIUS, 500] and cli.DEFAULT_RADIUS == 300
    assert facts["radius"] == 500 and facts["grown_from"] == 300
    assert facts["probed"] == {"crude-oil": {"distance": 429.5, "radius": 500, "searched": 600}}
    assert hints == {}  # the grown snapshot holds every needed resource
    q = decide.questions(gd, raw, demand, 600, radius_hints=hints, snapshot=facts)
    assert q["snapshot"]["grown_from"] == 300 and q["patches"]["crude-oil"]["candidates"]
    # a pinned radius is kept: today's note with the radius to ask for
    taken.clear()
    raw, hints, facts = cli.snapshot_for(SimpleNamespace(rcon=None), gd, demand, 300)
    assert taken == [300] and facts["grown_from"] is None and facts["radius"] == 300
    assert hints["crude-oil"]["radius"] == 500
    q = decide.questions(gd, raw, demand, 600, radius_hints=hints, snapshot=facts)
    assert "--radius 500" in q["patches"]["crude-oil"]["note"]
    # nothing found anywhere: no growth either
    monkeypatch.setattr(
        cli,
        "probe_radius",
        lambda srv, res, r: {"distance": None, "radius": None, "searched": 1200},
    )
    taken.clear()
    _raw, hints, facts = cli.snapshot_for(SimpleNamespace(rcon=None), gd, demand, None)
    assert taken == [300] and facts["grown_from"] is None and hints["crude-oil"]["radius"] is None


def _shore_map(water: bool) -> Terrain:
    area = (Tile(-20, -30), Tile(60, 30))
    res = paint.to_resources(paint.rectangle(10, 0, 8, 7, 3000), "iron-ore")
    wet = {t for t in area_tiles(area) if t.x >= 40} if water else set()
    return Terrain.from_resources(res, area=area, water=wet)


def test_candidates_carry_the_distance_to_the_nearest_shore(gd):
    """C7: the steam plant and the water source are anchored on the shore nearest the
    patch they serve, but a candidate's facts had no shore in them (only
    ``water_tiles_within_45``, 0 for the blind test's coal patch). Now each candidate
    says how far the nearest shore tile is, the question says how many shore tiles the
    snapshot has, and a shoreless snapshot is a fact against the default."""
    from fgen.gen.power import shore_tiles

    t = _shore_map(water=True)
    assert shore_tiles(t) == sorted(Tile(39, y) for y in range(-30, 31))
    q = decide.questions(gd, t, {"iron-ore": 1.0}, 600)
    c = q["patches"]["iron-ore"]["candidates"][0]
    assert c["bounds"] == [[10, 0], [17, 6]]
    # box-to-tile distance is the `_between` measure (dx + dy): 22 + dy <= 45 -> y in -23..29
    assert c["shore"] == {"nearest": [39, 0], "distance": 22.0, "within_45": 53}
    assert q["shore"]["tiles"] == 61 and q["shore"]["nearest_to_spawn"] == pytest.approx(39.5)
    assert not any("shore" in s for s in q["default_check"])
    dry = decide.questions(
        gd,
        _shore_map(water=False),
        {"iron-ore": 1.0},
        600,
        planned={"params": {"power": "steam", "water": "pump"}, "error": "x"},
    )
    c = dry["patches"]["iron-ore"]["candidates"][0]
    assert c["shore"] == {"nearest": None, "distance": None, "within_45": 0}
    assert dry["shore"] == {"tiles": 0, "nearest_to_spawn": None, "meaning": q["shore"]["meaning"]}
    (line,) = [s for s in dry["default_check"] if s.startswith("no shore")]
    assert "steam plant and the water source" in line and "--radius" in line
    json.dumps(dry)


def test_the_planned_station_says_how_far_a_shared_fluid_network_may_span(gd):
    """C4 (the facts half): every patch of the blind test's answer was within the
    pipeline extent of the oil field, yet the gas network failed routing at 343 tiles:
    the router charges the network's box plus the producer's and *every* consumer's
    segment extent. The planned station now lists each fluid network with the extent
    its units already spend and what is left for pipes."""
    from fgen.layout.model import PlacedUnit
    from fgen.site.build import SitePlan
    from fgen.site.model import Endpoint, Link

    from .test_multi import pipe_unit

    extent = gd.constant("pipeline_extent")
    src = pipe_unit(gd, "petroleum-gas", role="output", rate=20.0, n=4)
    a = pipe_unit(gd, "petroleum-gas", role="input", rate=5.0, n=3)
    b = pipe_unit(gd, "petroleum-gas", role="input", rate=5.0, n=5)
    plan = SitePlan(
        Terrain(area_tiles((Tile(-5, -5), Tile(5, 5)))),
        fixed=[PlacedUnit("refinery", src, Tile(0, 0))],
        free=[("plastic", a), ("sulfur", b)],
        links=[
            Link(Endpoint("refinery", 0), Endpoint("plastic", 0), "gas>plastic"),
            Link(Endpoint("refinery", 0), Endpoint("sulfur", 0), "gas>sulfur"),
        ],
    )
    (net,) = decide.fluid_networks(plan, gd)
    assert net["port"] == "refinery#0" and net["consumers"] == ["plastic", "sulfur"]
    assert net["material"] == "petroleum-gas"
    assert net["producer_extent"] == 4 and net["consumers_extent"] == 8
    assert net["pipeline_extent"] == extent
    assert net["pipes_may_span"] == int(extent) - 12 - 1
