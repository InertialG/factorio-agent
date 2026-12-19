"""plan-phase20: routed shuttle lines (curved rails) -- the search over the measured
rail poses (``data/seed/rails.json``) and the terminals; the game's run is
``scripts/verify_rail_route.py`` (VERIFY §35)."""

from __future__ import annotations

import math

import pytest

from fgen.data.loader import load_seed
from fgen.gen import rail_route as rr
from fgen.gen.base import Infeasible
from fgen.geom import footprint
from fgen.geom.vec import Direction, Tile, Vec2


@pytest.fixture(scope="module")
def gd():
    return load_seed()


def _ends(pl):
    """The two ends of a placed piece, from its measured pose moved to its position."""
    for p in rr.poses():
        d = int(pl.direction)
        if p.name == pl.name and p.direction == d:
            dx, dy = round(pl.position.x - p.position[0]), round(pl.position.y - p.position[1])
            if (pl.position.x - p.position[0]) == dx and (pl.position.y - p.position[1]) == dy:
                return [((q[0] + dx, q[1] + dy), qd) for q, qd in p.ends]
    raise AssertionError(pl)


def _free(r=200):
    return {Tile(x, y) for x in range(-r, r) for y in range(-r, r)}


def test_every_pose_has_two_ends_and_its_tiles(gd):
    assert {p.name for p in rr.poses()} == {
        n for n, e in gd.entities.items() if e.type in footprint.RAIL_TYPES
    }
    for p in rr.poses():
        assert len(p.ends) == 2 and p.tiles
        pos = Vec2(*p.position)
        assert footprint.tiles_of(gd, p.name, pos, Direction(p.direction)) == frozenset(
            Tile(*t) for t in p.tiles
        )


def test_a_route_is_pieces_end_to_end(gd):
    start, goal = ((1, 0), 8), ((40, 61), 4)
    track = rr.route(start, goal, _free())
    at = start
    for pl in track:
        ends = _ends(pl)
        (q, qd), (r, rd) = ends if ends[0][0] == at[0] else ends[::-1]
        assert q == at[0] and qd == (at[1] + 8) % 16  # joins the open end, facing it
        at = (r, rd)
    assert at == goal


def test_an_end_off_the_rail_grid_is_refused_at_once():
    with pytest.raises(Infeasible, match="no rail end"):
        rr.route(((1, 0), 8), ((41, 60), 4), _free())


def test_a_route_keeps_off_taken_tiles(gd):
    free = _free()
    wall = {Tile(x, y) for x in range(-100, 100) for y in (30, 31)}
    track = rr.route(((1, 0), 8), ((1, 80), 8), free - wall)
    for pl in track:
        assert not (pl.tiles(gd) & wall)
    with pytest.raises(Infeasible, match="no track"):
        rr.route(
            ((1, 0), 8),
            ((1, 80), 8),
            free - {Tile(x, y) for x in range(-200, 200) for y in (30, 31)},
        )


def test_terminals_turn_with_their_heading_and_the_line_joins_them(gd):
    p = rr.RouteParams(
        ends=(rr.TerminalSpec((-101, -101), "north", "A"), rr.TerminalSpec((101, 51), "east", "B")),
        load=1,
    )
    u = rr.generate(p, gd, _free())
    n0, nt, n1 = u.meta["parts"]
    assert n0 + nt + n1 == len(u.layout.placements) and nt > 0
    roles = [(i.role, i.material) for i in u.interfaces if i.kind == "item"]
    assert roles == [("output", "iron-ore"), ("input", "iron-ore")]  # end 1 loads
    stops = [pl for pl in u.layout.placements if pl.name == "train-stop"]
    assert [(pl.extra["station"], pl.direction) for pl in stops] == [
        ("A", Direction.N),
        ("B", Direction.E),
    ]
    # the train at the loading end: its lead car by the stop, facing in
    cars = rr.car_positions(p, 1, gd)
    assert cars[0][2] == int(Direction.E) and cars[-1][2] == int(Direction.W)
    assert math.isclose(cars[0][1], 51) and cars[0][0] < 101
    # nothing overlaps but rail pieces (connected pieces may share tiles)
    seen: set[Tile] = set()
    for pl in u.layout.placements:
        if pl.name in ("straight-rail", "curved-rail-a", "curved-rail-b", "half-diagonal-rail"):
            continue
        ts = pl.tiles(gd)
        assert not (ts & seen), pl
        seen |= ts


def test_the_routed_records_split_and_each_station_passes_the_judge(gd):
    from fgen.layout.validate import validate
    from fgen.world import god, rail

    p = rr.RouteParams(
        ends=(
            rr.TerminalSpec((-101, -101), "west", "A", power_to=(-80, -130)),
            rr.TerminalSpec((51, 101), "south", "B"),
        )
    )
    u = rr.generate(p, gd, _free())
    recs = {r.name: r for r in rail.split_routed("x", u, p, sha="s", grids=["g", None])}
    assert set(recs) == {"x.load", "x.unload", "x.line"}
    assert sum(len(r.placements) for r in recs.values()) == len(u.layout.placements)
    assert recs["x.load"].meta["grid"] == "g" and "grid" not in recs["x.unload"].meta
    for name in ("x.load", "x.unload"):
        pu = god.record_unit(recs[name])
        ends = [Tile(*t) for t in recs[name].meta.get("belt_terminals") or []]
        assert validate(pu.unit.layout, gd, pu.unit.interfaces, belt_terminals=ends) == []


def test_a_terminal_chain_keeps_off_taken_tiles_and_a_terminal_on_them_is_refused(gd):
    """World epsilon act 24: the chain's last pole stood on the park plant's boiler."""
    free = _free()
    boiler = {Tile(x, y) for x in range(-22, -17) for y in range(-140, -136)}
    p = rr.RouteParams(
        ends=(
            rr.TerminalSpec((-101, -101), "south", "A", power_to=(-20, -138)),
            rr.TerminalSpec((51, 101), "north", "B"),
        )
    )
    u = rr.generate(p, gd, free - boiler)
    assert not any(pl.tiles(gd) & boiler for pl in u.layout.placements)
    with pytest.raises(Infeasible, match="not free"):
        rr.generate(p, gd, free - {Tile(-101, -101)})
