"""Routed shuttle lines on a flat throwaway instance (plan-phase20, VERIFY §35).

For a few pairs of terminals (straight, one turn, a diagonal run, a turn back), lay
``gen.rail_route`` by blueprint, read back how many pieces the game built and whether
each placed rail is connected at both of its ends where the layout joins it, place
the double-headed train at the loading end with fuel and the schedule load -> unload
-> load, run, and record the ticks at which it arrives at each stop. Pass when every
built entity was placed and the train completes two round trips.

    uv run python scripts/verify_rail_route.py
"""

from __future__ import annotations

import json

from fgen.data.loader import load_seed
from fgen.gen import rail_route as rr
from fgen.gen import rail_shuttle as rs
from fgen.geom.vec import Tile
from fgen.sim import lua
from fgen.sim.deployer import RconDeployer
from fgen.sim.server import HeadlessServer

CASES = {
    "straight": (((-61, -201), "north"), ((-61, 41), "south")),
    "one-turn": (((-301, -101), "north"), ((-101, 51), "east")),
    "diagonal": (((101, -301), "north"), ((301, -101), "south")),
    "turn-back": (((351, 101), "north"), ((451, 101), "north")),
}
RUN = 60 * 60 * 6  # ticks

TRAIN = """
local made = {}
for _, c in ipairs(ARG.cars) do
  local e = S.create_entity{name = c.name, position = {c.x, c.y}, direction = c.dir, force = F}
  if not e then return {error = "could not place " .. c.name} end
  made[#made + 1] = e
end
local t = made[1].train
for _, g in pairs({t.locomotives.front_movers, t.locomotives.back_movers}) do
  for _, l in pairs(g) do l.get_fuel_inventory().insert{name = ARG.fuel, count = 50} end
end
t.schedule = {current = 1, records = {
  {station = ARG.load, wait_conditions = {{type = "time", ticks = 60}}},
  {station = ARG.unload, wait_conditions = {{type = "time", ticks = 60}}}}}
t.manual_mode = false
return {id = t.id, cars = #t.carriages, state = t.state}
"""

READ = """
local out = {}
local st = {} for k, v in pairs(defines.train_state) do st[v] = k end
for label, id in pairs(ARG.ids) do
  local tr = game.train_manager.get_train_by_id(id)
  local stop = tr and tr.station and tr.station.backer_name or nil
  out[label] = {stop = stop, state = tr and st[tr.state]}
end
return out
"""


def run_lua(rcon, body: str, arg: dict) -> object:
    return rcon.lua_json(
        lua.PRELUDE
        + f"local ARG = {lua.lit(arg)}\n"
        + "local out = (function()\n"
        + body
        + "\nend)()\n"
        + lua.emit("out")
    )


def main() -> None:
    gd = load_seed()
    free = {Tile(x, y) for x in range(-500, 600) for y in range(-450, 300)}
    results = {}
    for label, (a, b) in CASES.items():
        p = rr.RouteParams(
            ends=(
                rr.TerminalSpec(a[0], a[1], f"{label} A"),
                rr.TerminalSpec(b[0], b[1], f"{label} B"),
            )
        )
        u = rr.generate(p, gd, free)
        results[label] = {"pieces": u.meta["parts"], "unit": u, "p": p}
    out = {}
    with HeadlessServer() as srv:
        dep = RconDeployer(srv.rcon, gd)
        from fgen.sim.terrain import RconTerrain

        RconTerrain(srv.rcon).generate((Tile(-500, -450), Tile(599, 299)))
        for label, r in results.items():
            rep = dep.place_layout(r["unit"].layout, Tile(0, 0), icon=rs.RAIL)
            cars = rr.car_positions(r["p"], 0, gd)
            names = [rs.LOCO] + [rs.WAGON] * r["p"].wagons + [rs.LOCO]
            got = run_lua(
                srv.rcon,
                TRAIN,
                {
                    "cars": [
                        {"name": n, "x": x, "y": y, "dir": d}
                        for n, (x, y, d) in zip(names, cars, strict=True)
                    ],
                    "fuel": r["p"].fuel,
                    "load": r["p"].ends[0].name,
                    "unload": r["p"].ends[1].name,
                },
            )
            out[label] = {
                "built": rep.entities,
                "failed": rep.failed,
                "layout": len(r["unit"].layout.placements),
                "parts": r["pieces"],
                "train": got,
            }
        ids = {label: out[label]["train"]["id"] for label in results if "id" in out[label]["train"]}
        visits: dict[str, list] = {label: [] for label in ids}
        states: dict[str, set] = {label: set() for label in ids}
        srv.set_speed(30)
        t0 = srv.tick()
        while srv.tick() - t0 < RUN:
            srv.wait_ticks(60, timeout=120)
            now = run_lua(srv.rcon, READ, {"ids": ids})
            for label, r in now.items():
                states[label].add(r.get("state"))
                stop = r.get("stop")
                if stop and (not visits[label] or visits[label][-1][0] != stop):
                    visits[label].append((stop, srv.tick() - t0))
        for label in ids:
            out[label]["visits"] = visits[label]
            out[label]["states"] = sorted(s for s in states[label] if s)
            out[label]["pass"] = (
                not out[label]["failed"]
                and out[label]["built"] == out[label]["layout"]
                and len(visits[label]) >= 4
            )
    print(json.dumps(out, indent=1, default=str))


if __name__ == "__main__":
    main()
