"""plan-phase11 item 1, offline: the lab bank (``fgen.gen.lab_bank``) from the seed
numbers, the station planner's ``consumer`` hook (a lab bank in place of the product's
sink, the steam plant sized with it) and the god module's pure parts (technology
order, lab sizing, prop tiles). No server."""

from __future__ import annotations

import math

import pytest

from fgen.data.runtime import RuntimeState
from fgen.gen import lab_bank as lb
from fgen.gen import power as pw
from fgen.gen import site_sweep as ss
from fgen.gen import throughput as tp
from fgen.gen.base import Infeasible
from fgen.geom import inserter
from fgen.geom.vec import Direction, Tile
from fgen.layout.model import MinRate, Placement
from fgen.world import god

from .test_power import red_fake, red_terrain  # noqa: F401  (fixture)

PACK = "automation-science-pack"


def test_lab_rate_and_count_from_the_seed(gd):
    lab = gd.entity("lab")
    assert lab.type == "lab" and lab.researching_speed is not None and PACK in lab.inputs
    p = lb.LabBankParams(rate=0.5, unit_time_s=10.0)
    per = p.amount * lab.researching_speed / 10.0
    assert lb.per_lab_rate(p, gd) == pytest.approx(per)
    assert lb.labs_needed(p, gd) == math.ceil(0.5 / per)
    assert lb.labs_needed(lb.LabBankParams(rate=0.0, unit_time_s=10.0, min_labs=2), gd) == 2
    # a 30 s technology with 2 packs per unit: each lab eats twice as much per unit
    p2 = lb.LabBankParams(rate=1.0, unit_time_s=30.0, amount=2)
    assert lb.per_lab_rate(p2, gd) == pytest.approx(2 * lab.researching_speed / 30.0)


def test_lab_bank_layout_and_interfaces(gd):
    p = lb.LabBankParams(rate=0.5, unit_time_s=10.0)
    u = lb.generate(p, gd)
    n = lb.labs_needed(p, gd)
    labs = [q for q in u.layout.placements if q.name == "lab"]
    ins = [q for q in u.layout.placements if q.name == "inserter"]
    assert len(labs) == n == len(ins) == u.meta["labs"]
    assert lb.invariants(u, gd) == []
    # every inserter picks from the belt row and drops into a lab
    belts = {t for q in u.layout.placements if q.name == "transport-belt" for t in q.tiles(gd)}
    for q in ins:
        assert inserter.pickup_tile(gd, q.name, q.position, q.direction) in belts
        drop = inserter.drop_tile(gd, q.name, q.position, q.direction)
        assert any(drop in lab.tiles(gd) for lab in labs)
    item, power = u.interfaces
    assert item.kind == "item" and item.material == PACK and item.role == "input"
    assert item.tile == Tile(0, 0) and MinRate(0.5) in item.requires
    assert item.rate == pytest.approx(u.meta["capacity"]) and item.rate >= 0.5
    assert power.kind == "power" and power.entity == p.pole
    assert u.meta["belt_terminals"] == [Tile(len(belts) - 1, 0)]
    assert u.meta["power"]["demand_w"] == pytest.approx(pw.site_demand_w(gd, [u]))
    assert u.meta["power"]["demand_w"] >= n * pw.peak_power_w(gd, "lab")
    assert lb.predict(u, gd, RuntimeState())["throughput"] == pytest.approx(u.meta["capacity"])


def test_lab_bank_refuses_bad_params(gd):
    with pytest.raises(Infeasible):
        lb.generate(lb.LabBankParams(rate=0.5, unit_time_s=10.0, pack="iron-plate"), gd)
    with pytest.raises(Infeasible):
        lb.per_lab_rate(lb.LabBankParams(rate=0.5, unit_time_s=0.0), gd)
    with pytest.raises(Infeasible):
        lb.generate(lb.LabBankParams(rate=0.5, unit_time_s=10.0, inserter="burner-inserter"), gd)
    cap = tp.inserter_throughput_estimate(gd, "inserter")
    with pytest.raises(Infeasible):  # a lab hungrier than its inserter
        lb.generate(lb.LabBankParams(rate=1.0, unit_time_s=0.5 / cap, amount=1), gd)


# ---- the station's consumer -------------------------------------------------------------------


def test_station_consumer_replaces_the_sink_and_sizes_the_plant(gd, red_fake):  # noqa: F811
    terrain, pt = red_terrain()
    lp = lb.LabBankParams(rate=1.0, unit_time_s=10.0)
    spec = ss.StationSpec(
        ss.RED_RECIPE,
        1.0,
        pt,
        300,
        power="steam",
        consumer=lambda gd_, product, rate: lb.generate(lp, gd_),
    )
    plan = ss.station_plan(gd, terrain, spec)
    free = dict(plan.free)
    assert [n for n, u in plan.free if "fixture" in u.meta] == []  # nothing fed by magic
    bank = free[ss.CONSUMER_NAME]
    assert bank.meta["family"] == lb.FAMILY
    (ln,) = [ln for ln in plan.links if ln.dst.unit == ss.CONSUMER_NAME]
    assert ln.src.unit == ss.TOP_NAME and ln.dst.iface == 0
    assert all(ln.dst.unit != f"{ss.TOP_NAME}.{ss.RED_RECIPE}" for ln in plan.links)
    plant = next(u for u in plan.fixed if u.name == "power")
    units = [u.unit for u in plan.fixed] + [u for _, u in plan.free]
    assert plant.unit.meta["power"]["demand_w"] == pytest.approx(pw.site_demand_w(gd, units))
    assert plant.unit.meta["power"]["demand_w"] > bank.meta["power"]["demand_w"]
    site, conn, _ = ss.plan_and_connect(plan, gd)
    assert conn.violations == []
    pred = ss.predict(site, gd, RuntimeState())
    assert pred["science#2"] == pytest.approx(1.0)  # the labs draw the whole contract
    row, _ = ss.plan_row("x", site, gd)
    assert ss.CONSUMER_NAME in row["params"]


def test_station_consumer_must_take_the_product(gd, red_fake):  # noqa: F811
    terrain, pt = red_terrain()
    lp = lb.LabBankParams(rate=1.0, unit_time_s=10.0)
    spec = ss.StationSpec(
        ss.RED_RECIPE,
        1.0,
        pt,
        300,
        power="steam",
        consumer=lambda gd_, product, rate: lb.generate(lp, gd_),
    )
    plan = ss.station_plan(gd, terrain, spec)
    assert ss.CONSUMER_NAME in dict(plan.free)
    from fgen.sim import harness as hs

    spec.consumer = lambda gd_, product, rate: hs.sink_unit(gd_, product, "transport-belt")
    with pytest.raises(ValueError):
        ss.station_plan(gd, terrain, spec)


# ---- god: pure parts ----------------------------------------------------------------------------


def T(name, pre=(), unit=10.0, amount=1, count=10):
    return god.Tech(name, count, unit, amount, tuple(pre))


def test_research_order_puts_prerequisites_first():
    techs = [
        T("heavy-armor", ("military", "steel-processing"), unit=30),
        T("military", (PACK,), unit=15),
        T("automation", (PACK,)),
        T("steel-processing", (PACK,), unit=5),
        T("physical-projectile-damage-1", ("military",), unit=30),
    ]
    order = god.research_order(techs)
    assert set(order) == {t.name for t in techs}
    assert order.index("military") < order.index("heavy-armor")
    assert order.index("steel-processing") < order.index("heavy-armor")
    assert order.index("military") < order.index("physical-projectile-damage-1")
    assert order[0] == "military"  # the first listed's first prerequisite comes first
    with pytest.raises(ValueError):
        god.research_order([T("a", ("b",)), T("b", ("a",))])


def test_lab_params_follow_the_hungriest_technology(gd):
    techs = [T("a", unit=10.0), T("b", unit=5.0, amount=1), T("c", unit=30.0, amount=2)]
    lp = god.lab_params(techs, 0.5, PACK, pole="medium-electric-pole")
    assert lp.unit_time_s == 5.0 and lp.amount == 2 and lp.rate == 0.5 and lp.pack == PACK
    assert lp.pole == "medium-electric-pole"
    with pytest.raises(Exception, match="no technology"):
        god.lab_params([], 0.5, PACK)


def test_recipes_of_and_prop_tiles():
    from fgen.geom.vec import Direction, Vec2
    from fgen.layout.model import Layout

    lay = Layout(
        [
            Placement("assembling-machine-1", Vec2(1.5, 1.5), Direction.N, {"recipe": "b"}),
            Placement("assembling-machine-1", Vec2(4.5, 1.5), Direction.N, {"recipe": "a"}),
            Placement("transport-belt", Vec2(0.5, 3.5), Direction.E),
        ]
    )
    assert god.recipes_of(lay) == ["a", "b"]
    e = {"lt": [-7.4, -8.4], "rb": [-2.6, -3.6]}
    tiles = god._bb_tiles(e)
    assert Tile(-8, -9) in tiles and Tile(-3, -4) in tiles and Tile(-2, -4) not in tiles
    assert god._centre(e) == pytest.approx((-5.0, -6.0))


# ---- plan-phase12: two packs, co-products ------------------------------------------------------


def test_lab_bank_with_a_second_pack_has_two_belts(gd):
    p = lb.LabBankParams(
        rate=0.5,
        unit_time_s=15.0,
        pack="logistic-science-pack",
        extra=(("automation-science-pack", 1),),
        min_labs=15,
    )
    u = lb.generate(p, gd)
    assert u.meta["labs"] == 15 and u.meta["packs"] == ["logistic-science-pack", PACK]
    assert lb.invariants(u, gd) == []
    green, red, power = u.interfaces
    assert (green.material, red.material) == ("logistic-science-pack", PACK)
    assert green.tile.y < red.tile.y and green.tile.x == red.tile.x == 0
    assert MinRate(0.5) in red.requires  # 1:1 per unit at the station's rate
    assert red.rate == pytest.approx(u.meta["capacities"][PACK])
    assert len(u.meta["belt_terminals"]) == 2 and power.kind == "power"
    ins = [q for q in u.layout.placements if q.name == "inserter"]
    assert len(ins) == 30 and len({q.direction for q in ins}) == 2
    with pytest.raises(Infeasible):  # three belts have nowhere to go
        lb.generate(
            lb.LabBankParams(
                rate=0.5, unit_time_s=15.0, extra=(("logistic-science-pack", 1), ("x", 1))
            ),
            gd,
        )
    with pytest.raises(Infeasible):  # the same pack twice
        lb.generate(lb.LabBankParams(rate=0.5, unit_time_s=15.0, extra=((PACK, 1),)), gd)


def test_lab_params_take_the_other_packs_as_extra_belts():
    techs = [
        god.Tech(
            "a", 10, 15.0, 1, (), (("automation-science-pack", 1), ("logistic-science-pack", 1))
        ),
        god.Tech(
            "b", 10, 30.0, 1, (), (("automation-science-pack", 2), ("logistic-science-pack", 1))
        ),
    ]
    lp = god.lab_params(techs, 0.5, "logistic-science-pack")
    assert lp.unit_time_s == 15.0 and lp.amount == 1
    assert lp.extra == (("automation-science-pack", 2),)
    assert god.co_products(lp) == {"automation-science-pack": pytest.approx(1.0)}
    # the one-pack case is unchanged
    lp1 = god.lab_params([T("x")], 0.5, PACK)
    assert lp1.extra == () and god.co_products(lp1) == {}


def test_station_co_product_gets_its_own_chain_into_the_consumer(gd, red_fake):  # noqa: F811
    terrain, pt = red_terrain()
    lp = lb.LabBankParams(
        rate=1.0, unit_time_s=15.0, pack="logistic-science-pack", extra=((PACK, 1),)
    )
    spec = ss.StationSpec(
        "logistic-science-pack",
        1.0,
        pt,
        300,
        power="steam",
        consumer=lambda gd_, product, rate: lb.generate(lp, gd_),
        co_products={PACK: 1.0},
    )
    counts = ss.demand_counts(spec, gd)
    plan = ss.station_plan(gd, terrain, spec)
    free = dict(plan.free)
    assert [n for n, u in plan.free if "fixture" in u.meta] == []
    bank = free[ss.CONSUMER_NAME]
    assert bank.meta["packs"] == ["logistic-science-pack", PACK]
    into = sorted(
        (ln.src.unit, ln.dst.iface) for ln in plan.links if ln.dst.unit == ss.CONSUMER_NAME
    )
    assert into == [("automation-science-pack", 1), (ss.TOP_NAME, 0)]
    # both chains' plates come from one set of rows: the counts saw two consumers
    assert counts["iron-plate"] == 2 and counts["copper-plate"] == 2
    _site, conn, _ = ss.plan_and_connect(plan, gd)
    assert conn.violations == []


# ---- plan-phase13 §2.2: chained labs ----------------------------------------------------------


def test_chain_len_follows_the_seed_and_verify_24(gd):
    cap = tp.inserter_throughput_estimate(gd, "inserter")
    p = lb.LabBankParams(rate=1.6, unit_time_s=5.0, feed="chain")
    per = lb.per_lab_rate(p, gd)
    assert lb.chain_len(p, gd) == max(
        1, min(math.floor(cap / per + 1e-9), 1 + math.floor(cap / per + 1e-9))
    )
    # two packs at the same per-lab rate: the inserter after the head carries both
    p2 = lb.LabBankParams(
        rate=0.4, unit_time_s=10.0, pack="logistic-science-pack", extra=((PACK, 1),), feed="chain"
    )
    rates = lb.pack_rates(p2, gd)
    assert set(rates) == {"logistic-science-pack", PACK}
    assert lb.chain_len(p2, gd) == max(
        1,
        min(
            min(math.floor(cap / r + 1e-9) for r in rates.values()),
            1 + math.floor(cap / sum(rates.values()) + 1e-9),
        ),
    )
    fast = lb.LabBankParams(rate=1.6, unit_time_s=5.0, feed="chain", inserter="fast-inserter")
    assert lb.chain_len(fast, gd) > lb.chain_len(p, gd)


def test_chained_bank_feeds_only_the_heads_and_passes_packs_along(gd):
    p = lb.LabBankParams(rate=1.6, unit_time_s=5.0, feed="chain")
    u = lb.generate(p, gd)
    n, c = u.meta["labs"], u.meta["chain_len"]
    chains = math.ceil(n / c)
    assert u.meta["feed"] == "chain" and u.meta["chains"] == chains
    assert lb.invariants(u, gd) == []
    labs = [q for q in u.layout.placements if q.name == "lab"]
    ins = [q for q in u.layout.placements if q.name == "inserter"]
    assert len(labs) == n and len(ins) == chains + (n - chains)
    belts = {t for q in u.layout.placements if q.name == "transport-belt" for t in q.tiles(gd)}
    lab_tiles = {t for q in labs for t in q.tiles(gd)}
    from_belt = [
        q for q in ins if inserter.pickup_tile(gd, q.name, q.position, q.direction) in belts
    ]
    along = [
        q for q in ins if inserter.pickup_tile(gd, q.name, q.position, q.direction) in lab_tiles
    ]
    assert len(from_belt) == chains and len(along) == n - chains
    for q in along:  # picks from one lab, drops into the next one east
        pick = inserter.pickup_tile(gd, q.name, q.position, q.direction)
        drop = inserter.drop_tile(gd, q.name, q.position, q.direction)
        assert pick in lab_tiles and drop in lab_tiles and drop.x > pick.x
    item, _power = u.interfaces
    assert item.direction == Direction.W and item.tile.y == 0 and item.tile.x == max(belts).x
    assert u.meta["belt_terminals"] == [Tile(0, 0)]
    assert item.rate == pytest.approx(u.meta["capacity"]) and MinRate(1.6) in item.requires
    # the belt-fed bank of the same params is unchanged
    b = lb.generate(lb.LabBankParams(rate=1.6, unit_time_s=5.0), gd)
    assert b.meta["feed"] == "belt" and b.meta["chain_len"] is None
    assert b.interfaces[0].tile == Tile(0, 0) and b.interfaces[0].direction == Direction.E


def test_three_packs_take_one_chain_up_the_west_side(gd):
    extra = ((PACK, 1), ("logistic-science-pack", 1))
    p = lb.LabBankParams(
        rate=0.3,
        unit_time_s=10.0,
        pack="chemical-science-pack",
        extra=extra,
        feed="chain",
        inserter="fast-inserter",
    )
    u = lb.generate(p, gd)
    assert u.meta["chains"] == 1 and lb.invariants(u, gd) == []
    items = [i for i in u.interfaces if i.kind == "item"]
    assert [i.material for i in items] == ["chemical-science-pack", PACK, "logistic-science-pack"]
    west = items[2]
    assert west.tile.x < 0 and west.direction == Direction.S and west.tile.y == 0
    assert len(u.meta["belt_terminals"]) == 3
    # the port's lead tiles are off the unit (a link can reach every port)
    from fgen.site.place import port_tiles

    own = u.layout.tiles(gd)
    for i in items:
        assert not (set(port_tiles(i)) & own), i.material
    # more labs than one chain carries: refused, naming a faster inserter
    with pytest.raises(Infeasible) as exc:
        lb.generate(
            lb.LabBankParams(
                rate=2.0, unit_time_s=10.0, pack="chemical-science-pack", extra=extra, feed="chain"
            ),
            gd,
        )
    assert any("inserter=" in s for s in exc.value.suggestions)
    # a belt-fed bank cannot take three packs; the error points at the chain
    with pytest.raises(Infeasible) as exc:
        lb.generate(
            lb.LabBankParams(rate=0.3, unit_time_s=10.0, pack="chemical-science-pack", extra=extra),
            gd,
        )
    assert "feed='chain'" in exc.value.suggestions
    with pytest.raises(Infeasible):
        lb.generate(lb.LabBankParams(rate=0.3, unit_time_s=10.0, feed="rope"), gd)
    lp = god.lab_params([T("x")], 0.5, PACK, feed="chain")
    assert lp.feed == "chain"
