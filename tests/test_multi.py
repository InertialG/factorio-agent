"""Multi-product stations (plan-phase10 10D): a fluid network shared by several
consumers, the water source on the shore, shared smelting rows packed by an exact rule,
the chemical-science station with fake chains; hand-written terrain, no solver, no
server. Expected numbers come from the seed data."""

from __future__ import annotations

import pytest

from fgen.data.runtime import RuntimeState
from fgen.gen import power as pw
from fgen.gen import site_sweep as ss
from fgen.gen import throughput as tp
from fgen.gen import water as wt
from fgen.gen.base import Infeasible
from fgen.gen.direct_chain import DirectChainParams
from fgen.gen.smelting_row import SmeltingRowParams, max_rate
from fgen.geom.vec import CARDINALS, Direction, Tile
from fgen.layout.model import (
    Interface,
    Layout,
    MinRate,
    PlacedUnit,
    Placement,
    PortGroup,
    PortSpace,
    RateProfile,
    Unit,
)
from fgen.route.connect import connect
from fgen.site.model import Endpoint, Link, Site
from fgen.site.place import fluid_too_long
from fgen.terrain import paint
from fgen.terrain.model import Terrain, area_tiles, patches

from .test_station import FAKE, painted

E, W = Direction.E, Direction.W


# ---- water source ------------------------------------------------------------------------


def lake(x0: int = 30) -> Terrain:
    """Flat land with water east of ``x0``."""
    area = (Tile(-40, -30), Tile(60, 30))
    return Terrain.from_resources({}, area=area, water={t for t in area_tiles(area) if t.x >= x0})


def test_the_pumped_fluid_is_the_water_tiles_fluid(gd):
    pump = wt.WaterSourceParams().pump
    want = {t.fluid for t in gd.tiles.values() if "water_tile" in t.layers}
    assert want == {wt.pumped_fluid(gd, pump)}
    assert wt.pumpable(gd, "water")
    assert not wt.pumpable(gd, "steam") and not wt.pumpable(gd, "petroleum-gas")


def test_water_source_unit_and_its_shore(gd):
    u = wt.generate(wt.WaterSourceParams(), gd)
    assert wt.invariants(u, gd) == []
    (port,) = u.interfaces
    e = gd.entity(wt.WaterSourceParams().pump)
    assert port.kind == "fluid" and port.role == "output" and port.material == "water"
    assert port.fixed_rate() == pytest.approx(e.pumping_speed * gd.constant("ticks_per_second"))
    t = lake()
    pu = wt.anchor("pump", u, gd, t, (0.0, 0.0))
    w = pu.world()
    assert wt.invariants(w, gd, t) == []
    q = w.layout.placements[0]
    assert pw.water_tiles(gd, q.name, q.position, q.direction) <= t.water
    # the shore nearest the point, on land, the port facing away from the water
    assert q.position.floor().x == 29
    assert w.interfaces[0].direction == W
    # a blocked shore pushes it along the coast
    blocked = frozenset(Tile(29, y) for y in range(-3, 4))
    other = wt.anchor("pump", u, gd, t, (0.0, 0.0), blocked=blocked).world()
    assert other.layout.placements[0].position.floor() not in blocked
    # the steam plant goes through the same shore rule
    plant = pw.generate(pw.SteamPowerParams(demand_w=1.5e6), gd)
    pp = pw.anchor("power", plant, gd, t, (0.0, 0.0))
    assert pw.invariants(pp.world(), gd, t) == []


def test_supplier_family_finds_the_pump_only_when_the_site_has_one(gd):
    assert ss.supplier_family(gd, "water", {}) is None  # the fixture, as before 10D
    assert ss.supplier_family(gd, "water", {}, water=True) == (
        ss.WATER,
        wt.WaterSourceParams().pump,
    )
    # an item or another fluid is not pumped
    assert ss.supplier_family(gd, "iron-plate", {}, water=True) == (ss.ROW, "iron-plate")
    assert ss.supplier_family(gd, "steam", {}, water=True) is None


def test_pump_resources_from_the_recipes(gd):
    res = ("iron-ore", "copper-ore", "coal", "crude-oil")
    assert ss.pump_resources(gd, "chemical-science-pack", res) == ["crude-oil"]
    assert ss.pump_resources(gd, "automation-science-pack", res) == []


# ---- fluid networks in the router ----------------------------------------------------------


def pipe_unit(gd, fluid: str, *, role: str, rate: float | None, n: int = 3) -> Unit:
    """``n`` pipes on row 0; the port is the west end (an input) or the east end (an
    output), facing outward."""
    ps = [Placement("pipe", Tile(x, 0).center()) for x in range(n)]
    tile, d = (Tile(0, 0), W) if role == "input" else (Tile(n - 1, 0), E)
    iface = Interface(
        "fluid",
        fluid,
        tile,
        d,
        None,
        rate,
        role,
        rate_profile=RateProfile.fixed(rate) if role == "output" and rate else None,
        requires=(MinRate(rate),) if role == "input" and rate else (),
        entity="pipe",
        temperature=gd.fluids[fluid].default_temperature,
        segment_extent=n,
    )
    return Unit(
        Layout(ps), [iface], {"family": "test/pipes", "fluids": dict.fromkeys(range(n), fluid)}
    )


def three(gd, have: float, a: float, b: float) -> Site:
    t = Terrain(buildable=area_tiles((Tile(-30, -30), Tile(30, 30))))
    return Site(
        t,
        [
            PlacedUnit(
                "src", pipe_unit(gd, "petroleum-gas", role="output", rate=have), Tile(-10, 0)
            ),
            PlacedUnit("a", pipe_unit(gd, "petroleum-gas", role="input", rate=a), Tile(5, -6)),
            PlacedUnit("b", pipe_unit(gd, "petroleum-gas", role="input", rate=b), Tile(5, 7)),
        ],
        [
            Link(Endpoint("src", 0), Endpoint("a", 0), "gas>a"),
            Link(Endpoint("src", 0), Endpoint("b", 0), "gas>b"),
        ],
    )


def test_one_fluid_port_feeds_two_consumers_through_one_network(gd):
    site = three(gd, 20.0, 8.0, 7.0)
    conn = connect(site, gd)
    assert conn.violations == [] and conn.ok
    assert [r.link for r in conn.routes] == ["gas>a", "gas>b"]
    # the second consumer's pipes end beside the first link's: one network
    first = {p.position.floor() for p in conn.routes[0].placements}
    second = [p.position.floor() for p in conn.routes[1].placements]
    assert second and any(n in first for n in (second[-1].neighbor(d) for d in CARDINALS))
    # both checks see the whole network's demand
    checks = {c["interface"]: c for c in conn.checks}
    assert checks["a#0"]["ok"] and checks["b#0"]["ok"]
    assert "shared by 2 consumers asking 15/s together" in checks["b#0"]["detail"]


def test_a_network_too_small_for_its_consumers_fails_every_check(gd):
    conn = connect(three(gd, 10.0, 8.0, 7.0), gd)  # 15 asked, 10 delivered
    assert [c["ok"] for c in conn.checks] == [False, False]


def test_placement_drops_candidates_whose_pipe_would_be_too_long(gd):
    limit = gd.constant("pipeline_extent")
    u = pipe_unit(gd, "water", role="input", rate=1.0)
    other = pipe_unit(gd, "water", role="output", rate=5.0).interfaces[0]
    from fgen.layout.model import Pose
    from fgen.site.place import LinkEnd

    ends = [LinkEnd(0, other, False)]
    near = Tile(10, 0)
    far = Tile(int(limit), 0)
    assert not fluid_too_long(u, near, Pose(), ends, limit)
    assert fluid_too_long(u, far, Pose(), ends, limit)
    assert not fluid_too_long(u, far, Pose(), ends, None)


def test_placement_judges_a_shared_fluid_network_as_the_router_does(gd):
    """10-fixes3 C4 (blind test 2): the sulfur plant's own pipe to the refinery stayed
    within the extent, but the plastic plant on the other side already shared that
    gas port, and the router measures the *network*: every connection's box plus every
    consumer's extent. The placement filter now takes the producer port's placed
    consumers (``peers``) into account, so such a candidate is dropped before 1053 s of
    routing instead of after."""
    from fgen.layout.model import Pose
    from fgen.site.build import ends_of
    from fgen.site.place import LinkEnd

    limit = gd.constant("pipeline_extent")
    n = 3
    src = PlacedUnit(
        "src", pipe_unit(gd, "petroleum-gas", role="output", rate=20.0, n=n), Tile(0, 0)
    )
    # the first consumer sits far east of the producer, within the extent on its own
    east = int(limit) // 2
    a = PlacedUnit("a", pipe_unit(gd, "petroleum-gas", role="input", rate=5.0, n=n), Tile(east, 0))
    b = pipe_unit(gd, "petroleum-gas", role="input", rate=5.0, n=n)
    links = [
        Link(Endpoint("src", 0), Endpoint("a", 0), "gas>a"),
        Link(Endpoint("src", 0), Endpoint("b", 0), "gas>b"),
    ]
    placed = {"src": src, "a": a}
    (end,) = ends_of("b", b, links, placed)
    assert end.other.tile == src.world().interfaces[0].tile
    assert [p.tile for p in end.peers] == [a.world().interfaces[0].tile]
    alone = [LinkEnd(end.iface, end.other, False)]
    # west of the producer by a little less than half the extent: fine on its own, but
    # the network (a far east, b far west) spans more than the extent
    west = Tile(-(int(limit) // 2) + 2 * n, 0)
    assert not fluid_too_long(b, west, Pose(), alone, limit)
    assert fluid_too_long(b, west, Pose(), [end], limit)
    # a candidate near the producer passes both ways: the filter never drops a routable spot
    assert not fluid_too_long(b, Tile(-6, 0), Pose(), [end], limit)
    # an item input gets no peers, and a fluid input whose port has no other consumer none
    (only,) = ends_of("b", b, links[1:], placed)
    assert only.peers == ()


# ---- shared smelting rows ------------------------------------------------------------------


def test_pack_rows_is_exact():
    assert ss.pack_rows([2.0, 3.0, 1.5], 7.5) == [[0, 1, 2]]
    # 12/s over rows of 7.5: two rows; the larger load as small as it can be
    assert ss.pack_rows([4.0, 3.0, 5.0], 7.5) == [[0, 1], [2]]
    assert ss.pack_rows([5.0, 5.0, 5.0], 7.5) == [[0], [1], [2]]
    # first-fit would open a third row here; the exact rule needs two
    assert len(ss.pack_rows([4.0, 4.0, 3.5, 3.5], 7.5)) == 2
    with pytest.raises(Infeasible, match="one smelting row makes at most"):
        ss.pack_rows([8.0], 7.5, "iron-plate")


def test_row_capacity_comes_from_the_rows_own_checks(gd):
    p = SmeltingRowParams()
    lane = tp.belt_lane_capacity(gd, p.belt)
    each = tp.machine_rate(gd, p.recipe, p.furnace)
    cap = max_rate(p, gd)
    assert cap <= lane + 1e-9 and cap + each > lane  # whole furnaces up to one lane
    steel = SmeltingRowParams(recipe="steel-plate")
    (_, per), *_ = tp.ingredient_rates(gd, steel.recipe, steel.furnace).items()
    n = round(max_rate(steel, gd) / tp.machine_rate(gd, steel.recipe, steel.furnace))
    assert n * per <= lane + 1e-9 < (n + 1) * per  # the ore (iron plate) lane binds


@pytest.fixture
def green_fake(gd, monkeypatch):
    from .test_station import fake_chain

    shares = {
        "logistic-science-pack": [("electronic-circuit", 1.0), ("iron-plate", 4.5)],
        "electronic-circuit": [("iron-plate", 1.0), ("copper-plate", 1.5)],
    }
    monkeypatch.setattr(
        ss, "gen_chain", lambda p, gd_: fake_chain(gd_, shares[p.recipe], p.recipe, p.target_rate)
    )
    ss.register_capacity(FAKE, lambda u, gd_, rs: {"throughput": u.meta["rate"]})
    yield
    ss.CAPACITY.pop(FAKE, None)


def test_iron_beyond_one_row_takes_two_rows_and_splits_the_ore(gd, green_fake):
    terrain, pt = painted(gd)
    plan = ss.green_science_plan(gd, terrain, pt, 1.4, window_s=300)  # 6.3 + 1.4 plates/s
    free = dict(plan.free)
    rows = sorted(n for n in free if n.startswith("iron-row") and "." not in n)
    assert rows == ["iron-row", "iron-row2"]
    loads = sorted(free[n].meta["params"]["target_rate"] for n in rows)
    assert loads == pytest.approx([1.4, 6.3])
    splits = {n: u.meta["params"]["material"] for n, u in free.items() if n.endswith("split")}
    assert set(splits.values()) == {"iron-ore"}  # each row feeds one consumer straight
    ore = [ln for ln in plan.links if ln.src.unit == "iron-mine"]
    assert len(ore) == 1 and ore[0].dst.unit in splits  # one mine, its ore split to two rows
    row, conn = ss.plan_row("test", plan, gd)
    assert conn.ok and row["connection"]["violations"] == []
    assert row["allocation"] and all(a["ok"] for a in row["allocation"])


def test_one_row_is_the_plan_before_10d(gd, green_fake):
    terrain, pt = painted(gd)
    plan = ss.green_science_plan(gd, terrain, pt, 1.0, window_s=300)
    free = dict(plan.free)
    assert "iron-row2" not in free and "iron-split" in free


# ---- the chemical-science station with fake chains ----------------------------------------

SHARES = {
    "chemical-science-pack": [("engine-unit", 1.0), ("advanced-circuit", 1.5), ("sulfur", 0.5)],
    "engine-unit": [("steel-plate", 1.0), ("iron-plate", 2.0)],
    "advanced-circuit": [("iron-plate", 1.0), ("copper-plate", 2.0), ("plastic-bar", 2.0)],
    "plastic-bar": [("coal", 0.5), ("petroleum-gas", 10.0)],
    "sulfur": [("water", 15.0), ("petroleum-gas", 15.0)],
    "basic-oil-processing": [("crude-oil", 100 / 45)],
}


def fake_any_chain(gd, inputs: list[tuple[str, float]], recipe: str, rate: float) -> Unit:
    """A chain stand-in with belts for items and pipes for fluids, every port on its own
    row (an empty row between two: different fluids never touch); flows east."""
    product = tp.main_product(gd, recipe)[0]
    ps: list[Placement] = []
    ifaces: list[Interface] = []
    fluids: dict[int, str] = {}
    terminals: list[Tile] = []
    groups: list[PortGroup] = []

    def row(y: int, m: str, role: str, r: float) -> None:
        tile = Tile(0, y) if role == "input" else Tile(3, y)
        if gd.is_fluid(m):
            for x in range(4):
                fluids[len(ps)] = m
                ps.append(Placement("pipe", Tile(x, y).center()))
            ifaces.append(
                Interface(
                    "fluid",
                    m,
                    tile,
                    W if role == "input" else E,
                    None,
                    r,
                    role,
                    rate_profile=RateProfile.fixed(r) if role == "output" else None,
                    requires=(MinRate(r),) if role == "input" else (),
                    entity="pipe",
                    temperature=gd.fluids[m].default_temperature,
                    segment_extent=4,
                )
            )
            return
        ps.extend(Placement("transport-belt", Tile(x, y).center(), E) for x in range(4))
        g = f"p{y}"
        groups.append(PortGroup(g))
        if role == "input":
            terminals.append(Tile(3, y))
        ifaces.append(
            Interface(
                "item",
                m,
                tile,
                E,
                "both",
                r,
                role,
                rate_profile=RateProfile.fixed(r) if role == "output" else None,
                requires=(MinRate(r),) if role == "input" else (),
                entity="transport-belt",
                port_group=g,
                space=PortSpace.item("direct"),
                buffer_items=8.0,
            )
        )

    for k, (m, share) in enumerate(inputs):
        row(2 * k, m, "input", rate * share)
    row(2 * len(inputs), product, "output", rate)
    meta = {
        "family": FAKE,
        "belt_terminals": terminals,
        "params": {"recipe": recipe, "target_rate": rate},
        "rate": rate,
        "fluids": fluids,
        "recipe": recipe,
    }
    return Unit(Layout(ps), ifaces, meta, tuple(groups))


@pytest.fixture
def blue_fake(gd, monkeypatch):
    monkeypatch.setattr(
        ss,
        "gen_chain",
        lambda p, gd_: fake_any_chain(gd_, SHARES[p.recipe], p.recipe, p.target_rate),
    )
    ss.register_capacity(FAKE, lambda u, gd_, rs: {"throughput": u.meta["rate"]})
    yield
    ss.CAPACITY.pop(FAKE, None)


def blue_terrain(gd):
    res = {}
    res.update(paint.to_resources(paint.rectangle(-60, 0, 20, 16, 5000), "iron-ore"))
    res.update(paint.to_resources(paint.rectangle(-60, -40, 16, 16, 5000), "copper-ore"))
    res.update(paint.to_resources(paint.rectangle(-20, -50, 12, 12, 5000), "coal"))
    for w in (Tile(40, 30), Tile(46, 33), Tile(42, 38)):
        res[w] = ("crude-oil", 900000)
    area = (Tile(-130, -110), Tile(110, 100))
    water = {t for t in area_tiles(area) if t.x >= 75}
    terrain = Terrain.from_resources(res, area=area, water=water)
    reach = gd.resources["crude-oil"].resource_patch_search_radius
    pt = {r: patches(terrain, r)[0] for r in ("iron-ore", "copper-ore", "coal")}
    (pt["crude-oil"],) = patches(terrain, "crude-oil", reach)
    return terrain, pt


def blue_spec(pt, rate: float = 0.5) -> ss.StationSpec:
    top = DirectChainParams(
        recipe="chemical-science-pack", belt_inputs=("engine-unit", "advanced-circuit")
    )
    return ss.StationSpec(
        "chemical-science-pack",
        rate,
        pt,
        300,
        chains={"chemical-science-pack": top},
        power="steam",
        water="pump",
    )


def test_blue_station_counts_its_shared_materials(gd):
    _, pt = (None, {r: None for r in ("iron-ore", "copper-ore", "coal", "crude-oil")})
    counts = ss.demand_counts(blue_spec(pt), gd)
    assert counts["petroleum-gas"] == 2  # plastic and sulfur
    assert counts["iron-plate"] == 3  # engines, advanced circuits, the steel row
    assert counts["coal"] == 5  # three burner rows, the plastic, the plant
    assert counts["water"] == 1 and counts["crude-oil"] == 1


def test_blue_station_has_only_the_product_sink_as_a_fixture(gd, blue_fake):
    terrain, pt = blue_terrain(gd)
    plan = ss.station_plan(gd, terrain, blue_spec(pt))
    fixtures = [n for n, u in plan.free if "fixture" in u.meta]
    assert fixtures == ["science.chemical-science-pack"]
    fixed = {u.name: u for u in plan.fixed}
    assert {
        "iron-mine",
        "copper-mine",
        "coal-mine",
        "crude-oil-field",
        "power",
        "water-pump",
    } == set(fixed)
    assert fixed["water-pump"].unit.meta["family"] == wt.FAMILY
    # the pump stands on the shore nearest the field (the sulfur's gas comes from there)
    shore = fixed["water-pump"].world().layout.placements[0].position.floor()
    _, cy = pt["crude-oil"].centroid()
    assert abs(shore.y - cy) < 15 and shore.x == 74
    # one gas port, two links: one pipe network
    gas = [ln for ln in plan.links if ln.label.startswith("petroleum-gas")]
    assert len(gas) == 2 and len({ln.src for ln in gas}) == 1
    # route, contracts, allocation
    row, conn = ss.plan_row("blue", plan, gd)
    assert conn.ok and row["connection"]["violations"] == []
    assert row["allocation"] and all(a["ok"] for a in row["allocation"])
    site = ss.plan_and_connect(plan, gd)[0]
    pred = ss.predict(site, gd, RuntimeState())
    top = next(p for p in row["ports"] if p.get("sink") and p["port"].startswith("science"))
    assert pred[top["port"]] == pytest.approx(0.5)
    # the refinery's port carries what both consumers draw
    (src,) = {str(ln.src) for ln in gas}
    drawn = sum(pred[str(ln.dst)] for ln in gas)
    assert pred[src] == pytest.approx(drawn)
    # plastic 1.5/s x 10 gas, sulfur 0.25/s x 15 gas (the fake shares)
    assert drawn == pytest.approx(0.75 * 2.0 * 10 + 0.5 * 0.5 * 15)
    # judged once, not once per link
    assert [p["port"] for p in row["ports"]].count(src) == 1
    # the plant's own water joins the judged water counters
    inner = ss.plant_fluids(site, gd, RuntimeState())
    load = ss.power_load(site, gd, RuntimeState())["power"]["load_w"]
    assert inner["water"] == pytest.approx(pw.water_per_s(fixed["power"].unit, load))


def test_the_pipe_weight_prices_fluid_links_only(gd):
    from fgen.layout.model import Pose
    from fgen.site.place import LinkEnd, PlaceCosts, link_cost

    u = pipe_unit(gd, "water", role="input", rate=1.0)
    other = pipe_unit(gd, "water", role="output", rate=5.0).interfaces[0]
    ends = [LinkEnd(0, other, False)]
    at = Tile(20, 0)
    one = link_cost(u, at, Pose(), ends, PlaceCosts())
    assert link_cost(u, at, Pose(), ends, PlaceCosts(pipe=2.0)) == pytest.approx(2 * one)
    assert link_cost(u, at, Pose(), ends, PlaceCosts(step=3.0)) == pytest.approx(one)


def test_a_one_stage_item_chain_is_asked_for_by_its_belt_inputs(gd):
    from fgen.gen import direct_chain as dc

    p = DirectChainParams(
        recipe="chemical-science-pack",
        target_rate=0.5,
        machine="assembling-machine-2",
        belt_inputs=("engine-unit", "advanced-circuit"),
    )
    types = dc.plans(p, gd)
    rate = tp.machine_rate(gd, p.recipe, p.machine)
    assert types and all(len(pl.spec.stages) == 1 for pl in types)
    assert all(pl.spec.stages[0].count * pl.periods * rate + 1e-9 >= 0.5 for pl in types)
    with pytest.raises(Infeasible, match="nothing to chain"):
        dc.plans(DirectChainParams(recipe="iron-gear-wheel", target_rate=1.0), gd)


def test_a_boiler_takes_water_by_the_fluids_heat_capacities(gd):
    from fgen.data.schema import parse_energy

    plant = pw.generate(pw.SteamPowerParams(demand_w=1.5e6), gd)
    nb = plant.meta["power"]
    heat = {f: parse_energy(gd.fluids[f].heat_capacity) for f in (nb["water"], nb["steam"])}
    assert nb["water_per_steam"] == pytest.approx(heat[nb["steam"]] / heat[nb["water"]])
    steam = 1e6 * nb["engine_steam_per_s"] / nb["engine_w"]
    assert pw.water_per_s(plant, 1e6) == pytest.approx(steam * nb["water_per_steam"])
