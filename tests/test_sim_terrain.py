"""M3 (phase 2): terrain read-back from headless Factorio and painted ore."""

from __future__ import annotations

import pytest

from fgen.geom.vec import Direction, Tile
from fgen.sim import lua
from fgen.sim.terrain import RconTerrain
from fgen.terrain import paint
from fgen.terrain.model import area_tiles, patches

pytestmark = pytest.mark.headless

AREA = (Tile(100, 100), Tile(139, 139))  # inside the verified flat field


@pytest.fixture(scope="module")
def rt(server):
    t = RconTerrain(server.rcon)
    t.generate(AREA)
    yield t
    server.rcon.lua_json(lua.clear_area(((90, 90), (150, 150))))
    t.clear_resources(AREA)
    t.set_tiles(area_tiles(AREA), "grass-1")


def test_flat_field_all_buildable(rt):
    snap = rt.snapshot(AREA)
    assert snap.buildable == area_tiles(AREA)
    assert snap.water == frozenset() and snap.occupied == frozenset()
    assert dict(snap.resources) == {}


def test_paint_and_read_back(rt):
    shape = paint.with_hole(paint.rectangle(104, 106, 12, 9, 777), 108, 109, 3, 2)
    shape.update(paint.blob(5, 40, 300, cx=128, cy=128, spread=50))
    res = paint.to_resources(shape, "iron-ore")
    res.update(paint.to_resources(paint.rectangle(120, 102, 3, 3, 55), "copper-ore"))
    assert rt.paint(res) == len(res)
    snap = rt.snapshot(AREA)
    assert dict(snap.resources) == res
    assert snap.buildable == area_tiles(AREA)  # ore tiles are buildable
    assert len(patches(snap, "iron-ore")) == 2
    # repainting replaces instead of stacking
    rt.paint({Tile(104, 106): ("iron-ore", 5)})
    assert rt.resources((Tile(104, 106), Tile(104, 106))) == {Tile(104, 106): ("iron-ore", 5)}
    assert rt.clear_resources(AREA) == len(res)
    assert rt.resources(AREA) == {}


def test_water_and_blocked(rt):
    lake = {Tile(x, y) for x in range(110, 116) for y in range(120, 124)}
    rt.set_tiles(lake, "water")
    deep = {Tile(130, 130), Tile(131, 130)}
    rt.set_tiles(deep, "deepwater")
    snap = rt.snapshot(AREA)
    assert snap.water == frozenset(lake | deep)
    assert snap.buildable == area_tiles(AREA) - lake - deep
    assert not rt.buildable(Tile(111, 121)) and rt.buildable(Tile(109, 121))
    rt.set_tiles(lake | deep, "grass-1")
    assert rt.water(AREA) == frozenset()


def test_occupied(rt, server):
    server.rcon.lua_json(
        lua.create_entities(
            [
                {"name": "steel-chest", "position": [105.5, 105.5]},
                {"name": "stone-furnace", "position": [110, 110]},
            ]
        )
    )
    occ = rt.occupied(AREA)
    assert occ == {Tile(105, 105), Tile(109, 109), Tile(110, 109), Tile(109, 110), Tile(110, 110)}
    assert not rt.buildable(Tile(105, 105))
    snap = rt.snapshot(AREA)
    assert not snap.can_build(Tile(110, 110)) and snap.can_build(Tile(111, 110))
    server.rcon.lua_json(lua.clear_area(((100, 100), (120, 120))))
    assert rt.occupied(AREA) == frozenset()


def test_belt_ends_are_the_tiles_ahead_of_dead_ends(rt, server):
    """Plan-phase15: a belt, an underground exit or a splitter whose flow ends in nothing
    reports the tile ahead (a later route there would take what the end holds); a belt
    flowing into another belt, and an underground entrance, report nothing."""
    east, south = "defines.direction.east", "defines.direction.south"
    put = (
        "S.create_entity{{name='{n}', position={{{x}, {y}}}, direction={d}, force='player'{x_}}}\n"
    )
    code = lua.PRELUDE
    for n, x, y, d, x_ in (
        ("transport-belt", 104.5, 104.5, east, ""),  # flows into the next
        ("transport-belt", 105.5, 104.5, east, ""),  # dead end -> (106, 104)
        ("transport-belt", 104.5, 110.5, south, ""),  # dead end -> (104, 111)
        ("underground-belt", 110.5, 104.5, east, ", type='input'"),  # entrance: nothing
        ("underground-belt", 113.5, 104.5, east, ", type='output'"),  # exit -> (114, 104)
        ("splitter", 120.5, 111.0, east, ""),  # two outputs -> (121, 110), (121, 111)
        ("transport-belt", 121.5, 110.5, east, ""),  # takes the splitter's north output
    ):
        code += put.format(n=n, x=x, y=y, d=d, x_=x_)
    server.rcon.lua(code)
    ends = set(rt.belt_ends(AREA))
    assert ends == {
        (Tile(105, 104), Tile(106, 104)),
        (Tile(104, 110), Tile(104, 111)),
        (Tile(113, 104), Tile(114, 104)),
        (Tile(120, 111), Tile(121, 111)),
        (Tile(121, 110), Tile(122, 110)),
    }
    server.rcon.lua_json(lua.clear_area(((100, 100), (140, 140))))


def test_fluid_ports_are_the_open_connections_of_built_pipes(rt, server, gd):
    """World epsilon, milestone 3: every normal connection of a built pipe, from the
    prototypes at the entity's position and direction (2.1 has no
    ``LuaEntity.fluidbox``); a pipe-to-ground has one normal side (its underground side
    is not a neighbour connection)."""
    west = "defines.direction.west"
    code = lua.PRELUDE
    for n, x, y, extra in (
        ("pipe", 104.5, 104.5, ""),
        ("pipe", 105.5, 104.5, ""),
        ("pipe-to-ground", 110.5, 104.5, f", direction={west}"),
    ):
        code += f"S.create_entity{{name='{n}', position={{{x}, {y}}}, force='player'{extra}}}\n"
    server.rcon.lua(code)
    got = rt.fluid_ports(AREA, gd)
    N, E, S, W = Direction.N, Direction.E, Direction.S, Direction.W
    pipes = {(Tile(104, 104), d) for d in (N, S, W)} | {(Tile(105, 104), d) for d in (N, E, S)}
    p2g = {k for k in got if k[0] == Tile(110, 104)}
    assert pipes <= set(got) and (Tile(104, 104), E) in got  # faces its neighbour: kept
    assert p2g == {(Tile(110, 104), W)}, p2g  # its normal side is where it points
    assert set(got) - pipes - p2g == {(Tile(104, 104), E), (Tile(105, 104), W)}
    server.rcon.lua_json(lua.clear_area(((100, 100), (140, 140))))
