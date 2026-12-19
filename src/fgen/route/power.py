"""Pole chains joining every power interface of a site (plan-phase3a §3.4).

Each power interface is a pole of its unit (``Interface.tile`` = the pole's tile,
``Interface.entity`` = the pole). The
interfaces are joined by a Euclidean minimum spanning tree (Kruskal); each tree edge
already in wire reach needs nothing, otherwise a chain of poles is searched with A*
over free tiles, one hop = one pole, a hop never longer than the wire reach of the two
poles it joins (``geom.pole.wire_reaches``: the smaller ``maximum_wire_distance``).
Wires cross anything (water, cliffs, belts), so the chain only needs free tiles to
stand on; it detours around blocked areas by itself. The chain pole is ``pole_name``
or, per edge, the endpoint pole with the shorter reach.
"""

from __future__ import annotations

import math
from typing import Any

from fgen.data.schema import GameData
from fgen.geom import footprint, pole
from fgen.geom.vec import Direction, Tile, Vec2
from fgen.layout.model import Placement
from fgen.route.astar import NoPath, astar
from fgen.route.belt import RouteError
from fgen.route.grid import RouteGrid

_EPS = 1e-9


def power_poles(site: Any, gd: GameData) -> list[tuple[str, str, Vec2]]:
    """(endpoint label, pole name, centre) of every power interface in the site, from the
    contract: ``entity`` is the pole, ``tile`` its tile (``position.floor()``)."""
    out = []
    for ep, i in site.interfaces():
        if i.kind != "power":
            continue
        if i.entity is None or gd.entity(i.entity).type != "electric-pole":
            raise RouteError(str(ep), f"power interface {i.tile} names no electric pole")
        centre = i.position
        if centre is None:
            centre = footprint.center_at_tile(gd, i.entity, i.tile)
        out.append((str(ep), i.entity, centre))
    return out


def mst(points: list[Vec2]) -> list[tuple[int, int]]:
    edges = sorted(
        (points[a].distance(points[b]), a, b)
        for a in range(len(points))
        for b in range(a + 1, len(points))
    )
    parent = list(range(len(points)))

    def find(k: int) -> int:
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    out = []
    for _, a, b in edges:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb
            out.append((a, b))
    return out


def chain(
    grid: RouteGrid,
    name: str,
    a: tuple[str, Vec2],
    b: tuple[str, Vec2],
    label: str,
) -> list[Placement]:
    """Poles of type ``name`` from pole ``a`` to pole ``b`` (both already built)."""
    gd = grid.gd
    if pole.wire_reaches(gd, a[0], a[1], b[0], b[1]):
        return []
    reach = pole.wire_distance(gd, name, name)
    end_reach = pole.wire_distance(gd, name, b[0])
    pw, ph = footprint.size(gd, name)
    ra = math.ceil(reach) + 1
    # the search box: the two ends' box widened by a few wire reaches; when that is not
    # enough (world epsilon, milestone 3: a lake wider than the box between the oil
    # field and the plant), wider, and last the whole grid with the link budget -- a
    # chain the first box finds is found the same way as before
    last: NoPath | None = None
    for widen, budget in ((3, 20_000), (12, 200_000), (None, grid.costs.max_expansions)):
        try:
            path = _search(grid, name, a, b, reach, end_reach, ra, (pw, ph), widen, budget)
        except NoPath as exc:
            last = exc
            continue
        return [Placement(name, c) for c in path.actions]
    assert last is not None
    where = last.closest[1].floor() if last.closest else None
    raise RouteError(label, f"no pole chain ({last.reason or 'unreachable'})", where) from None


def _search(
    grid: RouteGrid,
    name: str,
    a: tuple[str, Vec2],
    b: tuple[str, Vec2],
    reach: float,
    end_reach: float,
    ra: int,
    size: tuple[int, int],
    widen: float | None,
    budget: int,
):  # -> astar Path
    """One A* over pole positions inside the ends' box widened by ``widen`` wire reaches
    (None: the grid's bounds) with ``budget`` expansions."""
    gd = grid.gd
    pw, ph = size
    if widen is None:
        lo, hi = grid.bounds
        lo_x, lo_y, hi_x, hi_y = lo.x, lo.y, hi.x + 1, hi.y + 1
    else:
        lo_x = min(a[1].x, b[1].x) - widen * reach
        hi_x = max(a[1].x, b[1].x) + widen * reach
        lo_y = min(a[1].y, b[1].y) - widen * reach
        hi_y = max(a[1].y, b[1].y) + widen * reach

    memo: dict[Tile, Vec2 | None] = {}

    def fits(anchor: Tile) -> Vec2 | None:
        if anchor in memo:
            return memo[anchor]
        c: Vec2 | None = footprint.center_for_tile_anchor(gd, name, anchor)
        assert c is not None
        if not (lo_x <= c.x <= hi_x and lo_y <= c.y <= hi_y) or not all(
            grid.free(t) and t not in grid.item_hazards
            for t in footprint.tiles_of(gd, name, c, Direction.N)
        ):
            c = None
        memo[anchor] = c
        return c

    start = ("start", a[1])

    def is_goal(s: tuple[str, Vec2]) -> bool:
        return s[0] != "start" and pole.wire_reaches(gd, name, s[1], b[0], b[1])

    def h(s: tuple[str, Vec2]) -> float:
        return max(0.0, (s[1].distance(b[1]) - end_reach) / reach)

    def expand(s: tuple[str, Vec2]):
        kind, c = s
        src = a[0] if kind == "start" else name
        base = c.floor()
        for dx in range(-ra, ra + 1):
            for dy in range(-ra, ra + 1):
                anchor = Tile(base.x + dx - (pw - 1) // 2, base.y + dy - (ph - 1) // 2)
                n = fits(anchor)
                if n is None or not pole.wire_reaches(gd, src, c, name, n):
                    continue
                # one pole per hop; prefer long hops (fewer poles, straighter chains)
                yield ("pole", n), 1.0 + 1e-3 * (reach - c.distance(n)), n

    return astar([start], is_goal, expand, h, max_expansions=budget)


def edges(site: Any, gd: GameData, pole_name: str | None):  # -> Iterator
    """The spanning tree's edges: (label, chain pole, (pole, centre), (pole, centre))."""
    poles = power_poles(site, gd)
    if len(poles) < 2:
        return
    for a, b in mst([p[2] for p in poles]):
        (la, na, ca), (lb, nb, cb) = poles[a], poles[b]
        name = pole_name or (
            na if pole.wire_distance(gd, na, na) <= pole.wire_distance(gd, nb, nb) + _EPS else nb
        )
        yield f"power {la}-{lb}", name, (na, ca), (nb, cb)


def route_site(
    site: Any,
    gd: GameData,
    grid: RouteGrid,
    conn: Any,
    pole_name: str | None,
    held: Any = None,
) -> None:
    from fgen.route.connect import LinkRoute

    for label, name, a, b in edges(site, gd, pole_name):
        keep = (held or {}).get(label)  # plan-phase14: a kept chain, on the grid already
        if keep is not None:
            ps = list(keep.placements)
        else:
            ps = chain(grid, name, a, b, label)
            grid.add(ps, label)
        conn.routes.append(LinkRoute(label, "power", ps))
        conn.order.append(label)
