"""Probes: small read-only questions to the running game (plan-phase11 §2, the
reconciler's second part). Each returns plain data; :mod:`fgen.world.reconcile` turns
it into sentences. Only names and ``defines`` appear in the Lua; no game numbers."""

from __future__ import annotations

from typing import Any

from fgen.geom.vec import Tile
from fgen.sim import lua
from fgen.sim.rcon import RconClient
from fgen.terrain.model import Area, Patch, Terrain, patches


def _lua_area(area: Area) -> lua.Area:
    a, b = area
    return (a.x, a.y), (b.x + 1, b.y + 1)


def square(radius: int) -> Area:
    return Tile(-radius, -radius), Tile(radius - 1, radius - 1)


def overview(rcon: RconClient) -> dict[str, Any]:
    """Tick, speed, whether the clock is paused (``paused``: ``game.tick_paused``), who
    is connected, research state and the force's item production / consumption totals
    (``LuaFlowStatistics``: input = produced, output = consumed)."""
    return rcon.lua_json(
        lua.PRELUDE
        + "local players, online = {}, {}\n"
        + "for _, p in pairs(game.players) do table.insert(players, p.name) end\n"
        + "for _, p in pairs(game.connected_players) do table.insert(online, p.name) end\n"
        + "local n, t, done = 0, 0, {}\n"
        + "for name, tech in pairs(F.technologies) do t = t + 1\n"
        + "  if tech.researched then n = n + 1; table.insert(done, name) end end\n"
        + "table.sort(done)\n"
        + "local cur = F.current_research\n"
        + "local st = F.get_item_production_statistics(S)\n"
        + lua.emit(
            "{tick=game.tick, speed=game.speed, paused=game.tick_paused, "
            "players=players, online=online, "
            "researched=n, technologies=t, researched_names=done, "
            "current_research=cur and cur.name or nil, "
            "research_progress=cur and F.research_progress or nil, "
            "queue_size=#F.research_queue, "
            "produced=st.input_counts, consumed=st.output_counts, "
            "evolution=F.get_evolution_factor(S)}"
        )
    )


def electric(rcon: RconClient, area: Area) -> dict[str, Any]:
    """The player force's electric networks in the area and the entities short of
    power (``status`` low_power / no_power), by name."""
    return rcon.lua_json(
        lua.PRELUDE
        + f"local A = {lua.area_lit(_lua_area(area))}\n"
        + "local nets, short, consumers, poles = {}, {}, 0, 0\n"
        + "for _, e in pairs(S.find_entities_filtered{area=A, force=F}) do\n"
        + "  local id = e.electric_network_id\n"
        + "  if id then nets[tostring(id)] = true end\n"
        + "  if e.type == 'electric-pole' then poles = poles + 1 end\n"
        + "  local p = e.prototype.electric_energy_source_prototype\n"
        + "  if p and e.type ~= 'electric-pole' then consumers = consumers + 1 end\n"
        + "  local s = e.status\n"
        + "  if s == defines.entity_status.low_power or s == defines.entity_status.no_power "
        + "then short[e.name] = (short[e.name] or 0) + 1 end\n"
        + "end\n"
        + "local k = 0\nfor _ in pairs(nets) do k = k + 1 end\n"
        + lua.emit("{networks=k, poles=poles, consumers=consumers, short=short}")
    )


def labs(rcon: RconClient, area: Area) -> dict[str, Any]:
    """Labs in the area by status name."""
    return rcon.lua_json(
        lua.PRELUDE
        + "local names = {}\nfor k, v in pairs(defines.entity_status) do names[v] = k end\n"
        + f"local A = {lua.area_lit(_lua_area(area))}\n"
        + "local out = {}\n"
        + "for _, e in pairs(S.find_entities_filtered{area=A, force=F, type='lab'}) do\n"
        + "  local s = names[e.status] or tostring(e.status)\n"
        + "  out[s] = (out[s] or 0) + 1\nend\n"
        + lua.emit("{labs=out}")
    )


def obstacles(rcon: RconClient, area: Area) -> dict[str, int]:
    """Neutral entities (trees, rocks, cliffs, fish) in the area by type."""
    out = rcon.lua_json(
        lua.PRELUDE
        + f"local A = {lua.area_lit(_lua_area(area))}\n"
        + "local n = {}\n"
        + "for _, e in pairs(S.find_entities_filtered{area=A, force='neutral'}) do\n"
        + "  if e.type ~= 'resource' then n[e.type] = (n[e.type] or 0) + 1 end\nend\n"
        + "local water = S.count_tiles_filtered{area=A, collision_mask={'water_tile'}}\n"
        + lua.emit("{types=n, water_tiles=water}")
    )
    types = {k: int(v) for k, v in (out["types"] or {}).items()}
    return {**types, "water_tiles": int(out["water_tiles"])}


def resources(rcon: RconClient, area: Area) -> Terrain:
    """Only the resource layer of a terrain snapshot (the fast part): enough for
    :func:`fgen.terrain.model.patches`."""
    from fgen.sim.terrain import RconTerrain
    from fgen.terrain.model import area_tiles

    rt = RconTerrain(rcon)
    res = rt.resources(area)
    return Terrain(buildable=area_tiles(area), resources=res)


def nature(rcon: RconClient, area: Area, reach_of: dict[str, int] | None = None) -> dict[str, Any]:
    """Patches of every resource in the area (tiles, amount, bounds) plus obstacles and
    water; the data :func:`fgen.world.reconcile.nature_sentences` compares over time.
    ``reach_of`` gives the cluster reach of spread resources (oil)."""
    terr = resources(rcon, area)
    names = sorted({n for n, _ in terr.resources.values()})
    out: dict[str, Any] = {"area": [[area[0].x, area[0].y], [area[1].x, area[1].y]], "patches": {}}
    for res in names:
        ps: list[Patch] = patches(terr, res, (reach_of or {}).get(res))
        out["patches"][res] = [
            {
                "tiles": len(p.tiles),
                "amount": p.total_amount,
                "bounds": [[p.bounds[0].x, p.bounds[0].y], [p.bounds[1].x, p.bounds[1].y]],
                "centroid": [round(c, 1) for c in p.centroid()],
            }
            for p in ps
        ]
    out["obstacles"] = obstacles(rcon, area)
    return out
