"""``RconTerrain``: read terrain from a running game, paint ore (plan-phase2 §3.3).

Implements ``fgen.sim.protocol.TerrainQuery`` and exports a
:class:`fgen.terrain.model.Terrain` snapshot. Measured on 2.1.23 (VERIFY.md §9):

- ``LuaTilePrototype.collision_mask`` is ``{layers = {name = true, ...}}`` (2.0+ form;
  no longer a list). Grass/dirt carry only ``ground_tile``; water has ``water_tile``
  (+ item, player, resource, floor, doodad); ``out-of-map`` additionally ``out_of_map``.
- ``find_tiles_filtered{collision_mask = {names...}}`` matches tiles having *any* of the
  layers. A tile blocks building when it shares a layer with the building's own
  ``collision_mask.layers``; :class:`RconTerrain` uses the union over its
  ``reference_entities`` (default: the drill, belt and pole a mining unit uses).
- ``surface.request_to_generate_chunks`` + ``force_generate_chunk_requests()`` in the
  same ``/sc`` generates the chunks synchronously (``is_chunk_generated`` is true
  right after).
- Resource entities: ``find_entities_filtered{type="resource"}``, one per tile at the
  tile centre, ``amount`` per entity.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from fgen.data.schema import GameData
from fgen.geom.vec import Direction, Tile
from fgen.sim import lua
from fgen.sim.rcon import RconClient
from fgen.terrain.model import Area, Terrain, area_tiles

DEFAULT_REFERENCE = ("electric-mining-drill", "transport-belt", "small-electric-pole")
BAND_ROWS = 32  # rows per RCON query (keeps each answer small)


def _lua_area(area: Area) -> lua.Area:
    a, b = area
    return (a.x, a.y), (b.x + 1, b.y + 1)


def _bands(area: Area, rows: int = BAND_ROWS) -> Iterable[Area]:
    a, b = area
    y = a.y
    while y <= b.y:
        yield Tile(a.x, y), Tile(b.x, min(b.y, y + rows - 1))
        y += rows


def _rle_rows(rows: Any) -> set[Tile]:
    """Decode ``{y: [x0, x1, x0, x1, ...]}`` (inclusive runs)."""
    out: set[Tile] = set()
    if not rows:
        return out
    for y, runs in rows.items():
        rs = list(runs.values()) if isinstance(runs, dict) else list(runs)
        for i in range(0, len(rs), 2):
            for x in range(int(rs[i]), int(rs[i + 1]) + 1):
                out.add(Tile(x, int(y)))
    return out


RLE_FN = """
local function rle(tiles)
  local rows = {}
  for _, p in pairs(tiles) do
    local y = math.floor(p.y)
    rows[y] = rows[y] or {}
    table.insert(rows[y], math.floor(p.x))
  end
  local out = {}
  for y, xs in pairs(rows) do
    table.sort(xs)
    local runs, s, e = {}, nil, nil
    for _, x in ipairs(xs) do
      if s == nil then s, e = x, x
      elseif x == e + 1 then e = x
      elseif x ~= e then table.insert(runs, s); table.insert(runs, e); s, e = x, x end
    end
    if s ~= nil then table.insert(runs, s); table.insert(runs, e) end
    out[tostring(y)] = runs
  end
  return out
end
"""


# ``LuaEntity.bounding_box`` of a diagonal cliff carries ``orientation`` (0.125 ...):
# left_top/right_bottom are then the *unrotated* box, rotated about its centre. The
# axis-aligned box of the rotated corners covers every tile the cliff blocks (checked
# against ``can_place_entity`` on 2.1.23, VERIFY.md §10).
AABB_FN = """
local function aabb(bb)
  local x0, y0, x1, y1 = bb.left_top.x, bb.left_top.y, bb.right_bottom.x, bb.right_bottom.y
  local o = bb.orientation
  if not o or o == 0 then return x0, y0, x1, y1 end
  local cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
  local hw, hh = (x1 - x0) / 2, (y1 - y0) / 2
  local a = o * 2 * math.pi
  local c, s = math.abs(math.cos(a)), math.abs(math.sin(a))
  local ex, ey = hw * c + hh * s, hw * s + hh * c
  return cx - ex, cy - ey, cx + ex, cy + ey
end
"""


class RconTerrain:
    """Terrain queries over RCON. ``reference_entities`` define what "buildable"
    means (no tile layer shared with any of their collision masks)."""

    def __init__(
        self,
        rcon: RconClient,
        reference_entities: Iterable[str] = DEFAULT_REFERENCE,
    ) -> None:
        self.rcon = rcon
        self.reference = tuple(reference_entities)

    # -- helpers ------------------------------------------------------------------
    def _layers_lua(self) -> str:
        return (
            f"local refs = {lua.lit(list(self.reference))}\n"
            "local L, layers = {}, {}\n"
            "for _, n in ipairs(refs) do\n"
            "  for k in pairs(prototypes.entity[n].collision_mask.layers) do L[k] = true end\n"
            "end\n"
            "for k in pairs(L) do table.insert(layers, k) end\n"
        )

    def generate(self, area: Area) -> None:
        """Generate every chunk the area touches (synchronous)."""
        a, b = area
        cx, cy = (a.x + b.x + 1) / 2, (a.y + b.y + 1) / 2
        radius = int(max(b.x - a.x + 1, b.y - a.y + 1) / 2 // 32) + 1
        self.rcon.lua_json(lua.generate_chunks((cx, cy), radius))

    # -- TerrainQuery ---------------------------------------------------------------
    def resources(self, area: Area) -> dict[Tile, tuple[str, int]]:
        out: dict[Tile, tuple[str, int]] = {}
        for band in _bands(area):
            res = self.rcon.lua_json(
                lua.PRELUDE
                + "local names, idx, rows = {}, {}, {}\n"
                + f"local A = {lua.area_lit(_lua_area(band))}\n"
                + "for _, e in pairs(S.find_entities_filtered{area=A, type='resource'}) do\n"
                + "  local k = idx[e.name]\n"
                + "  if not k then table.insert(names, e.name); k = #names; idx[e.name] = k end\n"
                + "  table.insert(rows, {math.floor(e.position.x), math.floor(e.position.y), k, "
                + "e.amount})\n"
                + "end\n"
                + lua.emit("{names=names, rows=rows}")
            )
            names = _as_list(res["names"])
            for x, y, k, amount in _as_list(res["rows"]):
                out[Tile(int(x), int(y))] = (names[int(k) - 1], int(amount))
        return out

    def blocked(self, area: Area) -> frozenset[Tile]:
        """Tiles whose collision layers clash with a reference entity."""
        out: set[Tile] = set()
        for band in _bands(area):
            res = self.rcon.lua_json(
                lua.PRELUDE
                + RLE_FN
                + self._layers_lua()
                + f"local ts = S.find_tiles_filtered{{area={lua.area_lit(_lua_area(band))}, "
                + "collision_mask=layers}\n"
                + "local ps = {}\nfor _, t in pairs(ts) do table.insert(ps, t.position) end\n"
                + lua.emit("{rows=rle(ps)}")
            )
            out |= _rle_rows(res["rows"])
        return frozenset(out)

    def water(self, area: Area) -> frozenset[Tile]:
        out: set[Tile] = set()
        for band in _bands(area):
            res = self.rcon.lua_json(
                lua.PRELUDE
                + RLE_FN
                + f"local ts = S.find_tiles_filtered{{area={lua.area_lit(_lua_area(band))}, "
                + "collision_mask={'water_tile'}}\n"
                + "local ps = {}\nfor _, t in pairs(ts) do\n"
                + "  if not t.prototype.collision_mask.layers.out_of_map then "
                + "table.insert(ps, t.position) end\nend\n"
                + lua.emit("{rows=rle(ps)}")
            )
            out |= _rle_rows(res["rows"])
        return frozenset(out)

    def buildable(self, tile: Tile) -> bool:
        return tile not in self.blocked((tile, tile)) and tile not in self.occupied((tile, tile))

    def occupied(self, area: Area) -> frozenset[Tile]:
        """Tiles under the collision boxes of non-resource entities (trees, rocks,
        cliffs, buildings), characters excluded; clipped to ``area``."""
        out: set[Tile] = set()
        for band in _bands(area):
            res = self.rcon.lua_json(
                lua.PRELUDE
                + RLE_FN
                + AABB_FN
                + f"local A = {lua.area_lit(_lua_area(band))}\n"
                + "local ps = {}\n"
                + "for _, e in pairs(S.find_entities_filtered{area=A}) do\n"
                + "  if e.type ~= 'resource' and e.type ~= 'character' then\n"
                + "    local x0, y0, x1, y1 = aabb(e.bounding_box)\n"
                + "    for x = math.floor(x0), math.ceil(x1) - 1 do\n"
                + "      for y = math.floor(y0), math.ceil(y1) - 1 do\n"
                + "        table.insert(ps, {x=x, y=y})\n"
                + "      end\n    end\n  end\nend\n"
                + lua.emit("{rows=rle(ps)}")
            )
            out |= _rle_rows(res["rows"])
        return frozenset(out) & area_tiles(area)

    def belt_ends(self, area: Area) -> list[tuple[Tile, Tile]]:
        """``(belt tile, the tile it flows into)`` for every belt, underground exit and
        splitter in ``area`` whose flow ends in nothing (no belt-like entity on the tile
        ahead). A belt laid on that tile later would take whatever the dead end holds: a
        smelting row's feed belt ends on purpose, so does a spare port (plan-phase15:
        a later station's route passed a row's end and carried its ore away). Splitters
        give one pair per output tile."""
        out: list[tuple[Tile, Tile]] = []
        for band in _bands(area):
            res = self.rcon.lua_json(
                lua.PRELUDE
                + f"local A = {lua.area_lit(_lua_area(band))}\n"
                + "local D = defines.direction\n"
                + "local V = {[D.north]={0,-1}, [D.east]={1,0}, [D.south]={0,1}, [D.west]={-1,0}}\n"
                + "local kinds = {'transport-belt', 'underground-belt', 'splitter'}\n"
                + "local rows = {}\n"
                + "local function ahead(e, x, y)\n"
                + "  local v = V[e.direction]\n"
                + "  if not v then return end\n"
                + "  local fx, fy = math.floor(x) + v[1], math.floor(y) + v[2]\n"
                + "  local at = {fx + 0.5, fy + 0.5}\n"
                + "  local n = S.count_entities_filtered{position=at, type=kinds}\n"
                + "  if n == 0 then\n"
                + "    rows[#rows + 1] = {math.floor(x), math.floor(y), fx, fy}\n"
                + "  end\nend\n"
                + "for _, e in pairs(S.find_entities_filtered{area=A, type=kinds}) do\n"
                + "  local x, y = e.position.x, e.position.y\n"
                + "  if e.type == 'splitter' then\n"
                + "    local v = V[e.direction]\n"
                + "    if v then  -- two tiles side by side across the flow\n"
                + "      local ox, oy = math.abs(v[2]) * 0.5, math.abs(v[1]) * 0.5\n"
                + "      ahead(e, x - ox, y - oy); ahead(e, x + ox, y + oy)\n"
                + "    end\n"
                + "  elseif e.type ~= 'underground-belt'\n"
                + "      or e.belt_to_ground_type == 'output' then\n"
                + "    ahead(e, x, y)\n"
                + "  end\nend\n"
                + lua.emit("{rows=rows}")
            )
            for bx, by, fx, fy in _as_list(res["rows"]):
                out.append((Tile(int(bx), int(by)), Tile(int(fx), int(fy))))
        return out

    def fluid_ports(self, area: Area, gd: GameData) -> dict[tuple[Tile, Direction], str | None]:
        """``(tile, outward direction) -> fluid`` of every normal fluid connection of a
        fluid entity built in ``area`` (world epsilon, milestone 3: a pipe laid on the
        tile one faces joins that system). 2.1 has no ``LuaEntity.fluidbox`` (VERIFY
        §10), so the game gives each entity's name, position, direction, mirroring and
        recipe and the connections come from the prototypes, as for a planned layout
        (:func:`fgen.geom.fluid.entity_ports`); the label is the fluid in its first box
        (``get_fluid(1)``), else None. Entities the seed does not know are skipped.
        Connections facing an entity they are joined to are included: that tile is
        occupied anyway."""
        from fgen.geom import fluid as fluidgeom
        from fgen.geom.vec import Vec2

        out: dict[tuple[Tile, Direction], str | None] = {}
        for band in _bands(area):
            res = self.rcon.lua_json(
                lua.PRELUDE
                + f"local A = {lua.area_lit(_lua_area(band))}\n"
                + "local rows = {}\n"
                + "for _, e in pairs(S.find_entities_filtered{area=A}) do\n"
                + "  local ok, n = pcall(function() return e.fluids_count end)\n"
                + "  if ok and n and n > 0 then\n"
                + "    local f = e.get_fluid(1)\n"
                + "    local okr, r = pcall(function() return e.get_recipe() end)\n"
                + "    local okm, m = pcall(function() return e.mirroring end)\n"
                + "    rows[#rows + 1] = {e.name, e.position.x, e.position.y, e.direction,\n"
                + "      f and f.name or false, okr and r and r.name or false,\n"
                + "      okm and m or false}\n"
                + "  end\nend\n"
                + lua.emit("{rows=rows}")
            )
            for name, x, y, d, fl, recipe, mirror in _as_list(res["rows"]):
                if str(name) not in gd.entities:
                    continue
                extra: dict[str, object] = {}
                if recipe:
                    extra["recipe"] = str(recipe)
                if mirror:
                    extra["mirror"] = True
                ports = fluidgeom.entity_ports(
                    gd,
                    str(name),
                    Vec2(float(x), float(y)),
                    Direction(int(d)),
                    extra,
                    str(fl) if fl else None,
                )
                for t, pd, label in ports:
                    out[(t, pd)] = label
        return out

    def snapshot(self, area: Area, *, generate: bool = True) -> Terrain:
        if generate:
            self.generate(area)
        blocked = self.blocked(area)
        return Terrain(
            buildable=area_tiles(area) - blocked,
            resources=self.resources(area),
            water=self.water(area),
            occupied=self.occupied(area),
        )

    # -- painting -----------------------------------------------------------------
    def clear_resources(self, area: Area) -> int:
        out = self.rcon.lua_json(
            lua.PRELUDE
            + "local n = 0\n"
            + f"for _, e in pairs(S.find_entities_filtered{{area={lua.area_lit(_lua_area(area))}, "
            + "type='resource'}) do e.destroy(); n = n + 1 end\n"
            + lua.emit("{destroyed=n}")
        )
        return int(out["destroyed"])

    def paint(self, resources: Mapping[Tile, tuple[str, int]], *, chunk: int = 2000) -> int:
        """Create one resource entity per tile (at the tile centre). Existing resources
        on those tiles are removed first. Returns the number created."""
        items = sorted(resources.items())
        created = 0
        for i in range(0, len(items), chunk):
            part = items[i : i + chunk]
            names = sorted({n for _, (n, _) in part})
            idx = {n: k + 1 for k, n in enumerate(names)}
            rows = [[t.x, t.y, idx[n], int(a)] for t, (n, a) in part]
            out = self.rcon.lua_json(
                lua.PRELUDE
                + f"local names = {lua.lit(names)}\n"
                + f"local rows = {lua.lit(rows)}\n"
                + "local n, failed = 0, 0\n"
                + "for _, r in ipairs(rows) do\n"
                + "  local pos = {r[1] + 0.5, r[2] + 0.5}\n"
                + "  for _, e in pairs(S.find_entities_filtered{position=pos, type='resource'})"
                + " do e.destroy() end\n"
                + "  local e = S.create_entity{name=names[r[3]], position=pos, amount=r[4]}\n"
                + "  if e then n = n + 1 else failed = failed + 1 end\n"
                + "end\n"
                + lua.emit("{created=n, failed=failed}")
            )
            if int(out["failed"]):
                raise RuntimeError(f"{out['failed']} resource entities could not be created")
            created += int(out["created"])
        return created

    def set_tiles(self, tiles: Iterable[Tile], name: str) -> None:
        """Replace map tiles (e.g. make a test lake with ``name='water'``)."""
        ts = [{"name": name, "position": [t.x, t.y]} for t in tiles]
        self.rcon.lua(lua.PRELUDE + f"S.set_tiles({lua.lit(ts)})")


def _as_list(x: Any) -> list[Any]:
    if isinstance(x, dict):
        return [] if not x else [x[k] for k in sorted(x, key=int)]
    return list(x or [])
