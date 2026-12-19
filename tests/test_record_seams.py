"""plan-phase17 §2.3: the seam between a deployed station and the next plan, per unit
family. World epsilon hit it three times in a row (007: a port without its approach
space; 008: the only pole port at the far end of a line; 009: the judge did not know a
wagon): each time a record that was fine as part of its station failed as a *fixed end*
of the next one. Here every station kind is planned without a game, its records are
written the way a deploy writes them (``god.station_records``), and every record a later
station can name -- one with a port row or a pole -- is rebuilt (``god.record_unit``) and
must pass the judge on its own, with every item port carrying what the router reads.
The rail line's records have the same check in ``test_rail_shuttle``. A new family that
writes records gets a spec here first."""

from __future__ import annotations

import pytest

from fgen.gen import buffer as bf
from fgen.gen import site_sweep as ss
from fgen.gen.junction import FAMILY as JUNCTION
from fgen.geom.vec import Tile
from fgen.layout.validate import validate
from fgen.world import god

from .test_power import red_terrain
from .test_research_centre import centre

ROUTER_FIELDS = ("entity", "approach", "upstream", "tile", "direction", "material", "role")


def _specs(pt) -> dict[str, ss.StationSpec]:
    ore = {"iron-ore": pt["iron-ore"]}
    return {
        "outlet": ss.StationSpec("iron-plate", 3.0, ore, 300, outlet=ss.OutletSpec(ports=2)),
        "mine-buffer-block": ss.StationSpec(
            "iron-plate",
            3.0,
            ore,
            300,
            outlet=ss.OutletSpec(ports=1),
            mines={"iron-ore": ss.MineSpec()},
            buffers={"iron-plate": bf.BufferSpec()},
            blocks=("iron-plate",),
        ),
        "plant": ss.StationSpec(
            god.plant_product(),
            2e6,
            {"coal": pt["coal"]},
            300,
            power="steam",
            plant_only=True,
            plant_w=2e6,
        ),
        # a solved chain (CP-SAT), its own plant, a coal junction
        "chain": ss.StationSpec(
            "electronic-circuit",
            0.5,
            pt,
            300,
            power="steam",
            water="pump",
            outlet=ss.OutletSpec(ports=1),
        ),
    }


def _records(gd, name: str):
    terrain, pt = red_terrain()
    if name == "labs":
        plan = centre(gd)[2]
    else:
        if name == "chain":
            pytest.importorskip("ortools")
        plan = ss.station_plan(gd, terrain, _specs(pt)[name])
    site, conn, _ = ss.plan_and_connect(plan, gd)
    main = [u for u in site.units if "fixture" not in u.unit.meta and "record" not in u.unit.meta]
    draw = ss.draw_w(gd, [u.unit for u in main])
    recs = god.station_records(site, conn, main, lambda n: f"{name}.{n}", draw=draw)
    return [r for r in recs if r.family != god.ROUTES_FAMILY]


def nameable(rec) -> bool:
    """Can a later station name it (``supplies`` / ``deliver`` / ``grid_at``)?"""
    return bool(rec.meta.get("ports") or rec.meta.get("power_port"))


@pytest.mark.parametrize("name", ["labs", "outlet", "mine-buffer-block", "plant", "chain"])
def test_every_nameable_record_is_a_fixed_end_that_passes_the_judge(gd, name):
    recs = _records(gd, name)
    assert recs
    for rec in recs:
        if not nameable(rec):
            # only a junction keeps no ports (its links are inside its station): no
            # later station can name it, so it is never rebuilt as a fixed end
            assert rec.family == JUNCTION, rec.name
            continue
        for row in rec.meta.get("ports") or []:
            if row.get("kind") == "item":
                missing = [k for k in ROUTER_FIELDS if row.get(k) is None]
                assert not missing, f"{rec.name} {row.get('port')}: no {missing}"
        pu = god.record_unit(rec)
        ends = [Tile(*t) for t in rec.meta.get("belt_terminals") or []]
        v = validate(pu.unit.layout, gd, pu.unit.interfaces, belt_terminals=ends)
        assert v == [], f"{rec.name} ({rec.family}): {v[:3]}"
        if rec.meta.get("power_port"):
            assert any(i.kind == "power" for i in pu.unit.interfaces)


def test_the_specs_cover_the_families_a_station_writes(gd):
    """The families above, without the solved chain (``chain`` adds direct-chain and a
    junction): a family that starts writing records shows up here first."""
    fams = {
        r.family
        for name in ("labs", "outlet", "mine-buffer-block", "plant")
        for r in _records(gd, name)
    }
    assert fams >= {
        "lab-bank",
        "anchor/mining-patch",
        "anchor/splitter",
        "belt-fed-row/smelting",
        "smelting-block",
        "buffer/chest",
        "power/steam",
    }
