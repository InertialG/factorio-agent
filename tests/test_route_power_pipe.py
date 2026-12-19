"""M3 (phase 3a): pole chains and pipe routing on hand-written terrain (no server)."""

from __future__ import annotations

import pytest

from fgen.gen.smelting_row import SmeltingRowParams
from fgen.gen.smelting_row import generate as gen_smelting
from fgen.geom import pole
from fgen.geom.vec import Direction, Tile
from fgen.layout.model import Interface, Layout, PlacedUnit, Placement, RateProfile, Unit
from fgen.route.belt import RouteError
from fgen.route.connect import connect
from fgen.route.power import mst
from fgen.sim import harness as hs
from fgen.site.model import Site, link
from fgen.site.place import place_port

from .route_helpers import flat, rect

E, S, W, N = Direction.E, Direction.S, Direction.W, Direction.N


def _poles(gd, layout):
    return [p for p in layout.placements if gd.entity(p.name).type == "electric-pole"]


def test_mst_is_spanning():
    from fgen.geom.vec import Vec2

    pts = [Vec2(0, 0), Vec2(10, 0), Vec2(0, 10), Vec2(30, 30)]
    edges = mst(pts)
    assert len(edges) == 3 and (0, 1) in edges and (0, 2) in edges


def test_pole_chain_across_a_lake_joins_three_units(gd):
    row = gen_smelting(SmeltingRowParams(target_rate=2.5), gd)
    lake = rect(-10, 12, 60, 24)  # wires cross water, poles cannot stand on it
    terrain = flat(-30, -20, 70, 60, water=lake)
    power = hs.power_unit(gd)
    site = Site(
        terrain,
        [
            PlacedUnit("a", row, Tile(0, 0)),
            PlacedUnit("b", row, Tile(0, 40)),
            PlacedUnit("pw", power, Tile(-20, 30)),
        ],
    )
    conn = connect(site, gd)
    assert not [v for v in conn.violations if v.code.startswith("power.")]
    chain = _poles(gd, conn.layout)
    assert chain and not (conn.layout.tiles(gd) & lake)
    # every chain pole is in reach of some other pole: the whole site is one network
    allp = [(p.name, p.position) for p in _poles(gd, conn.site_layout(site))]
    assert len(pole.copper_tree(gd, allp)) == len(allp) - 1
    assert [r.kind for r in conn.routes] == ["power", "power"]


def test_pole_chain_unreachable_island(gd):
    power = hs.power_unit(gd)
    row = gen_smelting(SmeltingRowParams(target_rate=2.5), gd)
    reach = pole.wire_distance(gd, "small-electric-pole", "small-electric-pole")
    w = int(reach) + 4
    moat = rect(-w - 4, -w - 4, w + 4, w + 4) - rect(-3, -3, 3, 3)
    terrain = flat(-40, -40, 80, 40, water=moat)
    site = Site(terrain, [PlacedUnit("pw", power, Tile(-1, -1)), PlacedUnit("a", row, Tile(20, 0))])
    with pytest.raises(RouteError, match="no pole chain"):
        connect(site, gd)


def test_pole_chain_goes_round_a_lake_wider_than_its_first_box(gd):
    """World epsilon, milestone 3: between the oil field and the plant a lake reached
    further than three wire reaches past both ends; the chain was searched only inside
    that box and gave up on the shore. It now widens the box when the first one fails."""
    power = hs.power_unit(gd)
    row = gen_smelting(SmeltingRowParams(target_rate=2.5), gd)
    reach = pole.wire_distance(gd, "small-electric-pole", "small-electric-pole")
    # a wall of water across, open only far to the west -- past 3 reaches of both ends
    gap = -int(6 * reach)
    wall = rect(gap + 4, 14, 70, 30)
    terrain = flat(gap - 10, -20, 70, 60, water=wall)
    site = Site(terrain, [PlacedUnit("pw", power, Tile(10, 0)), PlacedUnit("a", row, Tile(10, 40))])
    conn = connect(site, gd)
    assert not [v for v in conn.violations if v.code.startswith("power.")]
    chain = _poles(gd, conn.layout)
    assert min(p.position.x for p in chain) < gap + 4  # round the end of the wall
    assert not (conn.layout.tiles(gd) & wall)


def _fluid_site(gd, terrain, gap_at=10, foreign=None):
    src = hs.fluid_source_unit(gd, "water")
    snk = hs.fluid_sink_unit(gd, "water")
    units = [
        PlacedUnit("src", src, Tile(0, 0)),
        place_port("tank", snk, 0, Tile(2 * gap_at, 0), W),
    ]
    if foreign is not None:
        units.append(foreign)
    return Site(terrain, units, [link(("src", 0), ("tank", 0))])


def test_pipe_keeps_away_from_a_built_pipe_the_snapshot_saw(gd):
    """World epsilon, milestone 3: the sulfur station's water pipe ran beside the
    plastic outpost's crude pipe and flooded it. The built pipe is no unit of this site,
    only occupied tiles in the snapshot -- now with its open fluid connections
    (``Terrain.fluid_ports``), which no new pipe may face."""
    from dataclasses import replace

    built = {Tile(x, 1) for x in range(3, 15)}  # a crude pipe along y = 1
    ports = {(t, N): "crude-oil" for t in built}  # each faces the line y = 0
    terrain = replace(flat(-5, -15, 30, 15), occupied=frozenset(built), fluid_ports=ports)
    conn = connect(_fluid_site(gd, terrain), gd)
    for p in conn.layout.placements:
        if p.name == "pipe":
            assert p.position.floor().neighbor(S) not in built, p
    # the same ground without the ports: the straight line along y = 0 is taken
    plain = connect(_fluid_site(gd, replace(terrain, fluid_ports={})), gd)
    assert any(
        p.name == "pipe" and p.position.floor().neighbor(S) in built
        for p in plain.layout.placements
    )


def test_pipe_with_underground_over_water(gd):
    strip = rect(8, -30, 10, 30)  # 3 wide, edge to edge: only pipe-to-ground crosses
    site = _fluid_site(gd, flat(-5, -30, 30, 30, water=strip))
    conn = connect(site, gd)
    assert conn.violations == []
    (r,) = conn.routes
    p2g = [p for p in r.placements if p.name == "pipe-to-ground"]
    assert len(p2g) == 2
    a, b = sorted(p2g, key=lambda p: p.position.x)
    assert a.direction == W and b.direction == E  # normal connections face the path
    assert not conn.layout.tiles(gd) & strip
    assert r.fluid == "water" and all(f == "water" for f in conn.route_fluids().values())


def test_pipe_too_wide_gap(gd):
    reach = int(gd.entity("pipe-to-ground").max_underground_distance)
    strip = rect(6, -30, 6 + reach, 30)  # reach tiles wide: the exit would need offset reach+1
    site = _fluid_site(gd, flat(-5, -30, 40, 30, water=strip), gap_at=15)
    with pytest.raises(RouteError, match="no pipe path"):
        connect(site, gd)


def test_pipe_keeps_away_from_foreign_fluid(gd):
    # a crude-oil pipe right next to the straight line between source and tank
    oil = Unit(
        Layout([Placement("pipe", Tile(x, 1).center()) for x in range(3, 15)]),
        [],
        {"fluids": {k: "crude-oil" for k in range(12)}},
    )
    site = _fluid_site(gd, flat(-5, -15, 30, 15), foreign=PlacedUnit("oil", oil))
    conn = connect(site, gd)
    assert not [v for v in conn.violations if v.code == "fluid.unintended_adjacency"]
    oil_tiles = {Tile(x, 1) for x in range(3, 15)}
    for p in conn.layout.placements:
        if p.name == "pipe":
            t = p.position.floor()
            assert all(t.neighbor(d) not in oil_tiles for d in (N, E, S, W)), t
    # and the validator does flag a pipe that touches it
    bad = Layout([*conn.site_layout(site).placements, Placement("pipe", Tile(3, 0).center())])
    from fgen.layout.validate import validate

    fl = site.fluids()
    n = len(site.merged().placements)
    fl.update({n + k: f for k, f in conn.route_fluids().items()})
    fl[len(bad.placements) - 1] = "water"
    assert any(v.code == "fluid.unintended_adjacency" for v in validate(bad, gd, fluids=fl))


def test_pipe_port_connects_on_every_side_of_a_plain_pipe(gd):
    # plan-phase13 round 3, intervention 3: the oil field's stub pipe faces N by contract
    # but the refinery's crude input pipe stands two tiles east of it. A plain pipe
    # connects all round, so the link is the one pipe between them -- the router used to
    # call the stub's east side a foreign port and refuse the gap tile.
    stub = Unit(
        Layout([Placement("pipe", Tile(0, 0).center())]),
        [
            Interface(
                "fluid",
                "water",
                Tile(0, 0),
                N,
                None,
                None,
                "output",
                [],
                rate_profile=RateProfile.on_demand(),
                entity="pipe",
                segment_extent=1,
            )
        ],
        {"fluids": {0: "water"}},
    )
    sink = Unit(
        Layout([Placement("pipe", Tile(0, 0).center())]),
        [
            Interface(
                "fluid",
                "water",
                Tile(0, 0),
                W,
                None,
                None,
                "input",
                [],
                rate_profile=RateProfile.on_demand(),
                entity="pipe",
                segment_extent=1,
            )
        ],
        {"fluids": {0: "water"}},
    )
    site = Site(
        flat(-10, -10, 10, 10),
        [PlacedUnit("field", stub, Tile(0, 0)), PlacedUnit("refinery", sink, Tile(2, 0))],
        [link(("field", 0), ("refinery", 0))],
    )
    conn = connect(site, gd)
    assert conn.violations == []
    (r,) = conn.routes
    assert [(p.name, p.position.floor()) for p in r.placements] == [("pipe", Tile(1, 0))]
