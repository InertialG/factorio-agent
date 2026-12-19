"""plan-phase15 §2.4, offline: a plant station is the steam plant alone, sized in watts;
any station can join a deployed plant's grid instead of building a plant (``grid``): no
plant, no fuel mine for one, no power fixture -- its poles are chained to a deployed unit
of that grid, and its peak draw goes onto the plant's books. Both off by default
(``StationSpec.plant_only`` False, ``grid`` None: the plan it was). No server."""

from __future__ import annotations

import math
from dataclasses import replace
from pathlib import Path

import pytest

from fgen.gen import anchor as an
from fgen.gen import lab_bank as lb
from fgen.gen import power as pw
from fgen.gen import site_sweep as ss
from fgen.gen.base import Infeasible
from fgen.geom.vec import Tile
from fgen.terrain.model import Terrain
from fgen.world import god, request
from fgen.world.state import World, WorldError

from .test_power import red_fake, red_terrain  # noqa: F401  (fixture)
from .test_research_centre import bank_params

RED = "automation-science-pack"
PLATE, FUEL = "iron-plate", "coal"
WATTS = 2e6  # what the plant is asked for (a request's number, not game data)
RATE = 0.5
PLANT = "plant.power"


def plant_spec(pt, **kw) -> ss.StationSpec:
    patches = kw.pop("patches", {FUEL: pt[FUEL]})
    fields = {"power": "steam", "plant_only": True, "plant_w": WATTS, **kw}
    return ss.StationSpec(god.plant_product(), WATTS, patches, 300, **fields)


def fixtures(plan) -> list[str]:
    return [n for n, u in plan.free if "fixture" in u.meta]


def world_at(tmp_path: Path) -> World:
    w = World("w", tmp_path)
    w.path.mkdir(parents=True, exist_ok=True)
    return w


def write(w: World, site, gd, station: str, grid: str | None = None) -> set[Tile]:
    """What ``deploy_station`` writes after a build, without a server: every unit's
    record with its ports, its fixed-end keys, the grid it is on and -- on a plant --
    the grid's books. Returns the tiles the station stands on."""
    main = [u for u in site.units if "fixture" not in u.unit.meta and "record" not in u.unit.meta]
    draw = ss.draw_w(gd, [u.unit for u in main])
    recs = god.station_records(site, None, main, lambda n: f"{station}.{n}", grid=grid, draw=draw)
    tiles: set[Tile] = set()
    for rec in recs:
        w.write_record(rec)
        tiles |= rec.layout.tiles(gd)
    return tiles


def deployed_plant(gd, tmp_path: Path):
    terrain, pt = red_terrain()
    site, conn, _ = ss.plan_and_connect(ss.station_plan(gd, terrain, plant_spec(pt)), gd)
    w = world_at(tmp_path)
    write(w, site, gd, "plant")
    built = conn.site_layout(site).tiles(gd)
    return w, Terrain(terrain.buildable, terrain.resources, terrain.water, frozenset(built)), pt


def pole_edges(conn) -> list[str]:
    return [str(r.link) for r in conn.routes if r.kind == "power"]


def test_a_plant_station_is_the_plant_and_its_fuel_sized_to_the_watts(gd):
    terrain, pt = red_terrain()
    plan = ss.station_plan(gd, terrain, plant_spec(pt))
    # the plant and the mine of its fuel; nothing else, no fixture
    assert {u.name for u in plan.fixed} == {ss.POWER_NAME, "coal-mine"}
    assert plan.free == [] and fixtures(plan) == []
    assert [(str(ln.src), str(ln.dst)) for ln in plan.links] == [("coal-mine#0", "power#0")]
    plant = next(u.unit for u in plan.fixed if u.name == ss.POWER_NAME)
    m = plant.meta["power"]
    # sized to the watts asked plus what the station itself draws (the plant's inserters,
    # the fuel mine's drills), with the plant's own headroom on top
    own = ss.draw_w(gd, [u.unit for u in plan.fixed])
    assert own > 0 and m["demand_w"] == pytest.approx(WATTS + own)
    p = pw.SteamPowerParams(demand_w=m["demand_w"])
    nb = pw.numbers(p, gd)
    boilers = math.ceil(
        math.ceil(m["demand_w"] * (1 + p.headroom) / nb["engine_w"] - 1e-9)
        / nb["engines_per_boiler"]
        - 1e-9
    )
    assert (m["boilers"], m["engines"]) == (boilers, boilers * nb["engines_per_boiler"])
    assert m["capacity_w"] >= WATTS + own
    # a station's own plant (no watts) is sized to its draw alone: smaller
    small = pw.generate(pw.SteamPowerParams(demand_w=own), gd)
    assert small.meta["power"]["capacity_w"] < m["capacity_w"]
    _, conn, log = ss.plan_and_connect(plan, gd)
    assert conn.ok and conn.violations == [] and len(log) == 1
    # the books its record starts with
    books = god.grid_meta(plant, own)
    assert books == {
        "capacity_w": m["capacity_w"],
        "demand_w": m["demand_w"],
        "drawn_w": own,
        "loads": [],
    }


def test_a_plant_station_stands_on_the_shore_nearest_near(gd):
    terrain, pt = red_terrain()
    xs = []
    for y in (-80, 60):
        plan = ss.station_plan(gd, terrain, plant_spec(pt, near=Tile(49, y)))
        plant = next(u for u in plan.fixed if u.name == ss.POWER_NAME)
        lo, hi = plant.world().layout.bounds(gd)
        xs.append((lo.y + hi.y) / 2)
    assert xs[0] < xs[1]  # the two plants stand at the two ends of the shore


def test_a_plant_station_burns_fuel_from_a_deployed_port(gd, tmp_path: Path):
    # a coal outlet (the mine and its one port), then the plant fed from that port
    terrain, pt = red_terrain()
    spec1 = ss.StationSpec(FUEL, 2.0, {FUEL: pt[FUEL]}, 300, outlet=ss.OutletSpec(1))
    site1, conn1, _ = ss.plan_and_connect(ss.station_plan(gd, terrain, spec1), gd)
    w = world_at(tmp_path)
    write(w, site1, gd, "coal")
    built = conn1.site_layout(site1).tiles(gd)
    terrain2 = Terrain(terrain.buildable, terrain.resources, terrain.water, frozenset(built))
    (ref,) = [
        f"{r.name}#{str(row['port']).rsplit('#', 1)[-1]}"
        for r in w.records()
        for row in r.meta.get("ports") or []
        if row.get("spare")
    ]
    supplies = god.resolve_supplies(w, {FUEL: ref})
    plan = ss.station_plan(gd, terrain2, plant_spec(pt, patches={}, external=supplies))
    # no mine of its own: the plant and the deployed port's unit
    assert {u.name for u in plan.fixed} == {ss.POWER_NAME, ref.rsplit("#", 1)[0]}
    assert plan.free == [] and fixtures(plan) == []
    (ln,) = plan.links
    assert str(ln.dst) == "power#0" and ln.src.unit == ref.rsplit("#", 1)[0]
    plant = next(u.unit for u in plan.fixed if u.name == ss.POWER_NAME)
    # only the plant's own inserters come on top of the watts (no drills of a mine)
    assert plant.meta["power"]["demand_w"] == pytest.approx(WATTS + ss.draw_w(gd, [plant]))
    _, conn, _ = ss.plan_and_connect(plan, gd)
    assert conn.ok and conn.violations == []


def test_a_station_on_the_grid_has_no_plant_and_its_poles_reach_the_plant(
    gd,
    red_fake,  # noqa: F811
    tmp_path: Path,
):
    w, terrain, pt = deployed_plant(gd, tmp_path)
    grid = god.resolve_grid(w, PLANT)
    rec = next(r for r in w.records() if r.name == PLANT)
    assert grid.plant == PLANT and grid.end is not None and grid.end.name == PLANT
    assert grid.capacity_w == rec.meta["power"]["capacity_w"]
    assert grid.drawn_w == rec.meta["power"]["drawn_w"] > 0
    patches = {k: v for k, v in pt.items() if k != FUEL}  # electric demand only: no coal here
    spec = ss.StationSpec(RED, RATE, patches, 300, power="steam", grid=grid)
    assert spec.steam() is None and FUEL not in ss.demand_counts(spec, gd)
    plan = ss.station_plan(gd, terrain, spec)
    # the plant is a fixed end (not a unit of this station); no plant, no power fixture;
    # the rows' coal has no patch here, so it is the one source fixture of this test
    assert PLANT in {u.name for u in plan.fixed}
    assert ss.POWER_NAME not in {u.name for u in plan.fixed} | {n for n, _ in plan.free}
    kinds = [u.meta["fixture"]["kind"] for _, u in plan.free if "fixture" in u.meta]
    assert "power" not in kinds
    site, conn, _ = ss.plan_and_connect(plan, gd)
    assert conn.ok and conn.violations == []  # one pole network, the plant's poles in it
    assert any(e.endswith(f"-{PLANT}#1") or f" {PLANT}#1-" in e for e in pole_edges(conn))
    # the station's draw is its own units', the deployed plant left out
    draw = ss.draw_w(gd, [u.unit for u in site.units])
    assert (
        0
        < draw
        == pytest.approx(
            pw.site_demand_w(
                gd,
                [u.unit for u in site.units if u.name != PLANT and "fixture" not in u.unit.meta],
            )
        )
    )
    # the default is as it was: a plant of the station's own
    own = ss.station_plan(gd, terrain, ss.StationSpec(RED, RATE, pt, 300, power="steam"))
    assert ss.POWER_NAME in {u.name for u in own.fixed}


def test_a_station_that_draws_more_than_the_plant_has_left_is_refused(
    gd,
    red_fake,  # noqa: F811
    tmp_path: Path,
):
    w, terrain, pt = deployed_plant(gd, tmp_path)
    grid = god.resolve_grid(w, PLANT)
    spec = ss.StationSpec(RED, RATE, pt, 300, power="steam", grid=grid)
    draw = ss.draw_w(gd, [u.unit for u in ss.station_plan(gd, terrain, spec).fixed]) or 1.0
    full = replace(grid, drawn_w=grid.capacity_w - draw / 2)
    with pytest.raises(Infeasible, match="MW are drawn already") as err:
        ss.station_plan(gd, terrain, replace(spec, grid=full))
    assert f"{grid.capacity_w / 1e6:g} MW" in err.value.reason and PLANT in err.value.reason
    # unchecked without a capacity; refused when no deployed unit of the plan has a pole
    ss.station_plan(gd, terrain, replace(spec, grid=replace(full, capacity_w=None)))
    with pytest.raises(Infeasible, match="carries a pole"):
        ss.station_plan(gd, terrain, replace(spec, grid=ss.GridSpec(PLANT)))


def test_the_books_after_a_station_joined(gd, red_fake, tmp_path: Path):  # noqa: F811
    w, _, _ = deployed_plant(gd, tmp_path)
    before = god.resolve_grid(w, PLANT)
    q: dict = {}
    god.deployed_facts(w, q)
    (p,) = q["plants"]["plants"]
    assert p["plant"] == PLANT and p["loads"] == []
    assert p["free_w"] == pytest.approx(before.capacity_w - before.drawn_w)
    assert set(p["poles_at"]) == {PLANT, "plant.coal-mine"}
    line = god.link_grid(w, PLANT, "red", 50_000.0, 7)
    assert line["drawn_w"] == pytest.approx(before.drawn_w + 50_000.0)
    rec = next(r for r in w.records() if r.name == PLANT)
    # plan-phase16 (request 023): a load also keeps the tick it was booked at
    assert rec.meta["power"]["loads"] == [{"station": "red", "w": 50_000.0, "tick": 7}]
    assert god.resolve_grid(w, PLANT).drawn_w == pytest.approx(line["drawn_w"])
    assert [e["act"] for e in w.ledger()] == ["deploy.power"]
    god.deployed_facts(w, q)
    assert q["plants"]["plants"][0]["free_w"] == pytest.approx(p["free_w"] - 50_000.0)


def test_where_the_station_is_chained_on(gd, tmp_path: Path):
    w, _, _ = deployed_plant(gd, tmp_path)
    # default: the plant itself; `grid_at`: another record of that grid with a pole
    assert god.resolve_grid(w, PLANT).end.name == PLANT
    at = god.resolve_grid(w, PLANT, "plant.coal-mine")
    assert at.end.name == "plant.coal-mine"
    assert any(i.kind == "power" for i in at.end.unit.interfaces)
    # an end the station already uses on that grid: nothing is added
    mine = god.record_unit(next(r for r in w.records() if r.name == "plant.coal-mine"))
    assert god.resolve_grid(w, PLANT, None, [mine]).end is None
    with pytest.raises(WorldError, match="no record"):
        god.resolve_grid(w, "nowhere.power")
    with pytest.raises(WorldError, match="not a plant"):
        god.resolve_grid(w, "plant.coal-mine")
    with pytest.raises(WorldError, match="grid_at: no record"):
        god.resolve_grid(w, PLANT, "nowhere.labs")
    # a record of another grid, and a plant deployed before the books were kept
    rec = next(r for r in w.records() if r.name == "plant.coal-mine")
    other = replace(rec, name="red.coal-mine", meta={**rec.meta, "grid": "red.power"})
    w.write_record(other)
    with pytest.raises(WorldError, match=r"not on plant\.power's grid"):
        god.resolve_grid(w, PLANT, "red.coal-mine")
    assert god.resolve_grid(w, PLANT, None, [god.record_unit(other)]).end.name == PLANT
    old = next(r for r in w.records() if r.name == PLANT)
    w.write_record(replace(old, meta={k: v for k, v in old.meta.items() if k != "power"}))
    with pytest.raises(WorldError, match="grid bookkeeping"):
        god.resolve_grid(w, PLANT)


def test_a_research_centre_on_the_grid_is_the_bank_alone(gd, tmp_path: Path):
    w, terrain, _ = deployed_plant(gd, tmp_path)
    lp = bank_params(gd)
    spec = ss.StationSpec(
        RED,
        RATE,
        {},
        300,
        power="steam",
        labs_only=True,
        near=Tile(-60, 40),
        consumer=lambda g, p, r: lb.generate(lp, g),
        grid=god.resolve_grid(w, PLANT),
    )
    plan = ss.station_plan(gd, terrain, spec)
    assert [u.name for u in plan.fixed] == [PLANT]  # no plant, no coal mine of its own
    assert [n for n, _ in plan.free] == [ss.CONSUMER_NAME] and fixtures(plan) == []
    _, conn, _ = ss.plan_and_connect(plan, gd)
    assert conn.ok and conn.violations == []
    (edge,) = pole_edges(conn)  # the bank's pole chained to the plant's
    assert ss.CONSUMER_NAME in edge and PLANT in edge


def test_an_outlet_station_on_the_grid(gd, tmp_path: Path):
    w, terrain, pt = deployed_plant(gd, tmp_path)
    grid = god.resolve_grid(w, PLANT)
    patches = {k: v for k, v in pt.items() if k != "copper-ore"}
    spec = ss.StationSpec(
        PLATE, 1.0, patches, 300, power="steam", outlet=ss.OutletSpec(2), grid=grid
    )
    plan = ss.station_plan(gd, terrain, spec)
    # the furnaces still burn coal (a material like any other: its own mine); no plant
    assert {u.name for u in plan.fixed} == {"iron-mine", "coal-mine", PLANT}
    free = dict(plan.free)
    assert set(free) == {"iron-row", "iron-anchor"} and fixtures(plan) == []
    assert an.spare_ports(free["iron-anchor"]) == [1, 2]
    _, conn, _ = ss.plan_and_connect(plan, gd)
    assert conn.ok and conn.violations == []
    assert any(PLANT in e for e in pole_edges(conn))


def test_plants_and_grids_nobody_would_build_are_refused(gd, tmp_path: Path):
    w, terrain, pt = deployed_plant(gd, tmp_path)
    grid = god.resolve_grid(w, PLANT)

    def plan(**kw):
        return ss.station_plan(gd, terrain, plant_spec(pt, **kw))

    with pytest.raises(Infeasible, match="no outlet"):
        plan(outlet=ss.OutletSpec(1))
    with pytest.raises(Infeasible, match="no grid"):
        plan(grid=grid)
    with pytest.raises(Infeasible, match="watts must be positive"):
        plan(plant_w=0.0)
    with pytest.raises(Infeasible, match=f"its fuel \\({FUEL}\\) only"):
        plan(anchors={PLATE: an.AnchorSpec(1, 1.0)})
    with pytest.raises(Infeasible, match="steam plant"):
        plan(power="fixture")


def test_a_request_spec_carries_the_plant_and_the_grid(gd, tmp_path: Path):
    kw = request._station_kwargs({"kind": "power", "watts": 2e6, "station": "plant"})
    assert kw["kind"] == "power" and kw["watts"] == 2e6 and kw["station"] == "plant"
    assert (kw["product"], kw["rate"]) == (god.plant_product(), 2e6)
    assert gd.entity(kw["product"]).type == "generator"
    with pytest.raises(WorldError, match="watts"):
        request._station_kwargs({"kind": "power"})
    plain = request._station_kwargs({"product": RED})
    assert "watts" not in plain and "grid" not in plain
    # `grid` is resolved against the world's records, like `supplies` and `deliver`
    w, _, _ = deployed_plant(gd, tmp_path)
    assert request.grid_of(w, {"product": RED}, {}) == {}
    got = request.grid_of(w, {"product": RED, "grid": PLANT}, {})["grid"]
    assert got.plant == PLANT and got.end.name == PLANT
    at = request.grid_of(w, {"grid": PLANT, "grid_at": "plant.coal-mine"}, {})["grid"]
    assert at.end.name == "plant.coal-mine"
    with pytest.raises(WorldError, match="goes with `grid`"):
        request.grid_of(w, {"grid_at": "plant.coal-mine"}, {})
    # what a site record keeps of the spec
    base = (RED, 0.5, None, None, 150, 45, 7200.0, None, "red", None, None, None)
    assert not {"watts", "grid", "grid_at"} & set(god._spec_json(*base))
    assert god._spec_json(*base, kind="power", watts=2e6)["watts"] == 2e6
    spec = god._spec_json(*base, grid=at)
    assert spec["grid"] == PLANT and spec["grid_at"] == "plant.coal-mine"
    assert "grid_at" not in god._spec_json(*base, grid=replace(at, end=None))


def test_a_measured_basis_books_the_grid_by_what_it_drew(gd, tmp_path: Path):
    """Scaffold request 023 (world epsilon): ``grid_basis: measured`` holds a station
    against the grid's measured peak plus what was booked since the window opened; the
    default stays the sum of booked peaks."""
    w, _, _ = deployed_plant(gd, tmp_path)
    god.link_grid(w, PLANT, "old", 1.0e6, tick=100)
    god.link_grid(w, PLANT, "new", 0.5e6, tick=50_000)
    rec = next(r for r in w.records() if r.name == PLANT)
    peak = god.resolve_grid(w, PLANT)
    assert peak.drawn_w == float(rec.meta["power"]["drawn_w"])
    m = {"peak_w": 2.0e6, "tick": 60_000, "window_ticks": 36_000}
    got = god.resolve_grid(w, PLANT, measured=m)
    assert got.drawn_w == 2.0e6 + 0.5e6  # "old" is inside the measured peak
    assert god.booked_since(rec, 0) == 1.5e6
    calls = []

    def measure(r):
        calls.append(r.name)
        return m

    g = request.grid_of(w, {"grid": PLANT, "grid_basis": "measured"}, {}, measure)
    assert calls == [PLANT] and g["grid"].drawn_w == 2.5e6 and g["grid_measured"] == m
    assert "grid_measured" not in request.grid_of(w, {"grid": PLANT}, {}, measure)
    with pytest.raises(WorldError, match="needs the live world"):
        request.grid_of(w, {"grid": PLANT, "grid_basis": "measured"}, {})
    with pytest.raises(WorldError, match="grid_basis"):
        request.grid_of(w, {"grid": PLANT, "grid_basis": "average"}, {}, measure)


def test_world_ports_lists_what_a_later_station_can_attach_to(gd, tmp_path: Path):
    """plan-phase17 §2.2 (``fgen world ports``): the same facts as the question file,
    each row with its record and grid, plus every power port."""
    w, _, _ = deployed_plant(gd, tmp_path)
    op = god.open_ports(w)
    q: dict = {}
    god.deployed_facts(w, q)
    assert [x["port"] for x in op["outputs"]] == [x["port"] for x in q["spare_ports"]["ports"]]
    assert all(x["record"] == x["port"].split("#")[0] for x in op["outputs"])
    assert [x["plant"] for x in op["plants"]] == [PLANT]
    assert {x["record"] for x in op["poles"]} == set(op["plants"][0]["poles_at"])
    assert all(x["grid"] == PLANT for x in op["poles"] if x["record"] != PLANT)
