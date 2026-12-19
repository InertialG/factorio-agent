"""holo 2026-11-11, offline: a station that puts chest buffers on materials
(``StationSpec.buffers``), what the prediction and the unit records make of them, and
what is refused. No server."""

from __future__ import annotations

import pytest

from fgen.data.runtime import RuntimeState
from fgen.gen import buffer as bf
from fgen.gen import junction
from fgen.gen import site_sweep as ss
from fgen.gen.base import Infeasible
from fgen.geom import belt as beltgeom
from fgen.world import god, request

from .test_power import red_fake, red_terrain  # noqa: F401  (fixture)


def buffered_site(gd, buffers, **kw):
    terrain, pt = red_terrain()
    spec = ss.StationSpec(ss.RED_RECIPE, 1.0, pt, 300, power="steam", buffers=buffers, **kw)
    plan = ss.station_plan(gd, terrain, spec)
    return plan, ss.plan_and_connect(plan, gd)


def test_a_buffered_material_passes_a_buffer_between_its_producer_and_its_consumers(gd, red_fake):  # noqa: F811
    buffers = {
        "iron-ore": bf.BufferSpec(),
        "iron-plate": bf.BufferSpec(grow_to=None),
        "coal": bf.BufferSpec(),
    }
    plan, (site, conn, _) = buffered_site(gd, buffers)
    free = dict(plan.free)
    cap = beltgeom.items_per_second(gd, "transport-belt")
    # one buffer each, named after the unit it stands behind, sized to that unit's port
    for name, src, material in (
        ("iron-mine-buffer", "iron-mine", "iron-ore"),
        ("iron-row-buffer", "iron-row", "iron-plate"),
        ("coal-mine-buffer", "coal-mine", "coal"),
    ):
        u = free[name]
        assert bf.is_buffer(u) and u.meta["params"]["sides"] == 2
        out = next(
            i for i in site.placed(src).unit.interfaces if i.kind == "item" and i.role == "output"
        )
        assert u.meta["params"]["rate"] == out.fixed_rate()
        (into,) = [ln for ln in plan.links if ln.dst.unit == name]
        assert (into.src.unit, into.label) == (src, f"{material}>{name}")
        assert not any(
            ln.src.unit == src and ln.dst.unit != name
            for ln in plan.links
            if site.interface(ln.src).kind == "item"
        )
    # the ground a whole belt's stacks would take is kept, unless told otherwise
    assert (
        free["iron-mine-buffer"].meta["params"]["grow_to"] == cap
        and free["iron-mine-buffer"].meta["reserve"]
    )
    assert "reserve" not in free["iron-row-buffer"].meta
    # coal has three consumers (two rows and the plant): the splitters hang off the buffer
    first = next(ln for ln in plan.links if ln.src.unit == "coal-mine-buffer")
    assert free[first.dst.unit].meta["family"] == junction.FAMILY
    # routed, contracts hold, and the buffers are no ports of their own in the judgement
    assert conn.violations == [] and all(c["ok"] is not False for c in conn.checks)
    assert all("buffer" not in r["port"] for r in ss.ports(site))
    assert all(a["ok"] for a in ss.allocation(site, gd))
    # the prediction sees through them: the chain makes what it made without buffers
    fl = ss.flows(site, gd, RuntimeState())
    assert fl[ss.TOP_NAME]["actual"] == pytest.approx(1.0)
    assert fl["iron-mine-buffer"]["actual"] == pytest.approx(fl["iron-row"]["actual"])
    assert (
        bf.predict(free["iron-mine-buffer"], gd)["throughput"]
        >= free["iron-mine-buffer"].meta["params"]["rate"]
    )


def test_without_buffers_the_plan_is_the_plan_it_was(gd, red_fake):  # noqa: F811
    plan, _ = buffered_site(gd, {})
    assert not any(bf.is_buffer(u) for _, u in plan.free)


def test_a_buffers_record_rows_give_its_ports_and_its_reading(gd, red_fake):  # noqa: F811
    _, (site, _, _) = buffered_site(gd, {"iron-ore": bf.BufferSpec()})
    rows = {r["role"]: r for r in god.unit_ports(site, "iron-mine-buffer")}
    w = site.world("iron-mine-buffer")
    assert rows["input"]["rate"] == w.meta["params"]["rate"] and rows["input"]["link"]
    out = rows["output"]
    assert out["on_demand"] is True and out["limit"] == w.meta["params"]["rate"]
    assert out["chests"] == len(bf.chest_tiles(w, gd)) == w.meta["buffer"]["stacks"]
    (x0, y0), (x1, y1) = out["area"]
    inside = {t for t in w.layout.tiles(gd) if x0 <= t.x <= x1 and y0 <= t.y <= y1}
    assert set(bf.chest_tiles(w, gd)) <= inside
    others = {
        t
        for u in site.units
        if u.name != "iron-mine-buffer"
        for t in site.world(u.name).layout.tiles(gd)
    }
    assert not inside & others
    assert out["tile"] == [w.interfaces[1].tile.x, w.interfaces[1].tile.y]


def test_buffers_that_would_not_be_built_are_refused(gd, red_fake):  # noqa: F811
    terrain, pt = red_terrain()

    def plan(buffers):
        return ss.station_plan(
            gd, terrain, ss.StationSpec(ss.RED_RECIPE, 1.0, pt, 300, buffers=buffers)
        )

    with pytest.raises(Infeasible, match="produces no steel-plate"):
        plan({"steel-plate": bf.BufferSpec()})
    with pytest.raises(Infeasible, match="fluid"):
        plan({"water": bf.BufferSpec()})
    with pytest.raises(ValueError):
        bf.BufferSpec(grow_to="wide")
    with pytest.raises(ValueError):
        bf.BufferSpec(grow_to=-1)


def test_a_request_spec_carries_buffers(gd):
    kw = request._station_kwargs(
        {
            "product": ss.RED_RECIPE,
            "rate": 0.5,
            "buffers": {"iron-ore": {}, "iron-plate": {"grow_to": 7.5}},
        }
    )
    assert kw["buffers"] == {"iron-ore": {}, "iron-plate": {"grow_to": 7.5}}
    assert "buffers" not in request._station_kwargs({"product": ss.RED_RECIPE, "rate": 0.5})
