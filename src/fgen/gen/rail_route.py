"""A routed shuttle line (plan-phase20, holo 2026-11-12: "做弯轨"): two terminal
stations joined by track a search lays over the terrain with straight, half-diagonal and
curved pieces -- not only a straight north-south or east-west line.

**Pieces.** 2.1's ground rails (``straight-rail``, ``half-diagonal-rail``,
``curved-rail-a``, ``curved-rail-b``) and where their ends are come from
``data/seed/rails.json``, which ``scripts/probe_rails.py`` measured in the game (the
engine, not the prototypes, decides it; VERIFY §35): every pose's position, its two
ends (``position``, outward ``direction`` in sixteenths) and the tiles it keeps a 1x1
entity off. Two pieces join where an end of one sits on an end of the other facing the
opposite way. A pose moved by an even vector is a pose (the rail grid is 2x2).

**Search.** A state is an open end: a point and the direction a next piece must leave
it in. From a state every pose with an end on the same point (same parity) facing back
at it is a move; the move's cost is the distance between its ends, curved pieces a
little more. A* from the first terminal's open end to the second's (arriving facing
into it), every piece's tiles on buildable, unoccupied ground and off the reserved
tiles (the terminals and the space in front of their belt ports).

**Terminals.** Each end is the north end of :mod:`fgen.gen.rail_shuttle` (stop on the
right of an arriving train, inserters and belt on the stop's side by the wagons, a
pole column, a chain to a grid) drawn heading north and turned to ``heading``: the way
a train runs into the terminal, towards its dead end. ``at`` is the track centre on the
stop's row (odd, odd).
"""

from __future__ import annotations

import heapq
import json
import math
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

from fgen.data.schema import GameData
from fgen.gen import rail_shuttle as rs
from fgen.gen.base import Infeasible
from fgen.geom.vec import Direction, Tile, Vec2
from fgen.layout import transform
from fgen.layout.model import Interface, Layout, Placement, PortSpace, RateProfile, Unit

FAMILY = "rail/route"
RAILS = Path(__file__).resolve().parents[1] / "data" / "seed" / "rails.json"
CURVE_EXTRA = 2.0  # cost added per non-straight piece: prefer straight track
PORT_CLEAR = 4  # tiles kept free in front of a terminal's belt port
HEADINGS = {"north": Direction.N, "east": Direction.E, "south": Direction.S, "west": Direction.W}


@dataclass(frozen=True)
class Pose:
    name: str
    direction: int
    position: tuple[float, float]
    ends: tuple[tuple[tuple[int, int], int], tuple[tuple[int, int], int]]
    tiles: tuple[tuple[int, int], ...]


@dataclass(frozen=True)
class Move:
    """One pose entered at ``entry`` (relative to the state's point: (0, 0)) and left
    at ``exit``; ``pose`` position and ``tiles`` relative to the state's point."""

    name: str
    direction: int
    position: tuple[float, float]
    exit: tuple[int, int]
    exit_dir: int
    tiles: tuple[tuple[int, int], ...]
    cost: float


@cache
def poses() -> tuple[Pose, ...]:
    raw = json.loads(RAILS.read_text())
    out = []
    for r in raw["pieces"]:
        ends = tuple(
            ((int(e["position"][0]), int(e["position"][1])), int(e["direction"]))
            for e in (r["ends"]["front"], r["ends"]["back"])
        )
        out.append(
            Pose(
                r["name"],
                int(r["direction"]),
                (float(r["position"][0]), float(r["position"][1])),
                ends,  # type: ignore[arg-type]
                tuple((int(t[0]), int(t[1])) for t in r["tiles"]),
            )
        )
    return tuple(out)


@cache
def moves() -> dict[tuple[int, int, int], tuple[Move, ...]]:
    """(x mod 2, y mod 2, d) of an open end -> the moves from it."""
    table: dict[tuple[int, int, int], list[Move]] = {}
    for p in poses():
        for k in (0, 1):
            (q, qd), (r, rd) = p.ends[k], p.ends[1 - k]
            d = (qd + 8) % 16  # the open end this pose's end ``q`` attaches to
            length = math.hypot(r[0] - q[0], r[1] - q[1])
            m = Move(
                p.name,
                p.direction,
                (p.position[0] - q[0], p.position[1] - q[1]),
                (r[0] - q[0], r[1] - q[1]),
                rd,
                tuple((t[0] - q[0], t[1] - q[1]) for t in p.tiles),
                length + (0.0 if p.name == "straight-rail" else CURVE_EXTRA),
            )
            table.setdefault((q[0] % 2, q[1] % 2, d), []).append(m)
    return {k: tuple(v) for k, v in table.items()}


type End = tuple[tuple[int, int], int]  # an open end: point, direction a piece leaves in


def route(
    start: End,
    goal: End,
    free: set[Tile] | frozenset[Tile],
    *,
    weight: float = 1.3,
    max_expansions: int = 3_000_000,
) -> list[Placement]:
    """Pieces from the open end ``start`` until an open end equals ``goal`` (the second
    terminal's open end with its direction turned round: the last piece faces into it).
    ``free``: tiles a piece may stand on. Weighted A* (``weight`` on the distance)."""
    table = moves()
    gp, gd = goal
    for name, (pt, d) in (("start", start), ("goal", goal)):
        if (pt[0] % 2, pt[1] % 2, d) not in table:
            raise Infeasible(
                f"the {name} {(pt, d)} is no rail end (wrong parity for direction {d})"
            )
    best: dict[End, float] = {start: 0.0}
    came: dict[End, tuple[End, Move]] = {}
    count = 0
    heap = [(0.0, 0.0, count, start)]
    expansions = 0
    while heap:
        _, g, _, s = heapq.heappop(heap)
        if s == (gp, gd):
            return _placements(s, start, came)
        if g > best.get(s, math.inf):
            continue
        expansions += 1
        if expansions > max_expansions:
            break
        (px, py), d = s
        for m in table.get((px % 2, py % 2, d), ()):
            if any(Tile(px + t[0], py + t[1]) not in free for t in m.tiles):
                continue
            ns = ((px + m.exit[0], py + m.exit[1]), m.exit_dir)
            ng = g + m.cost
            if ng < best.get(ns, math.inf):
                best[ns] = ng
                came[ns] = (s, m)
                h = math.hypot(ns[0][0] - gp[0], ns[0][1] - gp[1])
                count += 1
                heapq.heappush(heap, (ng + weight * h, ng, count, ns))
    raise Infeasible(
        f"no track from {start} to {goal} ({expansions} states searched)",
        ["clear the way, move a terminal, or raise max_expansions"],
    )


def _placements(s: End, start: End, came: dict[End, tuple[End, Move]]) -> list[Placement]:
    out = []
    while s != start:
        prev, m = came[s]
        (px, py), _ = prev
        pos = Vec2(px + m.position[0], py + m.position[1])
        out.append(Placement(m.name, pos, Direction(m.direction)))
        s = prev
    out.reverse()
    return out


# ---- terminals ----------------------------------------------------------------------


@dataclass(frozen=True)
class TerminalSpec:
    at: tuple[int, int]  # world: the track centre on the stop's row (odd, odd)
    heading: str  # "north" | "east" | "south" | "west": the way a train runs in
    name: str
    power_to: tuple[int, int] | None = None  # world tile near a pole of the grid


@dataclass(frozen=True)
class RouteParams:
    ends: tuple[TerminalSpec, TerminalSpec]
    load: int = 0  # which end loads
    wagons: int = 2
    material: str = "iron-ore"
    inserter: str = "inserter"
    belt: str = "transport-belt"
    pole: str = "small-electric-pole"
    pole_step: int = 5
    fuel: str = "coal"
    margin: int = 4  # straight rails past the train's tail before the routed track
    extra: dict = field(default_factory=dict, compare=False, hash=False)


def _heading(t: TerminalSpec) -> Direction:
    if t.heading not in HEADINGS:
        raise Infeasible(f"heading: one of {sorted(HEADINGS)}, not {t.heading!r}")
    return HEADINGS[t.heading]


def _to_frame(v: Vec2, h: Direction) -> Vec2:
    """World point -> the terminal's frame (heading north): the inverse turn."""
    return v.rotate(Direction((4 - h.quarter_turns) % 4 * 4)) if h != Direction.N else v


def _tile_to_frame(t: Tile, h: Direction) -> Tile:
    return t.rotate(Direction((4 - h.quarter_turns) % 4 * 4)) if h != Direction.N else t


def terminal(
    p: RouteParams, k: int, gd: GameData, free: set[Tile] | frozenset[Tile] | None = None
) -> tuple[Unit, End, set[Tile]]:
    """End ``k`` in world coordinates: the unit (track, stop, station, poles, chain),
    its open end (where the routed track starts / arrives) and the tiles kept free in
    front of its belt port."""
    t = p.ends[k]
    h = _heading(t)
    c = _to_frame(Vec2(*t.at), h)
    x, n = round(c.x), round(c.y)
    if x % 2 == 0 or n % 2 == 0:
        raise Infeasible(f"end {k}: `at` {t.at} must be odd, odd (a rail centre on the stop row)")
    sp = rs.ShuttleParams(x=x, north=n, south=n + 2, wagons=p.wagons, material=p.material)
    lead = round(rs._half_len(gd, rs.LOCO))
    cars = rs.car_centres(sp, gd, "north")
    tail = cars[-1] + lead
    y0 = n - 2 * ((lead + 1) // 2) - 2
    y1 = tail + 2 * p.margin
    if y1 % 2 == 0:
        y1 += 1
    pl: list[Placement] = [
        Placement(rs.RAIL, Vec2(x, y), Direction.N) for y in range(y0 - (y0 % 2 == 0), y1 + 1, 2)
    ]
    pl.append(Placement(rs.STOP, Vec2(x + rs.STOP_OFFSET, n), Direction.N, {"station": t.name}))
    ix, bx, px = x + 1, x + 2, x + 3
    rows = rs.wagon_rows(sp, gd, "north")
    r0, r1 = rows[0], rows[-1]
    loading = k == p.load
    for r in rows:
        at = Vec2(ix + 0.5, r + 0.5)
        src = Tile(bx, r) if loading else Tile(x, r)
        pl.append(Placement(p.inserter, at, rs._inserter_facing(gd, p.inserter, src, at)))
    flow = Direction.N if loading else Direction.S
    for r in range(r0, r1 + 1):
        pl.append(Placement(p.belt, Vec2(bx + 0.5, r + 0.5), flow))
    port = Tile(bx, r1)
    cap = len(rows) * rs._inserter_rate(gd, p.inserter)
    if loading:
        iface = Interface(
            "item", p.material, port, flow, "both", cap, "input",
            [f"{len(rows)} inserters into the wagons at {t.name}"],
            entity=p.belt, space=PortSpace.item("direct"),
        )  # fmt: skip
    else:
        iface = Interface(
            "item", p.material, port, flow, "both", None, "output",
            [f"{len(rows)} inserters out of the wagons at {t.name}"],
            rate_profile=RateProfile.on_demand(cap), entity=p.belt,
            space=PortSpace.item("direct"),
        )  # fmt: skip
    reach = float(gd.entities[p.pole].maximum_wire_distance or 0)
    if p.pole_step > reach:
        raise Infeasible(f"pole_step {p.pole_step} > wire reach {reach:g}")
    pole_rows = list(range(y0, r1 + p.pole_step + 1, p.pole_step))
    for r in pole_rows:
        pl.append(Placement(p.pole, Vec2(px + 0.5, r + 0.5), Direction.N))
    power = Tile(px, pole_rows[0])
    if t.power_to is not None:
        to = _to_frame(Vec2(*t.power_to), h)
        tt = Tile(round(to.x), round(to.y))
        near = min(pole_rows, key=lambda r: (abs(r - tt.y), r))
        ffree = None if free is None else {_tile_to_frame(t, h) for t in free}
        power = rs._chain(pl, sp, gd, Tile(px, near), tt, reach, ffree)  # type: ignore[arg-type]
    pwr = Interface(
        "power", None, power, Direction.N, None, None, "input", [f"{t.name}'s poles"],
        entity=p.pole,
    )  # fmt: skip
    terminals = [Tile(bx, r0)] if loading else []
    frame = Unit(
        Layout(pl), [iface, pwr], {"family": f"{FAMILY}/terminal", "belt_terminals": terminals}
    )
    reserve = {Tile(bx, r1 + j) for j in range(1, PORT_CLEAR + 1)}
    end_pt = Vec2(x, y1 + 1)
    if h == Direction.N:
        world = frame
    else:
        world = transform.rotate(frame, h)
        reserve = {r.rotate(h) for r in reserve}
        end_pt = end_pt.rotate(h)
    end_dir = int(Direction.S.rotate_cw(h.quarter_turns))
    return world, ((round(end_pt.x), round(end_pt.y)), end_dir), reserve


def car_positions(p: RouteParams, k: int, gd: GameData) -> list[tuple[float, float, int]]:
    """World centre and direction (sixteenths) of each car of a train stopped at end
    ``k``: locomotive, wagons, locomotive facing back."""
    t = p.ends[k]
    h = _heading(t)
    c = _to_frame(Vec2(*t.at), h)
    sp = rs.ShuttleParams(x=round(c.x), north=round(c.y), south=round(c.y) + 2, wagons=p.wagons)
    out = []
    cars = rs.car_centres(sp, gd, "north")
    for j, row in enumerate(cars):
        v = Vec2(round(c.x), row)
        w = v.rotate(h) if h != Direction.N else v
        facing = h if j < len(cars) - 1 else Direction.S.rotate_cw(h.quarter_turns)
        out.append((w.x, w.y, int(facing)))
    return out


def generate(p: RouteParams, gd: GameData, free: set[Tile] | frozenset[Tile]) -> Unit:
    """Both terminals and the track between them. ``free``: tiles the routed track may
    use (buildable, not taken); the terminals' own tiles and their port space are taken
    off it here."""
    if p.load not in (0, 1):
        raise Infeasible(f"load: 0 or 1 (an index into ends), not {p.load!r}")
    ends = [terminal(p, k, gd, free) for k in (0, 1)]
    taken: set[Tile] = set()
    for k, (u, _, reserve) in enumerate(ends):
        own = u.layout.tiles(gd)
        bad = sorted(own - set(free))
        if bad:
            raise Infeasible(
                f"end {k} ({p.ends[k].name}): {len(bad)} tile(s) not free, first {bad[:4]}",
                ["move the terminal (`at`) or turn it (`heading`)"],
            )
        taken |= own | reserve
    ok = set(free) - taken
    (sa, sd), (ga, gdir) = ends[0][1], ends[1][1]
    track = route((sa, sd), (ga, (gdir + 8) % 16), ok, **p.extra)
    pl = [*ends[0][0].layout.placements, *track, *ends[1][0].layout.placements]
    ifaces = [*ends[0][0].interfaces, *ends[1][0].interfaces]
    meta = {
        "family": FAMILY,
        "params": {
            "ends": [{"at": list(t.at), "heading": t.heading, "name": t.name} for t in p.ends],
            "load": p.load,
            "wagons": p.wagons,
            "material": p.material,
        },
        "cars": {str(k): car_positions(p, k, gd) for k in (0, 1)},
        "track_pieces": len(track),
        "belt_terminals": [
            *ends[0][0].meta.get("belt_terminals", []),
            *ends[1][0].meta.get("belt_terminals", []),
        ],
        "parts": [
            len(ends[0][0].layout.placements),
            len(track),
            len(ends[1][0].layout.placements),
        ],
    }
    return Unit(Layout(pl), ifaces, meta)


__all__ = [
    "FAMILY",
    "RouteParams",
    "TerminalSpec",
    "car_positions",
    "generate",
    "moves",
    "poses",
    "route",
    "terminal",
]
