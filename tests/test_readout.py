"""plan-phase18 §1.1: the belt readout of a routed site (measures only)."""

from __future__ import annotations

from types import SimpleNamespace

from fgen.geom.vec import Direction, Tile
from fgen.route.connect import connect
from fgen.sim import harness as hs
from fgen.site import readout
from fgen.site.model import Site, link
from fgen.site.place import place_port

from .route_helpers import flat

E, S = Direction.E, Direction.S


def _routed(gd, dst: Tile, d: Direction, blocked=()):
    terrain = flat(-5, -5, 40, 40, blocked=blocked)
    units = [
        place_port("src", hs.source_unit(gd, "iron-plate"), 0, Tile(0, 0), E),
        place_port("snk", hs.sink_unit(gd, "iron-plate"), 0, dst, d),
    ]
    site = Site(terrain, units, [link(("src", 0), ("snk", 0))])
    conn = connect(site, gd)
    assert conn.violations == []
    return SimpleNamespace(units=site.units, links=site.links, conn=conn)


def test_a_straight_link_reads_detour_one_and_no_turns(gd):
    (row,) = readout.link_rows(_routed(gd, Tile(20, 0), E), gd)
    assert row.material == "iron-plate" and row.manhattan == 20
    assert row.path == 19 and row.detour == 1.0
    assert (row.turns, row.undergrounds, row.crossings, row.beside) == (0, 0, 0, 0)


def test_an_l_shaped_link_turns_once(gd):
    (row,) = readout.link_rows(_routed(gd, Tile(15, 12), S), gd)
    assert row.manhattan == 27 and row.turns == 1 and row.detour == 1.0
    s = readout.summary([row])
    assert s["short"]["links"] == 1 and s["long"]["links"] == 0
    assert s["all"]["turns"] == 1 and s["all"]["detour"] == 1.0
