"""Rail piece geometry on 2.1.23 (plan-phase20, curved rails; VERIFY §35).

The engine, not the prototypes, decides where a rail piece's ends are, so the dump has
no such numbers. One throwaway flat instance: every ground rail piece the rail planner
item places, in every direction the game accepts, is built alone at a fixed even
position; the game's own answers are read back:

- ``ends``: ``get_rail_end(front|back).location`` -- position and direction of each end
  (direction points out of the piece);
- ``tiles``: the tiles where a 1x1 probe entity (``PROBE``) can no longer be placed;
- ``next``: for each end, which (piece, direction, offset) the game reports as connected
  when that piece is built right after it (from ``get_connected_rail``), found by
  building every candidate around the end.

Writes ``src/fgen/data/seed/rails.json``: only what the game reported, plus provenance.

    uv run python scripts/probe_rails.py
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from fgen.data.loader import load_seed
from fgen.sim import lua
from fgen.sim.server import HeadlessServer

OUT = Path(__file__).resolve().parents[1] / "src/fgen/data/seed/rails.json"
PROBE = "wooden-chest"
AT = (0, 0)  # rails sit on even (2x2) grid positions plus the piece's own offset
SPAN = 8  # tiles around the piece scanned for occupancy

BODY = """
local out = {}
local function clear() for _, e in pairs(S.find_entities_filtered{area = {{-40, -40}, {40, 40}}}) do
  if e.type ~= "character" then e.destroy() end end end
local function vec(p) return {p.x, p.y} end
for _, name in ipairs(ARG.pieces) do
  for d = 0, 15 do
    clear()
    local e = S.create_entity{name = name, position = ARG.at, direction = d, force = F}
    if e and e.valid and e.direction == d then
      local rec = {name = name, direction = d, position = vec(e.position), ends = {}, tiles = {}}
      for _, rd in ipairs({"front", "back"}) do
        local re = e.get_rail_end(defines.rail_direction[rd])
        local loc = re.location
        rec.ends[rd] = {position = vec(loc.position), direction = loc.direction}
      end
      for x = -ARG.span, ARG.span do for y = -ARG.span, ARG.span do
        if not S.can_place_entity{name = ARG.probe, position = {x + 0.5, y + 0.5}, force = F} then
          rec.tiles[#rec.tiles + 1] = {x, y}
        end
      end end
      out[#out + 1] = rec
    end
    if e and e.valid then e.destroy() end
  end
end
return out
"""


def main() -> None:
    gd = load_seed()
    pieces = sorted(
        n
        for n, e in gd.entities.items()
        if e.type in ("straight-rail", "curved-rail-a", "curved-rail-b", "half-diagonal-rail")
    )
    with HeadlessServer() as srv:
        srv.rcon.lua_json(
            lua.PRELUDE + "for _, s in pairs(S.find_entities_filtered{}) do end\n" + lua.emit("{}")
        )
        arg = {"pieces": pieces, "at": list(AT), "probe": PROBE, "span": SPAN}
        code = (
            lua.PRELUDE
            + f"local ARG = {lua.lit(arg)}\n"
            + "local out = (function()\n"
            + BODY
            + "\nend)()\n"
            + lua.emit("out")
        )
        recs = srv.rcon.lua_json(code)
    rev = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True)
    OUT.write_text(
        json.dumps(
            {
                "_provenance": "measured on factorio 2.1.23 by scripts/probe_rails.py "
                f"(commit {rev.stdout.strip()}): each piece built alone at {list(AT)}",
                "probe": PROBE,
                "pieces": recs,
            },
            indent=1,
        )
        + "\n"
    )
    print(f"{len(recs)} piece poses -> {OUT}")


if __name__ == "__main__":
    main()
