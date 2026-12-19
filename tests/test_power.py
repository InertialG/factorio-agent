"""Steam plant unit, its anchoring on a shore, and the station with real power and coal
(plan-phase10 10C); hand-written terrain, no solver, no server. Expected numbers come
from the seed data, never from memory."""

from __future__ import annotations

import math

import pytest

from fgen.data.runtime import RuntimeState
from fgen.data.schema import parse_energy
from fgen.gen import junction
from fgen.gen import power as pw
from fgen.gen import site_sweep as ss
from fgen.gen.base import Infeasible
from fgen.geom.vec import Tile
from fgen.site import decide
from fgen.terrain import paint
from fgen.terrain.model import Terrain, area_tiles, patches

from .test_station import FAKE, fake_chain


def test_numbers_come_from_the_seed(gd):
    p = pw.SteamPowerParams(demand_w=1.0)
    nb = pw.numbers(p, gd)
    b, g = gd.entity(p.boiler), gd.entity(p.engine)
    tps = gd.constant("ticks_per_second")
    heat = parse_energy(gd.fluids[nb["steam"]].heat_capacity)
    dt = g.maximum_temperature - gd.fluids[nb["steam"]].default_temperature
    assert nb["engine_w"] == pytest.approx(g.fluid_usage_per_tick * tps * dt * heat * g.effectivity)
    t_in = gd.fluids[nb["water"]].default_temperature
    steam = parse_energy(b.energy_consumption) / ((b.target_temperature - t_in) * heat)
    assert nb["boiler_steam_per_s"] == pytest.approx(steam)
    assert nb["engines_per_boiler"] == math.floor(steam / (g.fluid_usage_per_tick * tps) + 1e-9)
    fuel = parse_energy(gd.items[p.fuel].fuel_value)
    assert nb["boiler_fuel_per_s"] == pytest.approx(parse_energy(b.energy_consumption) / fuel)
    assert nb["pump_water_per_s"] == pytest.approx(gd.entity(p.pump).pumping_speed * tps)


@pytest.mark.parametrize("boilers", [1, 2, 3])
def test_plant_is_sized_to_the_demand_and_valid(gd, boilers):
    nb = pw.numbers(pw.SteamPowerParams(demand_w=1.0), gd)
    per_row = nb["engine_w"] * nb["engines_per_boiler"]
    demand = per_row * boilers / 1.1 * 0.99  # just under the headroom boundary
    unit = pw.generate(pw.SteamPowerParams(demand_w=demand), gd)
    m = unit.meta["power"]
    assert m["boilers"] == boilers
    assert m["engines"] == boilers * nb["engines_per_boiler"]
    assert m["capacity_w"] >= demand * 1.1
    assert pw.invariants(unit, gd) == []
    # every boiler fed by the pump's water chain, every engine on its boiler's steam:
    # pump-boiler 1, boiler-boiler (n-1, a pipe across a gap row counts twice), boiler or
    # engine to the next engine k per boiler
    gaps = (boilers - 1 + 1) // 2  # pairs joined across a gap row by a pipe
    want = 1 + (boilers - 1) + gaps + boilers * nb["engines_per_boiler"]
    assert unit.meta["fluid_links"] == want
    fuel, out = unit.interfaces
    assert (fuel.kind, fuel.role, fuel.material) == ("item", "input", "coal")
    assert fuel.min_rate() == pytest.approx(m["fuel_per_s_at_demand"])
    assert (out.kind, out.role) == ("power", "output") and out.rate == m["capacity_w"]


def test_a_demand_beyond_one_pump_is_infeasible(gd):
    nb = pw.numbers(pw.SteamPowerParams(demand_w=1.0), gd)
    too_many = nb["pump_water_per_s"] / nb["boiler_steam_per_s"] + 1
    with pytest.raises(Infeasible, match="one pump"):
        pw.generate(pw.SteamPowerParams(demand_w=too_many * nb["boiler_w"]), gd)


def test_peak_power_reads_the_data(gd):
    e = gd.entity("inserter")
    tps = gd.constant("ticks_per_second")
    want = tps * (
        e.rotation_speed * parse_energy(e.energy_per_rotation)
        + e.extension_speed * parse_energy(e.energy_per_movement)
    ) + parse_energy(e.energy_source.drain)
    assert pw.peak_power_w(gd, "inserter") == pytest.approx(want)
    am = gd.entity("assembling-machine-1")
    assert pw.peak_power_w(gd, "assembling-machine-1") == pytest.approx(
        parse_energy(am.energy_usage)
    )
    assert pw.peak_power_w(gd, "stone-furnace") == 0.0  # a burner
    assert pw.peak_power_w(gd, "small-electric-pole") == 0.0


def lake_terrain(extra: dict | None = None, *, water_x: int = 40) -> Terrain:
    """Land x < water_x, a lake from water_x east (ragged by one tile at y = 5..6)."""
    area = (Tile(-40, -30), Tile(70, 40))
    water = {t for t in area_tiles(area) if t.x >= water_x} | {Tile(water_x - 1, 5)}
    return Terrain.from_resources(extra or {}, area=area, water=water)


def test_anchor_puts_the_pump_on_water_facing_it(gd):
    terrain = lake_terrain()
    unit = pw.generate(pw.SteamPowerParams(demand_w=2e6), gd)
    pu = pw.anchor("power", unit, gd, terrain, (0.0, 0.0))
    w = pu.world()
    assert pw.invariants(w, gd, terrain) == []
    pump = w.layout.placements[unit.meta["pump_placement"]]
    assert pw.water_tiles(gd, pump.name, pump.position, pump.direction) <= terrain.water
    assert pu.unit.meta["anchor"]["shore"] == [pump.position.floor().x, pump.position.floor().y]
    # nearest shore to the point: the west shore of the lake, around y = 0
    assert abs(pump.position.y) < 12


def test_anchor_without_water_is_infeasible(gd):
    terrain = Terrain.from_resources({}, area=(Tile(0, 0), Tile(40, 40)))
    unit = pw.generate(pw.SteamPowerParams(demand_w=1e6), gd)
    with pytest.raises(Infeasible, match="no shore"):
        pw.anchor("power", unit, gd, terrain, (0.0, 0.0))


def test_allocate_first_serves_the_priority_side():
    assert ss.allocate_first(1.0, [0.8, 0.5], 0) == [0.8, pytest.approx(0.2)]
    assert ss.allocate_first(1.0, [0.8, 0.5], None) == [0.5, 0.5]
    assert ss.allocate_first(2.0, [0.8, 0.5], 1) == [0.8, 0.5]


def red_terrain():
    res = {}
    res.update(paint.to_resources(paint.rectangle(-30, 0, 20, 16, 3000), "iron-ore"))
    res.update(paint.to_resources(paint.rectangle(-30, -40, 16, 16, 3000), "copper-ore"))
    res.update(paint.to_resources(paint.rectangle(0, -20, 12, 12, 3000), "coal"))
    area = (Tile(-90, -90), Tile(80, 70))
    water = {t for t in area_tiles(area) if t.x >= 50}
    terrain = Terrain.from_resources(res, area=area, water=water)
    return terrain, {r: patches(terrain, r)[0] for r in ("iron-ore", "copper-ore", "coal")}


@pytest.fixture
def red_fake(gd, monkeypatch):
    def gen(p, gd_):
        return fake_chain(
            gd_, [("copper-plate", 1.0), ("iron-plate", 2.0)], p.recipe, p.target_rate
        )

    monkeypatch.setattr(ss, "gen_chain", gen)
    ss.register_capacity(FAKE, lambda u, gd_, rs: {"throughput": u.meta["rate"]})
    yield
    ss.CAPACITY.pop(FAKE, None)


def test_red_station_with_steam_power_and_a_coal_mine(gd, red_fake):
    terrain, pt = red_terrain()
    spec = ss.StationSpec(ss.RED_RECIPE, 1.0, pt, 300, power="steam")
    counts = ss.demand_counts(spec, gd)
    assert counts["coal"] == 3  # two burner rows and the plant
    plan = ss.red_science_plan(gd, terrain, pt, 1.0, window_s=300, power="steam")
    free = dict(plan.free)
    fixtures = [n for n, u in plan.free if "fixture" in u.meta]
    # only the product's sink is a fixture: no power, no coal sources
    assert fixtures == ["science.automation-science-pack"]
    assert {u.name for u in plan.fixed} == {"iron-mine", "copper-mine", "power", "coal-mine"}
    plant = next(u for u in plan.fixed if u.name == "power")
    assert plant.unit.meta["family"] == pw.FAMILY
    # the plant takes coal first: the first splitter's priority side feeds it
    first = next(ln for ln in plan.links if ln.dst.unit == "power")
    sp = free[first.src.unit]
    assert sp.meta["family"] == junction.FAMILY and sp.meta["params"]["priority"] == 0
    assert first.src.iface == 1
    assert sp.layout.placements[1].extra["output_priority"] == "left"
    # the coal mine is sized to the rows' fuel and the plant's
    coal_need = sum(
        u.interfaces[ln.dst.iface].min_rate()
        for ln in plan.links
        if ln.label.startswith("coal>")
        for u in [free.get(ln.dst.unit) or plant.unit]
    )
    mine = next(u for u in plan.fixed if u.name == "coal-mine")
    assert mine.unit.meta["anchor"]["rate"] + 1e-9 >= coal_need
    # the plant covers the peak draw of everything placed, itself and the coal mine
    units = [u.unit for u in plan.fixed] + [u for n, u in plan.free if n not in fixtures]
    assert plant.unit.meta["power"]["demand_w"] == pytest.approx(pw.site_demand_w(gd, units))
    # placed, routed, contracts met
    site, conn, _ = ss.plan_and_connect(plan, gd)
    assert conn.violations == []
    pred = ss.predict(site, gd, RuntimeState())
    assert pred["science#2"] == pytest.approx(1.0)
    load = ss.power_load(site, gd, RuntimeState())["power"]
    assert 0 < load["load_w"] <= plant.unit.meta["power"]["capacity_w"]
    assert pred[str(first.dst)] == pytest.approx(load["fuel_per_s"])


def test_ore_demand_counts_the_rows_fuel_only_when_mined(gd):
    from fgen.gen import throughput as tp

    without = decide.ore_demand(gd, ss.RED_RECIPE, 1.0, ("iron-ore", "copper-ore"))
    assert "coal" not in without
    full = decide.ore_demand(gd, ss.RED_RECIPE, 1.0, ("iron-ore", "copper-ore", "coal"))
    assert {k: full[k] for k in without} == without
    furnace, fuel = ss.SmeltingRowParams().furnace, ss.row_fuel(gd)
    per_plate = tp.fuel_rate(gd, furnace, fuel) / tp.machine_rate(gd, "iron-plate", furnace)
    plates = float(without["iron-ore"] + without["copper-ore"])  # one ore per plate here
    assert float(full["coal"]) == pytest.approx(plates * per_plate)


@pytest.mark.parametrize(
    "product", ["automation-science-pack", "advanced-circuit", "engine-unit", "iron-gear-wheel"]
)
def test_site_demand_for_any_product(gd, product):
    from fgen.cli import site_demand

    demand, parts = site_demand(gd, product, 0.5)
    ore = decide.ore_demand(gd, product, 0.5, tuple(gd.resources))
    for r, v in ore.items():
        if r != parts["fuel_resource"]:
            assert demand[r] == pytest.approx(float(v))
    assert demand[parts["fuel_resource"]] >= float(ore.get(parts["fuel_resource"], 0))
    assert parts["power"]["electric_w_lower_bound"] > 0


def test_site_demand_refuses_what_no_family_makes(gd):
    from fgen.cli import site_demand

    with pytest.raises(ValueError, match="no site family"):
        site_demand(gd, "water", 1.0)
