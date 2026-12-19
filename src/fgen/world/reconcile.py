"""The reconciler (plan-phase11 §2): records are hypotheses, the map is the truth.

Part 1, the round trip of our own entities: every placement a record holds must be on
the map with the same name, position, direction (where the game keeps it) and recipe;
player-force entities the records do not know are reported in clusters, by name, never
as a list. Part 2, probes: research, power, labs, nature (ore left, what changed since
the last look). The planner reads the sentences; nothing here changes the game.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from fgen.data.schema import GameData
from fgen.geom.vec import Tile
from fgen.layout import settings
from fgen.layout.compare import placement_key
from fgen.layout.model import Placement
from fgen.sim.deployer import entity_to_placement
from fgen.sim.rcon import RconClient
from fgen.terrain.model import Area
from fgen.world import probe
from fgen.world.state import UnitRecord, World

CLUSTER_CELL = 8  # tiles: unrecorded entities within neighbouring cells form one cluster


@dataclass
class UnitCheck:
    name: str
    family: str
    recorded: int
    present: int
    missing: list[Placement] = field(default_factory=list)
    changed: list[tuple[Placement, Placement]] = field(default_factory=list)  # (recorded, found)

    @property
    def ok(self) -> bool:
        return not self.missing and not self.changed


@dataclass
class Cluster:
    count: int
    names: Counter[str]
    bounds: Area

    def describe(self) -> str:
        lo, hi = self.bounds
        top = ", ".join(f"{n} x{k}" for n, k in self.names.most_common(4))
        more = f" (+{len(self.names) - 4} more kinds)" if len(self.names) > 4 else ""
        return f"{self.count} entities at ({lo.x},{lo.y})..({hi.x},{hi.y}): {top}{more}"


@dataclass
class Report:
    tick: int | None
    units: list[UnitCheck]
    unrecorded: list[Cluster]
    probes: dict[str, Any]
    nature_before: dict[str, Any] | None = None

    @property
    def deviations(self) -> int:
        return sum(len(u.missing) + len(u.changed) for u in self.units) + sum(
            c.count for c in self.unrecorded
        )

    def to_json(self) -> dict[str, Any]:
        return {
            "tick": self.tick,
            "deviations": self.deviations,
            "units": [
                {
                    "name": u.name,
                    "family": u.family,
                    "recorded": u.recorded,
                    "present": u.present,
                    "missing": [_pj(p) for p in u.missing],
                    "changed": [{"recorded": _pj(a), "found": _pj(b)} for a, b in u.changed],
                }
                for u in self.units
            ],
            "unrecorded": [
                {
                    "count": c.count,
                    "names": dict(c.names),
                    "bounds": [[c.bounds[0].x, c.bounds[0].y], [c.bounds[1].x, c.bounds[1].y]],
                }
                for c in self.unrecorded
            ],
            "probes": self.probes,
        }


def _pj(p: Placement) -> dict[str, Any]:
    return {
        "name": p.name,
        "position": [p.position.x, p.position.y],
        "direction": int(p.direction),
        **({"extra": p.extra} if p.extra else {}),
    }


# ---- part 1: the round trip -------------------------------------------------------------------


def _pos_key(p: Placement) -> tuple[str, float, float]:
    return (p.name, round(p.position.x, 3) + 0.0, round(p.position.y, 3) + 0.0)


# Player-force entities nobody built: the freeplay scenario's crash site (the wreck and
# its debris). They are not "unrecorded" for the reconciler.
SCENARIO_PREFIXES = ("crash-site-",)


def scenario_entity(e: dict[str, Any]) -> bool:
    return str(e.get("name", "")).startswith(SCENARIO_PREFIXES)


def match(
    records: list[UnitRecord], entities: list[dict[str, Any]], gd: GameData
) -> tuple[list[UnitCheck], list[Placement]]:
    """Match the records' placements against the entities read from the map (player
    force). Returns the per-unit checks and the entities no record claims."""
    found: dict[tuple[str, float, float], list[Placement]] = {}
    for e in entities:
        if scenario_entity(e):
            continue
        p = entity_to_placement(e, Tile(0, 0))
        found.setdefault(_pos_key(p), []).append(p)
    checks: list[UnitCheck] = []
    for rec in records:
        chk = UnitCheck(rec.name, rec.family, len(rec.placements), 0)
        for p in rec.placements:
            cands = found.get(_pos_key(p))
            if not cands:
                chk.missing.append(p)
                continue
            q = cands.pop()
            if not cands:
                del found[_pos_key(p)]
            chk.present += 1
            if placement_key(gd, p) != placement_key(gd, q):
                chk.changed.append((p, q))
        checks.append(chk)
    extra = [p for ps in found.values() for p in ps]
    return checks, extra


def clusters(extra: list[Placement], cell: int = CLUSTER_CELL) -> list[Cluster]:
    """Group unrecorded entities whose ``cell``-sized grid cells touch (8-neighbours),
    largest first."""
    if not extra:
        return []
    cells: dict[tuple[int, int], list[Placement]] = {}
    for p in extra:
        c = (int(p.position.x // cell), int(p.position.y // cell))
        cells.setdefault(c, []).append(p)
    seen: set[tuple[int, int]] = set()
    out: list[Cluster] = []
    for start in cells:
        if start in seen:
            continue
        stack, members = [start], []
        seen.add(start)
        while stack:
            c = stack.pop()
            members.extend(cells[c])
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    n = (c[0] + dx, c[1] + dy)
                    if n in cells and n not in seen:
                        seen.add(n)
                        stack.append(n)
        xs = [int(p.position.x // 1) for p in members]
        ys = [int(p.position.y // 1) for p in members]
        out.append(
            Cluster(
                len(members),
                Counter(p.name for p in members),
                (Tile(min(xs), min(ys)), Tile(max(xs), max(ys))),
            )
        )
    out.sort(key=lambda c: (-c.count, c.bounds[0].x, c.bounds[0].y))
    return out


def records_area(records: list[UnitRecord], gd: GameData, margin: int = 4) -> Area | None:
    tiles: set[Tile] = set()
    for r in records:
        tiles |= r.layout.tiles(gd)
    if not tiles:
        return None
    lo = Tile(min(t.x for t in tiles) - margin, min(t.y for t in tiles) - margin)
    hi = Tile(max(t.x for t in tiles) + margin, max(t.y for t in tiles) + margin)
    return lo, hi


def union(a: Area | None, b: Area) -> Area:
    if a is None:
        return b
    return (
        Tile(min(a[0].x, b[0].x), min(a[0].y, b[0].y)),
        Tile(max(a[1].x, b[1].x), max(a[1].y, b[1].y)),
    )


# ---- the whole report ---------------------------------------------------------------------------


def reconcile(
    rcon: RconClient,
    gd: GameData,
    records: list[UnitRecord],
    *,
    radius: int = 300,
    world: World | None = None,
    reach_of: dict[str, int] | None = None,
) -> Report:
    """Read the map around the spawn (``radius``) and wherever the records reach, match,
    probe. With ``world`` the nature probe is compared with and then stored as the
    world's last one (the only write, and it is to the records, not the game)."""
    from fgen.sim import lua

    area = union(records_area(records, gd), probe.square(radius))
    ov = probe.overview(rcon)
    ents = rcon.lua_json(lua.read_entities(probe._lua_area(area), force="player"))
    ents = list(ents.values()) if isinstance(ents, dict) else list(ents or [])
    checks, extra = match(records, ents, gd)
    nat = probe.nature(rcon, area, reach_of)
    before = world.read_nature() if world is not None else None
    if world is not None:
        world.write_nature({"utc": nat_utc(), "tick": ov["tick"], **nat})
    probes = {
        "overview": ov,
        "electric": probe.electric(rcon, area),
        "labs": probe.labs(rcon, area)["labs"],
        "nature": nat,
    }
    return Report(int(ov["tick"]), checks, clusters(extra), probes, before)


def nat_utc() -> str:
    from fgen.world.state import utc_now

    return utc_now()


# ---- sentences -----------------------------------------------------------------------------------


def _hms(ticks: int, tps: float) -> str:
    s = int(ticks / tps)
    return f"{s // 3600}h{(s % 3600) // 60:02d}m"


def sentences(rep: Report, gd: GameData, *, science: str = "science-pack") -> list[str]:
    tps = float(gd.constant("ticks_per_second"))
    ov = rep.probes.get("overview", {})
    out: list[str] = []
    if rep.tick is not None:
        online = (
            list((ov.get("online") or {}).values())
            if isinstance(ov.get("online"), dict)
            else list(ov.get("online") or [])
        )
        out.append(
            f"world: tick {rep.tick} ({_hms(rep.tick, tps)} of game time), "
            f"speed {ov.get('speed', 1)}, "
            + ("paused, " if ov.get("paused") else "running, ")
            + (f"online: {', '.join(online)}" if online else "nobody online")
        )
    if ov:
        cur = ov.get("current_research")
        prog = ov.get("research_progress")
        out.append(
            f"research: {ov.get('researched', 0)} of {ov.get('technologies', 0)} "
            "technologies done; "
            + (
                f"researching {cur} ({float(prog or 0) * 100:.0f}%)"
                if cur
                else "nothing being researched"
            )
        )
        cons = ov.get("consumed") or {}
        packs = {k: v for k, v in cons.items() if science in k}
        if packs:
            out.append(
                "science packs consumed so far: "
                + ", ".join(f"{k} {int(v)}" for k, v in sorted(packs.items()))
            )
    labs = rep.probes.get("labs") or {}
    if labs:
        out.append("labs: " + ", ".join(f"{k} x{v}" for k, v in sorted(labs.items())))
    el = rep.probes.get("electric")
    if el:
        short = el.get("short") or {}
        out.append(
            f"power: {el.get('networks', 0)} electric network(s), {el.get('poles', 0)} poles, "
            f"{el.get('consumers', 0)} consumers"
            + (
                "; short of power: " + ", ".join(f"{k} x{v}" for k, v in sorted(short.items()))
                if short
                else "; nobody short of power"
            )
        )
    # records
    if not rep.units:
        out.append("records: none (nothing deployed through the ledger yet)")
    for u in rep.units:
        if u.ok:
            out.append(f"unit {u.name} ({u.family}): all {u.recorded} entities in place")
        else:
            bits = []
            if u.missing:
                c = Counter(p.name for p in u.missing)
                bits.append(
                    f"{len(u.missing)} missing ("
                    + ", ".join(f"{n} x{k}" for n, k in c.most_common(3))
                    + ")"
                )
            if u.changed:
                a, b = u.changed[0]
                diff = settings.differing(gd.entity(a.name).type, a.extra, b.extra)
                what = ", ".join(diff) if diff else "direction"
                bits.append(
                    f"{len(u.changed)} changed (e.g. {a.name} at "
                    f"({a.position.x:g},{a.position.y:g}): {what})"
                )
            out.append(
                f"unit {u.name} ({u.family}): {u.present} of {u.recorded} entities in place; "
                + "; ".join(bits)
            )
    if rep.unrecorded:
        total = sum(c.count for c in rep.unrecorded)
        out.append(
            f"unrecorded: {total} player entities in {len(rep.unrecorded)} cluster(s) "
            "that no record claims:"
        )
        for c in rep.unrecorded[:8]:
            out.append("  - " + c.describe())
        if len(rep.unrecorded) > 8:
            out.append(f"  - ... {len(rep.unrecorded) - 8} more clusters")
    out.extend(nature_sentences(rep.probes.get("nature") or {}, rep.nature_before))
    return out


def nature_sentences(nat: dict[str, Any], before: dict[str, Any] | None) -> list[str]:
    out: list[str] = []
    area = nat.get("area")
    pat = nat.get("patches") or {}
    if area:
        out.append(
            f"nature within ({area[0][0]},{area[0][1]})..({area[1][0]},{area[1][1]}): "
            + (
                ", ".join(f"{res} {len(ps)} patch(es)" for res, ps in sorted(pat.items()))
                or "no resources"
            )
        )
    prev = (before or {}).get("patches") or {}
    for res, ps in sorted(pat.items()):
        for i, p in enumerate(ps[:3]):
            c = p["centroid"]
            line = (
                f"  - {res} #{i + 1}: {p['tiles']} tiles, {p['amount']} left, "
                f"around ({c[0]:g},{c[1]:g})"
            )
            old = _same_patch(prev.get(res) or [], p)
            if old is not None and (old["amount"] != p["amount"] or old["tiles"] != p["tiles"]):
                line += f" (was {old['amount']}: {old['amount'] - p['amount']} mined)"
            out.append(line)
        if len(ps) > 3:
            out.append(f"  - ... {len(ps) - 3} more {res} patches")
    obs = nat.get("obstacles") or {}
    if obs:
        parts = [f"{k} x{v}" for k, v in sorted(obs.items()) if k != "water_tiles" and v]
        out.append(
            "obstacles: "
            + (", ".join(parts) if parts else "none")
            + f"; water tiles: {obs.get('water_tiles', 0)}"
        )
    return out


def _same_patch(old: list[dict[str, Any]], p: dict[str, Any]) -> dict[str, Any] | None:
    """The earlier patch whose bounds overlap this one's (ids do not survive)."""
    (ax0, ay0), (ax1, ay1) = p["bounds"]
    for q in old:
        (bx0, by0), (bx1, by1) = q["bounds"]
        if ax0 <= bx1 and bx0 <= ax1 and ay0 <= by1 and by0 <= ay1:
            return q
    return None
