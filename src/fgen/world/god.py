"""God power on a world (plan-phase11 item 1): what the outer agent does to the map
that play would not, every act on the ledger (``god`` names the power used).

``deploy_station`` runs the ``site`` flow on the world's own map: the station's demand
per resource from the recipes, chunk generation and obstacle clearing over the chosen
patches (god), the plan (``site_sweep.station_plan`` with a steam plant, offshore pumps
and a lab bank taking the product in place of a counting sink; no fixture may remain:
the world has no infinity chests), placement and routing, one blueprint build (god),
the recipes it needs unlocked (god; the planner never asks for this, the outer agent
does it for the force), the plant's start-up fuel (god), the technologies the pack
alone researches queued in prerequisite order (not god: a player does this through the
UI), then ``units/<name>.json`` for every built unit and the routes. Research the
queue may wait on (a prerequisite the game grants on a trigger, e.g. crafting the
first packs) is marked researched (god) only when ``--trigger`` says so; by default it
is left to the game and listed in the result.

No ``runtime.prepare`` / ``research_all`` here: the world's force state is the game's.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

from fgen import timing
from fgen.blueprint import objjson
from fgen.data.schema import GameData
from fgen.gen import anchor as an
from fgen.gen import buffer as bf
from fgen.gen import direct_chain as dc
from fgen.gen import lab_bank as lb
from fgen.gen import lab_block as lblk
from fgen.gen import mining_outlet as mo
from fgen.gen import power as pw
from fgen.gen import site_sweep as ss
from fgen.gen import smelting_block as sb
from fgen.geom.vec import Direction, Tile, Vec2
from fgen.layout.model import (
    Interface,
    Layout,
    MinRate,
    PlacedUnit,
    PortSpace,
    RateProfile,
    Unit,
)
from fgen.sim import lua
from fgen.sim.deployer import RconDeployer
from fgen.sim.rcon import RconClient
from fgen.sim.server import HeadlessServer
from fgen.sim.terrain import AABB_FN
from fgen.site.model import SiteError
from fgen.terrain.model import Area
from fgen.world import reconcile
from fgen.world.state import UnitRecord, World, WorldError, record_from_layout, world_root

ROUTES_RECORD = "routes"
ROUTES_FAMILY = "route"
PROP_PREFIXES = reconcile.SCENARIO_PREFIXES  # the freeplay wreck may be cleared for a build


# ---- technologies ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Tech:
    """A technology researched with one science pack alone, as the game reports it:
    ``unit_time_s`` is ``research_unit_energy`` (ticks) over the tick rate."""

    name: str
    count: int
    unit_time_s: float
    amount: int  # of the pack the station makes
    prerequisites: tuple[str, ...]
    # every research ingredient, ``(pack, amount per unit)`` (plan-phase12: technologies
    # that take several packs); empty for the one-pack case of older callers
    ingredients: tuple[tuple[str, int], ...] = ()


def pack_technologies(
    rcon: RconClient, gd: GameData, pack: str, packs: tuple[str, ...] | None = None
) -> list[Tech]:
    """The enabled, unresearched technologies whose research ingredients are exactly
    ``packs`` (default: ``pack`` alone), by name. ``pack`` is the one the station makes;
    ``amount`` is its amount per unit."""
    want = tuple(sorted(set(packs or (pack,))))
    if pack not in want:
        raise WorldError(f"{pack} is not among the packs {want}")
    tps = float(gd.constant("ticks_per_second"))
    out = rcon.lua_json(
        lua.PRELUDE
        + f"local want = {lua.lit(list(want))}\n"
        + "local set = {}\n"
        + "for _, n in ipairs(want) do set[n] = true end\n"
        + "local t = {}\n"
        + "for n, tech in pairs(F.technologies) do\n"
        + "  local ings = tech.research_unit_ingredients\n"
        + "  local ok = tech.enabled and not tech.researched and tech.research_unit_count > 0\n"
        + "           and #ings == #want\n"
        + "  if ok then for _, ing in ipairs(ings) do\n"
        + "    if not set[ing.name] then ok = false end end end\n"
        + "  if ok then\n"
        + "    local pre = {}\n"
        + "    for pn, _ in pairs(tech.prerequisites) do pre[#pre + 1] = pn end\n"
        + "    table.sort(pre)\n"
        + "    local amounts = {}\n"
        + "    for _, ing in ipairs(ings) do amounts[#amounts + 1] = {ing.name, ing.amount} end\n"
        + "    t[n] = {count=tech.research_unit_count, energy=tech.research_unit_energy,\n"
        + "            amounts=amounts, pre=pre}\n"
        + "  end\nend\n"
        + lua.emit("t")
    )
    techs = []
    for name, d in sorted((out or {}).items()):
        pre = d.get("pre") or []
        pre = list(pre.values()) if isinstance(pre, dict) else list(pre)
        amounts = d.get("amounts") or []
        amounts = list(amounts.values()) if isinstance(amounts, dict) else list(amounts)
        ings = tuple(sorted((str(a[0]), int(a[1])) for a in amounts))
        techs.append(
            Tech(
                str(name),
                int(d["count"]),
                float(d["energy"]) / tps,
                dict(ings)[pack],
                tuple(sorted(str(x) for x in pre)),
                ings,
            )
        )
    return techs


def research_order(techs: list[Tech]) -> list[str]:
    """Prerequisites first, names otherwise in order of the list (stable): a queue the
    game accepts. A prerequisite outside the list is assumed researched or granted."""
    names = {t.name: t for t in techs}
    done: list[str] = []
    seen: set[str] = set()

    def visit(n: str, trail: tuple[str, ...]) -> None:
        if n in seen:
            return
        if n in trail:
            raise ValueError(f"technology prerequisites form a cycle: {' -> '.join(trail)}")
        for p in names[n].prerequisites:
            if p in names:
                visit(p, (*trail, n))
        seen.add(n)
        done.append(n)

    for t in techs:
        visit(t.name, ())
    return done


def outside_prerequisites(rcon: RconClient, techs: list[Tech]) -> dict[str, dict[str, Any]]:
    """Prerequisites of ``techs`` that are neither in the list nor researched: what the
    queue waits on, with whether the game grants them on a trigger (a
    ``research_trigger`` such as crafting an item: on 2.1.23 the red pack's technology
    is granted for crafting one lab, which a blueprint build never does) and its
    kind."""
    names = {t.name for t in techs}
    want = sorted({p for t in techs for p in t.prerequisites} - names)
    if not want:
        return {}
    out = rcon.lua_json(
        lua.PRELUDE
        + f"local out = {{}}\nfor _, n in ipairs({lua.lit(want)}) do\n"
        + "  local tech = F.technologies[n]\n"
        + "  local rt = tech and tech.prototype.research_trigger\n"
        + "  if tech then out[n] = {researched=tech.researched, enabled=tech.enabled,\n"
        + "    trigger=(rt ~= nil), trigger_type=rt and rt.type} end\nend\n"
        + lua.emit("out")
    )
    return {k: v for k, v in (out or {}).items() if not v.get("researched")}


def grant_technologies(rcon: RconClient, names: list[str]) -> list[str]:
    """Mark technologies researched (god). Returns those that changed."""
    if not names:
        return []
    out = rcon.lua_json(
        lua.PRELUDE
        + f"local out = {{}}\nfor _, n in ipairs({lua.lit(sorted(set(names)))}) do\n"
        + "  local tech = F.technologies[n]\n"
        + "  if tech and not tech.researched then tech.researched = true; out[#out + 1] = n end\n"
        + "end\n"
        + lua.emit("out")
    )
    return [str(x) for x in (list(out.values()) if isinstance(out, dict) else out or [])]


def queue_research(rcon: RconClient, order: list[str]) -> dict[str, Any]:
    """``add_research`` for each name not researched and not already queued, in
    order (not god: the UI does the same). Returns what was added, what the game
    refused (a prerequisite it does not hold yet) and the queue after."""
    out = rcon.lua_json(
        lua.PRELUDE
        + "local queued = {}\nfor _, t in ipairs(F.research_queue) do queued[t.name] = true end\n"
        + "local added, refused = {}, {}\n"
        + f"for _, n in ipairs({lua.lit(order)}) do\n"
        + "  local tech = F.technologies[n]\n"
        + "  if tech and not tech.researched and not queued[n] then\n"
        + "    if F.add_research(n) then added[#added + 1] = n else refused[#refused + 1] = n end\n"
        + "  end\nend\n"
        + "local q = {}\nfor _, t in ipairs(F.research_queue) do q[#q + 1] = t.name end\n"
        + lua.emit("{added=added, refused=refused, queue=q}")
    )
    return {k: _lst(out.get(k)) for k in ("added", "refused", "queue")}


def research_state(rcon: RconClient, names: list[str] | None = None) -> dict[str, Any]:
    """The research queue (names, in order) and, of ``names``, those not researched."""
    out = rcon.lua_json(
        lua.PRELUDE
        + "local q, left = {}, {}\n"
        + "for _, t in ipairs(F.research_queue) do q[#q + 1] = t.name end\n"
        + f"for _, n in ipairs({lua.lit(list(names or []))}) do\n"
        + "  local tech = F.technologies[n]\n"
        + "  if tech and not tech.researched then left[#left + 1] = n end\nend\n"
        + lua.emit("{queue=q, left=left}")
    )
    return {k: _lst(out.get(k)) for k in ("queue", "left")}


def _lst(x: Any) -> list[Any]:
    if x is None:
        return []
    return list(x.values()) if isinstance(x, dict) else list(x)


def lab_params(techs: list[Tech], rate: float, pack: str, **over: Any) -> lb.LabBankParams:
    """The lab bank sized for the hungriest technology of the list (the shortest unit
    time, the largest pack amount): it keeps up with every one of them. The other packs
    the technologies take (``Tech.ingredients``) become the bank's ``extra`` belts, each
    at its largest amount."""
    if not techs:
        raise WorldError(f"no technology is researched with exactly these packs ({pack}, ...)")
    extra: dict[str, int] = {}
    for t in techs:
        for name, amount in t.ingredients:
            if name != pack:
                extra[name] = max(extra.get(name, 0), amount)
    if extra and "extra" not in over:
        over["extra"] = tuple(sorted(extra.items()))
    return lb.LabBankParams(
        rate=rate,
        unit_time_s=min(t.unit_time_s for t in techs),
        pack=pack,
        amount=max(t.amount for t in techs),
        **over,
    )


def co_products(lp: lb.LabBankParams) -> dict[str, float]:
    """The other packs the bank's labs eat, items/s at the station's rate: what the
    station makes besides its product (``StationSpec.co_products``)."""
    return {name: lp.rate * amount / lp.amount for name, amount in lp.extra}


CENTRE_KIND = "labs"
POWER_KIND = "power"  # plan-phase15 §2.4: the steam plant alone, sized in watts
KINDS = ("station", CENTRE_KIND, POWER_KIND)


def centre_packs(product: str, packs: Any, lab: dict[str, Any] | None) -> tuple[str, ...]:
    """The packs of a research centre (plan-phase15 §2.2), ``product`` first; refused
    past what the lab bank's generator feeds (belts: two, a chain: three)."""
    out = (product, *sorted({str(x) for x in (packs or ())} - {product}))
    feed = (lab or {}).get("feed", lb.LabBankParams.__dataclass_fields__["feed"].default)
    limit = lblk.max_packs() if feed == lblk.FEED else 3 if feed == "chain" else 2
    if len(out) > limit:
        how = {"chain": "a chain", lblk.FEED: "two edges (a block)"}.get(feed, "belts")
        raise WorldError(
            f"labs: {len(out)} packs ({', '.join(out)}), a lab bank fed by "
            f"{how} takes at most {limit} (more packs: `lab: {{feed: {lblk.FEED}}}`, up to "
            f"{lblk.max_packs()})"
        )
    return out


def centre_technologies(rcon: RconClient, gd: GameData, packs: tuple[str, ...]) -> list[Tech]:
    """What a research centre with inputs for ``packs`` can research (plan-phase15
    §2.2): the technologies of every non-empty subset of them -- labs holding red and
    green also research what takes red alone -- by name. ``Tech.amount`` is of the
    subset's first pack; the centre's sizing reads ``ingredients``."""
    from itertools import combinations

    want = tuple(sorted(set(packs)))
    out: dict[str, Tech] = {}
    for n in range(1, len(want) + 1):
        for sub in combinations(want, n):
            for t in pack_technologies(rcon, gd, sub[0], sub):
                out[t.name] = t
    return [out[n] for n in sorted(out)]


def centre_lab_params(
    techs: list[Tech], rate: float, packs: tuple[str, ...], gd: GameData, **over: Any
) -> lb.LabBankParams:
    """The lab bank of a research centre (plan-phase15 §2.2) that keeps up with ``rate``
    packs/s of each pack on every technology of ``techs``. Two sizes come out of the
    list, where :func:`lab_params` has one: the bank is generated for the hungriest
    technology (the shortest unit time, the largest amounts: what its inserters and
    its ports' capacity must carry), and it has as many labs as the slowest-eating one
    needs to eat ``rate`` (the longest unit time per pack -- a bank sized for the
    hungriest leaves packs on the belt whenever a slower technology is researched;
    world gamma, planner lesson 003). ``packs[0]`` is the bank's first belt."""
    if not techs:
        raise WorldError(f"no technology is researched with these packs ({', '.join(packs)})")
    amount: dict[str, int] = {}
    for t in techs:
        for name, a in t.ingredients:
            amount[name] = max(amount.get(name, 0), a)
    unused = [m for m in packs if m not in amount]
    if unused:
        raise WorldError(
            f"labs: no technology left to research takes {', '.join(unused)} with only "
            f"these packs ({', '.join(packs)})"
        )
    over = dict(over)
    floor = int(over.pop("min_labs", 1))
    over.setdefault("extra", tuple((m, amount[m]) for m in packs[1:]))
    # plan: the science park -- ``feed: block`` is the square block of ``gen.lab_block``
    make = lblk.LabBlockParams if over.get("feed") == lblk.FEED else lb.LabBankParams
    if make is lblk.LabBlockParams:  # what one lab eats on the technology that eats most
        speed = float(gd.entity(over.get("lab", "lab")).researching_speed or 0.0)
        over.setdefault(
            "intake_per_lab",
            max(speed * sum(a for _n, a in t.ingredients) / t.unit_time_s for t in techs),
        )
    base = make(
        rate=rate,
        unit_time_s=min(t.unit_time_s for t in techs),
        pack=packs[0],
        amount=amount[packs[0]],
        **over,
    )
    need = floor
    for t in techs:
        for _name, a in t.ingredients:
            per = lb.per_lab_rate(replace(base, unit_time_s=t.unit_time_s, amount=a), gd)
            need = max(need, math.ceil(rate / per - 1e-9))
    return replace(base, min_labs=need)


# ---- the station -----------------------------------------------------------------------------


def _entities_in(rcon: RconClient, area: Area) -> list[dict[str, Any]]:
    """Built or scenery entities in the area with their bounding boxes (no resources,
    no characters, nothing the obstacle clearing takes)."""
    a, b = area
    box = lua.area_lit(((a.x, a.y), (b.x + 1, b.y + 1)))
    out = rcon.lua_json(
        lua.PRELUDE
        + AABB_FN
        + "local out = {}\n"
        + f"for _, e in pairs(S.find_entities_filtered{{area={box}}}) do\n"
        + "  local t = e.type\n"
        + "  if t ~= 'resource' and t ~= 'character' and t ~= 'tree' and t ~= 'simple-entity'\n"
        + "     and t ~= 'item-entity' and t ~= 'corpse' and t ~= 'fish' then\n"
        # the same box the snapshot blocks tiles with: a diagonal cliff's bounding box is
        # the unrotated one plus an orientation, and read raw it covers tiles the cliff
        # does not (epsilon rehearsal 016: a route the planner had laid beside a cliff
        # was refused here)
        + "    local x0, y0, x1, y1 = aabb(e.bounding_box)\n"
        + "    out[#out + 1] = {name=e.name, type=t, force=e.force.name,\n"
        + "      lt={x0, y0}, rb={x1, y1}}\n"
        + "  end\nend\n"
        + lua.emit("out")
    )
    return [dict(e) for e in _lst(out)]


def _bb_tiles(e: dict[str, Any]) -> set[Tile]:
    import math

    lt, rb = _lst(e["lt"]), _lst(e["rb"])
    x0, y0 = math.floor(float(lt[0]) + 1e-6), math.floor(float(lt[1]) + 1e-6)
    x1, y1 = math.ceil(float(rb[0]) - 1e-6), math.ceil(float(rb[1]) - 1e-6)
    return {Tile(x, y) for x in range(x0, x1) for y in range(y0, y1)}


def _centre(e: dict[str, Any]) -> tuple[float, float]:
    lt, rb = _lst(e["lt"]), _lst(e["rb"])
    return (float(lt[0]) + float(rb[0])) / 2, (float(lt[1]) + float(rb[1])) / 2


def clear_props(rcon: RconClient, layout: Layout, gd: GameData, area: Area) -> dict[str, Any]:
    """Entities in the way of ``layout`` (world coordinates): scenery with a scenario
    prefix (the freeplay crash site) is destroyed (god); anything else in the way
    (a player's building) refuses the build. Returns what was removed."""
    tiles = layout.tiles(gd)
    removed: list[dict[str, Any]] = []
    blocking: list[dict[str, Any]] = []
    for e in _entities_in(rcon, area):
        if not (_bb_tiles(e) & tiles):
            continue
        (removed if str(e["name"]).startswith(PROP_PREFIXES) else blocking).append(e)
    if blocking:
        what = ", ".join(f"{e['name']} ({e['force']}) at {e['lt']}" for e in blocking[:6])
        raise WorldError(f"{len(blocking)} entities stand where the station goes: {what}")
    if removed:
        centres = [[e["name"], *_centre(e)] for e in removed]
        rcon.lua(
            lua.PRELUDE
            + f"for _, d in ipairs({lua.lit(centres)}) do\n"
            + "  for _, e in pairs(S.find_entities_filtered{name=d[1], position={d[2], d[3]},"
            + " radius=1}) do e.destroy() end\nend\n"
            + lua.emit("{ok=true}")
        )
    return {"removed": [{"name": e["name"], "at": e["lt"]} for e in removed]}


def station_records(
    site: Any,
    conn: Any,
    main: list[PlacedUnit],
    rec_name: Callable[[str], str],
    *,
    grid: str | None = None,
    draw: float = 0.0,
    **common: Any,
) -> list[UnitRecord]:
    """What a deploy writes after the build (plan-phase17 §2.3: one place, so the seam
    test checks the same records the world gets): every unit of ``main`` with its ports
    (:func:`unit_ports`) and fixed-end keys (:func:`fixed_end_meta`), the grid it is on
    (``grid``, the deployed plant joined; else the station's own plant) and, on its own
    plant, the grid's books; then the routes record (none without ``conn``). ``common``
    (``blueprint_sha``, ``product``, ``rate``) goes on every unit record,
    ``blueprint_sha`` also on the routes."""
    own = next((u for u in main if u.unit.meta.get("family") == pw.FAMILY), None)
    on_grid = grid if grid is not None else (rec_name(own.name) if own is not None else None)
    out = []
    for u in main:
        more = dict(fixed_end_meta(site, u.name))
        if on_grid is not None:
            more["grid"] = on_grid
        if u is own:
            more["power"] = grid_meta(u.unit, draw)
        out.append(
            record_from_layout(
                rec_name(u.name),
                str(u.unit.meta.get("family")),
                site.world(u.name).layout,
                Tile(0, 0),
                params=u.unit.meta.get("params"),
                **common,
                ports=unit_ports(site, u.name, rec_name),
                **more,
            )
        )
    if conn is not None:
        sha = {k: common[k] for k in ("blueprint_sha",) if k in common}
        out.append(
            record_from_layout(
                rec_name(ROUTES_RECORD), ROUTES_FAMILY, conn.layout, Tile(0, 0), **sha
            )
        )
    return out


def recipes_of(layout: Layout) -> list[str]:
    return sorted({str(p.extra["recipe"]) for p in layout.placements if p.extra.get("recipe")})


def unit_ports(
    site: Any, name: str, rename: Callable[[str], str] | None = None
) -> list[dict[str, Any]]:
    """The contract rows of ``name``'s material ports (``site_sweep.ports``: port, link,
    role, material, lane, input ``rate`` / ``min_rate``, output ``initial`` /
    ``depletion_s_lower_bound``) with where each port is in the world (``tile``,
    ``direction``, ``kind``): what a unit record keeps as ``meta["ports"]`` so the planner
    can hold the game's counters against the contracts (plan-phase11 §9.3)."""
    from fgen.site.model import Endpoint

    def where(i: Interface) -> dict[str, Any]:
        # plan-phase13 §2.1: enough of the contract to rebuild the port as a supply end
        # in a later plan (:func:`record_unit`): the belt at the port and its lead space
        return {
            "kind": i.kind,
            "tile": [i.tile.x, i.tile.y],
            "direction": int(i.direction),
            "entity": i.entity,
            **(
                {"approach": i.space.approach, "upstream": i.space.upstream}
                if i.space is not None
                else {}
            ),
        }

    try:
        pu = site.placed(name)
    except SiteError:
        return []  # not a unit of this site: no rows
    if an.is_anchor(pu.unit):
        return anchor_ports(site, name, rename)
    if bf.is_buffer(pu.unit):
        return buffer_ports(site, name)
    out = []
    for row in ss.ports(site):
        unit, k = str(row["port"]).rsplit("#", 1)
        if unit != name:
            continue
        i = site.interface(Endpoint(unit, int(k)))
        out.append({**row, **where(i)})
    if pu.unit.meta.get("family") == lb.FAMILY:
        # plan-phase15 §2.2: a research centre's pack inputs are open -- nothing is linked
        # and no fixture stands there; a later station delivers to them (``deliver``).
        # ``accepts``: what the labs can eat of that pack (the port's capacity)
        listed = {r["port"] for r in out}
        for k, i in enumerate(site.world(name).interfaces):
            ep = str(Endpoint(name, k))
            if i.kind != "item" or i.role != "input" or ep in listed:
                continue
            out.append(
                {
                    "port": ep,
                    "link": None,
                    "role": i.role,
                    "material": i.material,
                    "lane": i.lane,
                    "rate": i.rate,
                    "free": True,
                    "accepts": i.rate,
                    "linked_to": None,
                    **where(i),
                }
            )
    return out


def fixed_end_meta(site: Any, name: str) -> dict[str, Any]:
    """What a unit record keeps besides its ports so the unit can stand in a later plan
    as a fixed end (plan-phase15 §2.3, :func:`record_unit`), in world coordinates:
    ``belt_terminals`` -- where its belts end on purpose (a lab bank's pack belts) --
    and ``power_port`` -- the pole its network is joined at, so the later station's
    poles are wired to it (one pole network per site). Keys with nothing to say are
    left out (an anchor has neither)."""
    w = site.world(name)
    out: dict[str, Any] = {}
    ends = [[t.x, t.y] for t in w.meta.get("belt_terminals", [])]
    if ends:
        out["belt_terminals"] = ends
    power = next((i for i in w.interfaces if i.kind == "power" and i.entity), None)
    if power is not None:
        pos = power.position
        out["power_port"] = {
            "tile": [power.tile.x, power.tile.y],
            "direction": int(power.direction),
            "entity": power.entity,
            **({"position": [pos.x, pos.y]} if pos is not None else {}),
        }
    return out


def buffer_ports(site: Any, name: str) -> list[dict[str, Any]]:
    """The contract rows of a chest buffer (holo 2026-11-11): its input (fixed rate) and
    its output (on demand, ``limit``), each with where it is, and on the output row the
    reading -- ``chests``: how many, ``slots``: usable slots in all, ``area``: the box to
    sum chest contents over (the ``stock`` query's ``area``)."""
    from fgen.site.model import Endpoint

    w = site.world(name)
    lo, hi = bf.chest_area(w)
    link = {str(ep): ln.label for ln in site.links for ep in (ln.src, ln.dst)}
    out = []
    for k, i in enumerate(w.interfaces):
        if i.kind != "item":
            continue
        ep = str(Endpoint(name, k))
        row: dict[str, Any] = {
            "port": ep,
            "link": link.get(ep),
            "role": i.role,
            "material": i.material,
            "lane": i.lane,
            "kind": i.kind,
            "tile": [i.tile.x, i.tile.y],
            "direction": int(i.direction),
            "entity": i.entity,
        }
        if i.space is not None:
            row |= {"approach": i.space.approach, "upstream": i.space.upstream}
        if i.role == "input":
            row["rate"] = i.rate
        else:
            row |= {
                "on_demand": True,
                "limit": i.rate_profile.limit if i.rate_profile else None,
                "chests": w.meta["buffer"]["stacks"],
                "slots": w.meta["buffer"]["slots"],
                "area": [[lo.x, lo.y], [hi.x, hi.y]],
            }
        out.append(row)
    return out


def anchor_ports(
    site: Any, name: str, rename: Callable[[str], str] | None = None
) -> list[dict[str, Any]]:
    """The contract rows of an anchor unit (plan-phase13 §2.1): its input, every consumer
    output with the link it serves and ``linked_to`` (the consumer's record name, via
    ``rename``, and port), and every spare output with ``link`` / ``linked_to`` null and
    ``free`` = the reserve a later station may take from it."""
    from fgen.site.model import Endpoint

    rename = rename or (lambda n: n)
    pu = site.placed(name)
    unit = pu.unit
    world = site.world(name)
    reserve = float((unit.meta.get("params") or {}).get("reserve", 0.0))
    spare = set(an.spare_ports(unit))
    by_ep = {}
    for ln in site.links:
        for ep in (ln.src, ln.dst):
            if ep.unit == name:
                by_ep[ep.iface] = ln
    out = []
    for k, i in enumerate(world.interfaces):
        if i.kind != "item" or i.material is None:
            continue
        ln = by_ep.get(k)
        row: dict[str, Any] = {
            "port": str(Endpoint(name, k)),
            "link": ln.label if ln is not None else None,
            "role": i.role,
            "material": i.material,
            "lane": i.lane,
            "kind": i.kind,
            "tile": [i.tile.x, i.tile.y],
            "direction": int(i.direction),
            "entity": i.entity,
        }
        if i.space is not None:
            row.update({"approach": i.space.approach, "upstream": i.space.upstream})
        if i.role == "input":
            row.update({"min_rate": i.min_rate(), "rate": i.rate})
        else:
            row["initial"] = i.fixed_rate()
            if k in spare:
                row.update({"spare": True, "free": reserve, "linked_to": None})
            elif ln is not None:
                row["linked_to"] = f"{rename(ln.dst.unit)}#{ln.dst.iface}"
        out.append(row)
    return out


def record_unit(rec: UnitRecord) -> PlacedUnit:
    """A deployed unit as a fixed end of a later plan (plan-phase13 §2.1): its
    placements as recorded (world coordinates, so the pose is the identity) and one
    interface per recorded port -- a spare output promises its ``free`` reserve. Units
    recorded before ports carried their belt entity cannot be supply ends."""
    ports = rec.meta.get("ports") or []
    ifaces = []
    for row in ports:
        if row.get("kind") != "item":
            continue
        if not row.get("entity"):
            raise WorldError(
                f"record {rec.name!r} predates port entities in meta.ports; it cannot supply "
                "a later station (deploy it again or backfill its ports)"
            )
        role = row["role"]
        rate: float | None
        if role == "output" and "free" in row:
            # a spare port gives whatever is asked, up to what is still free (the rest
            # goes down the anchor's trunk or backs up): on demand, so a later station
            # that takes less -- onto one lane of a row's feed -- is not refused
            rate, req = None, ()
            prof = RateProfile.on_demand(float(row["free"] or 0.0))
        elif role == "output" and row.get("on_demand"):
            # a buffer's or a whole-patch mine's port: whatever is asked, up to its limit
            rate, req = None, ()
            prof = RateProfile.on_demand(float(row["limit"]) if row.get("limit") else None)
        elif role == "output":
            rate = float(row.get("initial") or 0.0)
            prof = RateProfile.fixed(rate)
            req: tuple[MinRate, ...] = ()
        elif "accepts" in row:
            # plan-phase15 §2.2/§2.3: an input a station delivers to (a research centre's
            # pack port, open or taken): it takes up to ``accepts`` and asks nothing --
            # a station may deliver less than the labs can eat
            rate, prof, req = float(row.get("accepts") or 0.0), None, ()
        else:
            rate = float(row.get("rate") or 0.0)
            prof = None
            mr = row.get("min_rate")
            req = (MinRate(float(mr)),) if mr is not None else ()
        space = PortSpace(row["approach"], int(row["upstream"])) if row.get("approach") else None
        ifaces.append(
            Interface(
                "item",
                str(row["material"]),
                Tile(int(row["tile"][0]), int(row["tile"][1])),
                Direction(int(row["direction"])),
                row.get("lane", "both"),
                rate,
                role,
                [f"deployed unit {rec.name}: recorded contract"],
                rate_profile=prof,
                requires=req,
                entity=row.get("entity"),
                space=space,
            )
        )
    pp = rec.meta.get("power_port")
    if pp:  # plan-phase15 §2.3: its poles are part of the later site's one pole network
        pos = pp.get("position")
        ifaces.append(
            Interface(
                "power",
                None,
                Tile(int(pp["tile"][0]), int(pp["tile"][1])),
                Direction(int(pp["direction"])),
                None,
                None,
                "input",
                [f"deployed unit {rec.name}: its pole network"],
                entity=pp["entity"],
                position=Vec2(float(pos[0]), float(pos[1])) if pos else None,
            )
        )
    unit = Unit(
        Layout(list(rec.placements)),
        ifaces,
        {
            "family": rec.family,
            "anchor": True,  # its tiles are the snapshot's occupied ones: not "unbuildable"
            "record": rec.name,
            "params": rec.meta.get("params"),
            "belt_terminals": [
                Tile(int(t[0]), int(t[1])) for t in rec.meta.get("belt_terminals") or []
            ],
        },
    )
    return PlacedUnit(rec.name, unit)


def resolve_supplies(w: World, supplies: dict[str, str]) -> dict[str, tuple[PlacedUnit, int]]:
    """``material -> "record#k"`` (a spare output of a deployed anchor, or any free output
    port of a deployed unit) into the planner's ``external`` map. Refuses a port that is
    not an output of that material, is linked already, or has nothing free."""
    recs = {r.name: r for r in w.records()}
    units: dict[str, PlacedUnit] = {}
    out: dict[str, tuple[PlacedUnit, int]] = {}
    for material, ref in supplies.items():
        name, _, k_s = str(ref).rpartition("#")
        if not name or not k_s.isdigit():
            raise WorldError(f"supply of {material}: {ref!r} is not RECORD#PORT")
        rec = recs.get(name)
        if rec is None:
            raise WorldError(f"supply of {material}: no record {name!r} in world {w.name!r}")
        k = int(k_s)
        # a port row names the site's unit ("iron-anchor#2"), the record the station's
        # ("red.iron-anchor"): match on the port index
        rows = [
            r
            for r in (rec.meta.get("ports") or [])
            if str(r.get("port", "")).rsplit("#", 1)[-1] == str(k)
        ]
        if not rows:
            raise WorldError(f"supply of {material}: record {name!r} has no port #{k}")
        row = rows[0]
        if row.get("role") != "output" or str(row.get("material")) != material:
            raise WorldError(f"{name}#{k} is not an output of {material}")
        if row.get("linked_to"):
            raise WorldError(f"{name}#{k} is already linked to {row['linked_to']}")
        if row.get("link") and not row.get("spare"):
            raise WorldError(f"{name}#{k} already feeds {row['link']} (not a spare port)")
        if units.get(name) is None:
            units[name] = record_unit(rec)
        pu = units[name]
        kk = next(
            (
                j
                for j, i in enumerate(pu.unit.interfaces)
                if [i.tile.x, i.tile.y] == list(row["tile"]) and i.role == "output"
            ),
            None,
        )
        if kk is None:
            raise WorldError(f"{name}#{k}: port not rebuilt from the record")
        out[material] = (pu, kk)
    return out


def resolve_delivery(w: World, ref: str, material: str) -> tuple[PlacedUnit, int]:
    """``"record#k"`` -- a free input port of a deployed unit (a research centre's pack
    port, plan-phase15 §2.3) -- into the planner's ``deliver`` end. Refuses a port that
    is not an input of ``material``, is not open to deliveries, or is taken already."""
    name, _, k_s = str(ref).rpartition("#")
    if not name or not k_s.isdigit():
        raise WorldError(f"deliver {material}: {ref!r} is not RECORD#PORT")
    rec = next((r for r in w.records() if r.name == name), None)
    if rec is None:
        raise WorldError(f"deliver {material}: no record {name!r} in world {w.name!r}")
    rows = [
        r for r in (rec.meta.get("ports") or []) if str(r.get("port", "")).rsplit("#", 1)[-1] == k_s
    ]
    if not rows:
        raise WorldError(f"deliver {material}: record {name!r} has no port #{k_s}")
    row = rows[0]
    if row.get("role") != "input" or str(row.get("material")) != material:
        raise WorldError(f"{name}#{k_s} is not an input of {material}")
    if row.get("linked_to"):
        raise WorldError(f"{name}#{k_s} is already fed by {row['linked_to']}")
    if "accepts" not in row or not row.get("free"):
        raise WorldError(f"{name}#{k_s} is not a free input (it is fed inside its own station)")
    pu = record_unit(rec)
    kk = next(
        (
            j
            for j, i in enumerate(pu.unit.interfaces)
            if [i.tile.x, i.tile.y] == list(row["tile"]) and i.role == "input"
        ),
        None,
    )
    if kk is None:
        raise WorldError(f"{name}#{k_s}: port not rebuilt from the record")
    return pu, kk


def link_delivery(
    w: World, site: Any, deliver: tuple[PlacedUnit, int], rec_name: Any, tick: int | None
) -> list[dict[str, Any]]:
    """After a build: mark the deployed input port a station delivers to as taken (the
    producer's record name and port, what it brings) -- the mirror of
    :func:`link_supplies`; one ``deploy.link`` ledger line."""
    from fgen.site.model import Endpoint

    pu, k = deliver
    rec = next(r for r in w.records() if r.name == pu.name)
    iface = pu.unit.interfaces[k]
    ln = next((x for x in site.links if x.dst == Endpoint(pu.name, k)), None)
    if ln is None:
        return []
    src = site.interface(ln.src)
    rate = ss.port_rate(src)
    tile = [iface.tile.x, iface.tile.y]
    for row in rec.meta.get("ports") or []:
        if list(row.get("tile") or []) == tile and row.get("role") == "input":
            row["linked_to"] = f"{rec_name(ln.src.unit)}#{ln.src.iface}"
            row["link"] = f"{rec_name(ln.src.unit)}>{iface.material}"
            row["free"] = False
            row["delivered"] = rate
    w.write_record(rec)
    line = {
        "material": iface.material,
        "from": f"{rec_name(ln.src.unit)}#{ln.src.iface}",
        "to": f"{pu.name}#{k}",
        "rate": rate,
        "accepts": iface.rate,
    }
    w.ledger_append("deploy.link", tick=tick, god="link to a deployed port", **line)
    return [line]


def plant_product() -> str:
    """What a plant station's records and site record carry as ``product`` (its
    ``rate`` is the watts asked): the plant's engine -- an identity, nothing is made."""
    return pw.SteamPowerParams(demand_w=0.0).engine


def grid_meta(plant_unit: Any, drawn_w: float) -> dict[str, Any]:
    """The bookkeeping a deployed plant's record keeps (plan-phase15 §2.4):
    ``capacity_w`` (what its engines and boilers make), ``demand_w`` (what it was sized
    for), ``drawn_w`` (the peak draw of everything on its grid so far: its own station
    at first) and ``loads`` (the stations that joined later: ``{station, w}``)."""
    m = plant_unit.meta["power"]
    return {
        "capacity_w": float(m["capacity_w"]),
        "demand_w": float(m["demand_w"]),
        "drawn_w": float(drawn_w),
        "loads": [],
    }


_MEASURE = """
local pole
for _, e in pairs(S.find_entities_filtered{type = "electric-pole", position = ARG.at,
                                           radius = 1}) do pole = e end
if not pole then return {error = "no pole at the plant's power port"} end
local st = pole.electric_network_statistics
local P = defines.flow_precision_index.ten_minutes
local names = {}
for n, _ in pairs(st.output_counts) do names[#names + 1] = n end
local peak, n = 0, 0
for i = 1, ARG.samples do
  local s = 0
  for _, nm in ipairs(names) do
    s = s + st.get_flow_count{name = nm, category = "output", precision_index = P,
                              sample_index = i, count = false}
  end
  if s > peak then peak = s end
  n = n + 1
end
return {peak = peak, samples = n, outputs = names, tick = game.tick}
"""


def measured_draw(rcon: RconClient, gd: GameData, plant: UnitRecord) -> dict[str, Any]:
    """The plant's grid's highest generation over the game's ten-minute statistics (its
    samples are averages of J per tick, VERIFY §33), in W, with the tick it was read at
    and the window in ticks (scaffold request 023: books by peak ran at three times the
    draw)."""
    pp = plant.meta.get("power_port")
    if not pp:
        raise WorldError(f"grid basis measured: {plant.name} keeps no power_port")
    n = int(gd.constant("flow_samples_ten_minutes"))
    tps = float(gd.constant("ticks_per_second"))
    at = pp.get("position") or [pp["tile"][0] + 0.5, pp["tile"][1] + 0.5]
    code = (
        lua.PRELUDE
        + f"local ARG = {lua.lit({'at': at, 'samples': n})}\n"
        + "local out = (function()\n"
        + _MEASURE
        + "\nend)()\n"
        + lua.emit("out")
    )
    out = rcon.lua_json(code)
    if not isinstance(out, dict) or out.get("error"):
        raise WorldError(f"grid basis measured: {out}")
    return {
        "peak_w": float(out["peak"]) * tps,
        "tick": int(out["tick"]),
        "window_ticks": int(10 * 60 * tps),
    }


def booked_since(plant: UnitRecord, tick: int) -> float:
    """W of the loads booked on the plant at ``tick`` or later (loads booked before
    loads carried a tick count as older)."""
    loads = (plant.meta.get("power") or {}).get("loads") or []
    return sum(float(x["w"]) for x in loads if x.get("tick") is not None and x["tick"] >= tick)


def resolve_grid(
    w: World,
    plant: str,
    at: str | None = None,
    ends: Any = (),
    measured: dict[str, Any] | None = None,
) -> ss.GridSpec:
    """``grid: "RECORD"`` -- a deployed plant -- into the planner's
    :class:`site_sweep.GridSpec` (plan-phase15 §2.4). The pole to chain from: a fixed
    end the station already has (``ends``: its supply and delivery units) when one of
    them is on that grid and carries a pole -- nothing is added then; else ``at`` (a
    record of that grid with a ``power_port``), else the plant itself. Refuses a record
    that is no plant, keeps no bookkeeping, or an ``at`` that is not on the grid."""
    recs = {r.name: r for r in w.records()}
    rec = recs.get(str(plant))
    if rec is None:
        raise WorldError(f"grid: no record {plant!r} in world {w.name!r}")
    book = rec.meta.get("power")
    if rec.family != pw.FAMILY or not isinstance(book, dict) or "capacity_w" not in book:
        raise WorldError(
            f"grid: {plant} is not a plant with grid bookkeeping (family {rec.family}; plants "
            "deployed before plan-phase15 keep none)"
        )

    def on_grid(r: Any) -> bool:
        return r.name == rec.name or r.meta.get("grid") == rec.name

    end = None
    if at is not None:
        r = recs.get(str(at))
        if r is None:
            raise WorldError(f"grid_at: no record {at!r} in world {w.name!r}")
        if not on_grid(r):
            raise WorldError(f"grid_at: {at} is not on {plant}'s grid")
        if not r.meta.get("power_port"):
            raise WorldError(f"grid_at: {at} keeps no pole to chain from (no power_port)")
        end = record_unit(r)
    else:
        joined = [
            pu
            for pu in ends
            if pu.name in recs and on_grid(recs[pu.name]) and recs[pu.name].meta.get("power_port")
        ]
        if not joined:
            if not rec.meta.get("power_port"):
                raise WorldError(f"grid: {plant} keeps no pole to chain from (no power_port)")
            end = record_unit(rec)
    drawn = float(book.get("drawn_w") or 0.0)
    if measured is not None:  # request 023: what the grid did draw, plus what joined since
        since = int(measured["tick"]) - int(measured["window_ticks"])
        drawn = float(measured["peak_w"]) + booked_since(rec, since)
    return ss.GridSpec(rec.name, end, float(book["capacity_w"]), drawn)


def link_grid(w: World, plant: str, station: str | None, watts: float, tick: int | None) -> dict:
    """After a build: the station's peak draw goes onto the plant's books (``loads``,
    ``drawn_w``); one ``deploy.power`` ledger line."""
    rec = next(r for r in w.records() if r.name == plant)
    book = rec.meta["power"]
    book.setdefault("loads", []).append({"station": station, "w": float(watts), "tick": tick})
    book["drawn_w"] = float(book.get("drawn_w") or 0.0) + float(watts)
    w.write_record(rec)
    line = {
        "plant": plant,
        "station": station,
        "w": float(watts),
        "drawn_w": book["drawn_w"],
        "capacity_w": book["capacity_w"],
    }
    w.ledger_append("deploy.power", tick=tick, god="joined a deployed plant's grid", **line)
    return line


def link_supplies(
    w: World,
    site: Any,
    external: dict[str, tuple[PlacedUnit, int]],
    rec_name: Any,
    tick: int | None,
) -> list[dict[str, Any]]:
    """After a build: mark the tapped ports of the deployed records as linked (the new
    consumer's record name and port) and take what they feed from their siblings'
    ``free`` reserve; one ``deploy.link`` ledger line per tap."""
    from fgen.site.model import Endpoint

    recs = {r.name: r for r in w.records()}
    out = []
    for material, (pu, k) in external.items():
        rec = recs[pu.name]
        iface = pu.unit.interfaces[k]
        taken = 0.0
        dst = None
        for ln in site.links:
            if ln.src == Endpoint(pu.name, k):
                dst = site.interface(ln.dst)
                taken += dst.min_rate() or dst.fixed_rate() or 0.0
                dst_ep = ln.dst
        if dst is None:
            continue
        tile = [iface.tile.x, iface.tile.y]
        for row in rec.meta.get("ports") or []:
            if list(row.get("tile") or []) == tile and row.get("role") == "output":
                row["linked_to"] = f"{rec_name(dst_ep.unit)}#{dst_ep.iface}"
                row["initial"] = taken
                row["link"] = f"{material}>{rec_name(dst_ep.unit)}"
            elif row.get("spare") and not row.get("linked_to"):
                row["free"] = max(0.0, float(row.get("free") or 0.0) - taken)
        w.write_record(rec)
        line = {
            "material": material,
            "from": f"{pu.name}#{k}",
            "to": f"{rec_name(dst_ep.unit)}#{dst_ep.iface}",
            "rate": taken,
            "free_left": max(
                (float(r.get("free") or 0.0) for r in rec.meta["ports"] if r.get("spare")),
                default=0.0,
            ),
        }
        w.ledger_append("deploy.link", tick=tick, god="link to a deployed port", **line)
        out.append(line)
    return out


def _resources_for(
    gd: GameData,
    product: str,
    rate: float,
    params: dict[str, Any] | None,
    extra: dict[str, float] | None = None,
    stop: frozenset[str] = frozenset(),
    mined: bool = False,
):
    from fgen.cli import plan_params, site_demand

    demand, parts = site_demand(gd, product, rate, extra, stop=stop, mined=mined)
    site_params = plan_params(json.dumps(params) if params else None, demand)
    return demand, parts, site_params


def solve_cache_dir() -> Path | None:
    """Where the world's planning keeps solved chains between processes (plan-phase14
    §3.4): ``$FGEN_SOLVE_CACHE`` (empty: off), else ``.cache/solve`` beside ``world/``."""
    env = os.environ.get("FGEN_SOLVE_CACHE")
    if env is not None:
        return Path(env) if env else None
    return world_root().parent / ".cache" / "solve"


def _spec_json(
    product: str,
    rate: float,
    decisions: Any,
    params: Any,
    radius: int,
    margin: int,
    window_s: float,
    lab: Any,
    station: str | None,
    packs: Any,
    anchors: Any,
    supplies: Any,
    buffers: Any = None,
    mines: Any = None,
    blocks: Any = None,
    outlet: Any = None,
    kind: str = "station",
    near: Any = None,
    deliver: Any = None,
    watts: Any = None,
    grid: Any = None,
) -> dict[str, Any]:
    """The item's spec as a site record keeps it: what was asked, in the request's own
    words (the answer file by name and content hash)."""
    out: dict[str, Any] = {
        "product": product,
        "rate": rate,
        "params": params,
        "lab": lab,
        "station": station,
        "packs": list(packs) if packs else None,
        "anchors": anchors,
        "buffers": buffers or None,
        "mines": mines or None,
        "blocks": list(blocks) if blocks else None,
        "outlet": outlet or None,
        "kind": kind if kind != "station" else None,
        "near": list(near) if near is not None else None,
        "deliver": f"{deliver[0].name}#{deliver[1]}" if deliver is not None else None,
        "watts": watts,
        "grid": grid.plant if grid is not None else None,
        "grid_at": grid.end.name if grid is not None and grid.end is not None else None,
        "supplies": {m: f"{pu.name}#{k}" for m, (pu, k) in (supplies or {}).items()} or None,
        "radius": radius,
        "margin": margin,
        "window_s": window_s,
    }
    if decisions is not None:
        out["decisions"] = getattr(decisions, "name", None)
        text = json.dumps(objjson.encode(decisions), sort_keys=True)
        out["decisions_sha"] = hashlib.sha256(text.encode()).hexdigest()[:16]
    return {k: v for k, v in out.items() if v is not None}


def _timing_report(spans: list[dict[str, Any]]) -> dict[str, Any]:
    """Plan-phase14 §3.0: seconds per stage of one planning run, the chains one by one
    and the placement attempts one by one (``route.*`` are inside ``route``, ``chain``
    inside ``station_plan``, ``place`` / ``route`` inside ``place_and_route``)."""
    tries: dict[int, dict[str, Any]] = {}
    for r in spans:
        if r["name"] in ("place", "route"):
            t = tries.setdefault(r["attempt"], {"attempt": r["attempt"]})
            t[r["name"] + "_s"] = r["s"]
            if r.get("error"):
                t["error"] = r["error"]
    return {
        "totals_s": timing.totals(spans),
        "chains": [{"product": r["product"], "s": r["s"]} for r in spans if r["name"] == "chain"],
        "attempts": [tries[k] for k in sorted(tries)],
    }


def _fill_spec(
    spec: Any,
    gd: GameData,
    lp: Any,
    extra: Any,
    anchor_specs: Any,
    external: Any,
    buffer_specs: Any = None,
    mine_specs: Any = None,
    blocks: Any = None,
    outlet: Any = None,
    centre: bool = False,
    near: Any = None,
    deliver: Any = None,
    watts: Any = None,
    grid: Any = None,
) -> None:
    if lp is not None:
        gen = lblk.generate if isinstance(lp, lblk.LabBlockParams) else lb.generate
        spec.consumer = lambda gd_, product_, rate_: gen(lp, gd_)
    spec.outlet = outlet  # plan-phase15 §2.1: no labs, the product leaves by spare ports
    spec.labs_only = centre  # §2.2: the lab bank alone, its inputs open
    spec.near = Tile(int(near[0]), int(near[1])) if near is not None else None
    spec.deliver = deliver  # §2.3: the product goes into a deployed unit's free input
    spec.plant_only = watts is not None  # §2.4: the plant alone, sized to ``watts``
    spec.plant_w = float(watts or 0.0)
    spec.grid = grid  # §2.4: a deployed plant's grid, no plant of the station's own
    spec.co_products = dict(extra)
    spec.anchors = anchor_specs
    spec.external = external
    spec.buffers = dict(buffer_specs or {})
    spec.mines = dict(mine_specs or {})
    spec.blocks = tuple(blocks or ())


def record_fit(record: Any, terrain: Any, gd: GameData) -> list[str]:
    """Why a site record cannot be built on ``terrain`` (empty: it fits). Its units
    already on the map (``external``) are not built and not checked."""
    from fgen.site.model import Site

    ext = set(record.summary.get("external") or [])
    problems = Site(terrain, [u for u in record.units if u.name not in ext]).check(gd)
    blocked = sorted(t for t in record.conn.layout.tiles(gd) if not terrain.can_build(t))
    if blocked:
        problems.append(f"{len(blocked)} route tiles are not free, e.g. {blocked[0]}")
    return problems


def _prepare_record(w: World, srv: HeadlessServer, gd: GameData, record: Any) -> Any:
    """The terrain a site record is built on: its own extent, checked as the map is now
    with trees and rocks counted as free (they would be cleared) -- refused before
    anything is cleared -- then cleared and read again."""
    from dataclasses import replace

    from fgen.sim import clear
    from fgen.sim import site_measure as sm
    from fgen.sim.terrain import RconTerrain

    rt = RconTerrain(srv.rcon)
    area = sm.site_area(record.site(None), record.conn, gd)
    box = [[area[0].x, area[0].y], [area[1].x, area[1].y]]
    tick0 = srv.tick()
    rt.generate(area)
    now = rt.snapshot(area, generate=False)
    soft = clear.entity_tiles(srv.rcon, area, clear.CLEARABLE_TYPES)
    problems = record_fit(record, replace(now, occupied=now.occupied - soft), gd)
    if problems:
        w.ledger_append(
            "deploy.refused",
            tick=tick0,
            blueprint_sha=record.sha,
            work_area=box,
            problems=len(problems),
            god="chunk generation",
        )
        raise WorldError(
            f"site record {record.sha} does not fit the map as it is now (nothing was "
            "cleared or built): " + "; ".join(problems)
        )
    cleared = clear.clear_obstacles(srv.rcon, area)
    w.ledger_append(
        "deploy.prepare",
        tick=tick0,
        blueprint_sha=record.sha,
        cleared=cleared,
        work_area=box,
        god="chunk generation + obstacle clearing",
    )
    return rt.snapshot(area, generate=False)


def deploy_station(
    w: World,
    srv: HeadlessServer,
    gd: GameData,
    *,
    product: str,
    rate: float,
    decisions: Any | None = None,
    params: dict[str, Any] | None = None,
    radius: int = 150,
    margin: int = 45,
    window_s: float = 7200.0,
    trigger: bool = False,
    dry_run: bool = False,
    lab: dict[str, Any] | None = None,
    station: str | None = None,
    packs: tuple[str, ...] | None = None,
    anchors: dict[str, dict[str, Any]] | None = None,
    supplies: dict[str, tuple[PlacedUnit, int]] | None = None,
    queue: bool = True,
    buffers: dict[str, dict[str, Any]] | None = None,
    mines: dict[str, dict[str, Any]] | None = None,
    blocks: list[str] | tuple[str, ...] | None = None,
    outlet: dict[str, Any] | int | None = None,
    kind: str = "station",
    near: tuple[int, int] | list[int] | None = None,
    deliver: tuple[PlacedUnit, int] | None = None,
    watts: float | None = None,
    grid: ss.GridSpec | None = None,
    record: Any | None = None,
    base: Any | None = None,
    release: dict[str, Any] | None = None,
    source: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build ``product`` at ``rate``/s with its labs in the world (module docstring).
    Plan-phase14 §3.1/§3.2: every plan, routed or not, is written to the library as a
    site record (``source``: who asked, for its index line); with ``record`` (a
    :class:`fgen.blueprint.siterecord.SiteRecord`) nothing is solved, placed or routed
    -- the record's units and routes are checked against the terrain as it is now and
    built (the check comes before any clearing: a refused record leaves the map alone).
    Plan-phase14 §3.3: with ``base`` (a site record, finished or not) the plan is pinned
    to it (:mod:`fgen.site.pin`): its units stay where they are and its routes are kept,
    but for ``release`` (``{"units": [...], "links": [...]}``; an unfinished base without
    one lets go of the unit its planner would have moved next).
    Plan-phase13 §2.1: ``anchors`` (material -> ``AnchorSpec`` fields) puts an anchor
    unit with spare outputs on those materials; ``supplies`` (:func:`resolve_supplies`)
    feeds those materials from deployed units' ports -- they are fixed ends of the plan,
    neither rebuilt nor recorded again, their records only noting the new link.
    ``buffers`` (material -> ``BufferSpec`` fields; holo 2026-11-11) puts a chest buffer
    on those materials' way out of their producer (:mod:`fgen.gen.buffer`).
    ``mines`` (material -> ``MineSpec`` fields) mines those materials' patches whole,
    one outlet each (``site_sweep.patch_mine``); ``blocks`` (materials) smelts those in
    a double-row block (:mod:`fgen.gen.smelting_block`). All three are off by default.
    Plan-phase15 §2.1: ``outlet`` (``{"ports": N}`` or N) makes an outlet station --
    ``product`` is any material the station can make (mined, smelted, a chain's), no
    labs are built, no technology is read or queued, and the product leaves through N
    spare ports a later station takes with ``supplies`` (``site_sweep.OutletSpec``).
    Plan-phase15 §2.2: ``kind="labs"`` builds a research centre -- the lab bank alone
    (with its plant), one input per pack of ``packs`` (``product`` = the first belt's),
    sized by :func:`centre_lab_params`; the inputs stay open (recorded ``free`` /
    ``accepts``), nothing is made, no research is queued; it stands nearest ``near``
    (default: the spawn). §2.3: ``deliver`` (:func:`resolve_delivery`) sends the
    product into such an input of a deployed unit instead of labs of its own: a fixed
    end like a supply, the station makes its product only (no other pack), and the
    technologies of ``packs`` are read and queued as for a station with labs.
    §2.4: ``kind="power"`` builds a plant station -- the steam plant alone, sized to
    ``watts`` (its own draw and its fuel mine's on top), fuel from its own mine or from
    ``supplies``; ``product`` / ``rate`` are then the plant's engine and the watts (an
    identity). Its record keeps the grid's books (:func:`grid_meta`). ``grid``
    (:func:`resolve_grid`) puts any station on a deployed plant's grid instead of
    building a plant: refused when its peak draw does not fit, booked on the plant's
    record after the build (:func:`link_grid`, one ``deploy.power`` line).
    ``packs``: every pack the labs' technologies take (default: ``product`` alone); the
    station makes the others too, at the technologies' ratio (``co_products``).
    ``params``: ``SiteParams`` fields over the defaults of a station without supply
    fixtures (``power: steam``, ``water: pump``, every demanded resource mined);
    ``lab``: ``LabBankParams`` fields but ``rate`` / ``unit_time_s`` / ``pack`` /
    ``amount``. ``dry_run`` plans and routes, writes and builds nothing. Returns a
    report; the ledger holds one line per act."""
    from fgen.compare.families import SiteFamily, SiteParams
    from fgen.gen.power import SteamPowerParams
    from fgen.gen.sweep import blueprint_sha
    from fgen.sim import site_measure as sm
    from fgen.site import pin
    from fgen.site.build import plan_and_connect, require_supply

    if kind not in KINDS:
        raise WorldError(f"kind {kind!r}: one of {', '.join(KINDS)}")
    plant = kind == POWER_KIND
    if plant:  # §2.4: an identity for the records; nothing is made
        if watts is None or not float(watts) > 0:
            raise WorldError(f"power: `watts` must be positive, got {watts!r}")
        product, rate = plant_product(), float(watts)
    elif watts is not None:
        raise WorldError("watts: what a plant station is sized to (kind: power)")
    for what, r in (("site record", record), ("base", base)):
        if r is not None and (r.summary["product"], r.summary["rate"]) != (product, rate):
            raise WorldError(
                f"{what} {r.sha} makes {r.summary['product']} at {r.summary['rate']:g}/s, "
                f"the item asks {product} at {rate:g}/s"
            )
    if record is not None and base is not None:
        raise WorldError("`blueprint` builds a record as it is, `base` plans on one: not both")
    if record is not None and not record.ok:
        raise WorldError(f"site record {record.sha} is an unfinished plan: it cannot be built")
    if w.records() and not station:
        raise WorldError(
            f"world {w.name!r} already holds units ({', '.join(r.name for r in w.records())}); "
            "name this station (spec field `station` / --station) so its records are "
            "told apart"
        )
    if station and not re.fullmatch(r"[a-z0-9][a-z0-9-]*", station):
        raise WorldError(f"station name {station!r}: lower-case letters, digits and dashes")
    rec_name = (lambda n: f"{station}.{n}") if station else (lambda n: n)
    rcon = srv.rcon
    centre = kind == CENTRE_KIND
    if near is not None and not (centre or plant):
        raise WorldError(
            "near: where a research centre stands (kind: labs) or the shore a plant station "
            "is anchored nearest (kind: power); a station is placed by its links"
        )
    outlet_spec = None
    fuel_name = SteamPowerParams(demand_w=0.0).fuel
    if plant:
        given = {
            "outlet": outlet,
            "deliver": deliver,
            "lab": lab,
            "packs": packs,
            "blocks": blocks,
            "grid": grid,
        }
        bad = sorted(k for k, v in given.items() if v)
        if bad:
            raise WorldError(
                f"power: a plant station is the plant and its fuel alone (no {', '.join(bad)})"
            )
        for m in (*(anchors or {}), *(buffers or {}), *(mines or {}), *(supplies or {})):
            if m != fuel_name:
                raise WorldError(
                    f"power: a plant station handles its fuel ({fuel_name}) only, not {m}"
                )
        techs, lp, extra = [], None, {}
    elif centre:
        given = {
            "outlet": outlet,
            "deliver": deliver,
            "anchors": anchors,
            "supplies": supplies,
            "buffers": buffers,
            "mines": mines,
            "blocks": blocks,
        }
        bad = sorted(k for k, v in given.items() if v)
        if bad:
            raise WorldError(
                "labs: a research centre makes nothing and takes what is delivered to it "
                f"(no {', '.join(bad)})"
            )
        pack_list = centre_packs(product, packs, lab)
        techs = centre_technologies(rcon, gd, pack_list)
        lp = centre_lab_params(techs, rate, pack_list, gd, **(lab or {}))
        extra = {}
    elif deliver is not None:
        if outlet is not None:
            raise WorldError("deliver: the product goes to a deployed port, not to an outlet")
        if lab:
            raise WorldError("deliver: the labs are the deployed unit's (no `lab` here)")
        port = deliver[0].unit.interfaces[deliver[1]]
        if port.rate is not None and rate > port.rate + 1e-9:
            raise WorldError(
                f"deliver: {deliver[0].name}#{deliver[1]} accepts {port.rate:g}/s of "
                f"{product}, the station makes {rate:g}/s"
            )
        # the technologies of ``packs`` are queued as for a station with labs; a product
        # that is no pack has none
        techs, lp, extra = pack_technologies(rcon, gd, product, packs), None, {}
    elif outlet is not None:
        if lab or packs:
            raise WorldError("outlet: an outlet station has no labs (no `lab`, no `packs`)")
        try:
            fields = dict(outlet) if isinstance(outlet, dict) else {"ports": outlet}
            outlet_spec = ss.OutletSpec(**fields)
        except (TypeError, ValueError) as exc:
            raise WorldError(f"outlet: {exc}") from exc
        outlet = asdict(outlet_spec)
        techs, lp, extra = [], None, {}
    else:
        techs = pack_technologies(rcon, gd, product, packs)
        lp = lab_params(techs, rate, product, **(lab or {}))
        extra = co_products(lp)
    external = dict(supplies or {})
    anchor_specs = {m: an.AnchorSpec(**dict(a)) for m, a in (anchors or {}).items()}
    try:
        buffer_specs = {m: bf.BufferSpec(**dict(b or {})) for m, b in (buffers or {}).items()}
    except (TypeError, ValueError) as exc:
        raise WorldError(f"buffers: {exc}") from exc
    try:
        mine_specs = {m: ss.MineSpec(**dict(v or {})) for m, v in (mines or {}).items()}
    except (TypeError, ValueError) as exc:
        raise WorldError(f"mines: {exc}") from exc
    if centre or plant:
        # nothing is made: the only resource is the plant's fuel (none with fixture power,
        # on a deployed plant's grid, or when the fuel comes from a deployed port)
        from fgen.cli import plan_params

        fuel_res = sorted(n for n, r in gd.resources.items() if r.product == fuel_name)[:1]
        if grid is not None or fuel_name in external:
            fuel_res = []
        site_params = plan_params(json.dumps(params) if params else None, dict.fromkeys(fuel_res))
        if site_params["power"] != "steam" and "resources" not in (params or {}):
            site_params["resources"] = []
        if plant and site_params["power"] != "steam":
            raise WorldError("power: a plant station is a steam plant (params power: steam)")
        demand = {}
        parts = {
            "meaning": "a plant station makes nothing; its fuel is mined here or supplied"
            if plant
            else "a research centre makes nothing; its plant's fuel is mined here"
        }
    else:
        try:
            demand, parts, site_params = _resources_for(
                gd,
                product,
                rate,
                params,
                extra,
                stop=frozenset(external),
                mined=outlet is not None or deliver is not None,
            )
        except ValueError as exc:
            if outlet is None and deliver is None:
                raise
            raise WorldError(f"{'outlet' if outlet is not None else 'deliver'}: {exc}") from exc
        if grid is not None:
            # §2.4: no plant here, so no plant's fuel: the recipes' ore alone (the rows'
            # fuel included) decides which resources the station mines
            from fgen.cli import plan_params

            demand = dict(parts["recipes"])
            site_params = plan_params(json.dumps(params) if params else None, demand)
    sp = SiteParams(
        product=product, rate=rate, **{**site_params, "resources": tuple(site_params["resources"])}
    )
    SiteFamily().check(sp)
    resources = list(sp.resources)
    tick0 = srv.tick()
    t_prep = time.monotonic()
    if record is not None:
        snap, patches, info, god_used = _prepare_record(w, srv, gd, record), {}, {}, None
    else:
        snap, patches, info = sm.real_map_prepare(
            srv,
            gd,
            resources,
            radius=radius,
            margin=margin,
            decisions=decisions,
            water=sp.power == "steam" and grid is None,
            water_near=fuel_name,
            pumps_near=() if centre or plant else tuple(ss.pump_resources(gd, product, resources)),
            # the ports it is supplied from and delivers to, and the spot a research
            # centre stands by, are part of the ground it is planned on
            also=(
                *(pu.unit.interfaces[k].tile for pu, k in external.values()),
                *([deliver[0].unit.interfaces[deliver[1]].tile] if deliver is not None else []),
                *([Tile(int(near[0]), int(near[1]))] if near is not None else []),
                *([Tile(0, 0)] if centre and near is None else []),
                # §2.4: the pole of the grid the station is chained to
                *(
                    i.tile
                    for i in (grid.end.unit.interfaces if grid and grid.end else ())
                    if i.kind == "power"
                ),
            ),
        )
        god_used = "chunk generation + obstacle clearing"
    spans: list[dict[str, Any]] = [{"name": "prepare", "s": round(time.monotonic() - t_prep, 3)}]
    if god_used:
        w.ledger_append(
            "deploy.prepare",
            tick=tick0,
            product=product,
            rate=rate,
            demand=demand,
            resources=resources,
            decisions=decisions.name if decisions is not None else None,
            patches={r: p.describe() for r, p in patches.items()},
            cleared=info.get("cleared"),
            work_area=info.get("work_area"),
            god=god_used,
        )
    spec = None if record is not None else SiteFamily.spec(sp, snap, patches, window_s, decisions)
    if spec is not None:
        _fill_spec(
            spec,
            gd,
            lp,
            extra,
            anchor_specs,
            external,
            buffer_specs,
            mine_specs,
            blocks,
            outlet_spec,
            centre,
            near,
            deliver,
            watts if plant else None,
            grid,
        )
    from fgen.blueprint import siterecord as sr

    fixed_ends = {pu.name for pu, _ in external.values()}
    if deliver is not None:
        fixed_ends.add(deliver[0].name)
    if grid is not None and grid.end is not None:
        fixed_ends.add(grid.end.name)
    pin_info: dict[str, Any] = {}

    def keep(site_: Any, conn_: Any, log_: Any, ok: bool, **info: Any) -> Any:
        rec = sr.build(
            site_,
            conn_,
            gd,
            ok=ok,
            product=product,
            rate=rate,
            log=log_,
            external=fixed_ends,
            ports={u.name: unit_ports(site_, u.name) for u in site_.units} if ok else None,
            spec=_spec_json(
                product,
                rate,
                decisions,
                params,
                radius,
                margin,
                window_s,
                lab,
                station,
                packs,
                anchors,
                supplies,
                buffers,
                mines,
                blocks,
                outlet,
                kind,
                near,
                deliver,
                watts if plant else None,
                grid,
            ),
            world=w.name,
            **pin_info,
            **info,
        )
        sr.write(rec, source)
        return rec

    if record is not None:
        s0 = record.summary
        site = record.site(snap)
        conn, log = record.conn, record.log
        plan_supplies: list[dict[str, Any]] = list(s0.get("supplies") or [])
        plan_sha = record.sha
    else:
        with timing.collect() as rows:
            try:
                with timing.span("station_plan"), dc.solve_cache(solve_cache_dir()):
                    plan = ss.station_plan(gd, snap, spec)
                if base is not None:
                    rel = release or {}
                    units = rel.get("units")
                    if units is None and not rel.get("links"):
                        units = pin.default_release(base.ok, base.log)
                    with timing.span("pin"):
                        pinned = pin.apply(
                            plan,
                            base.units,
                            base.links,
                            base.conn,
                            release_units=units or (),
                            release_links=rel.get("links") or (),
                        )
                    pin_info.update(base=base.sha, pin=pinned)
                require_supply(plan)
                with timing.span("place_and_route"):
                    site, conn, log = plan_and_connect(plan, gd)
            except Exception as exc:
                exc.timing = _timing_report(spans + rows)  # type: ignore[attr-defined]
                exc.pin_info = dict(pin_info)  # type: ignore[attr-defined]
                part, conn_part = getattr(exc, "site", None), getattr(exc, "conn", None)
                if part is not None and conn_part is not None:
                    rec = keep(
                        part,
                        conn_part,
                        getattr(exc, "attempts", None),
                        False,
                        error=f"{type(exc).__name__}: {getattr(exc, 'reason', None) or exc}",
                        failed_link=getattr(exc, "link", None),
                        timing=exc.timing,  # type: ignore[attr-defined]
                    )
                    exc.blueprint_sha = rec.sha  # type: ignore[attr-defined]
                raise
        spans += rows
        plan_supplies = [s for s in plan.supplies if s.get("external")]
        plan_sha = keep(
            site, conn, log, True, supplies=plan_supplies, timing=_timing_report(spans)
        ).sha
    left = sm.fixture_names(site)
    if left:
        raise WorldError(f"fixtures remain, the world has none: {', '.join(left)}")
    main = [u for u in site.units if u.name not in fixed_ends]
    # the deployed supply ends are on the map already: only the new units and the routes
    lay = Layout(
        [p for u in main for p in site.world(u.name).layout.placements] + conn.layout.placements
    )
    row, _ = ss.plan_row(f"{product}-{rate:g}", site, gd, placement=log)
    # §2.4: the station's peak draw; held against the plant's books here too when the
    # site comes from a record (a plan was checked before placement, ``join_grid``)
    draw = ss.draw_w(gd, [u.unit for u in main])
    power_rep: dict[str, Any] = {}
    if grid is not None:
        if grid.capacity_w is not None and grid.drawn_w + draw > grid.capacity_w + 1e-6:
            raise WorldError(
                f"grid: {grid.plant} makes {grid.capacity_w / 1e6:g} MW, "
                f"{grid.drawn_w / 1e6:g} MW are drawn already, this station draws "
                f"{draw / 1e6:g} MW at peak"
            )
        power_rep = {
            "power": {
                "grid": grid.plant,
                "at": grid.end.name if grid.end is not None else None,
                "draw_w": draw,
                "capacity_w": grid.capacity_w,
                "drawn_w_before": grid.drawn_w,
            }
        }
    own_plant = next((u for u in main if u.unit.meta.get("family") == pw.FAMILY), None)
    if plant:  # §2.4: the plant alone; nothing is researched
        assert own_plant is not None
        books = grid_meta(own_plant.unit, draw)
        power_rep = {"power": {**books, "record": rec_name(own_plant.name)}}
        ends: dict[str, Any] = {"kind": kind, "watts": float(watts or 0.0)}
    elif centre:  # §2.2: the labs and their open inputs; nothing is queued (no pack yet)
        bank = site.world(ss.CONSUMER_NAME)
        ends = {
            "kind": kind,
            "packs": list(pack_list),
            "technologies": [asdict(t) for t in techs],
            "lab_params": asdict(lp),
            "labs": bank.meta["labs"],
            "inputs": {
                str(r["material"]): {
                    "port": f"{rec_name(ss.CONSUMER_NAME)}#{str(r['port']).rsplit('#', 1)[-1]}",
                    "accepts": r["accepts"],
                }
                for r in unit_ports(site, ss.CONSUMER_NAME)
                if r.get("free")
            },
        }
    elif deliver is not None:  # §2.3: the labs are the deployed unit's
        ends = {
            "packs": list(packs or (product,)),
            "technologies": [asdict(t) for t in techs],
            "order": research_order(techs),
            "deliver": f"{deliver[0].name}#{deliver[1]}",
        }
    elif lp is not None:
        ends = {
            "packs": list(packs or (product,)),
            "co_products": extra,
            "technologies": [asdict(t) for t in techs],
            "order": research_order(techs),
            "lab_params": asdict(lp),
            "labs": site.world(ss.CONSUMER_NAME).meta["labs"],
        }
    else:  # an outlet station: nothing is researched with what it makes
        ends = {"outlet": outlet}
    report: dict[str, Any] = {
        "product": product,
        "rate": rate,
        **ends,
        **power_rep,
        "units": {u.name: u.unit.meta.get("family") for u in main},
        "entities": len(lay.placements),
        "recipes": recipes_of(lay),
        "demand": parts,
        "placement": log,
        "render": row.get("render"),
        "connection": row.get("connection"),
        "anchors": {
            u.name: {
                "material": u.unit.meta["params"]["material"],
                "spare_ports": [f"{u.name}#{k}" for k in an.spare_ports(u.unit)],
                "reserve": u.unit.meta["params"]["reserve"],
            }
            for u in main
            if an.is_anchor(u.unit)
        },
        "buffers": {
            u.name: {
                "material": u.unit.meta["buffer"]["material"],
                "rate": u.unit.meta["params"]["rate"],
                "grow_to": u.unit.meta["params"]["grow_to"],
                "chests": u.unit.meta["buffer"]["stacks"],
                "slots": u.unit.meta["buffer"]["slots"],
                "area": [[t.x, t.y] for t in bf.chest_area(site.world(u.name))],
            }
            for u in main
            if bf.is_buffer(u.unit)
        },
        "mines": {
            u.name: {
                "material": o.material,
                "limit": ss.port_rate(o),
                "rows": u.unit.meta["outlet"]["rows"],
                "rows_rate": u.unit.meta["outlet"]["rows_rate"],
                "drills": u.unit.meta["anchor"]["drills"],
            }
            for u in main
            if mo.is_outlet(u.unit)
            for o in [ss._one_output(u.unit)[1]]
        },
        "blocks": [u.name for u in main if u.unit.meta.get("family") == sb.FAMILY],
        "supplies": plan_supplies,
        "timing": _timing_report(spans),
        "blueprint_sha": plan_sha,
        "from_record": record is not None,
        **pin_info,
        "dry_run": dry_run,
    }
    if dry_run:
        return report
    area = sm.site_area(site, conn, gd)
    props = clear_props(rcon, lay, gd, area)
    if props["removed"]:
        w.ledger_append("deploy.props", tick=srv.tick(), god="scenario props removed", **props)
    # recipes first: an assembler built on a locked recipe never crafts (VERIFY §11)
    before = rcon.lua_json(lua.enable_recipes(recipes_of(lay)))
    unlocked = sorted(n for n, was in (before or {}).items() if not was)
    if unlocked:
        w.ledger_append("deploy.recipes", tick=srv.tick(), recipes=unlocked, god="recipes unlocked")
    sha = blueprint_sha(Unit(lay, meta={"icon": product}), gd)
    dep = RconDeployer(rcon, gd)
    rep = dep.place_layout(lay, Tile(0, 0), icon=product)
    w.ledger_append(
        "deploy.build",
        tick=srv.tick(),
        blueprint_sha=sha,
        entities=rep.entities,
        revived=rep.revived,
        failed=rep.failed,
        units=report["units"],
        god="blueprint build",
    )
    fuel = sm.startup(srv, gd, site)
    w.ledger_append("deploy.fuel", tick=srv.tick(), god="start-up fuel", **fuel)
    # §2.4: whose grid the station's units are on -- its own plant's, or the deployed
    # plant's it joined -- and, on a plant's record, the grid's books
    for rec in station_records(
        site,
        conn,
        main,
        rec_name,
        grid=grid.plant if grid is not None else None,
        draw=draw,
        blueprint_sha=sha,
        product=product,
        rate=rate,
    ):
        w.write_record(rec)
    links = link_supplies(w, site, external, rec_name, srv.tick()) if external else []
    if deliver is not None:
        links += link_delivery(w, site, deliver, rec_name, srv.tick())
    if grid is not None:
        report["power"]["booked"] = link_grid(w, grid.plant, station, draw, srv.tick())
    if report.get("order"):  # a station whose packs reach labs (its own or a centre's)
        waits = outside_prerequisites(rcon, techs)
        if trigger and waits:
            granted = grant_technologies(rcon, [n for n, v in waits.items() if v.get("trigger")])
            if granted:
                w.ledger_append(
                    "deploy.technologies",
                    tick=srv.tick(),
                    granted=granted,
                    god="trigger technologies marked researched",
                )
            waits = outside_prerequisites(rcon, techs)
        if queue:
            q = queue_research(rcon, report["order"])
            w.ledger_append("research.queue", tick=srv.tick(), waits_on=sorted(waits), **q)
        else:  # plan-phase17 §2 (phase 16 researched turrets and armour it did not want)
            q = {"queued": [], "skipped": "queue: false (the player queues research)"}
        report.update({"research": q, "waits_on": waits})
    report.update(
        {
            "blueprint_sha": sha,
            "built": {"entities": rep.entities, "revived": rep.revived, "failed": rep.failed},
            "props": props,
            "recipes_unlocked": unlocked,
            "fuel": fuel,
            "station": station,
            "records": [rec_name(u.name) for u in main] + [rec_name(ROUTES_RECORD)],
            "links": links,
        }
    )
    return report


def research(
    w: World,
    srv: HeadlessServer,
    gd: GameData,
    pack: str,
    *,
    trigger: bool = False,
    packs: tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """(Re)queue every technology researched with exactly ``packs`` (default: ``pack``
    alone), prerequisites first; with ``trigger`` the trigger prerequisites are granted
    first (god)."""
    rcon = srv.rcon
    techs = pack_technologies(rcon, gd, pack, packs)
    waits = outside_prerequisites(rcon, techs)
    out: dict[str, Any] = {"technologies": [t.name for t in techs]}
    if trigger and waits:
        granted = grant_technologies(rcon, [n for n, v in waits.items() if v.get("trigger")])
        if granted:
            w.ledger_append(
                "research.technologies",
                tick=srv.tick(),
                granted=granted,
                god="trigger technologies marked researched",
            )
            out["granted"] = granted
        waits = outside_prerequisites(rcon, techs)
    q = queue_research(rcon, research_order(techs))
    w.ledger_append("research.queue", tick=srv.tick(), waits_on=sorted(waits), **q)
    return {**out, **q, "waits_on": waits}


PLANT_KEYS = ("plant", "capacity_w", "drawn_w", "free_w", "loads", "poles_at")


def open_ports(w: World, recs: list[UnitRecord] | None = None) -> dict[str, list[dict[str, Any]]]:
    """What later stations can attach to, from the records alone (plan-phase17 §2.2,
    ``fgen world ports``): ``outputs`` -- unlinked spare outputs (``supplies``; ``free`` is
    the rate still free), ``inputs`` -- open inputs nobody feeds (``deliver``; ``accepts``),
    ``plants`` -- plants that keep grid books (``grid``; capacity, booked draw, the poles a
    station can chain from), ``poles`` -- every record's power port with its grid. Each
    port row names its record, ``record#k``, material, tile and the record's grid."""
    recs = w.records() if recs is None else recs
    outputs: list[dict[str, Any]] = []
    inputs: list[dict[str, Any]] = []
    plants: list[dict[str, Any]] = []
    poles: list[dict[str, Any]] = []
    for r in recs:
        grid = r.meta.get("grid")
        book = r.meta.get("power")
        if r.family == pw.FAMILY and isinstance(book, dict) and "capacity_w" in book:
            cap, drawn = float(book["capacity_w"]), float(book.get("drawn_w") or 0.0)
            plants.append(
                {
                    "plant": r.name,
                    "capacity_w": cap,
                    "drawn_w": drawn,
                    "free_w": max(0.0, cap - drawn),
                    "loads": list(book.get("loads") or []),
                    # where a station can be chained on: the grid's records with a pole
                    "poles_at": {
                        x.name: x.meta["power_port"]["tile"]
                        for x in recs
                        if x.meta.get("power_port")
                        and (x.name == r.name or x.meta.get("grid") == r.name)
                    },
                }
            )
        if r.meta.get("power_port"):
            pp = r.meta["power_port"]
            poles.append(
                {"record": r.name, "entity": pp.get("entity"), "tile": pp.get("tile"), "grid": grid}
            )
        for row in r.meta.get("ports") or []:
            name = f"{r.name}#{str(row.get('port')).rsplit('#', 1)[-1]}"
            base = {"record": r.name, "material": row.get("material"), "port": name}
            where = {"tile": row.get("tile"), "grid": grid}
            if row.get("role") == "input" and row.get("free") and not row.get("linked_to"):
                inputs.append({**base, "accepts": row.get("accepts"), **where})
            if row.get("spare") and not row.get("linked_to"):
                outputs.append({**base, "free": row.get("free"), **where})
    return {"outputs": outputs, "inputs": inputs, "plants": plants, "poles": poles}


def deployed_facts(w: World, q: dict[str, Any]) -> None:
    """What the world's records say about the candidates (scaffold request 013): each
    candidate patch gets ``mined_by`` -- the deployed mining units standing on it
    (record, drills, what the outlet gives, whether it takes the whole patch) -- and the
    question file ``spare_ports``: every unlinked spare output a later station may name
    in ``supplies`` (material, ``record#port``, the rate still free); with a plant that
    keeps grid books deployed also ``plants`` (plan-phase15 §2.4); with a research
    centre deployed also ``free_inputs``: the open inputs a station may ``deliver`` to
    (plan-phase15 §2.3). Read from the records alone; a world without records adds
    nothing."""
    recs = w.records()
    if not recs:
        return
    op = open_ports(w, recs)
    spare = [{k: x[k] for k in ("material", "port", "free", "tile")} for x in op["outputs"]]
    inputs = [{k: x[k] for k in ("material", "port", "accepts", "tile")} for x in op["inputs"]]
    plants = [{k: x[k] for k in PLANT_KEYS} for x in op["plants"]]
    mines: list[tuple[str, tuple[float, float], dict[str, Any]]] = []
    for r in recs:
        rows = r.meta.get("ports") or []
        # plan-phase18: an oil field's pumpjacks stand on wells as drills on ore
        if r.family not in (ss.MINING_FAMILY, ss.FIELD_FAMILY):
            continue
        drills = [p for p in r.placements if p.name == (r.meta.get("params") or {}).get("drill")]
        outs = [row for row in rows if row.get("role") == "output"]
        if not drills or not outs:
            continue
        cx = sum(p.position.x for p in drills) / len(drills)
        cy = sum(p.position.y for p in drills) / len(drills)
        whole: bool | None = bool(outs[0].get("on_demand"))
        if r.family == ss.FIELD_FAMILY:
            whole = None  # decided per candidate below: how many of its wells are taken
        mines.append(
            (
                str(outs[0].get("material")),
                (cx, cy),
                {
                    "record": r.name,
                    "drills": len(drills),
                    "gives": sum(float(o.get("limit") or o.get("initial") or 0.0) for o in outs),
                    "whole_patch": whole,
                },
            )
        )
    for res, entry in (q.get("patches") or {}).items():
        for cand in entry.get("candidates") or []:
            (x0, y0), (x1, y1) = cand["bounds"]
            # the drills' middle inside the candidate's box, the material the resource's
            on = [
                m for mat, (cx, cy), m in mines if mat == res and x0 <= cx <= x1 and y0 <= cy <= y1
            ]
            if on:
                if any(m["whole_patch"] is None for m in on):
                    # an oil field: a well holds one pumpjack, every well taken is the
                    # field whole (a field's candidate counts its wells as tiles)
                    taken = sum(int(m["drills"]) for m in on)
                    whole = taken >= int(cand.get("tiles") or 0)
                    on = [{**m, "whole_patch": whole} for m in on]
                cand["mined_by"] = on
    q["spare_ports"] = {
        "meaning": "unlinked spare outputs of deployed units: name one in `supplies` "
        '({"<material>": "<port>"}) to take the material from it instead of making it; '
        "`free` is the rate it can still give. A candidate patch's `mined_by` lists the "
        "deployed mines standing on it (`whole_patch`: it takes the patch whole -- a new "
        "mine there finds no room; take from its spare port)",
        "ports": spare,
    }
    if plants:  # plan-phase15 §2.4: deployed plants and what they still have
        q["plants"] = {
            "meaning": "deployed plants: name one in `grid` and the station builds no plant "
            "of its own, its poles are chained to that grid (from `grid_at`, one of "
            "`poles_at`, default: an end the station already uses there, else the plant); "
            "`free_w` = capacity less the peak draw booked so far -- a station drawing "
            "more is refused",
            "plants": plants,
        }
    if inputs:  # plan-phase15 §2.2/§2.3: a research centre's pack ports nobody feeds yet
        q["free_inputs"] = {
            "meaning": "open inputs of deployed units (a research centre's pack ports): name "
            'one in `deliver` ("<port>") and the station sends its product there instead of '
            "building labs; `accepts` is the most it takes",
            "ports": inputs,
        }


def write_questions(
    w: World,
    srv: HeadlessServer,
    gd: GameData,
    *,
    product: str,
    rate: float,
    params: dict[str, Any] | None,
    radius: int,
    out: Path,
    by: str = "outer",
    extra: dict[str, float] | None = None,
) -> dict[str, Any]:
    """``fgen ask site`` on the world's own map (the ``ask`` command snapshots a fresh
    map of the same settings, not this one): the question file for an answer under
    ``world/<name>/decisions/``. Chunk generation is the only touch (god) — none when
    ``by`` is the planner, whose ``srv`` is a throwaway instance of a snapshot."""
    from fgen.cli import questions_for
    from fgen.sim import site_measure as sm

    demand, parts, site_params = _resources_for(gd, product, rate, params, extra)
    tick = srv.tick()
    q = questions_for(
        srv, gd, product, rate, demand, parts, site_params, radius, window=sm.WARMUP_CAP_S
    )
    deployed_facts(w, q)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(q, indent=1, sort_keys=True) + "\n")
    w.ledger_append(
        "ask",
        by=by,
        tick=tick,
        product=product,
        rate=rate,
        radius=radius,
        file=str(out),
        **({"co_products": extra} if extra else {}),
        **({"god": "chunk generation"} if by == "outer" else {}),
    )
    return q


__all__ = [
    "ROUTES_FAMILY",
    "ROUTES_RECORD",
    "Tech",
    "clear_props",
    "co_products",
    "deploy_station",
    "deployed_facts",
    "grant_technologies",
    "lab_params",
    "outside_prerequisites",
    "pack_technologies",
    "queue_research",
    "recipes_of",
    "research",
    "research_order",
    "write_questions",
]
