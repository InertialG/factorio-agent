"""Link-driven placement and site building (plan-phase7 task A), hand-written terrain."""

from __future__ import annotations

import pytest

from fgen.geom.vec import Direction, Tile
from fgen.layout.model import MinRate, PlacedUnit, Pose
from fgen.site import place
from fgen.site.build import ContractUnmet, SitePlan, build, order, plan_and_connect
from fgen.site.model import Endpoint, Link
from fgen.terrain import paint
from fgen.terrain.model import Terrain, area_tiles, patches

from .route_helpers import belt_line, flat, ore_and_coal_input

E, S, W, N = Direction.E, Direction.S, Direction.W, Direction.N
C = place.PlaceCosts()


def test_estimate_orders_straight_before_bends_before_detours():
    straight = place.estimate(Tile(0, 0), E, Tile(10, 0), E, C)
    s_bend = place.estimate(Tile(0, 0), E, Tile(10, 3), E, C)
    one_turn = place.estimate(Tile(0, 0), E, Tile(10, 3), S, C)  # arrives moving south
    wrong_side = place.estimate(Tile(0, 0), E, Tile(10, -3), S, C)
    behind = place.estimate(Tile(0, 0), E, Tile(-10, 0), E, C)
    u_turn = place.estimate(Tile(0, 0), E, Tile(10, 0), W, C)
    assert straight == 10 * C.step
    assert straight < one_turn < s_bend < wrong_side
    assert straight < u_turn < behind


def test_link_ends_follow_the_consumer_contract(gd):
    src = belt_line(gd, 3, role="output").interfaces[0]  # port (2,0) facing E
    direct = belt_line(gd, 3, role="input").interfaces[0].world(Tile(10, 0))
    start, din, goal, dgoal = place.link_ends(src, direct)
    assert (start, din) == (Tile(3, 0), E)
    assert (goal, dgoal) == (Tile(9, 0), E)  # the tile before the port, moving its way
    side = ore_and_coal_input(gd).interfaces[0].world(Tile(10, 0))  # ore on the left lane
    _, _, goal, dgoal = place.link_ends(src, side)
    assert (goal, dgoal) == (Tile(9, -1), S)  # north of the stub tile, flowing south


def test_candidates_put_the_consumer_straight_ahead_and_off_the_ore(gd):
    from fgen.layout.transform import place_unit
    from fgen.site.build import free_fn

    producer = PlacedUnit("p", belt_line(gd, 3, role="output"))
    consumer = belt_line(gd, 12, role="input")
    ends = [place.LinkEnd(0, producer.world().interfaces[0], False)]

    def pick(terrain):
        free = free_fn(terrain, [producer], gd)
        return next(iter(place.candidates(consumer, gd, free, terrain, ends, poses=[Pose()])))

    terrain = flat(-10, -10, 40, 10)
    cost, origin, pose = pick(terrain)
    # both ports keep 2 tiles free (the producer's 3 and 4, the consumer's own two): the
    # nearest legal origin is x = 7, straight ahead, three belts
    assert (origin, pose) == (Tile(7, 0), Pose())
    assert cost == pytest.approx(C.step * 3)
    ore = paint.to_resources(paint.rectangle(4, -3, 10, 7, 500), "iron-ore")
    ored = Terrain.from_resources(ore, area=(Tile(-10, -10), Tile(40, 10)))
    cost2, origin2, _ = pick(ored)
    tiles = place_unit(consumer, origin2, Pose()).layout.tiles(gd)
    assert not any(ored.resource_at(t) for t in tiles)  # a longer belt beats 9 ore tiles
    assert cost2 > cost


def test_ore_clear_keeps_a_unit_away_from_every_patch(gd):
    """holo 2026-11-11: a unit beside a patch is in the way of whoever mines it later.
    The knob is off by default (the candidate above: next to the ore, not on it)."""
    from dataclasses import replace

    from fgen.layout.transform import place_unit
    from fgen.site.build import free_fn

    producer = PlacedUnit("p", belt_line(gd, 3, role="output"))
    consumer = belt_line(gd, 12, role="input")
    ends = [place.LinkEnd(0, producer.world().interfaces[0], False)]
    ore = paint.to_resources(paint.rectangle(4, -3, 10, 7, 500), "iron-ore")
    terrain = Terrain.from_resources(ore, area=(Tile(-30, -30), Tile(60, 30)))
    free = free_fn(terrain, [producer], gd)

    def gap(clear):
        costs = replace(C, ore_clear=clear)
        cost, origin, pose = next(
            iter(place.candidates(consumer, gd, free, terrain, ends, costs=costs))
        )
        tiles = place_unit(consumer, origin, pose).layout.tiles(gd)
        return cost, min(max(abs(t.x - o.x), abs(t.y - o.y)) for t in tiles for o in ore)

    cost0, gap0 = gap(0)
    cost5, gap5 = gap(5)
    assert 0 < gap0 <= 5 < gap5  # 5 tiles between the footprint and the nearest ore
    assert cost5 > cost0  # paid for in belt
    assert place.ore_halo(terrain, 0) == frozenset()
    assert Tile(4 - 5, -3 - 5) in place.ore_halo(terrain, 5)
    assert Tile(4 - 6, -3) not in place.ore_halo(terrain, 5)


def test_a_units_reserve_is_free_at_placement_and_kept_from_others(gd):
    """``meta["reserve"]``: ground a unit keeps for its own growth. It moves with the
    unit, has to be free where the unit is placed, later units stay off it, and of the
    links only the unit's own outputs cross it."""
    from fgen.layout.model import Unit
    from fgen.layout.transform import place_unit
    from fgen.route.connect import build_grid
    from fgen.site.build import free_fn
    from fgen.site.model import Site

    line = belt_line(gd, 3, role="output")
    held = [Tile(x, y) for x in range(3, 9) for y in (-1, 0, 1)]
    grower = Unit(line.layout, line.interfaces, {**line.meta, "reserve": held}, line.groups)
    for d in (Direction.E, Direction.S, Direction.W):  # in front of the port in any pose
        turned = place_unit(grower, Tile(10, 10), Pose(d))
        out = turned.interfaces[0]
        ahead = [out.tile.neighbor(out.direction, k) for k in range(1, 7)]
        side = out.direction.rotate_cw()
        assert set(turned.meta["reserve"]) == {
            t for a in ahead for t in (a, a.neighbor(side), a.neighbor(side.opposite))
        }

    terrain = flat(-20, -20, 40, 20)
    placed = PlacedUnit("g", grower)
    free = free_fn(terrain, [placed], gd)
    assert not free(Tile(8, 1)) and free(Tile(9, 1))
    # a consumer is placed off the reserve (without one: straight ahead at x = 7)
    consumer = belt_line(gd, 4, role="input")
    ends = [place.LinkEnd(0, placed.world().interfaces[0], False)]

    def spot(units):
        f = free_fn(terrain, units, gd)
        return next(iter(place.candidates(consumer, gd, f, terrain, ends, poses=[Pose()])))[1]

    assert spot([PlacedUnit("g", line)]) == Tile(7, 0)
    origin = spot([placed])
    assert not place_unit(consumer, origin, Pose()).layout.tiles(gd) & set(held)
    # the unit itself does not fit where its reserve is taken
    blocked = Terrain(terrain.buildable, occupied=frozenset({Tile(6, 1)}))
    assert not place.footprint_ok(grower, gd, blocked.can_build)
    assert place.footprint_ok(line, gd, blocked.can_build)
    # the router: only the unit's own output link may use the reserve
    site = Site(terrain, [placed, PlacedUnit("c", consumer, origin)], [])
    grid = build_grid(site, gd, None, None)
    assert not grid.free(Tile(6, 1))
    assert grid.free(Tile(6, 1), frozenset({str(Endpoint("g", 0))}))
    assert not grid.free(Tile(6, 1), frozenset({str(Endpoint("c", 0))}))


def test_order_is_flow_order_then_fixtures(gd):
    mine = PlacedUnit("mine", belt_line(gd, 4, role="output"))
    row_a = belt_line(gd, 5, role="input")
    row_b = belt_line(gd, 5, role="input")
    chain = ore_and_coal_input(gd)
    sink = belt_line(gd, 2, role="input", rate=None)
    sink_unit = type(sink)(sink.layout, sink.interfaces, {**sink.meta, "fixture": {}}, sink.groups)
    plan = SitePlan(
        flat(-30, -30, 60, 60),
        fixed=[mine],
        free=[("sink", sink_unit), ("chain", chain), ("b", row_b), ("a", row_a)],
        links=[
            Link(Endpoint("mine", 0), Endpoint("a", 0)),
            Link(Endpoint("mine", 0), Endpoint("b", 0)),
            Link(Endpoint("a", 0), Endpoint("chain", 0)),
            Link(Endpoint("b", 0), Endpoint("chain", 1)),
            Link(Endpoint("chain", 0), Endpoint("sink", 0)),
        ],
    )
    seq = order(plan, gd)
    assert set(seq[:2]) == {"a", "b"} and seq[2:] == ["chain", "sink"]


def test_order_breaks_a_cycle_of_a_fixture_fed_producer(gd):
    """A refinery whose crude oil is a fixture (no oil field on the map, plan-phase10):
    its consumer waits for it (flow order), it has no placed neighbour until the
    consumer is placed. The consumer goes first, then the producer, then its fixture."""
    mine = PlacedUnit("mine", belt_line(gd, 4, role="output"))
    top = ore_and_coal_input(gd)  # two inputs: the mine's ore and the plant's product
    plant = belt_line(gd, 5, role="input")  # consumer of the refinery
    refinery = belt_line(gd, 5, role="input")  # consumer of the fixture only
    src = belt_line(gd, 2, role="output", rate=None)
    fixture = type(src)(src.layout, src.interfaces, {**src.meta, "fixture": {}}, src.groups)
    plan = SitePlan(
        flat(-30, -30, 60, 60),
        fixed=[mine],
        free=[("fx", fixture), ("refinery", refinery), ("plant", plant), ("top", top)],
        links=[
            Link(Endpoint("mine", 0), Endpoint("top", 0)),
            Link(Endpoint("plant", 0), Endpoint("top", 1)),
            Link(Endpoint("refinery", 0), Endpoint("plant", 0)),
            Link(Endpoint("fx", 0), Endpoint("refinery", 0)),
        ],
    )
    assert order(plan, gd) == ["top", "plant", "refinery", "fx"]


def test_build_places_two_producers_onto_two_lanes_of_one_belt(gd):
    """Two fixed-rate producers (real units, not fixtures) feed the left and right lane of
    the same consumer belt; the builder places them, the router side-loads both."""
    ore = PlacedUnit("ore", belt_line(gd, 4, role="output", material="iron-ore", rate=5.0))
    coal = belt_line(gd, 4, role="output", material="coal", rate=0.5, lane="left")
    consumer = ore_and_coal_input(gd)
    plan = SitePlan(
        flat(-40, -40, 60, 40),
        fixed=[ore],
        free=[("coal", coal), ("row", consumer)],
        links=[
            Link(Endpoint("ore", 0), Endpoint("row", 0), "ore"),
            Link(Endpoint("coal", 0), Endpoint("row", 1), "coal"),
        ],
    )
    site, conn, log = plan_and_connect(plan, gd)
    assert conn.violations == [] and conn.ok and log[-1]["error"] is None
    modes = {r.link: (r.mode, r.lane) for r in conn.routes}
    assert modes == {"ore": ("side", "left"), "coal": ("side", "right")}
    assert all(c["ok"] for c in conn.checks if c["ok"] is not None)
    # no hand-written anchors: the row sits right past the ore belt's end
    row = site.placed("row")
    assert row.world().interfaces[0].tile.x > ore.world().interfaces[0].tile.x


def test_plan_and_connect_moves_a_unit_whose_link_cannot_be_routed(gd):
    """The cheapest spot lies past a wall too thick for an underground belt; the only
    other spot needs a detour. The first attempt fails to route, the second moves the
    consumer to its next candidate."""
    maxd = int(gd.entity("underground-belt").max_distance)
    land: set[Tile] = set()
    land |= area_tiles((Tile(-2, -1), Tile(4, 1)))  # around the producer (too short to fit)
    far = 5 + maxd
    land |= area_tiles((Tile(far, -1), Tile(far + 5, 1)))  # exactly one spot past the wall
    land |= area_tiles((Tile(3, 0), Tile(4, 9)))  # corridor down to the pocket
    land |= area_tiles((Tile(2, 7), Tile(12, 9)))  # the pocket (a detour away)
    terrain = Terrain(buildable=frozenset(land))
    producer = PlacedUnit("p", belt_line(gd, 3, role="output"))
    plan = SitePlan(
        terrain,
        fixed=[producer],
        free=[("c", belt_line(gd, 3, role="input"))],
        links=[Link(Endpoint("p", 0), Endpoint("c", 0), "ore")],
        poses=(Pose(),),
    )
    first = build(plan, gd).placed("c")
    assert first.origin == Tile(far + 2, 0)  # cheapest by the estimate
    site, conn, log = plan_and_connect(plan, gd)
    assert [x["moved"] for x in log] == ["c", None]
    assert site.placed("c").origin.y == 8 and conn.violations == []


def _walled(gd, **kw):
    """The plan above (``c`` has to move off its cheapest spot) plus a pair that has
    nothing to do with it: ``q`` -> ``d`` on a strip of its own."""
    maxd = int(gd.entity("underground-belt").max_distance)
    far = 5 + maxd
    land: set[Tile] = set()
    land |= area_tiles((Tile(-2, -1), Tile(4, 1)))
    land |= area_tiles((Tile(far, -1), Tile(far + 5, 1)))
    land |= area_tiles((Tile(3, 0), Tile(4, 9)))
    land |= area_tiles((Tile(2, 7), Tile(12, 9)))
    land |= area_tiles((Tile(-2, 39), Tile(20, 41)))  # the other pair's strip
    return SitePlan(
        Terrain(buildable=frozenset(land)),
        fixed=[
            PlacedUnit("p", belt_line(gd, 3, role="output")),
            PlacedUnit("q", belt_line(gd, 3, role="output"), Tile(0, 40)),
        ],
        free=[("c", belt_line(gd, 3, role="input")), ("d", belt_line(gd, 3, role="input"))],
        links=[
            Link(Endpoint("p", 0), Endpoint("c", 0), "ore"),
            Link(Endpoint("q", 0), Endpoint("d", 0), "other"),
        ],
        poses=(Pose(),),
        **kw,
    )


def test_a_retry_places_only_the_moved_unit_and_keeps_the_other_routes(gd, monkeypatch):
    """2026-11-11: after a routing failure only the failed link's unit is placed again;
    the units that stood still are not, and the routes between them are kept as laid."""
    from fgen.site import build as sb

    placed: list[str] = []
    kept: list[list[str]] = []
    real_place, real_connect = sb.place_linked, sb.connect

    def spy_place(name, *a, **kw):
        placed.append(name)
        return real_place(name, *a, **kw)

    def spy_connect(site, gd_, **kw):
        kept.append(sorted(k.label for k in (kw.get("kept") or {})))
        return real_connect(site, gd_, **kw)

    monkeypatch.setattr(sb, "place_linked", spy_place)
    monkeypatch.setattr(sb, "connect", spy_connect)
    site, conn, log = plan_and_connect(_walled(gd), gd)
    assert [x["moved"] for x in log] == ["c", None]
    assert log[0]["held"] == {"units": 3, "links": 1, "power": 0}  # p, q, d; q -> d
    assert sorted(placed) == ["c", "c", "d"]  # d once
    assert kept == [[], ["other"]]
    assert site.placed("c").origin.y == 8 and conn.violations == [] and conn.ok
    assert [u.name for u in site.units] == ["p", "q", "c", "d"]  # the order of the first try
    assert sorted(r.link for r in conn.routes) == ["ore", "other"]

    placed.clear()
    kept.clear()
    site2, conn2, log2 = plan_and_connect(_walled(gd, retry="replay"), gd)
    assert sorted(placed) == ["c", "c", "d", "d"] and kept == [[], []]  # the way before
    assert [x["moved"] for x in log2] == ["c", None] and "held" not in log2[0]
    assert conn2.layout.placements == conn.layout.placements
    assert [(u.name, u.origin) for u in site2.units] == [(u.name, u.origin) for u in site.units]
    with pytest.raises(ValueError, match="retry"):
        plan_and_connect(_walled(gd, retry="again"), gd)


def test_a_link_that_fails_again_moves_its_other_end(gd):
    """The producer starts on an island its belt cannot leave: moving the consumer (the
    end placed last) cannot help, so the second failure of the link moves the producer."""
    island = area_tiles((Tile(-2, -1), Tile(6, 1)))
    shore = area_tiles((Tile(-4, 12), Tile(16, 16)))  # too far for an underground belt
    plan = SitePlan(
        Terrain(buildable=frozenset(island | shore)),
        free=[("src", belt_line(gd, 5, role="output")), ("dst", belt_line(gd, 3, role="input"))],
        links=[Link(Endpoint("src", 0), Endpoint("dst", 0), "ore")],
        poses=(Pose(),),
    )
    assert build(plan, gd).placed("src").origin == Tile(0, 0)  # the larger unit starts the site
    site, conn, log = plan_and_connect(plan, gd)
    assert [x["moved"] for x in log] == ["dst", "src", None]
    assert site.placed("src").origin.y >= 12 and conn.ok and conn.violations == []
    # the way before: the consumer again and again
    from fgen.route.belt import RouteError

    plan.retry = "replay"
    with pytest.raises(RouteError) as err:
        plan_and_connect(plan, gd, attempts=3)
    assert [x["moved"] for x in err.value.attempts] == ["dst", "dst", "dst"]


def test_anchorless_plan_starts_at_the_origin(gd):
    consumer = belt_line(gd, 6, role="input", rate=None)
    producer = belt_line(gd, 3, role="output")
    plan = SitePlan(
        flat(-20, -20, 30, 20),
        free=[("src", producer), ("row", consumer)],
        links=[Link(Endpoint("src", 0), Endpoint("row", 0))],
    )
    site = build(plan, gd)
    assert site.placed("row").origin == Tile(0, 0)  # the largest unit first, at the origin
    assert site.placed("src").origin != Tile(0, 0)


@pytest.mark.skipif(
    not __import__("fgen.solve.cpsat", fromlist=["available"]).available(),
    reason="needs OR-Tools (uv run --extra solver)",
)
def test_red_science_plan_on_painted_patches(gd):
    """Two painted patches -> mines sized to the rows -> rows sized to the chain -> the
    chain; placed from the links and routed without violations; the prediction gives
    the target at every stage. A short solver time box keeps the test fast."""
    from fgen.data.runtime import RuntimeState
    from fgen.gen import site_sweep as ss
    from fgen.gen.direct_chain import DirectChainParams

    res = {}
    res.update(paint.to_resources(paint.rectangle(0, 0, 20, 16, 3000), "iron-ore"))
    res.update(paint.to_resources(paint.rectangle(60, 10, 16, 16, 3000), "copper-ore"))
    terrain = Terrain.from_resources(res, margin=50)
    pt = {
        "iron-ore": patches(terrain, "iron-ore")[0],
        "copper-ore": patches(terrain, "copper-ore")[0],
    }
    chain = DirectChainParams(recipe="automation-science-pack", time_limit=5)
    plan = ss.red_science_plan(gd, terrain, pt, 1.0, window_s=300, chain=chain)
    names = {n for n, _ in plan.free}
    assert {"science", "iron-row", "copper-row"} <= names
    assert {u.name for u in plan.fixed} == {"iron-mine", "copper-mine"}
    row, conn = ss.plan_row("test", plan, gd)
    assert row["connection"]["violations"] == [] and conn.ok
    assert all(x["error"] is None for x in row["placement"][-1:])
    # sizing from the contracts: the rows' targets are the chain's MinRates, the mines
    # deliver what the rows need (within one drill's rate)
    assert row["params"]["iron-row"]["target_rate"] == pytest.approx(2.0)
    assert row["params"]["copper-row"]["target_rate"] == pytest.approx(1.0)
    ports = {p["port"]: p for p in row["ports"]}
    assert ports["iron-mine#0"]["initial"] == pytest.approx(2.0)
    assert ports["copper-mine#0"]["initial"] == pytest.approx(1.0)
    site = ss.plan_and_connect(plan, gd)[0]
    pred = ss.predict(site, gd, RuntimeState(mining_drill_productivity_bonus=0.3))
    # at least the target: a chain with spare machines (the portfolio driver's 1:6 x2 in
    # this 5 s box; the sequential driver's 1:1 x10 had none) makes what the rows' slack
    # gives it
    eps = 1e-6
    assert pred["science#2"] >= 1.0 - eps
    assert pred["iron-row#2"] >= 2.0 - eps and pred["iron-mine#0"] >= 2.0 - eps
    assert pred["copper-row#2"] >= 1.0 - eps
    # no literal coordinates: every free unit was placed by the rule
    assert all(x["origin"] != [0, 0] for x in row["site"]["units"] if "mine" not in x["name"])
    assert not conn.warnings  # the chain's internal gear lane raises no "nothing arrives"


def test_plan_and_connect_refuses_a_short_supplier(gd):
    """Plan-phase9 task C: a site whose links do not supply a consumer's ``MinRate`` is
    not a site (it used to route with a warning); the suggestion names the supplier."""
    mine = PlacedUnit("mine", belt_line(gd, 3, role="output", rate=2.0), Tile(-5, -8))
    plan = SitePlan(
        flat(-10, -15, 40, 15),
        fixed=[mine],
        free=[("row", belt_line(gd, 6, role="input", rate=5.0, requires=(MinRate(5.0),)))],
        links=[Link(Endpoint("mine", 0), Endpoint("row", 0), "ore")],
    )
    with pytest.raises(ContractUnmet, match="MinRate") as exc:
        plan_and_connect(plan, gd)
    assert [c["ok"] for c in exc.value.checks] == [False]
    assert any(s.startswith("mine (anchored)") for s in exc.value.suggestions)
    enough = SitePlan(
        plan.terrain,
        fixed=[PlacedUnit("mine", belt_line(gd, 3, role="output", rate=5.0), Tile(-5, -8))],
        free=plan.free,
        links=plan.links,
    )
    assert plan_and_connect(enough, gd)[1].ok


def test_a_routing_failure_says_how_many_placements_were_tried(gd):
    """10G (B9): the failed row's reason names the placement attempts behind it (the
    blind run saw only the last attempt's error, a self-crossing path)."""
    from fgen.route.belt import RouteError

    maxd = int(gd.entity("underground-belt").max_distance)
    far = 5 + maxd
    land = area_tiles((Tile(-2, -1), Tile(4, 1))) | area_tiles((Tile(far, -1), Tile(far + 5, 1)))
    plan = SitePlan(
        Terrain(buildable=frozenset(land)),
        fixed=[PlacedUnit("p", belt_line(gd, 3, role="output"))],
        free=[("c", belt_line(gd, 3, role="input"))],
        links=[Link(Endpoint("p", 0), Endpoint("c", 0), "ore")],
        poses=(Pose(),),
    )
    with pytest.raises(RouteError, match=r"after 1 placement attempt\(s\); failed: link ore"):
        plan_and_connect(plan, gd, attempts=1)
