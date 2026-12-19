"""VERIFY 39: how fast a plain inserter (hand size 1) picks iron plates from each kind of
source, and drops them onto each kind of target, against side pickup from a belt as the
control. Every rig is built by script on a flat map; sources are infinity chests behind
loaders (both lanes full), moving belts end in a loader into a deleting infinity chest.

``cd fgen-kernel && uv run --extra solver python <this file> [TICKS]`` prints one JSON
line per rig (items per second over TICKS after a warm-up) and the engine numbers the
bound uses (pickup/drop vectors, pole supply distance)."""

import json
import sys

from fgen.sim import lua
from fgen.sim.server import HeadlessServer

TICKS = int(sys.argv[1]) if len(sys.argv) > 1 else 54000
WARM = 1800
ITEM = "iron-plate"
STEP = {"E": (1, 0), "S": (0, 1), "W": (-1, 0), "N": (0, -1)}


class Rig:
    def __init__(self, name: str, note: str) -> None:
        self.name, self.note = name, note
        self.ents: list[dict] = []  # name, tile (top-left), size, dir, extra
        self.probes: list[dict] = []  # inserters whose rate we read
        self.count: list[tuple[int, int]] = []  # chests whose content is the reading

    def put(self, name, x, y, d="E", w=1, h=1, **extra):
        self.ents.append({"name": name, "x": x, "y": y, "w": w, "h": h, "dir": d, "extra": extra})

    def belts(self, x0, x1, y, d="E"):
        for x in range(x0, x1 + 1):
            self.put("transport-belt", x, y, d)

    def col(self, x, y0, y1, d="S"):
        for y in range(y0, y1 + 1):
            self.put("transport-belt", x, y, d)

    def source(self, x, y, d="E"):
        """infinity chest at (x, y), loader on the next two tiles; returns the next tile."""
        dx, dy = STEP[d]
        self.put("infinity-chest", x, y, fill=True)
        lx, ly = x + dx, y + dy
        w, h = (2, 1) if d in "EW" else (1, 2)
        self.put("loader", min(lx, lx + dx), min(ly, ly + dy), d, w, h, type="output")
        return x + 3 * dx, y + 3 * dy

    def sink(self, x, y, d="E", count=False):
        """belt flowing d ends into a loader on (x, y) and the next tile, then a chest."""
        dx, dy = STEP[d]
        w, h = (2, 1) if d in "EW" else (1, 2)
        self.put("loader", min(x, x + dx), min(y, y + dy), d, w, h, type="input")
        cx, cy = x + 2 * dx, y + 2 * dy
        if count:
            self.put("iron-chest", cx, cy)
            self.count.append((cx, cy))
        else:
            self.put("infinity-chest", cx, cy, void=True)

    def inserter(self, at, pick, drop, name="inserter", probe=True, chest=True):
        self.ents.append({"name": name, "x": at[0], "y": at[1], "w": 1, "h": 1, "dir": None,
                          "pick": pick, "drop": drop, "extra": {}})  # fmt: skip
        if chest == "source":
            self.put("infinity-chest", pick[0], pick[1], fill=True)
        elif chest:
            self.put("iron-chest", drop[0], drop[1])
            if probe:
                self.count.append(drop)


def rigs() -> list[Rig]:
    out = []

    def rig(name, note):
        r = Rig(name, note)
        out.append(r)
        return r

    # ---- pickup (U1): the probe inserter stands north of the belt row y = 0 unless noted
    r = rig("side_moving", "control: from the side of a moving full belt")
    r.source(0, 0), r.belts(3, 12, 0), r.sink(13, 0)
    r.inserter((8, -1), (8, 0), (8, -2))
    r = rig(
        "side_moving_asm",
        "control as in VERIFY 38: into an assembler (gears x2)",
    )
    r.source(0, 0), r.belts(3, 12, 0), r.sink(13, 0)
    r.inserter((8, -1), (8, 0), (8, -2), chest=False)
    r.put("assembling-machine-1", 7, -4, w=3, h=3, recipe="iron-gear-wheel")
    r.inserter((8, -5), (8, -4), (8, -6))
    r.gears = True
    r = rig("side_stopped", "from the side of a full belt that does not move (dead end)")
    r.source(0, 0), r.belts(3, 12, 0)
    r.inserter((8, -1), (8, 0), (8, -2))
    r = rig("belt_end_axial", "facing the end of a belt that flows into it")
    r.source(0, 0), r.belts(3, 10, 0)
    r.inserter((11, 0), (10, 0), (12, 0))
    r = rig("curve_behind", "behind a curve: the belt flows away (fed from the north)")
    r.source(6, -7, "S"), r.col(6, -4, -1)
    r.belts(6, 12, 0), r.sink(13, 0)
    r.inserter((5, 0), (6, 0), (4, 0))
    r = rig("ug_exit_side_moving", "side of an underground exit, moving")
    r.source(0, 0), r.belts(3, 3, 0)
    r.put("underground-belt", 4, 0, type="input"), r.put("underground-belt", 7, 0, type="output")
    r.belts(8, 12, 0), r.sink(13, 0)
    r.inserter((7, -1), (7, 0), (7, -2))
    r = rig("ug_exit_side_stopped", "side of an underground exit, dead end after it")
    r.source(0, 0), r.belts(3, 3, 0)
    r.put("underground-belt", 4, 0, type="input"), r.put("underground-belt", 7, 0, type="output")
    r.belts(8, 10, 0)
    r.inserter((7, -1), (7, 0), (7, -2))
    r = rig("ug_exit_axial_back", "behind an underground exit (on its closed side), moving")
    r.source(0, 0), r.belts(3, 3, 0)
    (
        r.put("underground-belt", 4, 0, type="input"),
        r.put("underground-belt", 8, 0, type="output"),
    )
    r.belts(9, 12, 0), r.sink(13, 0)
    r.inserter((7, 0), (8, 0), (6, 0))
    r = rig("ug_entry_side_moving", "side of an underground entrance, moving")
    r.source(0, 0), r.belts(3, 5, 0)
    r.put("underground-belt", 6, 0, type="input"), r.put("underground-belt", 9, 0, type="output")
    r.belts(10, 12, 0), r.sink(13, 0)
    r.inserter((6, -1), (6, 0), (6, -2))
    r = rig("ug_entry_side_stopped", "side of an underground entrance, dead end after the exit")
    r.source(0, 0), r.belts(3, 5, 0)
    r.put("underground-belt", 6, 0, type="input"), r.put("underground-belt", 9, 0, type="output")
    r.belts(10, 10, 0)
    r.inserter((6, -1), (6, 0), (6, -2))
    r = rig("ug_entry_axial_back", "behind an underground entrance (on its closed side), moving")
    r.source(0, 0), r.belts(3, 5, 0)
    r.put("underground-belt", 6, 0, type="input"), r.put("underground-belt", 10, 0, type="output")
    r.belts(11, 12, 0), r.sink(13, 0)
    r.inserter((7, 0), (6, 0), (8, 0))
    r = rig("splitter_side_moving", "side of a splitter, both outputs moving")
    r.source(0, 0), r.belts(3, 5, 0)
    r.put("splitter", 6, 0, w=1, h=2)
    r.belts(7, 12, 0), r.sink(13, 0), r.belts(7, 12, 1), r.sink(13, 1)
    r.inserter((6, -1), (6, 0), (6, -2))
    r = rig("splitter_side_stopped", "side of a splitter, both outputs dead ends")
    r.source(0, 0), r.belts(3, 5, 0)
    r.put("splitter", 6, 0, w=1, h=2)
    r.belts(7, 9, 0), r.belts(7, 9, 1)
    r.inserter((6, -1), (6, 0), (6, -2))
    r = rig("splitter_axial_front", "in front of a splitter's idle half; the other moves")
    r.source(0, 0), r.belts(3, 5, 0)
    r.put("splitter", 6, 0, w=1, h=2)
    r.belts(7, 12, 0), r.sink(13, 0)
    r.inserter((7, 1), (6, 1), (8, 1))
    r = rig("ground_pick", "from the ground; a fast inserter keeps the spot filled")
    r.inserter((1, 0), (0, 0), (2, 0), name="fast-inserter", probe=False, chest="source")
    r.inserter((3, 0), (2, 0), (4, 0))
    # ---- drop (rule 2): the probe takes from an infinity chest north of it
    r = rig("drop_belt_side", "control: drop onto the side of a moving empty belt")
    r.belts(3, 12, 0), r.sink(13, 0, count=True)
    r.inserter((8, -1), (8, -2), (8, 0), chest="source")
    r = rig("drop_ug_exit_side", "drop onto the side of an underground exit")
    r.put("underground-belt", 4, 0, type="input"), r.put("underground-belt", 7, 0, type="output")
    r.belts(8, 12, 0), r.sink(13, 0, count=True)
    r.inserter((7, -1), (7, -2), (7, 0), chest="source")
    r = rig("drop_ug_entry_side", "drop onto the side of an underground entrance")
    r.put("underground-belt", 6, 0, type="input"), r.put("underground-belt", 9, 0, type="output")
    r.belts(10, 12, 0), r.sink(13, 0, count=True)
    r.inserter((6, -1), (6, -2), (6, 0), chest="source")
    r = rig("drop_splitter_side", "drop onto the side of a splitter (both outputs counted)")
    r.put("splitter", 6, 0, w=1, h=2)
    r.belts(7, 12, 0), r.sink(13, 0, count=True), r.belts(7, 12, 1), r.sink(13, 1, count=True)
    r.inserter((6, -1), (6, -2), (6, 0), chest="source")
    r = rig("drop_ground", "drop onto the ground; a fast inserter clears the spot")
    r.inserter((1, 0), (0, 0), (2, 0), chest="source")
    r.inserter((3, 0), (2, 0), (4, 0), name="fast-inserter")
    # ---- C3: a belt from the north side-loads into an underground entrance
    r = rig("ug_entry_sideload", "C3: belt side-loads an underground entrance (count = throughput)")
    r.source(6, -7, "S"), r.col(6, -4, -1)
    r.put("underground-belt", 6, 0, type="input"), r.put("underground-belt", 9, 0, type="output")
    r.belts(10, 12, 0), r.sink(13, 0, count=True)
    r = rig("sink_check", "harness: a source and a sink straight through (expect 15/s)")
    r.source(0, 0), r.belts(3, 12, 0), r.sink(13, 0, count=True)
    return out


LUA_DIR = (
    "{E=defines.direction.east, S=defines.direction.south, "
    "W=defines.direction.west, N=defines.direction.north}"
)


def build_lua(rs: list[Rig]) -> str:
    """One Lua chunk that builds every rig; rig k sits at y = 14k."""
    data = []
    for k, r in enumerate(rs):
        oy = 14 * k + 8
        for e in r.ents:
            d = dict(e)
            d["cx"], d["cy"] = e["x"] + e["w"] / 2, e["y"] + oy + e["h"] / 2
            if "pick" in e:
                d["pick"] = [e["pick"][0] + 0.5, e["pick"][1] + oy + 0.5]
                d["drop"] = [e["drop"][0] + 0.5, e["drop"][1] + oy + 0.5]
            data.append(d)
        # power: one substation (supply reaches x -4..14, y -15..3) and one source per rig
        data.append({"name": "substation", "cx": 5.0, "cy": oy - 6.0, "dir": "N", "extra": {}})
        data.append(
            {
                "name": "electric-energy-interface",
                "cx": 2.0,
                "cy": oy - 6.0,
                "dir": "N",
                "extra": {"power": True},
            }
        )
    return (
        lua.PRELUDE
        + f"local D = {LUA_DIR}\nlocal L = helpers.json_to_table({lua.lit(json.dumps(data))})\n"
        + """
local bad = {}
local function near(a, b) return math.abs(a.x - b[1]) < 0.3 and math.abs(a.y - b[2]) < 0.3 end
for _, e in ipairs(L) do
  local x = e.extra or {}
  local spec = {name=e.name, position={e.cx, e.cy}, force=F, direction=D[e.dir or 'N'],
                type=x.type, recipe=x.recipe, create_build_effect_smoke=false}
  local ent
  if e.pick then
    for _, d in pairs({'N', 'E', 'S', 'W'}) do
      spec.direction = D[d]
      ent = S.create_entity(spec)
      local ok = ent and near(ent.pickup_position, e.pick) and near(ent.drop_position, e.drop)
      if ok then break end
      if ent then ent.destroy() end
      ent = nil
    end
  else
    ent = S.create_entity(spec)
  end
  if not ent then table.insert(bad, e.name .. ' at ' .. e.cx .. ',' .. e.cy)
  else
    if x.fill then
      ent.infinity_container_filters = {{index=1, name='iron-plate', count=100, mode='exactly'}}
    end
    if x.void then ent.remove_unfiltered_items = true end
    if x.power then ent.power_production = 1e7; ent.electric_buffer_size = 1e8 end
  end
end
local proto = prototypes.entity['inserter']
local pole = prototypes.entity['small-electric-pole']
"""
        + lua.emit(
            "{bad=bad, pickup=proto.inserter_pickup_position, drop=proto.inserter_drop_position, "
            "pole_supply=pole.get_supply_area_distance(), pole_reach=pole.get_max_wire_distance()}"
        )
    )


def count_lua(rs: list[Rig]) -> str:
    spots = []
    for k, r in enumerate(rs):
        oy = 14 * k + 8
        spots.append([[x + 0.5, y + oy + 0.5] for x, y in r.count])
    return (
        lua.PRELUDE
        + f"local P = helpers.json_to_table({lua.lit(json.dumps(spots))})\nlocal out = {{}}\n"
        + """
for k, ps in ipairs(P) do
  local n, g = 0, 0
  for _, p in ipairs(ps) do
    local c = S.find_entities_filtered{position=p, type='container'}[1]
    if c then
      local inv = c.get_inventory(defines.inventory.chest)
      n = n + inv.get_item_count('iron-plate'); g = g + inv.get_item_count('iron-gear-wheel')
    else n = -1e9 end
  end
  out[k] = {n, g}
end
"""
        + lua.emit("{tick=game.tick, c=out}")
    )


def main() -> None:
    rs = rigs()
    with HeadlessServer() as srv:
        rc = srv.rcon
        rc.lua_json(lua.generate_chunks((8, 14 * len(rs) / 2), 6))
        rc.lua_json(lua.clear_area(((-10, -20), (30, 14 * len(rs) + 20))))
        info = rc.lua_json(build_lua(rs))
        print(json.dumps({"engine": {k: v for k, v in info.items() if k != "bad"}}))
        if info["bad"]:
            print(json.dumps({"not built": info["bad"]}))
            raise SystemExit(1)
        srv.set_speed(1)
        srv.wait_ticks(WARM)
        a = rc.lua_json(count_lua(rs))
        srv.set_speed(64)
        srv.wait_until_tick(a["tick"] + TICKS, timeout=3600)
        srv.set_speed(1)
        b = rc.lua_json(count_lua(rs))
    span = (b["tick"] - a["tick"]) / 60
    for r, (pa, ga), (pb, gb) in zip(rs, a["c"], b["c"], strict=True):
        made = (pb - pa) + 2 * (gb - ga) if getattr(r, "gears", False) else pb - pa
        print(json.dumps({"rig": r.name, "per_s": round(made / span, 4), "items": made,
                          "seconds": round(span, 1), "note": r.note}))  # fmt: skip


if __name__ == "__main__":
    main()
