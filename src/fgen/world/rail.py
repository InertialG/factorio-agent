"""Deploy a shuttle line (plan-phase16, milestone 2): ``gen.rail_shuttle`` built in the
live world, joined to a deployed plant's grid, the train placed with its schedule.
Every step is a ledger line (``rail.*``) with its ``god`` field.

The line is one record, ``<station>.line``: its ports are the loading end's input (open,
a station ``deliver``s to it) and the unloading end's output (spare, a station takes
it with ``supplies``), as a research centre's and an anchor's are, so the existing
linking does the belts. Its ``power_port`` is the end of its pole chain: stations that
join the plant's grid next to it chain from it.
"""

from __future__ import annotations

from typing import Any

from fgen.data.schema import GameData
from fgen.gen import rail_shuttle as rs
from fgen.gen import site_sweep as ss
from fgen.gen.sweep import blueprint_sha
from fgen.geom.vec import Tile
from fgen.layout.model import Layout, Unit
from fgen.sim import lua
from fgen.sim.deployer import RconDeployer
from fgen.sim.server import HeadlessServer
from fgen.world.state import UnitRecord, World, WorldError, record_from_layout

LINE, LOAD, UNLOAD = "line", "load", "unload"


def params_of(spec: dict[str, Any], station: str) -> rs.ShuttleParams:
    if spec.get("axis", "ns") == "ew":
        for k in ("y", "west", "east"):
            if k not in spec:
                raise WorldError(
                    f"kind rail, axis ew: give `{k}` (the track row and the two stop columns)"
                )
        names = spec.get("names") or [f"{station} east", f"{station} west"]
        try:
            return rs.frame_params(
                int(spec["y"]),
                int(spec["west"]),
                int(spec["east"]),
                load=str(spec.get("load", "west")),
                power_to=spec.get("power_to"),
                names=(str(names[0]), str(names[1])),
                wagons=int(spec.get("wagons", 2)),
                material=str(spec.get("material", "iron-ore")),
                fuel=str(spec.get("fuel", "coal")),
                **_station_parts(spec),
            )
        except rs.Infeasible as e:
            raise WorldError(str(e)) from e
    for k in ("x", "north", "south"):
        if k not in spec:
            raise WorldError(f"kind rail: give `{k}` (the track column and the two stop rows)")
    names = spec.get("names") or [f"{station} north", f"{station} south"]
    pt = spec.get("power_to")
    return rs.ShuttleParams(
        x=int(spec["x"]),
        north=int(spec["north"]),
        south=int(spec["south"]),
        wagons=int(spec.get("wagons", 2)),
        material=str(spec.get("material", "iron-ore")),
        load=str(spec.get("load", "south")),
        power_to=(int(pt[0]), int(pt[1])) if pt else None,
        names=(str(names[0]), str(names[1])),
        fuel=str(spec.get("fuel", "coal")),
        **_station_parts(spec),
    )


def _station_parts(spec: dict[str, Any]) -> dict[str, str]:
    """``inserter`` / ``belt`` of the two stations when the spec names them (a faster
    inserter loads a wagon sooner); the generator's defaults otherwise."""
    return {k: str(spec[k]) for k in ("inserter", "belt") if k in spec}


def _area(layout: Layout, gd: GameData) -> tuple[Tile, Tile]:
    return layout.bounds(gd)


def _fit(srv: HeadlessServer, layout: Layout, gd: GameData) -> list[str]:
    """Tiles of the layout on water or under something that is not scenery."""
    from fgen.sim import clear
    from fgen.sim.terrain import RconTerrain

    rt = RconTerrain(srv.rcon)
    problems: list[str] = []
    tiles = layout.tiles(gd)
    # the strip and the chain separately: one box over both would be mostly empty land
    for part in _parts(layout):
        area = _area(Layout(part), gd)
        rt.generate(area)
        now = rt.snapshot(area, generate=False)
        soft = clear.entity_tiles(srv.rcon, area, clear.CLEARABLE_TYPES)
        mine = Layout(part).tiles(gd) & tiles
        bad = sorted(t for t in mine if t not in now.buildable or (t in now.occupied - soft))
        if bad:
            problems.append(f"{len(bad)} tile(s) not buildable or taken, first {bad[:4]}")
    return problems


def _parts(layout: Layout) -> list[list[Any]]:
    """The track strip (rails, stops, station entities, the pole column) and the chain
    of poles off it: everything within 4 columns (rows, for an east-west line) of the
    track is the strip."""
    from fgen.geom.vec import Direction

    rail = next(p for p in layout.placements if p.name == rs.RAIL)
    ew = rail.direction == Direction.E

    def off(p: Any) -> float:
        return abs(p.position.y - rail.position.y) if ew else abs(p.position.x - rail.position.x)

    strip = [p for p in layout.placements if off(p) <= 4]
    rest = [p for p in layout.placements if off(p) > 4]
    return [strip, *([rest] if rest else [])]


def deploy(
    w: World,
    srv: HeadlessServer,
    gd: GameData,
    spec: dict[str, Any],
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    from fgen.sim import clear
    from fgen.world import god

    station = str(spec.get("station") or "rail")
    if "ends" in spec:
        return deploy_routed(w, srv, gd, spec, station, dry_run=dry_run)
    p = params_of(spec, station)
    unit = rs.generate(p, gd)
    lay = unit.layout
    if any(r.name.startswith(f"{station}.") for r in w.records()):
        raise WorldError(f"records of {station} exist: give another `station`")
    grid = spec.get("grid")
    plant = None
    if grid:
        plant = next((r for r in w.records() if r.name == grid), None)
        if plant is None or "capacity_w" not in (plant.meta.get("power") or {}):
            raise WorldError(f"grid: {grid} is not a deployed plant with grid bookkeeping")
    rcon = srv.rcon
    tick = srv.tick()
    draw = ss.draw_w(gd, [unit])
    if grid:
        basis = spec.get("grid_basis", "peak")
        measured = god.measured_draw(rcon, gd, plant) if basis == "measured" else None
        if measured is not None:
            w.ledger_append("rail.grid_basis", basis=basis, **measured)
        gs = god.resolve_grid(w, str(grid), None, (), measured=measured)
        if gs.capacity_w is not None and gs.drawn_w + draw > gs.capacity_w + 1e-6:
            raise WorldError(
                f"grid: {grid} makes {gs.capacity_w / 1e6:g} MW, {gs.drawn_w / 1e6:g} MW are "
                f"drawn already ({basis}), the line draws {draw / 1e6:g} MW at peak"
            )
    problems = _fit(srv, lay, gd)
    if problems:
        w.ledger_append("rail.refused", tick=tick, problems=problems, god="chunk generation")
        raise WorldError("the line does not fit the map: " + "; ".join(problems))
    report: dict[str, Any] = {
        "station": station,
        "params": unit.meta["params"],
        "cars": unit.meta["cars"],
        "entities": len(lay.placements),
        "ports": [f"{station}.{end}#0" for end in (LOAD, UNLOAD)],
        "dry_run": dry_run,
    }
    if dry_run:
        return report
    cleared: dict[str, Any] = {}
    for part in _parts(lay):
        got = clear.clear_obstacles(rcon, _area(Layout(part), gd))
        for k, v in got.items():
            cleared[k] = cleared.get(k, 0) + v
    w.ledger_append(
        "rail.prepare", tick=tick, cleared=cleared, god="chunk generation + obstacle clearing"
    )
    sha = blueprint_sha(Unit(lay, meta={"icon": rs.RAIL}), gd)
    rep = RconDeployer(rcon, gd).place_layout(lay, Tile(0, 0), icon=rs.RAIL)
    w.ledger_append(
        "rail.build",
        tick=srv.tick(),
        blueprint_sha=sha,
        entities=rep.entities,
        revived=rep.revived,
        failed=rep.failed,
        god="blueprint build",
    )
    power = next(i for i in unit.interfaces if i.kind == "power")
    wired = None
    if p.power_to is not None:
        wired = connect_pole(rcon, gd, p.pole, power.tile, _world_tile(p.power_to, p))
        w.ledger_append("rail.wire", tick=srv.tick(), god="blueprint build (one wire)", **wired)
    train = place_train(rcon, gd, p, unit.meta["cars"])
    w.ledger_append("rail.train", tick=srv.tick(), god="rolling stock + start-up fuel", **train)
    for rec in split_records(station, unit, p, gd, sha=sha, grid=grid):
        w.write_record(rec)
    if grid:
        report["power"] = god.link_grid(w, str(grid), station, draw, srv.tick())
    report.update(blueprint_sha=sha, built=rep.entities, wired=wired, train=train)
    return report


def _world_tile(t: tuple[int, int], p: rs.ShuttleParams) -> Tile:
    """A frame tile of ``p`` (``power_to``) back in the world."""
    from fgen.geom.vec import Vec2

    return rs.to_world(Vec2(t[0], t[1]), p).floor() if p.axis != "ns" else Tile(*t)


def port_row(port: str, i: Any) -> dict[str, Any]:
    """A record's port row for one of the line's item interfaces."""
    row: dict[str, Any] = {
        "port": port,
        "kind": "item",
        "role": i.role,
        "material": i.material,
        "lane": i.lane,
        "tile": [i.tile.x, i.tile.y],
        "direction": int(i.direction),
        "entity": i.entity,
        **(
            {"approach": i.space.approach, "upstream": i.space.upstream}
            if i.space is not None
            else {}
        ),
        "link": None,
        "linked_to": None,
    }
    if i.role == "input":  # open: a station delivers here (as a research centre's)
        row.update(rate=i.rate, accepts=i.rate, free=True)
    else:  # spare: a station takes it with ``supplies`` (as an anchor's)
        limit = i.rate_profile.limit if i.rate_profile else None
        row.update(free=limit, spare=True, initial=0.0)
    return row


def split_records(
    station: str,
    unit: Unit,
    p: rs.ShuttleParams,
    gd: GameData,
    *,
    sha: str,
    grid: Any = None,
) -> list[UnitRecord]:
    """Three records: ``<station>.load`` and ``<station>.unload`` (the stations: their
    stop, inserters and belt; one port each, ``#0``; the ``power_port`` is the line's
    pole nearest that port, so a station joining the grid there chains from it -- world
    epsilon 008: with one record its one pole was at the base, 200 tiles from the far
    mine) and ``<station>.line`` (rails, poles, the chain to the grid; no ports)."""
    world = unit
    unit = rs.to_frame(unit, p)  # the bands below are frame rows
    items = [i for i in unit.interfaces if i.kind == "item"]
    witems = [i for i in world.interfaces if i.kind == "item"]
    chain_x = p.x + 4  # the pole chain off the column: the line's, not a station's
    common = {"params": unit.meta["params"], "cars": unit.meta["cars"], "blueprint_sha": sha}
    if grid:
        common["grid"] = grid
    out = []
    taken: set[int] = set()
    terminals = [Tile(t.x, t.y) for t in unit.meta.get("belt_terminals") or []]
    for end in ("north", "south"):
        kind = LOAD if end == p.load else UNLOAD
        rows = rs.wagon_rows(p, gd, end)
        stop_y = p.north if end == "north" else p.south
        lo, hi = min(*rows, stop_y) - 3, max(*rows, stop_y) + 3
        i = next(x for x in items if lo <= x.tile.y <= hi)
        # its stop, inserters, belt, the rails beside its wagons and the poles that
        # power it: the station's own judge (``validate``) sees everything it needs
        mine = [
            (k, pl)
            for k, pl in enumerate(unit.layout.placements)
            if lo <= pl.position.y <= hi and pl.position.x < chain_x
        ]
        taken |= {k for k, _ in mine}
        poles = [(k, pl) for k, pl in mine if pl.name == p.pole]
        kp, _ = min(poles, key=lambda kpl: abs(kpl[1].position.y - (i.tile.y + 0.5)))
        pole = world.layout.placements[kp]
        wi = witems[items.index(i)]
        wterm = [rs.to_world(t.center(), p).floor() for t in terminals if lo <= t.y <= hi]
        out.append(
            record_from_layout(
                f"{station}.{kind}",
                f"{rs.FAMILY}/{kind}",
                Layout([world.layout.placements[k] for k, _ in mine]),
                Tile(0, 0),
                ports=[port_row(f"{kind}#0", wi)],
                power_port={
                    "tile": [pole.position.floor().x, pole.position.floor().y],
                    "direction": int(pole.direction),
                    "entity": p.pole,
                    "position": [pole.position.x, pole.position.y],
                },
                belt_terminals=[[t.x, t.y] for t in wterm],
                stop=p.names[0] if end == "north" else p.names[1],
                **common,
            )
        )
    track = [pl for k, pl in enumerate(world.layout.placements) if k not in taken]
    out.append(
        record_from_layout(f"{station}.{LINE}", rs.FAMILY, Layout(track), Tile(0, 0), **common)
    )
    return out


_WIRE = """
local a = S.find_entities_filtered{name = ARG.pole, position = ARG.at, radius = 0.5}[1]
if not a then return {error = "no pole at the end of the chain"} end
local best
for _, b in pairs(S.find_entities_filtered{type = "electric-pole", position = a.position,
                                           radius = ARG.reach}) do
  if b ~= a then
    local d = math.sqrt((b.position.x - a.position.x)^2 + (b.position.y - a.position.y)^2)
    local dt = math.sqrt((b.position.x - ARG.to[1])^2 + (b.position.y - ARG.to[2])^2)
    if d <= ARG.reach and (best == nil or dt < best.dt) then best = {e = b, dt = dt, d = d} end
  end
end
if not best then return {error = "no other pole in wire reach"} end
local already = best.e.electric_network_id == a.electric_network_id
local ok = already
if not already then
  local id = defines.wire_connector_id.pole_copper
  ok = a.get_wire_connector(id, true).connect_to(best.e.get_wire_connector(id, true))
end
return {ok = ok, already = already, to = {best.e.position.x, best.e.position.y},
        name = best.e.name, d = best.d, network = a.electric_network_id}
"""

_TRAIN = """
local made = {}
for _, c in ipairs(ARG.cars) do
  local e = S.create_entity{name = c.name, position = {c.x, c.y},
                            direction = defines.direction[c.dir], force = F}
  if not e then return {error = "could not place " .. c.name .. " at row " .. c.y} end
  made[#made + 1] = e
end
local t = made[1].train
local fuel = {}
for _, group in pairs({t.locomotives.front_movers, t.locomotives.back_movers}) do
  for _, l in pairs(group) do
    fuel[#fuel + 1] = l.get_fuel_inventory().insert{name = ARG.fuel, count = ARG.n_fuel}
  end
end
t.schedule = {current = 1, records = {
  {station = ARG.load, wait_conditions = {{type = "full", compare_type = "and"}}},
  {station = ARG.unload, wait_conditions = {{type = "empty", compare_type = "and"}}}}}
t.manual_mode = false
return {id = t.id, cars = #t.carriages, front = #t.locomotives.front_movers,
        back = #t.locomotives.back_movers, fuel = fuel}
"""


def _run(rcon: Any, body: str, arg: dict[str, Any]) -> Any:
    code = (
        lua.PRELUDE
        + f"local ARG = {lua.lit(arg)}\n"
        + "local out = (function()\n"
        + body
        + "\nend)()\n"
        + lua.emit("out")
    )
    return rcon.lua_json(code)


def connect_pole(rcon: Any, gd: GameData, pole: str, at: Tile, to: Tile) -> dict[str, Any]:
    """Wire the line's last pole (at ``at``) to the pole of another network within wire
    reach of it that is nearest ``to``."""
    reach = float(gd.entities[pole].maximum_wire_distance or 0)
    arg = {"pole": pole, "at": [at.x + 0.5, at.y + 0.5], "to": [to.x, to.y], "reach": reach}
    out = _run(rcon, _WIRE, arg)
    if not isinstance(out, dict) or out.get("error") or not out.get("ok"):
        raise WorldError(f"wiring the line to the grid failed: {out}")
    return out


def place_train(rcon: Any, gd: GameData, p: rs.ShuttleParams, cars: dict[str, list[int]]) -> dict:
    """Locomotive, wagons, locomotive (facing back) at the loading stop; one stack of
    start-up fuel in each locomotive (as a plant's boilers get); schedule load (until
    full) -> unload (until empty), automatic."""
    load, unload = p.load, ("north" if p.load == "south" else "south")
    stop = dict(zip(("north", "south"), p.names, strict=True))
    back = "south" if load == "north" else "north"
    names = [rs.LOCO] + [rs.WAGON] * p.wagons + [rs.LOCO]
    dirs = [load] * (p.wagons + 1) + [back]
    from fgen.geom.vec import Vec2

    def at(row: int) -> Vec2:
        return rs.to_world(Vec2(p.x, row), p)

    arg = {
        "cars": [
            {"name": n, "x": at(y).x, "y": at(y).y, "dir": rs.world_direction(d, p)}
            for n, y, d in zip(names, cars[load], dirs, strict=True)
        ],
        "fuel": p.fuel,
        "n_fuel": int(gd.items[p.fuel].stack_size),
        "load": stop[load],
        "unload": stop[unload],
    }
    out = _run(rcon, _TRAIN, arg)
    if not isinstance(out, dict) or out.get("error"):
        raise WorldError(f"placing the train failed: {out}")
    return {**out, "fuel_item": p.fuel, "schedule": [stop[load], stop[unload]]}


__all__ = [
    "LINE",
    "LOAD",
    "UNLOAD",
    "connect_pole",
    "deploy",
    "params_of",
    "place_train",
    "port_row",
    "split_records",
]


# ---- routed lines (plan-phase20: curved rails) ----------------------------------------


def route_params(spec: dict[str, Any], station: str) -> Any:
    """``kind: rail`` with ``ends``: two terminals, each ``{at: [x, y], heading,
    power_to?, grid?, name?}``; ``load`` is the index of the loading end (default 0)."""
    from fgen.gen import rail_route as rr

    ends = spec["ends"]
    if not isinstance(ends, list) or len(ends) != 2:
        raise WorldError("kind rail: `ends` is a list of two terminals")
    ts = []
    for k, e in enumerate(ends):
        for key in ("at", "heading"):
            if key not in e:
                raise WorldError(f"kind rail: end {k} needs `{key}`")
        pt = e.get("power_to")
        ts.append(
            rr.TerminalSpec(
                (int(e["at"][0]), int(e["at"][1])),
                str(e["heading"]),
                str(e.get("name") or f"{station} {k}"),
                (int(pt[0]), int(pt[1])) if pt else None,
            )
        )
    extra = {k: spec[k] for k in ("weight", "max_expansions") if k in spec}
    return rr.RouteParams(
        ends=(ts[0], ts[1]),
        load=int(spec.get("load", 0)),
        wagons=int(spec.get("wagons", 2)),
        material=str(spec.get("material", "iron-ore")),
        fuel=str(spec.get("fuel", "coal")),
        extra=extra,
        **_station_parts(spec),
    )


def _route_free(srv: HeadlessServer, gd: GameData, p: Any, margin: int) -> tuple[Any, set[Tile]]:
    """The rectangle around both terminals and the poles they wire to (plus ``margin``)
    and its tiles a track (or a pole) may
    use: buildable, not under anything but clearable scenery, not in front of a belt's
    dead end."""
    from fgen.sim import clear
    from fgen.sim.terrain import RconTerrain
    from fgen.terrain.model import area_tiles

    pts = [e.at for e in p.ends] + [e.power_to for e in p.ends if e.power_to is not None]
    xs = [t[0] for t in pts]
    ys = [t[1] for t in pts]
    area = (Tile(min(xs) - margin, min(ys) - margin), Tile(max(xs) + margin, max(ys) + margin))
    rt = RconTerrain(srv.rcon)
    rt.generate(area)
    blocked = rt.blocked(area)
    occupied = rt.occupied(area)
    soft = clear.entity_tiles(srv.rcon, area, clear.CLEARABLE_TYPES)
    ahead = {b for _, b in rt.belt_ends(area)}
    free = set(area_tiles(area)) - blocked - (occupied - soft) - ahead
    return area, free


def split_routed(
    station: str, unit: Unit, p: Any, *, sha: str, grids: list[Any]
) -> list[UnitRecord]:
    """``<station>.load`` / ``<station>.unload`` (each terminal: one port, its own
    ``power_port`` and ``grid``) and ``<station>.line`` (the routed track)."""
    n0, nt, _n1 = unit.meta["parts"]
    pls = unit.layout.placements
    groups = [pls[:n0], pls[n0 + nt :]]
    items = [i for i in unit.interfaces if i.kind == "item"]
    powers = [i for i in unit.interfaces if i.kind == "power"]
    terminals = [Tile(t.x, t.y) for t in unit.meta.get("belt_terminals") or []]
    common = {"params": unit.meta["params"], "cars": unit.meta["cars"], "blueprint_sha": sha}
    out = []
    for k in (0, 1):
        kind = LOAD if k == p.load else UNLOAD
        mine = Layout(groups[k])
        pole_at = powers[k].tile
        pole = min(
            (pl for pl in groups[k] if pl.name == p.pole),
            key=lambda pl: (
                abs(pl.position.x - (pole_at.x + 0.5)) + abs(pl.position.y - (pole_at.y + 0.5))
            ),
        )
        own = {(pl.position.x, pl.position.y) for pl in groups[k]}
        out.append(
            record_from_layout(
                f"{station}.{kind}",
                f"{rs.FAMILY}/{kind}",
                mine,
                Tile(0, 0),
                ports=[port_row(f"{kind}#0", items[k])],
                power_port={
                    "tile": [pole.position.floor().x, pole.position.floor().y],
                    "direction": int(pole.direction),
                    "entity": p.pole,
                    "position": [pole.position.x, pole.position.y],
                },
                belt_terminals=[[t.x, t.y] for t in terminals if (t.x + 0.5, t.y + 0.5) in own],
                stop=p.ends[k].name,
                **common,
                **({"grid": grids[k]} if grids[k] else {}),
            )
        )
    out.append(
        record_from_layout(
            f"{station}.{LINE}", rs.FAMILY, Layout(pls[n0 : n0 + nt]), Tile(0, 0), **common
        )
    )
    return out


_TRAIN_AT = """
local made = {}
for _, c in ipairs(ARG.cars) do
  local e = S.create_entity{name = c.name, position = {c.x, c.y}, direction = c.dir, force = F}
  if not e then return {error = "could not place " .. c.name .. " at " .. c.x .. "," .. c.y} end
  made[#made + 1] = e
end
local t = made[1].train
local fuel = {}
for _, group in pairs({t.locomotives.front_movers, t.locomotives.back_movers}) do
  for _, l in pairs(group) do
    fuel[#fuel + 1] = l.get_fuel_inventory().insert{name = ARG.fuel, count = ARG.n_fuel}
  end
end
t.schedule = {current = 1, records = {
  {station = ARG.load, wait_conditions = {{type = "full", compare_type = "and"}}},
  {station = ARG.unload, wait_conditions = {{type = "empty", compare_type = "and"}}}}}
t.manual_mode = false
return {id = t.id, cars = #t.carriages, front = #t.locomotives.front_movers,
        back = #t.locomotives.back_movers, fuel = fuel}
"""


def deploy_routed(
    w: World,
    srv: HeadlessServer,
    gd: GameData,
    spec: dict[str, Any],
    station: str,
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    import time

    from fgen.gen import rail_route as rr
    from fgen.gen.base import Infeasible
    from fgen.sim import clear
    from fgen.world import god

    if any(r.name.startswith(f"{station}.") for r in w.records()):
        raise WorldError(f"records of {station} exist: give another `station`")
    p = route_params(spec, station)
    grids = [e.get("grid") for e in spec["ends"]]
    plants = {}
    for g in grids:
        if g:
            plant = next((r for r in w.records() if r.name == g), None)
            if plant is None or "capacity_w" not in (plant.meta.get("power") or {}):
                raise WorldError(f"grid: {g} is not a deployed plant with grid bookkeeping")
            plants[g] = plant
    tick = srv.tick()
    t0 = time.monotonic()
    area, free = _route_free(srv, gd, p, int(spec.get("margin", 80)))
    t_snap = time.monotonic() - t0
    try:
        unit = rr.generate(p, gd, free)
    except Infeasible as e:
        w.ledger_append("rail.refused", tick=tick, problems=[str(e)], god="chunk generation")
        raise WorldError(f"the line found no track: {e}") from e
    t_route = time.monotonic() - t0 - t_snap
    lay = unit.layout
    n0, nt, _n1 = unit.meta["parts"]
    # each terminal's draw goes on its own grid's books
    draws = []
    for k in (0, 1):
        part = Layout(lay.placements[:n0] if k == 0 else lay.placements[n0 + nt :])
        draws.append(ss.draw_w(gd, [Unit(part)]))
    for k, g in enumerate(grids):
        if g:
            gs = god.resolve_grid(w, str(g), None, ())
            if gs.capacity_w is not None and gs.drawn_w + draws[k] > gs.capacity_w + 1e-6:
                raise WorldError(
                    f"grid: {g} makes {gs.capacity_w / 1e6:g} MW, {gs.drawn_w / 1e6:g} MW are "
                    f"drawn already, end {k} draws {draws[k] / 1e6:g} MW at peak"
                )
    report: dict[str, Any] = {
        "station": station,
        "params": unit.meta["params"],
        "entities": len(lay.placements),
        "track_pieces": nt,
        "area": [[area[0].x, area[0].y], [area[1].x, area[1].y]],
        "timing": {"snapshot_s": round(t_snap, 1), "route_s": round(t_route, 1)},
        "ports": [f"{station}.{k}#0" for k in (LOAD, UNLOAD)],
        "dry_run": dry_run,
    }
    if dry_run:
        return report
    cleared: dict[str, Any] = {}
    for part in (lay.placements[:n0], lay.placements[n0 : n0 + nt], lay.placements[n0 + nt :]):
        # the track in pieces of 50: one box over a long curved line is mostly empty land
        for j in range(0, len(part), 50):
            got = clear.clear_obstacles(rcon := srv.rcon, _area(Layout(part[j : j + 50]), gd))
            for kk, v in got.items():
                cleared[kk] = cleared.get(kk, 0) + v
    w.ledger_append(
        "rail.prepare", tick=tick, cleared=cleared, god="chunk generation + obstacle clearing"
    )
    sha = blueprint_sha(Unit(lay, meta={"icon": rs.RAIL}), gd)
    rep = RconDeployer(rcon, gd).place_layout(lay, Tile(0, 0), icon=rs.RAIL)
    w.ledger_append(
        "rail.build",
        tick=srv.tick(),
        blueprint_sha=sha,
        entities=rep.entities,
        revived=rep.revived,
        failed=rep.failed,
        god="blueprint build",
    )
    if rep.failed:
        raise WorldError(f"the line was not built whole: {rep.failed[:5]}")
    powers = [i for i in unit.interfaces if i.kind == "power"]
    wired = []
    for k, e in enumerate(p.ends):
        if e.power_to is not None:
            got = connect_pole(rcon, gd, p.pole, powers[k].tile, Tile(*e.power_to))
            w.ledger_append(
                "rail.wire", tick=srv.tick(), god="blueprint build (one wire)", end=k, **got
            )
            wired.append(got)
    names = [rs.LOCO] + [rs.WAGON] * p.wagons + [rs.LOCO]
    cars = rr.car_positions(p, p.load, gd)
    arg = {
        "cars": [
            {"name": n, "x": x, "y": y, "dir": d} for n, (x, y, d) in zip(names, cars, strict=True)
        ],
        "fuel": p.fuel,
        "n_fuel": int(gd.items[p.fuel].stack_size),
        "load": p.ends[p.load].name,
        "unload": p.ends[1 - p.load].name,
    }
    train = _run(rcon, _TRAIN_AT, arg)
    if not isinstance(train, dict) or train.get("error"):
        raise WorldError(f"placing the train failed: {train}")
    train = {**train, "fuel_item": p.fuel, "schedule": [arg["load"], arg["unload"]]}
    w.ledger_append("rail.train", tick=srv.tick(), god="rolling stock + start-up fuel", **train)
    for rec in split_routed(station, unit, p, sha=sha, grids=grids):
        w.write_record(rec)
    report["power"] = []
    for k, g in enumerate(grids):
        if g:
            report["power"].append(god.link_grid(w, str(g), f"{station}.{k}", draws[k], srv.tick()))
    report.update(blueprint_sha=sha, built=rep.entities, wired=wired, train=train)
    return report
