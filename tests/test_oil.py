"""Plan-phase10 task 10B: the oil chain in a site (no server).

Refinery ports (observed on 2.1.23, docs/experiments/10-oil.md §0), oil fields on
hand-written terrain, the supplier rule for fluids, pipe routing across belts.
"""

from __future__ import annotations

from fractions import Fraction

import pytest

from fgen.gen import oil_field as of
from fgen.gen import site_sweep as ss
from fgen.gen.direct_chain import DirectChainParams, tree
from fgen.geom import fluid
from fgen.geom.vec import Direction, Tile, Vec2
from fgen.layout.model import PlacedUnit
from fgen.layout.validate import validate_unit
from fgen.route.connect import connect
from fgen.sim import harness as hs
from fgen.site import decide
from fgen.site.model import Site, link
from fgen.site.place import place_port
from fgen.terrain.model import Terrain, clusters, patches

from .route_helpers import flat

N, E, S, W = Direction.N, Direction.E, Direction.S, Direction.W

# oil-refinery, basic-oil-processing: the tile outside the crude-oil and the
# petroleum-gas connection, relative to the refinery's centre, per (direction, mirror)
# (a pipe on every ring tile, ``get_fluid_box_neighbours`` + ``get_fluid_box_filter``)
OBSERVED_BASIC = {
    (N, False): ((1, 3), (2, -3)),
    (N, True): ((-1, 3), (-2, -3)),
    (E, False): ((-3, 1), (3, 2)),
    (E, True): ((-3, -1), (3, -2)),
    (S, False): ((-1, -3), (-2, 3)),
    (S, True): ((1, -3), (2, 3)),
    (W, False): ((3, -1), (-3, -2)),
    (W, True): ((3, 1), (-3, 2)),
}
# advanced-oil-processing (no fluidbox_index: in order), north, not mirrored
OBSERVED_ADVANCED_N = {
    "water": (-1, 3),
    "crude-oil": (1, 3),
    "heavy-oil": (-2, -3),
    "light-oil": (0, -3),
    "petroleum-gas": (2, -3),
}


@pytest.mark.parametrize("pose", sorted(OBSERVED_BASIC))
def test_basic_oil_processing_uses_the_named_boxes(gd, pose) -> None:
    d, mir = pose
    pts = fluid.machine_ports(gd, "oil-refinery", Vec2(0.5, 0.5), d, "basic-oil-processing", mir)
    used = {pt.fluid: (pt.outside.x, pt.outside.y) for pt in pts if pt.fluid is not None}
    assert used == dict(zip(("crude-oil", "petroleum-gas"), OBSERVED_BASIC[pose], strict=True))
    assert sum(1 for pt in pts if pt.fluid is None) == 3  # the other three idle


def test_advanced_oil_processing_follows_the_order_rule(gd) -> None:
    pts = fluid.machine_ports(gd, "oil-refinery", Vec2(0.5, 0.5), N, "advanced-oil-processing")
    assert {pt.fluid: (pt.outside.x, pt.outside.y) for pt in pts} == OBSERVED_ADVANCED_N


def test_fluid_recipes_are_never_chain_intermediates(gd) -> None:
    # light-oil-cracking makes petroleum gas, sulfur makes sulfur on the chemical plant:
    # the phase-5a chains must not pull them into their periods (fluid_chain unchanged)
    cp = "chemical-plant"
    assert tree(DirectChainParams(recipe="plastic-bar", machine=cp), gd) == []
    assert tree(DirectChainParams(recipe="sulfuric-acid", machine=cp), gd) == []


def test_clusters_join_wells_within_the_search_radius(gd) -> None:
    reach = gd.resource("crude-oil").resource_patch_search_radius
    assert reach == 12 and gd.resource("iron-ore").resource_patch_search_radius is None
    wells = [Tile(0, 0), Tile(5, 3), Tile(17, 3), Tile(40, 40)]
    groups = clusters(wells, reach)
    assert [len(g) for g in groups] == [3, 1]
    t = Terrain.from_resources({w: ("crude-oil", 300000) for w in wells})
    assert [len(p.tiles) for p in patches(t, "crude-oil", reach)] == [3, 1]
    assert [len(p.tiles) for p in patches(t, "crude-oil")] == [1, 1, 1, 1]  # 4-connected


def test_well_rate_and_depletion_from_the_data(gd) -> None:
    r, e = gd.resource("crude-oil"), gd.entity("pumpjack")
    per = e.mining_speed / r.mining_time * r.results[0][1]
    assert of.well_rate(gd, "pumpjack", "crude-oil", r.normal) == pytest.approx(per)
    assert of.well_rate(gd, "pumpjack", "crude-oil", 1) == pytest.approx(per * r.minimum / r.normal)
    lost = e.mining_speed / r.mining_time * r.infinite_depletion_amount * 100
    assert of.amount_after(gd, "pumpjack", "crude-oil", 500000, 100) == 500000 - lost


def _field(amounts: dict[Tile, int]) -> tuple[Terrain, object]:
    t = Terrain.from_resources({w: ("crude-oil", a) for w, a in amounts.items()}, margin=16)
    (p,) = patches(t, "crude-oil", 12)
    return t, p


def test_oil_field_merges_its_pumpjacks_into_one_port(gd) -> None:
    t, p = _field({Tile(0, 0): 600000, Tile(6, 2): 300000, Tile(2, 8): 450000})
    u = of.generate(of.OilFieldParams(), gd, p, t)
    assert validate_unit(u, gd, t.resources) == []
    jacks = [q for q in u.layout.placements if q.name == "pumpjack"]
    assert len(jacks) == 3
    (out,) = [i for i in u.interfaces if i.kind == "fluid"]
    want = sum(of.well_rate(gd, "pumpjack", "crude-oil", a) for a in p.amounts.values())
    assert out.material == "crude-oil" and out.rate == pytest.approx(want)
    assert out.segment_extent and out.buffer_items
    # one network: every pumpjack's output faces a pipe of the unit
    pipes = {
        q.position.floor() for q in u.layout.placements if q.name in ("pipe", "pipe-to-ground")
    }
    for j in jacks:
        ((ct, cd),) = fluid.connection_points(gd, "pumpjack", j.position, j.direction)
        assert ct.neighbor(cd) in pipes


def test_oil_field_takes_the_best_wells_up_to_the_cap(gd) -> None:
    t, p = _field({Tile(0, 0): 600000, Tile(6, 2): 300000, Tile(2, 8): 450000})
    one = of.well_rate(gd, "pumpjack", "crude-oil", 600000)
    u = of.generate(of.OilFieldParams(max_rate=one * 0.9), gd, p, t)
    assert u.meta["anchor"]["drills"] == 1
    assert u.meta["anchor"]["wells"][0]["tile"] == [0, 0]
    with pytest.raises(of.Infeasible, match="wanted"):
        of.generate(of.OilFieldParams(max_rate=100.0), gd, p, t)


def test_oil_field_skips_a_well_another_station_pumps(gd) -> None:
    t, p = _field({Tile(0, 0): 600000, Tile(6, 2): 300000, Tile(2, 8): 450000})
    one = of.well_rate(gd, "pumpjack", "crude-oil", 600000)
    jack = of._ptiles(gd, of.OilFieldParams(), Tile(0, 0))
    taken = Terrain.from_resources(t.resources, margin=16, occupied=jack)
    u = of.generate(of.OilFieldParams(max_rate=one * 0.9), gd, p, taken)
    assert u.meta["anchor"]["wells"][0]["tile"] == [2, 8]


def test_oil_field_drops_a_well_boxed_in_by_another_station(gd) -> None:
    amounts = {Tile(0, 0): 900000, Tile(40, 0): 300000, Tile(40, 6): 300000}
    t = Terrain.from_resources({w: ("crude-oil", a) for w, a in amounts.items()}, margin=16)
    (p,) = patches(t, "crude-oil", 50)
    # a wall of other buildings around the best well, wider than an underground pipe
    jack = of._ptiles(gd, of.OilFieldParams(), Tile(0, 0))
    wall = {Tile(x, y) for x in range(-14, 15) for y in range(-14, 15) if Tile(x, y) not in jack}
    boxed = Terrain.from_resources(t.resources, margin=16, occupied=wall)
    u = of.generate(of.OilFieldParams(), gd, p, boxed)
    assert validate_unit(u, gd, boxed.resources) == []
    assert sorted(w["tile"] for w in u.meta["anchor"]["wells"]) == [[40, 0], [40, 6]]


def test_supplier_family_reads_fluids_off_the_data(gd) -> None:
    _, p = _field({Tile(0, 0): 600000})
    pats = {"crude-oil": p}
    assert ss.supplier_family(gd, "plastic-bar", pats) == (ss.CHAIN, "plastic-bar")
    assert ss.supplier_family(gd, "petroleum-gas", pats) == (ss.CHAIN, "basic-oil-processing")
    assert ss.supplier_family(gd, "crude-oil", pats) == (ss.FIELD, "crude-oil")
    assert ss.supplier_family(gd, "crude-oil", {}) is None  # no field: a fixture
    assert ss.chain_machine(gd, "plastic-bar", "assembling-machine-1") == "chemical-plant"
    assert ss.chain_machine(gd, "basic-oil-processing", "assembling-machine-1") == "oil-refinery"
    # the old rules come first: plates from rows, circuits from the default machine
    assert ss.supplier_family(gd, "iron-plate", {})[0] == ss.ROW
    assert ss.supplier_family(gd, "electronic-circuit", {}) == (ss.CHAIN, "electronic-circuit")


def test_ore_demand_counts_crude_oil(gd) -> None:
    d = decide.ore_demand(gd, "plastic-bar", 1.0, ("crude-oil",))
    # 1 bar/s = 1/2 craft x 20 gas = 10 gas/s; 45 gas per 100 crude
    assert d == {"crude-oil": Fraction(10) * Fraction(100, 45)}
    # red science draws no oil, and the ore it draws is unchanged by the fluid rules
    assert "crude-oil" not in decide.ore_demand(gd, "automation-science-pack", 1.0, ("crude-oil",))


def test_candidates_are_fields_for_oil(gd) -> None:
    t, _ = _field({Tile(0, 0): 600000, Tile(6, 2): 300000})
    reach, least = decide.patch_rule(gd, "crude-oil")
    assert (reach, least) == (12, 1)
    assert [len(c.tiles) for c in decide.candidates(t, "crude-oil", least, reach)] == [2]
    assert decide.DEFAULT.choose(t, "crude-oil", gd=gd) is not None
    assert decide.patch_rule(gd, "iron-ore") == (None, decide.MIN_TILES)


def test_pipe_crosses_a_belt_and_poles_coexist(gd) -> None:
    """A water link and an iron-ore belt link cross at right angles: one of them goes
    under the other (pipe-to-ground or underground belt), the site validates."""
    terrain = flat(-5, -15, 30, 15)
    units = [
        PlacedUnit("src", hs.fluid_source_unit(gd, "water"), Tile(0, 0)),
        place_port("tank", hs.fluid_sink_unit(gd, "water"), 0, Tile(20, 0), W),
        place_port("ore", hs.source_unit(gd, "iron-ore"), 0, Tile(10, -8), S),
        place_port("bin", hs.sink_unit(gd, "iron-ore"), 0, Tile(10, 8), S),
    ]
    site = Site(terrain, units, [link(("src", 0), ("tank", 0)), link(("ore", 0), ("bin", 0))])
    conn = connect(site, gd)
    assert conn.violations == []
    names = {p.name for p in conn.layout.placements}
    assert "pipe-to-ground" in names or "underground-belt" in names
    kinds = {r.kind for r in conn.routes}
    assert kinds == {"item", "fluid"}


def test_fluid_min_rate_is_a_contract_check(gd) -> None:
    from dataclasses import replace

    from fgen.layout.model import MinRate

    t, p = _field({Tile(0, 0): 300000})
    t = Terrain.from_resources(t.resources, area=(Tile(-20, -20), Tile(30, 30)))
    field = of.generate(of.OilFieldParams(), gd, p, t)
    have = field.interfaces[0].rate
    for want, ok in ((have / 2, True), (have * 2, False)):
        tank = hs.fluid_sink_unit(gd, "crude-oil")
        tank = replace(tank, interfaces=[replace(tank.interfaces[0], requires=(MinRate(want),))])
        out = field.interfaces[0]
        units = [
            PlacedUnit("field", field),
            place_port(
                "tank", tank, 0, out.tile.neighbor(out.direction, 8), out.direction.opposite
            ),
        ]
        conn = connect(Site(t, units, [link(("field", 0), ("tank", 0))]), gd)
        (check,) = [c for c in conn.checks if c["predicate"].startswith("MinRate")]
        assert check["ok"] is ok
