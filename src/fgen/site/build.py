"""Build a site from units and links without hand-written coordinates (plan-phase7 task A).

A :class:`SitePlan` names the anchored units (already placed: mining units carry world
coordinates), the free units (generated units and fixtures) and the links. ``build``
places the free units one at a time with :func:`fgen.site.place.place_linked`:

- order: flow order. Repeatedly take, among the unplaced units that have at least one
  link to a placed unit and whose producers (other than fixtures) are all placed, the
  one that is not a fixture, then has the most placed neighbours, then the largest
  linked rate (big flows get the short belts); a unit with several producers is thus
  placed after all of them, between them. When no unit satisfies both (a flow fed only
  by a fixture: its consumer waits for it, it has no placed neighbour), the producer
  rule is dropped for that pick and the consumer goes first; the producer then follows
  it and the fixture the producer. When nothing is placed yet (a site without anchors)
  the largest non-fixture unit sits at the site origin facing north;
- position: the cheapest fitting candidate of the link estimate (belt length, turns,
  detours, footprint on resources), see :mod:`fgen.site.place`.

``plan_and_connect`` routes the result with :func:`fgen.route.connect.connect`; when a
link cannot be routed it moves the unit at that link's placed-last end to its next
candidate and tries again, a bounded number of times (a link that fails again has its
other end moved, then the first again, in turn). Only that unit moves
(``SitePlan.retry`` ``"pin"``, plan-phase14's pinning turned on the retry): every other
unit stays where the failed try put it and the routes laid between units that stood
still are kept, so a retry places one unit and searches its links. ``"replay"`` is the
way before: every unit placed again from the start, the moved one at its next
candidate, everything routed again. The record of what was tried is
returned with the connection. A routed site whose contract checks fail (a ``MinRate``
the links do not supply) or that breaks a whole-site invariant is not a site: it raises
:class:`ContractUnmet` (plan-phase9 task C: a row is ``ok`` only if its contracts are).
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any

from fgen import timing
from fgen.data.schema import GameData
from fgen.gen.base import Infeasible
from fgen.geom.vec import CARDINALS, Tile
from fgen.layout.model import Interface, Layout, PlacedUnit, Pose, Unit
from fgen.route import belt as rbelt
from fgen.route.connect import Connection, LinkRoute, connect
from fgen.route.grid import Costs as RouteCosts
from fgen.site.model import Link, Site, SiteError
from fgen.site.place import (
    LinkEnd,
    PlaceCosts,
    find_spot,
    place_linked,
    port_tiles,
    reserve_tiles,
)
from fgen.terrain.model import Terrain


@dataclass
class SitePlan:
    terrain: Terrain
    fixed: list[PlacedUnit] = field(default_factory=list)  # anchored, world coordinates
    free: list[tuple[str, Unit]] = field(default_factory=list)  # to be placed, in any order
    links: list[Link] = field(default_factory=list)
    costs: PlaceCosts = field(default_factory=PlaceCosts)
    route_costs: RouteCosts | None = None  # the router's weights and search budget
    # placement order priorities among the ready units (a permutation of ORDER_KEYS):
    # generated unit before fixture, most placed neighbours, largest linked rate
    order_priority: tuple[str, ...] = ("unit", "placed_neighbours", "linked_rate")
    margin: int = 1  # free tiles around every placed unit
    reach: int | None = None  # placement window radius (None: unit size + slack)
    poses: tuple[Pose, ...] = tuple(Pose(d) for d in CARDINALS)  # candidate rotations
    # plan-phase10 10G (B10, B2): every anchored supplier (mine, oil field) with the rate
    # it was generated at and the contracts it was sized for ({unit, material, resource,
    # rate, wanted}); read by :func:`require_supply` and the question file, nothing else
    supplies: list[dict[str, Any]] = field(default_factory=list)
    # plan-phase14 §3.3 (:mod:`fgen.site.pin`): routes of a base plan kept as they are
    # (link, or a pole chain's label, -> route; their tiles are taken, the router does
    # not search them) and
    # the base's unit order (the site lists its units in it, new ones after)
    kept: dict[Any, LinkRoute] = field(default_factory=dict)
    unit_order: tuple[str, ...] = ()
    # plan-phase15 §2.2: free units with no link to stand by (a research centre's lab
    # bank: its inputs are open) -> the tile each is placed nearest to
    near: dict[str, Tile] = field(default_factory=dict)
    # what a retry after a routing failure does (:func:`plan_and_connect`): "pin" = only
    # the moved unit is placed again, the rest and their routes stay; "replay" = every
    # unit is placed and every link routed again (the way before 2026-11-11)
    retry: str = "pin"

    def short(self) -> list[dict[str, Any]]:
        """The anchored suppliers short of their consumers' contracts."""
        return [s for s in self.supplies if s["rate"] + 1e-9 < s["wanted"]]


def require_supply(plan: SitePlan) -> None:
    """Refuse a plan before placement when an anchored supplier (a mine on its patch, an
    oil field) cannot give what its consumers' contracts ask (plan-phase10 10G, B10):
    routing would only end in :class:`ContractUnmet` (or a long search), so it is that
    failure, now. The suggestion is the answer file's: another candidate."""
    short = plan.short()
    if not short:
        return
    reasons = [
        f"{s['unit']} gives {s['rate']:g}/s of {s['material']}, its consumers' contracts "
        f"ask {s['wanted']:g}/s"
        for s in short
    ]

    def way_out(s: dict[str, Any]) -> str:
        if s.get("external"):
            return (
                f"{s['external']} (deployed): its free reserve is too small -- a smaller "
                "rate, another port, or a station with a larger reserve"
            )
        cut = s.get("cut")
        if cut is None:
            return f"{s['unit']} (anchored): another candidate in the answer file"
        if cut["whole"]:
            return (
                f"{s['unit']} (anchored, the whole patch with every drill in ore for "
                f"{cut['window_s']:g} s): a shorter window (window_s) or another candidate "
                "in the answer file"
            )
        return (
            f"{s['unit']} (anchored, one belt cut so that no drill runs dry within "
            f"{cut['window_s']:g} s): a shorter window (window_s), the whole patch (mines) "
            "or another candidate in the answer file"
        )

    raise ContractUnmet("before placement: " + "; ".join(reasons), [way_out(s) for s in short], [])


def free_fn(
    terrain: Terrain, units: list[PlacedUnit], gd: GameData, held: frozenset[Tile] = frozenset()
):  # -> Callable
    """Buildable and not covered by a placed unit nor by the tiles its ports keep clear
    or it reserves for its own growth (nor ``held``: the tiles of kept routes)."""
    taken: set[Tile] = set(held)
    for u in units:
        w = u.world()
        taken |= w.layout.tiles(gd)
        for i in w.interfaces:
            taken.update(port_tiles(i))
        taken.update(reserve_tiles(w))

    def free(t: Tile) -> bool:
        return terrain.can_build(t) and t not in taken

    return free


def _is_fixture(unit: Unit) -> bool:
    return "fixture" in unit.meta


def _linked_rate(unit: Unit, name: str, links: list[Link]) -> float:
    total = 0.0
    for ln in links:
        for ep in (ln.src, ln.dst):
            if ep.unit == name:
                i = unit.interfaces[ep.iface]
                total += i.fixed_rate() or i.min_rate() or 0.0
    return total


def ends_of(
    name: str, unit: Unit, links: list[Link], placed: dict[str, PlacedUnit]
) -> list[LinkEnd]:
    """The links of ``name`` whose other end is already placed, as placement inputs.
    A fluid input also carries the producer port's other consumers that are already
    placed (``peers``, 10-fixes3 C4): they share one pipe network, whose extent the
    router judges as a whole."""
    out: list[LinkEnd] = []
    for ln in links:
        if ln.src.unit == name and ln.dst.unit in placed:
            other = placed[ln.dst.unit].world().interfaces[ln.dst.iface]
            out.append(LinkEnd(ln.src.iface, other, True))
        elif ln.dst.unit == name and ln.src.unit in placed:
            other = placed[ln.src.unit].world().interfaces[ln.src.iface]
            peers: tuple[Interface, ...] = ()
            if other.kind == "fluid":
                peers = tuple(
                    placed[x.dst.unit].world().interfaces[x.dst.iface]
                    for x in links
                    if x.src == ln.src and x.dst.unit != name and x.dst.unit in placed
                )
            out.append(LinkEnd(ln.dst.iface, other, False, peers))
    return out


def order(plan: SitePlan, gd: GameData) -> list[str]:
    """Placement order of the free units (see the module docstring)."""
    placed = {u.name for u in plan.fixed}
    left = dict(plan.free)
    fixtures = {n for n, u in left.items() if _is_fixture(u)}
    out: list[str] = []
    while left:
        ready = []
        for name, unit in left.items():
            nbrs = {
                ln.dst.unit if ln.src.unit == name else ln.src.unit
                for ln in plan.links
                if name in (ln.src.unit, ln.dst.unit)
            }
            producers = {ln.src.unit for ln in plan.links if ln.dst.unit == name} - fixtures
            n = len(nbrs & placed)
            if n and producers <= placed:  # flow order: a unit follows all its producers
                score = {
                    "unit": not _is_fixture(unit),
                    "placed_neighbours": n,
                    "linked_rate": _linked_rate(unit, name, plan.links),
                }
                ready.append((tuple(score[k] for k in plan.order_priority), name))
        if not ready and placed:
            # a flow fed only by fixtures (an oil refinery whose crude oil is a fixture:
            # no field on the map, plan-phase10) has no producer to follow and no placed
            # neighbour until its consumer is placed; the consumer waits for it. Break the
            # cycle: any unit with a placed neighbour, consumers first (they are the
            # placed side), the producer then sits next to it and its fixture after
            for name, unit in left.items():
                nbrs = {
                    ln.dst.unit if ln.src.unit == name else ln.src.unit
                    for ln in plan.links
                    if name in (ln.src.unit, ln.dst.unit)
                }
                n = len(nbrs & placed)
                if n:
                    score = {
                        "unit": not _is_fixture(unit),
                        "placed_neighbours": n,
                        "linked_rate": _linked_rate(unit, name, plan.links),
                    }
                    ready.append((tuple(score[k] for k in plan.order_priority), name))
        if ready:
            ready.sort(key=lambda r: r[0], reverse=True)
            pick = ready[0][1]
        else:  # nothing placed yet: the largest non-fixture unit starts the site
            pick = max(
                left,
                key=lambda n: (not _is_fixture(left[n]), len(left[n].layout.tiles(gd)), n),
            )
        out.append(pick)
        placed.add(pick)
        del left[pick]
    return out


def build(
    plan: SitePlan,
    gd: GameData,
    skip: dict[str, int] | None = None,
    avoid: dict[str, set[tuple[Tile, Pose]]] | None = None,
) -> Site:
    """Place every free unit (``skip[name]``: take that unit's n-th cheapest candidate;
    ``avoid[name]``: not at these origins and poses)."""
    skip = skip or {}
    avoid = avoid or {}
    placed: dict[str, PlacedUnit] = {u.name: u for u in plan.fixed}
    units: list[PlacedUnit] = list(plan.fixed)
    free_units = dict(plan.free)
    held = frozenset(t for r in plan.kept.values() for t in Layout(list(r.placements)).tiles(gd))
    for name in order(plan, gd):
        unit = free_units[name]
        ends = ends_of(name, unit, plan.links, placed)
        if ends:
            pu = place_linked(
                name,
                unit,
                gd,
                free_fn(plan.terrain, units, gd, held),
                plan.terrain,
                ends,
                skip=skip.get(name, 0),
                avoid=avoid.get(name, ()),
                poses=plan.poses,
                margin=plan.margin,
                costs=plan.costs,
                reach=plan.reach,
            )
        elif name in plan.near:
            pu = find_spot(
                name,
                unit,
                gd,
                free_fn(plan.terrain, units, gd, held),
                plan.near[name],
                poses=plan.poses,
                margin=plan.margin,
            )
        elif not units:
            pu = PlacedUnit(name, unit, Tile(0, 0))
        else:
            raise SiteError(f"{name} has no link to any placed unit")
        placed[name] = pu
        units.append(pu)
    if plan.unit_order:
        rank = {n: k for k, n in enumerate(plan.unit_order)}
        units.sort(key=lambda u: rank.get(u.name, len(rank)))  # stable: new units after
    return Site(plan.terrain, units, plan.links)


def plan_and_connect(
    plan: SitePlan, gd: GameData, *, attempts: int = 6
) -> tuple[Site, Connection, list[dict[str, Any]]]:
    """Build, route; on a routing failure re-place the failing link's later-placed unit
    at its next candidate (``plan.retry``: with everything else held where it stands, or
    with every unit placed again). Returns the site, the connection and the attempt log."""
    if plan.retry not in RETRIES:
        raise ValueError(f"unknown retry mode {plan.retry!r} ({' | '.join(RETRIES)})")
    pinned = plan.retry == "pin"
    skip: dict[str, int] = {}
    tried: dict[str, set[tuple[Tile, Pose]]] = {}  # pin: where a moved unit has stood
    fails: dict[Link, int] = {}  # times each link has failed
    seq = order(plan, gd)
    log: list[dict[str, Any]] = []
    last: Exception | None = None
    cur = plan  # pin: the plan of this try (after a failure: all but the moved unit fixed)
    for k in range(attempts):
        with timing.span("place", attempt=k):
            site = build(cur, gd, None if pinned else skip, tried)
        try:
            with timing.span("route", attempt=k):
                conn = connect(
                    site,
                    gd,
                    costs=plan.route_costs,
                    kept=cur.kept or None,
                    # what a failed try could lay is the next try's start (pin), and
                    # what the last one leaves for a later plan
                    salvage=pinned or k == attempts - 1,
                )
        except rbelt.RouteError as exc:
            last = exc
            # the link itself when the router names it (a cascade's links share a label)
            ln = getattr(exc, "edge", None) or next(
                (x for x in plan.links if x.label == exc.link), None
            )
            who = None
            if ln is not None:
                cands = sorted(
                    (n for n in {ln.src.unit, ln.dst.unit} if n in seq),
                    key=seq.index,
                    reverse=True,
                )
                # the end placed last; pin: when moving it did not help, the other end
                # (the way out of a producer can be what is blocked), then again in turn
                n = fails.get(ln, 0) if pinned else 0
                who = cands[n % len(cands)] if cands else None
                fails[ln] = fails.get(ln, 0) + 1
            entry: dict[str, Any] = {"skip": dict(skip), "error": str(exc), "moved": who}
            log.append(entry)
            if who is None:
                break
            skip[who] = skip.get(who, 0) + 1
            if pinned and k + 1 < attempts:
                at = site.placed(who)
                tried.setdefault(who, set()).add((at.origin, at.pose))
                cur, held = _hold(plan, cur, site, getattr(exc, "conn", None), who)
                entry["held"] = held
            continue
        log.append({"skip": dict(skip), "error": None, "moved": None})
        require_contracts(plan, conn)
        return site, conn, log
    assert last is not None
    if isinstance(last, rbelt.RouteError):  # 10G: say how many placements were tried
        links = sorted({str(e["error"]).split(":", 1)[0] for e in log})
        last.reason += f" [after {len(log)} placement attempt(s); failed: {', '.join(links)}]"
        last.args = (last.reason,)
        last.attempts = log  # plan-phase12: the planner asks where the units stood
        last.site = site
    raise last


RETRIES = ("pin", "replay")


def _hold(
    plan: SitePlan, cur: SitePlan, site: Site, conn: Connection | None, who: str
) -> tuple[SitePlan, dict[str, Any]]:
    """The plan of the next try after ``site`` failed to route: ``plan`` with every unit
    but ``who`` (and the fixtures that hang on it alone) fixed where ``site`` has it, and
    every route that ``conn`` (what the failed try laid) or ``cur.kept`` (what it
    started from) has between units that stand still kept -- :func:`fgen.site.pin.apply`
    on the failed try as the base. Also what was held, for the log."""
    from fgen.site import pin  # pin imports this module

    loose = {who}
    for name, unit in plan.free:
        if not _is_fixture(unit):
            continue
        others = {
            ln.dst.unit if ln.src.unit == name else ln.src.unit
            for ln in plan.links
            if name in (ln.src.unit, ln.dst.unit)
        }
        if others == {who}:
            loose.add(name)  # a fixture stands at the port it serves: it goes along
    routes = list(conn.routes) if conn is not None else []
    for r in cur.kept.values():  # kept routes the failed try did not get to
        if not any(r.link == x.link and r.placements == x.placements for x in routes):
            routes.append(r)
    nxt = replace(plan, fixed=list(plan.fixed), free=list(plan.free), kept={})
    info = pin.apply(nxt, site.units, site.links, Connection(routes=routes), release_units=loose)
    return nxt, {
        "units": len(info["pinned"]),
        "links": len(info["kept_links"]),
        "power": info["kept_power"],
    }


class ContractUnmet(Infeasible):
    """The site routes but its contracts do not hold; ``checks`` are the failed ones."""

    def __init__(self, reason: str, suggestions: list[str], checks: list[dict[str, Any]]):
        super().__init__(reason, suggestions)
        self.checks = checks


def require_contracts(plan: SitePlan, conn: Connection) -> None:
    """Raise :class:`ContractUnmet` unless every contract check and invariant holds. The
    suggestions name the suppliers of each short input: an anchored supplier (a mine)
    is changed by choosing another candidate or a shorter window, a generated one by
    its own parameters."""
    failed = [c for c in conn.checks if c["ok"] is False]
    if not failed and not conn.violations:
        return
    anchored = {u.name for u in plan.fixed}
    reasons, suggestions = [], []
    for c in failed:
        reasons.append(f"{c['interface']} {c['predicate']}: {c['detail']}")
        for ln in plan.links:
            if str(ln.dst) != c["interface"] and ln.dst.unit != c["interface"]:
                continue
            src = ln.src.unit
            s = (
                f"{src} (anchored): another candidate in the answer file, or a shorter window"
                if src in anchored
                else f"{src}: a higher target rate"
            )
            if s not in suggestions:
                suggestions.append(s)
    reasons += [f"{v.code}: {v.message}" for v in conn.violations]
    raise ContractUnmet("contracts unmet: " + "; ".join(reasons), suggestions, failed)


ORDER_KEYS = SitePlan.order_priority

__all__ = [
    "ORDER_KEYS",
    "ContractUnmet",
    "SitePlan",
    "build",
    "ends_of",
    "free_fn",
    "order",
    "plan_and_connect",
    "require_contracts",
    "require_supply",
]
