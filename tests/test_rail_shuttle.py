"""plan-phase16 milestone 2: the straight shuttle line's geometry, from the seed."""

from __future__ import annotations

import itertools
import math

import pytest

from fgen.data.loader import load_seed
from fgen.gen import rail_shuttle as rs
from fgen.gen.base import Infeasible
from fgen.geom import inserter as ins
from fgen.geom.vec import Tile


@pytest.fixture(scope="module")
def gd():
    return load_seed()


def test_cars_couple_a_pitch_apart_behind_each_stop(gd):
    p = rs.ShuttleParams(x=-49, north=107, south=195)
    step = rs.pitch(gd)
    w = gd.entities[rs.WAGON]
    assert step == w.joint_distance + w.connection_distance
    north, south = rs.car_centres(p, gd, "north"), rs.car_centres(p, gd, "south")
    assert len(north) == p.wagons + 2
    assert all(b - a == step for a, b in itertools.pairwise(north))
    assert all(a - b == step for a, b in itertools.pairwise(south))
    lead = gd.entities[rs.LOCO].selection_box[1][1]
    assert north[0] - p.north == lead and p.south - south[0] == lead


def test_every_inserter_moves_between_the_belt_and_a_wagon(gd):
    p = rs.ShuttleParams(x=-75, north=41, south=275, load="south")
    u = rs.generate(p, gd)
    belts = {pl.position.floor() for pl in u.layout.placements if pl.name == p.belt}
    for end in ("north", "south"):
        rows = set(rs.wagon_rows(p, gd, end))
        assert len(rows) == p.wagons * (rs.pitch(gd) - 1)
        for pl in u.layout.placements:
            if pl.name != p.inserter or pl.position.floor().y not in rows:
                continue
            got = ins.pickup_tile(gd, p.inserter, pl.position, pl.direction)
            put = ins.drop_tile(gd, p.inserter, pl.position, pl.direction)
            wagon = Tile(p.x, pl.position.floor().y)
            if end == p.load:
                assert got in belts and put == wagon
            else:
                assert got == wagon and put in belts
    assert sum(pl.name == p.inserter for pl in u.layout.placements) == 2 * p.wagons * (
        rs.pitch(gd) - 1
    )


def test_ports_stops_and_nothing_overlaps(gd):
    p = rs.ShuttleParams(x=-75, north=41, south=275, power_to=(-40, 30))
    u = rs.generate(p, gd)
    seen: set[Tile] = set()
    for pl in u.layout.placements:
        ts = pl.tiles(gd)
        assert not (ts & seen), pl
        seen |= ts
    stops = [pl for pl in u.layout.placements if pl.name == rs.STOP]
    assert {pl.extra["station"] for pl in stops} == set(p.names)
    roles = [(i.role, i.material) for i in u.interfaces if i.kind == "item"]
    assert roles == [("output", "iron-ore"), ("input", "iron-ore")]  # north unloads
    power = next(i for i in u.interfaces if i.kind == "power")
    reach = gd.entities[p.pole].maximum_wire_distance
    assert math.hypot(power.tile.x - (-40), power.tile.y - 30) <= reach


def test_refuses_even_centres_and_short_lines(gd):
    with pytest.raises(Infeasible, match="odd"):
        rs.generate(rs.ShuttleParams(x=-74, north=41, south=275), gd)
    with pytest.raises(Infeasible, match="shorter"):
        rs.generate(rs.ShuttleParams(x=-75, north=41, south=61), gd)


def test_the_line_records_rebuild_as_fixed_ends(gd):
    """World epsilon 007 / 008: a later station's router wants every item port's space,
    and a station at either end chains its poles from that end, not from the base."""
    from fgen.world import god, rail

    p = rs.ShuttleParams(x=-75, north=41, south=279, power_to=(-35, 66))
    u = rs.generate(p, gd)
    recs = {r.name: r for r in rail.split_records("rail", u, p, gd, sha="x", grid="plant.power")}
    assert set(recs) == {"rail.load", "rail.unload", "rail.line"}
    n = sum(len(r.placements) for r in recs.values())
    assert n == len(u.layout.placements)  # every entity in exactly one record
    for name, role, end_y in (("rail.load", "input", p.south), ("rail.unload", "output", p.north)):
        pu = god.record_unit(recs[name])
        (item,) = [i for i in pu.unit.interfaces if i.kind == "item"]
        (power,) = [i for i in pu.unit.interfaces if i.kind == "power"]
        assert item.role == role and item.space is not None
        assert abs(power.tile.y - item.tile.y) <= p.pole_step  # the pole by its own end
        assert abs(item.tile.y - end_y) < abs(item.tile.y - (p.north + p.south - end_y))
    assert not recs["rail.line"].meta.get("ports")
    # each station passes the judge on its own record (world epsilon 009)
    from fgen.geom.vec import Tile as T
    from fgen.layout.validate import validate

    for name in ("rail.load", "rail.unload"):
        pu = god.record_unit(recs[name])
        ends = [T(*t) for t in recs[name].meta.get("belt_terminals") or []]
        assert validate(pu.unit.layout, gd, pu.unit.interfaces, belt_terminals=ends) == []


def test_an_east_west_line_is_the_north_south_one_turned(gd):
    """World epsilon's areas are not on one column (2026-11-12): an east-west line is
    the same line in a frame, turned a quarter clockwise; its records still split into
    the two stations and the track, and each station passes the judge."""
    from fgen.geom.vec import Direction
    from fgen.geom.vec import Tile as T
    from fgen.layout.validate import validate
    from fgen.world import god, rail

    p = rs.frame_params(y=-201, west=-41, east=201, load="east", power_to=(-30, -160))
    assert (p.x, p.north, p.south, p.load) == (-201, -201, 41, "north")
    u = rs.generate(p, gd)
    rails = [pl for pl in u.layout.placements if pl.name == rs.RAIL]
    assert {pl.direction for pl in rails} == {Direction.E}
    assert {pl.position.y for pl in rails} == {-201}
    xs = [pl.position.x for pl in rails]
    assert min(xs) < -41 and max(xs) > 201
    seen: set[Tile] = set()
    for pl in u.layout.placements:
        ts = pl.tiles(gd)
        assert not (ts & seen), pl
        seen |= ts
    # the loading end is the east one: its port is east of the unloading end's
    (out,) = [i for i in u.interfaces if i.kind == "item" and i.role == "output"]
    (inp,) = [i for i in u.interfaces if i.kind == "item" and i.role == "input"]
    assert inp.tile.x > out.tile.x
    power = next(i for i in u.interfaces if i.kind == "power")
    reach = gd.entities[p.pole].maximum_wire_distance
    assert math.hypot(power.tile.x + 30, power.tile.y + 160) <= reach
    assert rail._world_tile(p.power_to, p) == Tile(-30, -160)
    recs = {r.name: r for r in rail.split_records("ew", u, p, gd, sha="x")}
    assert sum(len(r.placements) for r in recs.values()) == len(u.layout.placements)
    for name in ("ew.load", "ew.unload"):
        pu = god.record_unit(recs[name])
        ends = [T(*t) for t in recs[name].meta.get("belt_terminals") or []]
        assert validate(pu.unit.layout, gd, pu.unit.interfaces, belt_terminals=ends) == []
    assert rail._parts(u.layout)[0]  # the strip by rows
    assert len(rail._parts(u.layout)) == 2  # and the chain to the grid off it


def test_a_north_south_line_is_unchanged_by_the_axis(gd):
    p = rs.ShuttleParams(x=-75, north=41, south=275)
    assert rs.generate(p, gd).layout.placements == rs.generate_frame(p, gd).layout.placements
    assert "axis" not in rs.generate(p, gd).meta["params"]
