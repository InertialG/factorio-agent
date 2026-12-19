"""Pipe routing between fluid interfaces (plan-phase3a §3.4).

A fluid interface is a fluid connection of its unit: ``tile`` is the entity tile that
carries the connection, ``direction`` points outward. A link's pipe runs from the tile
outside the producer's connection to the tile outside the consumer's; both ends are
plain pipes (they connect on all four sides).

Search states are ``(tile, direction of travel, after_underground)``. A plain pipe may
stand on a free tile only if no *foreign* fluid connection faces it (a pipe connects
on all four sides, so it would join that system; the producer's and consumer's own
connections are not foreign). Jump edges place a pipe-to-ground pair: the entrance's
normal connection faces back along the path, the exit's faces forward, the underground
offset is ``2..max_underground_distance`` (the largest offset the game pairs: 10 for
the pipe-to-ground, checked on 2.1.23, VERIFY §10). A pipe-to-ground connects only on
its normal side, so its ends may stand next to foreign pipes. No other pipe-to-ground
of the same name and axis may lie between the ends.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from fgen.data.schema import GameData
from fgen.geom.vec import CARDINALS, Direction, Tile
from fgen.layout.model import Placement
from fgen.route.astar import NoPath, astar
from fgen.route.belt import RouteError
from fgen.route.grid import RouteGrid

PIPE = "pipe"
PIPE_TO_GROUND = "pipe-to-ground"


def search(
    grid: RouteGrid,
    start: Tile,
    din: Direction,
    goal: Tile,
    own: frozenset[tuple[Tile, Direction]],
    allowed: frozenset[str],
    label: str,
    pipe: str = PIPE,
    underground: str = PIPE_TO_GROUND,
    goals: frozenset[Tile] | None = None,
    starts: Iterable[tuple[Tile, Direction]] = (),
) -> list[Placement]:
    """Pipes from ``start`` (entered moving ``din``) to ``goal``, both included. With
    ``goals`` (phase 10: merging into an existing network) the path may end on any usable
    tile of that set instead (``goal`` is then ignored). ``starts`` adds other
    ``(tile, direction)`` the path may begin from (a plain-pipe port connects on every
    side, not only the one its contract names)."""
    gd = grid.gd
    maxd = int(gd.entity(underground).max_underground_distance or 0)
    c = grid.costs

    def free(t: Tile) -> bool:
        return grid.free(t, allowed)

    def pipe_ok(t: Tile) -> bool:
        return free(t) and not grid.foreign_port_facing(t, own)

    if goals is None:
        if not pipe_ok(goal):
            raise RouteError(
                label, f"the tile outside the consumer's connection {goal} is not usable"
            )
        targets = frozenset({goal})
    else:
        targets = frozenset(t for t in goals if pipe_ok(t))
        if not targets:
            raise RouteError(label, "no usable tile next to the network to merge into")

    def is_goal(s: tuple[Tile, Direction, bool]) -> bool:
        return s[0] in targets

    def h(s: tuple[Tile, Direction, bool]) -> float:
        t = s[0]
        return c.step * min(abs(t.x - g.x) + abs(t.y - g.y) for g in targets)

    def expand(s: tuple[Tile, Direction, bool]):
        t, d, _ = s
        if pipe_ok(t):
            for o in (d, d.rotate_cw(), d.rotate_ccw()):
                cost = grid.tile_cost(t) + (c.turn if o != d else 0.0)
                yield (t.neighbor(o), o, False), cost, [Placement(pipe, t.center())]
        if not free(t) or grid.in_span(underground, d, t):
            return
        for n in range(1, maxd + 1):
            e = t.neighbor(d, n)
            if grid.same_line_end(underground, d, e):
                break
            if n < 2 or not free(e) or grid.in_span(underground, d, e):
                continue
            cost = grid.tile_cost(t) + grid.tile_cost(e) + c.step * (n - 1) + c.underground
            yield (
                (e.neighbor(d), d, True),
                cost,
                [
                    Placement(underground, t.center(), d.opposite),
                    Placement(underground, e.center(), d),
                ],
            )

    begins = [(start, din, False)] + [(t, d, False) for t, d in starts if (t, d) != (start, din)]
    try:
        path = astar(begins, is_goal, expand, h, max_expansions=c.max_expansions)
    except NoPath as exc:
        where = exc.closest[0] if exc.closest else None
        raise RouteError(label, f"no pipe path ({exc.reason or 'unreachable'})", where) from None
    end = path.goal[0]
    out = [p for step in path.actions for p in step] + [Placement(pipe, end.center())]
    seen: set[Tile] = set()
    for p in out:
        t = p.position.floor()
        if t in seen:
            raise RouteError(label, f"pipe path crosses itself at {t}", t)
        seen.add(t)
    return out


def _plain_pipe(gd: GameData, entity: str | None) -> bool:
    return entity is not None and gd.entity(entity).type == "pipe"


def _all_sides(gd: GameData, port: Any) -> list[tuple[Tile, Direction]]:
    """Every tile beside a plain-pipe port with the direction a path there leaves by."""
    return [(port.tile.neighbor(d), d) for d in CARDINALS]


def route_links(site: Any, gd: GameData, grid: RouteGrid, conn: Any, held: Any = None) -> None:
    from fgen.route.connect import LinkRoute

    fluid_links = [ln for ln in site.links if site.interface(ln.src).kind == "fluid"]
    # plan-phase10 10D: one fluid output port may feed several consumers -- one pipe
    # network. The port's first link is laid from the producer; each later one from its
    # consumer into that network (any tile beside one of its plain pipes). The extent and
    # the MinRate are judged over the whole network.
    sharing: dict[str, list[Any]] = {}
    for ln in fluid_links:
        sharing.setdefault(str(ln.src), []).append(ln)
    nets: dict[str, list[Placement]] = {}
    limit = gd.constants.get("pipeline_extent")
    for ln in fluid_links:
        src = site.interface(ln.src)
        dst = site.interface(ln.dst)
        if src.material is not None and dst.material is not None and src.material != dst.material:
            raise RouteError(ln.label, f"{src.material} into a {dst.material} input")
        f = src.material or dst.material
        allowed = frozenset({str(ln.src), str(ln.dst)})
        net = nets.get(str(ln.src))
        keep = (held or {}).get(ln)  # plan-phase14: a kept route, on the grid already
        if keep is not None:
            ps = list(keep.placements)
            if net is None:
                nets[str(ln.src)] = list(ps)
            else:
                net += ps
        elif net is None:
            # the link's own two connections (from the contracts) are not foreign, nor
            # is any other side of the same port tile (a plain pipe connects all round)
            own = frozenset({(src.tile, src.direction), (dst.tile, dst.direction)}) | frozenset(
                k for k in grid.fluid_ports if k[0] in (src.tile, dst.tile)
            )
            starts = _all_sides(gd, src) if _plain_pipe(gd, src.entity) else ()
            goals = None
            if _plain_pipe(gd, dst.entity):
                goals = frozenset(t for t, _ in _all_sides(gd, dst))
            ps = search(
                grid,
                src.tile.neighbor(src.direction),
                src.direction,
                dst.tile.neighbor(dst.direction),
                own,
                allowed,
                ln.label,
                goals=goals,
                starts=starts,
            )
            nets[str(ln.src)] = list(ps)
        else:
            ps = merge(grid, net, dst, f, allowed, ln.label)
            net += ps
        group = sharing[str(ln.src)]
        # one fluid segment must stay within the pipeline extent (VERIFY §13): the
        # network's span plus what each end's unit already spans (contract
        # segment_extent; a shared network adds every consumer's, conservatively)
        ts = [p.position.floor() for p in nets[str(ln.src)]]
        span = (
            max(
                max(t.x for t in ts) - min(t.x for t in ts),
                max(t.y for t in ts) - min(t.y for t in ts),
            )
            + 1
        )
        ends = group[: group.index(ln) + 1]
        total = (
            span
            + (src.segment_extent or 0)
            + sum(site.interface(x.dst).segment_extent or 0 for x in ends)
        )
        if limit is not None and total >= limit:
            raise RouteError(ln.label, f"fluid segment would span {total} tiles (limit {limit:g})")
        # the consumer's MinRate against what the producer delivers (phase 10; a fixture
        # source delivers on demand: no rate, no verdict); on a shared network against
        # the sum of every consumer's (10D)
        need, have = dst.min_rate(), src.fixed_rate()
        if need is not None:
            if len(group) == 1:
                ok = None if have is None else have + 1e-9 >= need
                detail = f"{ln.label}: {f} {'on demand' if have is None else f'{have:g}/s'}"
            else:
                every = sum(site.interface(x.dst).min_rate() or 0.0 for x in group)
                ok = None if have is None else have + 1e-9 >= every
                detail = (
                    f"{ln.label}: {f} {'on demand' if have is None else f'{have:g}/s'} "
                    f"shared by {len(group)} consumers asking {every:g}/s together"
                )
            conn.checks.append(
                {
                    "interface": str(ln.dst),
                    "predicate": f"MinRate({need:g})",
                    "ok": ok,
                    "detail": detail,
                }
            )
        if keep is None:
            grid.add(ps, ln.label, fluid_all=f)
        conn.routes.append(LinkRoute(ln.label, "fluid", ps, fluid=f))
        conn.order.append(ln.label)


def merge(
    grid: RouteGrid,
    net: list[Placement],
    dst: Any,
    fluid: str | None,
    allowed: frozenset[str],
    label: str,
) -> list[Placement]:
    """Pipes from the consumer port ``dst`` into the network ``net`` (plan-phase10 10D):
    from the tile outside the consumer's connection to any tile beside one of the
    network's plain pipes (a pipe joins its four neighbours; a pipe-to-ground only its
    normal side, so its neighbours are no goal). Connections of the same fluid are not
    foreign (the oil field's merge rule). Empty when the consumer already touches the
    network."""
    start = dst.tile.neighbor(dst.direction)
    tiles = {p.position.floor() for p in net if p.name == PIPE}
    if start in tiles:
        return []
    goals = frozenset(
        n for t in tiles for n in (t.neighbor(d) for d in CARDINALS) if n not in tiles
    )
    own = frozenset(k for k, lab in grid.fluid_ports.items() if fluid is not None and lab == fluid)
    own |= {(dst.tile, dst.direction)}
    return search(grid, start, dst.direction, start, own, allowed, label, goals=goals)
