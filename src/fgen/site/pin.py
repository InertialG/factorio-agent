"""Plan on top of an earlier plan (plan-phase14 §3.3): pin what the base already has.

:func:`apply` takes a fresh :class:`fgen.site.build.SitePlan` and a base (the units,
links and routes of a site record, finished or not):

- a unit of the base that is not released and is still the same unit (layout,
  interfaces, port groups) moves from ``free`` to ``fixed`` at the base's origin and
  pose: it is not placed again;
- a route of the base whose link is still in the plan, unchanged, between two units
  that did not move, is kept (``plan.kept``): its entities are on the routing grid
  before anything is searched, and the tiles are not free for placement (``plan.kept``
  is keyed by the link itself, a pole chain by its label). Belt links
  into one consumer belt, and fluid links out of one port (one pipe network), are kept
  or re-routed together; a pole chain is kept when both its ends stood still;
- everything else -- released units, units the base does not have, their links -- is
  placed and routed as always.

A unit that changed since the base (another rate, another contract) must be named in
``release``; otherwise :class:`PinError`. Nothing here is a coordinate of the caller's:
the planner says which base and which names to let go.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from typing import Any

from fgen.layout.model import PlacedUnit, Unit
from fgen.route.connect import Connection, LinkRoute
from fgen.site.build import SitePlan
from fgen.site.model import Link

_POWER = re.compile(r"power (.+?)#\d+-(.+)#\d+")


class PinError(ValueError):
    pass


def same_unit(a: Unit, b: Unit) -> bool:
    return (
        a.layout.placements == b.layout.placements
        and a.interfaces == b.interfaces
        and a.groups == b.groups
    )


def default_release(ok: bool, log: Iterable[dict[str, Any]]) -> list[str]:
    """What an unfinished base lets go when the caller names nothing: the unit the
    planner would have moved next (the failed link's end that was placed last)."""
    if ok:
        return []
    last = [e for e in log if e.get("moved")]
    return [last[-1]["moved"]] if last else []


def apply(
    plan: SitePlan,
    units: list[PlacedUnit],
    links: list[Link],
    conn: Connection,
    *,
    release_units: Iterable[str] = (),
    release_links: Iterable[str] = (),
) -> dict[str, Any]:
    """Pin ``plan`` to the base (module docstring); returns what was pinned, released,
    new, dropped and which links keep their routes."""
    base = {u.name: u for u in units}
    rel_u, rel_l = set(release_units), set(release_links)
    names = {u.name for u in plan.fixed} | {n for n, _ in plan.free}
    unknown = sorted(rel_u - set(base) - names)
    if unknown:
        raise PinError(f"release.units names no unit of the base or the plan: {unknown}")
    labels = {ln.label for ln in links} | {ln.label for ln in plan.links}
    unknown = sorted(rel_l - labels)
    if unknown:
        raise PinError(f"release.links names no link of the base or the plan: {unknown}")

    still: set[str] = set()  # units standing where the base has them
    changed: list[str] = []
    for u in plan.fixed:  # anchored: the plan says where they stand
        b = base.get(u.name)
        if b is None:
            continue
        if same_unit(u.unit, b.unit) and (u.origin, u.pose) == (b.origin, b.pose):
            still.add(u.name)
        elif u.name not in rel_u:
            changed.append(u.name)
    free: list[tuple[str, Unit]] = []
    pinned: list[PlacedUnit] = []
    for name, unit in plan.free:
        b = base.get(name)
        if b is None or name in rel_u:
            free.append((name, unit))
        elif same_unit(unit, b.unit):
            pinned.append(PlacedUnit(name, unit, b.origin, b.pose))
            still.add(name)
        else:
            changed.append(name)
    if changed:
        raise PinError(
            "these units are not the base's any more (another rate, contract or place): "
            f"{sorted(changed)} -- name them in release.units, or plan without a base"
        )

    old = set(links)
    by_label: dict[str, list[LinkRoute]] = {}
    for r in conn.routes:
        by_label.setdefault(r.link, []).append(r)
    shared = {
        k for ls in (links, plan.links) for k, n in Counter(ln.label for ln in ls).items() if n > 1
    }
    all_units = {u.name: u.unit for u in plan.fixed} | dict(plan.free)
    world: dict[str, Unit] = {}

    def route_of(ln: Link) -> LinkRoute | None:
        rs = by_label.get(ln.label, [])
        if ln.label not in shared:
            return rs[0] if len(rs) == 1 else None
        # several links carry this label (a splitter cascade's): the route is the one
        # that starts in front of this link's producer port
        if ln.src.unit not in world:
            world[ln.src.unit] = base[ln.src.unit].world()
        i = world[ln.src.unit].interfaces[ln.src.iface]
        start = i.tile.neighbor(i.direction)
        hits = [
            r
            for r in rs
            if r.kind == "item" and r.placements and r.placements[0].position.floor() == start
        ]
        return hits[0] if len(hits) == 1 else None

    def holds(ln: Link) -> bool:
        return (
            ln in old
            and ln.label not in rel_l
            and ln.src.unit in still
            and ln.dst.unit in still
            and route_of(ln) is not None
        )

    def together(ln: Link) -> tuple[str, str, str]:
        """Links routed as one thing: a port's pipe network, a consumer's belt."""
        if all_units[ln.src.unit].interfaces[ln.src.iface].kind == "fluid":
            return ("fluid", ln.src.unit, str(ln.src.iface))
        i = all_units[ln.dst.unit].interfaces[ln.dst.iface]
        return ("item", ln.dst.unit, i.port_group or f"#{ln.dst.iface}")

    groups: dict[tuple[str, str, str], list[Link]] = {}
    for ln in plan.links:
        groups.setdefault(together(ln), []).append(ln)
    kept: dict[Any, LinkRoute] = {}
    for members in groups.values():
        if all(holds(ln) for ln in members):
            for ln in members:
                r = route_of(ln)
                assert r is not None
                kept[ln] = r
    for r in conn.routes:
        m = _POWER.fullmatch(r.link) if r.kind == "power" else None
        if m and m.group(1) in still and m.group(2) in still and r.link not in rel_l:
            kept[r.link] = r

    plan.fixed = list(plan.fixed) + pinned
    plan.free = free
    plan.kept = kept
    plan.unit_order = tuple(u.name for u in units)
    return {
        "pinned": sorted(still),
        "released": sorted(n for n, _ in free if n in base),
        "new": sorted(n for n, _ in free if n not in base),
        "dropped": sorted(set(base) - names),
        "kept_links": sorted(k.label for k in kept if isinstance(k, Link)),
        "kept_power": sum(1 for r in kept.values() if r.kind == "power"),
        "rerouted": sorted(ln.label for ln in plan.links if ln not in kept),
    }


__all__ = ["PinError", "apply", "default_release", "same_unit"]
