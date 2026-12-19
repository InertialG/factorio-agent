"""Belt readout of a planned or deployed site (plan-phase18 §1.1; holo 2026-11-12: with
robots, belts matter most for short links and inside stations).

Measures only -- nothing here changes a plan. For every item link of a site record
(``blueprints/plan/<sha>``: units, links and the routes the router laid, in world
coordinates) :func:`link_rows` gives:

- ``manhattan``: |dx| + |dy| between the two ports' tiles;
- ``path``: tiles the route covers between the ports -- surface belts plus the tiles an
  underground pair passes under (the ports' own tiles belong to their units, so a
  straight link ``m`` apart has path ``m - 1``); ``detour`` = (path + 1) / manhattan,
  1.0 for a straight link;
- ``turns``: direction changes between consecutive belts of the route;
- ``undergrounds``: underground pairs; ``crossings``: pairs whose span passes under
  something (a unit, another route, ``others`` -- e.g. the world's other stations);
- ``beside``: surface tiles of this route with a 4-neighbour holding another link's
  belt (two routes running side by side).

:func:`summary` adds them up per site and by length class (``short`` up to
:data:`SHORT` tiles apart, ``long`` beyond). Placements of a route are in path order
(the router appends them as it walks); the turn count relies on it.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from fgen.data.schema import GameData
from fgen.geom import footprint
from fgen.geom.vec import Direction, Tile

SHORT = 32  # tiles: a link this short is inside a station or between neighbours
BELT_TYPES = ("transport-belt", "underground-belt", "splitter")
SIDES = (Direction.N, Direction.E, Direction.S, Direction.W)


@dataclass
class LinkRow:
    link: str
    material: str | None
    manhattan: int
    path: int
    turns: int
    undergrounds: int
    crossings: int
    beside: int

    @property
    def detour(self) -> float:
        return (self.path + 1) / max(self.manhattan, 1)

    def to_json(self) -> dict[str, Any]:
        return {
            "link": self.link,
            "material": self.material,
            "manhattan": self.manhattan,
            "path": self.path,
            "detour": round(self.detour, 3),
            "turns": self.turns,
            "undergrounds": self.undergrounds,
            "crossings": self.crossings,
            "beside": self.beside,
        }


def _tile(p: Any) -> Tile:
    return p.position.floor()


def _spans(ps: list[Any], gd: GameData) -> list[list[Tile]]:
    """Tiles strictly between each underground entrance and the exit that follows it."""
    out: list[list[Tile]] = []
    entry: Any = None
    for p in ps:
        if gd.entity(p.name).type != "underground-belt":
            continue
        if p.extra.get("type", "input") == "input":
            entry = p
        elif entry is not None:
            a, b = _tile(entry), _tile(p)
            d = entry.direction
            span, t = [], a.neighbor(d)
            while t != b and len(span) < 64:
                span.append(t)
                t = t.neighbor(d)
            out.append(span)
            entry = None
    return out


def link_rows(
    rec: Any, gd: GameData, others: Iterable[Tile] = (), other_belts: Iterable[Tile] = ()
) -> list[LinkRow]:
    """One row per routed item link of site record ``rec``
    (:func:`fgen.blueprint.siterecord.load`). ``others``: tiles held by what is not in
    the record (the world's other stations: an underground under them is a crossing);
    ``other_belts``: their belt tiles (a route beside one counts in ``beside``)."""
    from fgen.site.model import Site
    from fgen.terrain.model import Terrain

    site = Site(Terrain(buildable=frozenset()), list(rec.units), list(rec.links))
    links = {ln.label: ln for ln in site.links}
    holder: dict[Tile, str] = {}  # tile -> "unit:<name>", a route's label or "other"
    for u in site.units:
        for t in site.world(u.name).layout.tiles(gd):
            holder[t] = f"unit:{u.name}"
    belts_of: dict[str, set[Tile]] = {}
    for r in rec.conn.routes:
        for p in r.placements:
            for t in footprint.tiles_of(gd, p.name, p.position, p.direction):
                holder.setdefault(t, r.link)
            if gd.entity(p.name).type in BELT_TYPES:
                belts_of.setdefault(r.link, set()).add(_tile(p))
    for t in others:
        holder.setdefault(t, "other")
    for t in other_belts:
        if holder.get(t, "other-belt") in ("other", "other-belt"):
            holder[t] = "other-belt"
    rows: list[LinkRow] = []
    for r in rec.conn.routes:
        if r.kind != "item" or r.link not in links:
            continue
        ln = links[r.link]
        a, b = site.interface(ln.src), site.interface(ln.dst)
        belts = [p for p in r.placements if gd.entity(p.name).type in BELT_TYPES]
        spans = _spans(belts, gd)
        turns, last = 0, None
        for p in belts:
            if last is not None and p.direction != last:
                turns += 1
            last = p.direction
        mine = belts_of.get(r.link, set())
        beside = 0
        for t in mine:
            near = (holder.get(t.neighbor(x)) for x in SIDES)
            if any(
                h is not None and h != r.link and (h in belts_of or h == "other-belt") for h in near
            ):
                beside += 1
        crossings = sum(1 for s in spans if any(holder.get(t, r.link) != r.link for t in s))
        rows.append(
            LinkRow(
                r.link,
                a.material,
                abs(a.tile.x - b.tile.x) + abs(a.tile.y - b.tile.y),
                len(belts) + sum(len(s) for s in spans),
                turns,
                len(spans),
                crossings,
                beside,
            )
        )
    return rows


def summary(rows: list[LinkRow]) -> dict[str, Any]:
    """Totals over all rows and per length class (``short`` <= :data:`SHORT`)."""

    def tot(rs: list[LinkRow]) -> dict[str, Any]:
        path = sum(r.path for r in rs)
        man = sum(r.manhattan for r in rs)
        return {
            "links": len(rs),
            "path": path,
            "manhattan": man,
            "detour": round((path + len(rs)) / max(man, 1), 3),
            "turns": sum(r.turns for r in rs),
            "undergrounds": sum(r.undergrounds for r in rs),
            "crossings": sum(r.crossings for r in rs),
            "beside": sum(r.beside for r in rs),
        }

    short = [r for r in rows if r.manhattan <= SHORT]
    long_ = [r for r in rows if r.manhattan > SHORT]
    return {"all": tot(rows), "short": tot(short), "long": tot(long_)}


def world_rows(w: Any, gd: GameData) -> list[dict[str, Any]]:
    """Every deploy of world ``w`` (its ledger's ``deploy.build`` lines) whose site record
    is in the library: ``{sha, product, rows, summary}``; the world's other records'
    tiles count as ``others`` / ``other_belts`` for each."""
    from fgen.blueprint import siterecord

    recs = w.records()
    tiles: dict[str, set[Tile]] = {}
    belts: dict[str, set[Tile]] = {}
    for r in recs:
        station = r.name.split(".", 1)[0]
        for p in r.placements:
            ts = footprint.tiles_of(gd, p.name, p.position, p.direction)
            tiles.setdefault(station, set()).update(ts)
            if gd.entity(p.name).type in BELT_TYPES:
                belts.setdefault(station, set()).update(ts)
    out = []
    for e in w.ledger():
        if e.get("act") != "deploy.build" or not e.get("blueprint_sha"):
            continue
        try:
            rec = siterecord.load(str(e["blueprint_sha"]))
        except siterecord.RecordError:
            continue
        station = _station_of(rec, recs)
        others = set().union(*(v for k, v in tiles.items() if k != station))
        ob = set().union(*(v for k, v in belts.items() if k != station))
        rows = link_rows(rec, gd, others, ob)
        out.append(
            {
                "sha": rec.sha,
                "station": station,
                "product": rec.summary.get("product"),
                "rows": [r.to_json() for r in rows],
                "summary": summary(rows),
            }
        )
    return out


def _station_of(rec: Any, recs: list[Any]) -> str | None:
    """The station whose unit records carry this site's blueprint sha."""
    for r in recs:
        if r.meta.get("blueprint_sha") == rec.sha:
            return r.name.split(".", 1)[0]
    return None


__all__ = ["SHORT", "LinkRow", "link_rows", "summary", "world_rows"]
