"""plan-phase18 milestone 4: a recipe's other fluid products leave the period too, and a
station gives each one it does not use a storage tank (no fixture)."""

from __future__ import annotations

from fgen.gen import site_sweep as ss
from fgen.gen import tank
from fgen.geom.vec import Direction, Tile
from fgen.layout.model import Interface, Layout, Unit
from fgen.solve.period import CycleSpec, Stage, flows


def test_advanced_oil_processing_puts_out_all_three_oils(gd):
    f = flows(CycleSpec((Stage("advanced-oil-processing", "oil-refinery", 1),)), gd)
    results = dict(gd.recipe("advanced-oil-processing").results)
    heavy = f.output_rate["heavy-oil"]
    assert set(f.fluid_outputs) == {"heavy-oil", "light-oil", "petroleum-gas"}
    for n in ("light-oil", "petroleum-gas"):
        assert abs(f.output_rate[n] - heavy * results[n] / results["heavy-oil"]) < 1e-9
    # a one-product recipe is as before
    g = flows(CycleSpec((Stage("basic-oil-processing", "oil-refinery", 1),)), gd)
    assert g.fluid_outputs == ("petroleum-gas",)


def test_an_unused_byproduct_goes_to_a_tank(gd):
    def port(m, role):
        return Interface("fluid", m, Tile(0, 0), Direction.N, None, 1.0, role, [])

    u = Unit(
        Layout([]),
        [port("crude-oil", "input"), port("heavy-oil", "output"), port("light-oil", "output")],
        {"recipe": "advanced-oil-processing"},
    )
    assert tank.is_byproduct(gd, u, "light-oil") and not tank.is_byproduct(gd, u, "heavy-oil")
    plan = ss.SitePlan(None)
    ss.add_fixtures(plan, "ref", u, gd, power=False)
    names = dict(plan.free)
    assert names["ref-light-oil-tank"].meta["family"] == tank.FAMILY
    assert "fixture" not in names["ref-light-oil-tank"].meta
    assert "fixture" in names["ref.heavy-oil"].meta  # the main product: as before
    assert "fixture" in names["ref.crude-oil"].meta
