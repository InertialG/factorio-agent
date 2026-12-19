"""Terrain snapshots and ore patches (plan-phase2 §3.1).

A :class:`Terrain` is a frozen picture of one map area: which tiles can be built on,
which hold a resource entity (name and amount), which are water and which are already
covered by some entity. Generators read only this snapshot, never the game, so they
can be unit-tested with hand-written terrain (``Terrain.from_resources``). The headless
implementation (``fgen.sim.terrain.RconTerrain``) exports the same snapshot.

Everything here is a pure function of tiles; no game numbers.
"""

from __future__ import annotations

import gzip
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fgen.geom.vec import Tile

type Area = tuple[Tile, Tile]  # inclusive (top-left, bottom-right) tiles

_NEIGHBOURS = (Tile(1, 0), Tile(-1, 0), Tile(0, 1), Tile(0, -1))


def area_tiles(area: Area) -> frozenset[Tile]:
    (a, b) = area
    return frozenset(Tile(x, y) for x in range(a.x, b.x + 1) for y in range(a.y, b.y + 1))


def bounds_of(tiles: Iterable[Tile]) -> Area:
    ts = list(tiles)
    if not ts:
        raise ValueError("no tiles")
    return (
        Tile(min(t.x for t in ts), min(t.y for t in ts)),
        Tile(max(t.x for t in ts), max(t.y for t in ts)),
    )


@dataclass(frozen=True, eq=False)
class Terrain:
    """``buildable``: land tiles an ordinary building may stand on (resource tiles
    included; water, out-of-map and other blocking tiles excluded). ``resources``: tile
    -> (resource name, amount). ``water``: water tiles. ``occupied``: tiles already
    covered by a non-resource entity (trees, rocks, cliffs, buildings). ``fluid_ports``:
    (tile, outward direction) -> fluid (or None) of every unconnected fluid connection
    of an entity already built (a world snapshot): a new pipe facing one would join that
    system (world epsilon, milestone 3: a station's water pipe laid beside an outpost's
    crude pipe flooded it). Empty for hand-written and flat terrain."""

    buildable: frozenset[Tile]
    resources: Mapping[Tile, tuple[str, int]] = field(default_factory=dict)
    water: frozenset[Tile] = frozenset()
    occupied: frozenset[Tile] = frozenset()
    fluid_ports: Mapping[tuple[Tile, Any], str | None] = field(default_factory=dict)

    @classmethod
    def from_resources(
        cls,
        resources: Mapping[Tile, tuple[str, int]],
        *,
        area: Area | None = None,
        margin: int = 8,
        water: Iterable[Tile] = (),
        occupied: Iterable[Tile] = (),
        blocked: Iterable[Tile] = (),
    ) -> Terrain:
        """Flat land over ``area`` (default: the resources' bounds plus ``margin``)
        with the given resources; ``water`` and ``blocked`` tiles are not buildable."""
        if area is None:
            lo, hi = bounds_of(resources) if resources else (Tile(0, 0), Tile(0, 0))
            area = (lo.translate(-margin, -margin), hi.translate(margin, margin))
        w = frozenset(water)
        land = area_tiles(area) - w - frozenset(blocked)
        return cls(
            buildable=land,
            resources=dict(resources),
            water=w,
            occupied=frozenset(occupied),
        )

    def can_build(self, tile: Tile) -> bool:
        return tile in self.buildable and tile not in self.occupied

    def can_build_all(self, tiles: Iterable[Tile]) -> bool:
        return all(self.can_build(t) for t in tiles)

    def resource_at(self, tile: Tile) -> tuple[str, int] | None:
        return self.resources.get(tile)

    def resource_tiles(self, resource: str) -> dict[Tile, int]:
        return {t: a for t, (n, a) in self.resources.items() if n == resource}

    def bounds(self) -> Area:
        return bounds_of(self.buildable | self.water | frozenset(self.resources))

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Terrain):
            return NotImplemented
        return (
            self.buildable == other.buildable
            and dict(self.resources) == dict(other.resources)
            and self.water == other.water
            and self.occupied == other.occupied
        )

    __hash__ = None  # type: ignore[assignment]


@dataclass(frozen=True)
class Patch:
    """One 4-connected group of tiles of a single resource."""

    resource: str
    tiles: frozenset[Tile]
    amounts: Mapping[Tile, int] = field(default_factory=dict, compare=False)

    @property
    def bounds(self) -> Area:
        return bounds_of(self.tiles)

    @property
    def total_amount(self) -> int:
        return sum(self.amounts.get(t, 0) for t in self.tiles)

    @property
    def size(self) -> tuple[int, int]:
        lo, hi = self.bounds
        return hi.x - lo.x + 1, hi.y - lo.y + 1

    def centroid(self) -> tuple[float, float]:
        n = len(self.tiles)
        return (
            sum(t.x + 0.5 for t in self.tiles) / n,
            sum(t.y + 0.5 for t in self.tiles) / n,
        )

    def describe(self) -> str:
        (lo, hi), (w, h) = self.bounds, self.size
        return (
            f"{self.resource}: {len(self.tiles)} tiles in {w}x{h} at ({lo.x},{lo.y})..("
            f"{hi.x},{hi.y}), {self.total_amount} total"
        )


def components(tiles: Iterable[Tile]) -> list[frozenset[Tile]]:
    """4-connected components, largest first (ties: top-left-most first)."""
    left = set(tiles)
    out: list[frozenset[Tile]] = []
    while left:
        start = left.pop()
        comp, stack = {start}, [start]
        while stack:
            t = stack.pop()
            for d in _NEIGHBOURS:
                n = t + d
                if n in left:
                    left.discard(n)
                    comp.add(n)
                    stack.append(n)
        out.append(frozenset(comp))
    out.sort(key=lambda c: (-len(c), min(c)))
    return out


def clusters(tiles: Iterable[Tile], reach: int) -> list[frozenset[Tile]]:
    """Groups of tiles chained by steps of at most ``reach`` tiles on both axes
    (Chebyshev distance), largest first (ties: top-left-most first). Oil wells are
    single tiles a few tiles apart; the engine groups a resource's entities within its
    ``resource_patch_search_radius`` into one patch."""
    left = set(tiles)
    out: list[frozenset[Tile]] = []
    while left:
        start = min(left, key=lambda t: (t.y, t.x))
        left.discard(start)
        comp, stack = {start}, [start]
        while stack:
            t = stack.pop()
            near = [n for n in left if abs(n.x - t.x) <= reach and abs(n.y - t.y) <= reach]
            for n in near:
                left.discard(n)
                comp.add(n)
                stack.append(n)
        out.append(frozenset(comp))
    out.sort(key=lambda c: (-len(c), min(c)))
    return out


def patches(terrain: Terrain, resource: str, reach: int | None = None) -> list[Patch]:
    """Split the tiles of ``resource`` into 4-connected patches, largest first; with
    ``reach`` (the resource's ``resource_patch_search_radius``, oil) into
    :func:`clusters` instead."""
    amounts = terrain.resource_tiles(resource)
    comps = components(amounts) if reach is None else clusters(amounts, reach)
    return [Patch(resource, comp, {t: amounts[t] for t in comp}) for comp in comps]


def nearest_patch(
    terrain: Terrain,
    resource: str,
    point: tuple[float, float],
    *,
    min_tiles: int = 1,
    reach: int | None = None,
) -> Patch | None:
    """The patch with at least ``min_tiles`` tiles whose closest tile centre is nearest
    to ``point`` (``reach``: see :func:`patches`)."""

    def dist(p: Patch) -> float:
        return min((t.x + 0.5 - point[0]) ** 2 + (t.y + 0.5 - point[1]) ** 2 for t in p.tiles)

    cands = [p for p in patches(terrain, resource, reach) if len(p.tiles) >= min_tiles]
    return min(cands, key=dist) if cands else None


ORE_CHAR = ":"
OTHER_RESOURCE_CHAR = ","
WATER_CHAR = "~"
LAND_CHAR = "."
BLOCKED_CHAR = "x"


def background(
    terrain: Terrain, resource: str | None = None, area: Area | None = None
) -> dict[Tile, str]:
    """Characters for ASCII rendering under a layout: ``:`` for ``resource`` (or any
    resource when None), ``,`` for other resources, ``~`` water, ``x`` tiles that are
    neither buildable nor water, or occupied. Plain land is left out (renders ``.``).
    ``area`` limits the output (default: everything but plain land)."""
    out: dict[Tile, str] = {}
    keep = area_tiles(area) if area is not None else None
    for t, (name, _) in terrain.resources.items():
        out[t] = ORE_CHAR if resource is None or name == resource else OTHER_RESOURCE_CHAR
    for t in terrain.water:
        out[t] = WATER_CHAR
    for t in terrain.occupied:
        out[t] = BLOCKED_CHAR
    if keep is not None:
        for t in keep:
            if t not in out:
                plain = t in terrain.buildable or t in terrain.water
                out[t] = LAND_CHAR if plain else BLOCKED_CHAR
        out = {t: c for t, c in out.items() if t in keep}
    return out


# ---- snapshot files ------------------------------------------------------------------
#
# A terrain snapshot as JSON (``.json`` or gzip ``.json.gz``), so a comparison can plan
# on a real map offline (plan-phase9 task B): ``area`` is the bounding box of every tile
# the snapshot knows, ``unbuildable`` the tiles in it that are not buildable, then the
# resources (per name: ``[x, y, amount]``), water and occupied tiles. Round-trips exactly.

TERRAIN_FORMAT = "fgen-terrain/1"


def terrain_to_json(t: Terrain) -> dict[str, Any]:
    known = t.buildable | t.water | frozenset(t.resources) | t.occupied
    res: dict[str, list[list[int]]] = {}
    for tile, (name, amount) in sorted(t.resources.items(), key=lambda kv: (kv[0].y, kv[0].x)):
        res.setdefault(name, []).append([tile.x, tile.y, int(amount)])

    def tiles(ts: Iterable[Tile]) -> list[list[int]]:
        return [[q.x, q.y] for q in sorted(ts, key=lambda q: (q.y, q.x))]

    area: list[list[int]] | None = None
    unbuildable: list[list[int]] = []
    if known:
        lo, hi = bounds_of(known)
        area = [[lo.x, lo.y], [hi.x, hi.y]]
        unbuildable = tiles(area_tiles((lo, hi)) - t.buildable)
    return {
        "format": TERRAIN_FORMAT,
        "area": area,
        "unbuildable": unbuildable,
        "resources": dict(sorted(res.items())),
        "water": tiles(t.water),
        "occupied": tiles(t.occupied),
    }


def terrain_from_json(d: Mapping[str, Any]) -> Terrain:
    if d.get("format") != TERRAIN_FORMAT:
        raise ValueError(f"not a terrain snapshot ({TERRAIN_FORMAT}): format {d.get('format')!r}")
    land: frozenset[Tile] = frozenset()
    if d["area"] is not None:
        (x0, y0), (x1, y1) = d["area"]
        unb = frozenset(Tile(x, y) for x, y in d["unbuildable"])
        land = area_tiles((Tile(x0, y0), Tile(x1, y1))) - unb
    res = {Tile(x, y): (name, a) for name, ts in d["resources"].items() for x, y, a in ts}
    return Terrain(
        buildable=land,
        resources=res,
        water=frozenset(Tile(x, y) for x, y in d["water"]),
        occupied=frozenset(Tile(x, y) for x, y in d["occupied"]),
    )


def save_terrain(t: Terrain, path: str | Path) -> None:
    """Write a snapshot file (gzip when the name ends in ``.gz``). The gzip header holds
    no file name and no time (plan-phase10 10G): the same snapshot gives the same bytes
    under any name, so a duplicate snapshot is visible as one (phase 9 A9)."""
    text = json.dumps(terrain_to_json(t), separators=(",", ":"))
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    if str(path).endswith(".gz"):
        with (
            open(path, "wb") as raw,
            gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as f,
        ):
            f.write(text.encode())
    else:
        Path(path).write_text(text)


def load_terrain(path: str | Path) -> Terrain:
    if str(path).endswith(".gz"):
        with gzip.open(path, "rt") as f:
            return terrain_from_json(json.load(f))
    return terrain_from_json(json.loads(Path(path).read_text()))
