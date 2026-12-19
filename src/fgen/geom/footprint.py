"""Entity footprints: which tiles an entity occupies."""

from __future__ import annotations

import math

from fgen.data.schema import GameData
from fgen.geom.vec import Direction, Tile, Vec2

_EPS = 1e-6


def size(gd: GameData, name: str, direction: Direction = Direction.N) -> tuple[int, int]:
    """(width, height) in tiles; swapped for E/W-facing entities."""
    e = gd.entity(name)
    (x1, y1), (x2, y2) = e.collision_box
    w = e.tile_width if e.tile_width is not None else math.ceil(x2 - x1 - _EPS)
    h = e.tile_height if e.tile_height is not None else math.ceil(y2 - y1 - _EPS)
    d = Direction(direction)
    if not d.is_cardinal:
        raise ValueError(f"footprint for non-cardinal direction {d.name} is not supported")
    if d in (Direction.E, Direction.W):
        w, h = h, w
    return w, h


def top_left_tile(gd: GameData, name: str, pos: Vec2, direction: Direction) -> Tile:
    """Top-left tile of the footprint. Raises if ``pos`` is not a legal centre."""
    w, h = size(gd, name, direction)
    left, top = pos.x - w / 2, pos.y - h / 2
    tx, ty = round(left), round(top)
    if abs(left - tx) > _EPS or abs(top - ty) > _EPS:
        raise ValueError(
            f"{name} ({w}x{h}) at ({pos.x}, {pos.y}) is not tile-aligned: "
            "even sizes need integer centres, odd sizes need .5 centres"
        )
    return Tile(tx, ty)


def is_aligned(gd: GameData, name: str, pos: Vec2, direction: Direction) -> bool:
    try:
        top_left_tile(gd, name, pos, direction)
    except ValueError:
        return False
    return True


RAIL_TYPES = frozenset({"straight-rail", "half-diagonal-rail", "curved-rail-a", "curved-rail-b"})


def rail_tiles(gd: GameData, name: str, pos: Vec2, direction: int) -> frozenset[Tile] | None:
    """A rail piece's tiles as the game reported them (``data/seed/rails.json``,
    plan-phase20): the measured pose of that name and direction moved to ``pos`` (by an
    even vector). None for other entities and for straight rails facing N/E/S/W, whose
    2x2 box the generic rule already gives."""
    e = gd.entities.get(name)
    if e is None or e.type not in RAIL_TYPES:
        return None
    if e.type == "straight-rail" and int(direction) % 4 == 0:
        return None
    from fgen.gen import rail_route

    d = int(direction)
    if e.type in ("straight-rail", "half-diagonal-rail"):
        d %= 8  # a two-way piece: the game keeps the lower of the two directions
    for p in rail_route.poses():
        if p.name == name and p.direction == d:
            dx, dy = pos.x - p.position[0], pos.y - p.position[1]
            ix, iy = round(dx), round(dy)
            if abs(dx - ix) > _EPS or abs(dy - iy) > _EPS or ix % 2 or iy % 2:
                raise ValueError(f"{name} dir {d} at ({pos.x}, {pos.y}) is off the rail grid")
            return frozenset(Tile(t[0] + ix, t[1] + iy) for t in p.tiles)
    raise ValueError(f"{name}: no measured pose for direction {int(direction)}")


def tiles_of(gd: GameData, name: str, pos: Vec2, direction: Direction) -> frozenset[Tile]:
    rt = rail_tiles(gd, name, pos, direction)
    if rt is not None:
        return rt
    w, h = size(gd, name, direction)
    t = top_left_tile(gd, name, pos, direction)
    return frozenset(Tile(t.x + i, t.y + j) for i in range(w) for j in range(h))


def aabb_of(gd: GameData, name: str, pos: Vec2, direction: Direction) -> tuple[Vec2, Vec2]:
    """World-space collision box (left-top, right-bottom) after rotation."""
    (x1, y1), (x2, y2) = gd.entity(name).collision_box
    a = Vec2(x1, y1).rotate(direction)
    b = Vec2(x2, y2).rotate(direction)
    lt = Vec2(min(a.x, b.x), min(a.y, b.y))
    rb = Vec2(max(a.x, b.x), max(a.y, b.y))
    return lt + pos, rb + pos


def center_for_tile_anchor(
    gd: GameData, name: str, top_left: Tile, direction: Direction = Direction.N
) -> Vec2:
    """Centre position that puts the footprint's top-left tile at ``top_left``."""
    w, h = size(gd, name, direction)
    return Vec2(top_left.x + w / 2, top_left.y + h / 2)


# Entity types whose direction the game does not keep: it reports direction 0 (N) for
# them whatever the blueprint said (checked on 2.0.76 by the deployer round trip).
DIRECTIONLESS_TYPES = frozenset(
    {
        "furnace",
        "container",
        "logistic-container",
        "infinity-container",
        "electric-pole",
        "pipe",
        "electric-energy-interface",
        "lab",
        "beacon",
        "radar",
        "roboport",
    }
)


def center_at_tile(gd: GameData, name: str, tile: Tile, direction: Direction = Direction.N) -> Vec2:
    """Centre of ``name`` whose ``position.floor()`` is ``tile`` (how interfaces name an
    entity's tile, e.g. a pole's): the anchor is ``size // 2`` tiles up-left of it."""
    w, h = size(gd, name, direction)
    return center_for_tile_anchor(gd, name, Tile(tile.x - w // 2, tile.y - h // 2), direction)


# Entities the game keeps only up to a half turn: a steam engine placed S reads back N
# (world alpha, tick 242245, VERIFY §20).
TWO_WAY_TYPES = frozenset({"generator"})


def direction_matters(gd: GameData, name: str, recipe: str | None = None) -> bool:
    """Whether an entity's direction is meaningful (kept by the game).

    Assembling machines only keep their direction when their recipe moves fluids (an
    assembler without a recipe, or with an item-only recipe, reads back as N). Fluids are
    told by the fluid table, not by absence from the item table: science packs are tools,
    not items, and are not fluids.
    """
    e = gd.entity(name)
    if e.type in DIRECTIONLESS_TYPES:
        return False
    if e.type == "assembling-machine":
        r = gd.recipes.get(recipe) if recipe else None
        if r is None:
            return False
        return any(gd.is_fluid(n) for n, _ in (*r.ingredients, *r.results))
    return True


def canonical_direction(
    gd: GameData, name: str, direction: Direction | int, recipe: str | None = None
) -> int | None:
    """The direction the game would read back for a placed entity, as a comparison key:
    ``None`` where the game drops it, the half-turn class for two-way entities, else the
    16-way integer."""
    if not direction_matters(gd, name, recipe):
        return None
    d = int(direction)
    if gd.entity(name).type in TWO_WAY_TYPES:
        return d % (int(Direction.S) - int(Direction.N))
    return d
