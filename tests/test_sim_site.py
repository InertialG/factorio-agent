"""M4 (phase 3a): the flat-field site measured against its contracts."""

from __future__ import annotations

import pytest

from fgen.sim import site_measure

pytestmark = pytest.mark.headless


def test_flat_site_meets_contract(server, gd):
    row = site_measure.flat_row(server, gd)
    m = row["measured"]
    assert row["connection"]["violations"] == []
    assert all(c["ok"] is not False for c in row["connection"]["checks"])
    assert m["networks"] == {"pole_networks": 1, "consumer_networks": 1, "unpowered": 0}
    ports = {p["port"]: p for p in row["judged"]["ports"]}
    plates = ports["row#2"]
    # 7.5/s target; one item of quantisation per sample allowed
    assert plates["measured"] >= plates["contract"] - 1 / m["sample_s"], m["sink_samples"]
    assert ports["row#0"]["measured"] >= ports["row#0"]["contract"] - 1 / m["sample_s"]
    assert ports["row#1"]["measured"] > 0  # coal burned: the right lane carries coal
    assert abs(m["produced"]["iron-plate"] - plates["measured"]) <= 1 / m["sample_s"]


def test_flows_query_matches_measurement(server, gd):
    """plan-phase11 §9.4: the planner's `flows` query reads the same counters
    `site_measure.run` differences; over a ten-minute window the two agree to 5 %."""
    from fgen.gen import site_sweep as ss
    from fgen.sim.terrain import RconTerrain
    from fgen.world import query as wq

    rt = RconTerrain(server.rcon)
    rt.generate(ss.FLAT_AREA)
    site_measure.clear_site(server, ss.FLAT_AREA)
    snap = rt.snapshot(ss.FLAT_AREA, generate=False)
    mo = {**site_measure.FLAT_MEASURE, "sample_s": 100.0, "samples": 6}  # a 600 s window
    try:
        row = site_measure._measure_plan(
            server, gd, ss.FLAT, ss.flat_plan(gd, snap), mo, keep=True, note="flows"
        )
        flows = wq.ask(server.rcon, wq.resolve("flows"), {"window": "ten_minutes"})
    finally:
        site_measure.clear_site(server, ss.FLAT_AREA)
    assert flows.error is None, flows.error
    m = row["measured"]
    got = flows.result["items"]
    secs = flows.result["seconds"]
    assert secs == 6 * mo["sample_s"]
    for item, mean in m["produced_mean"].items():
        if mean > 0:
            assert got[item]["produced"] / secs == pytest.approx(mean, rel=0.05), item
    for item, mean in m["consumed_mean"].items():
        if mean > 0.1:  # fuel is taken in whole items: a slow flow quantises
            assert got[item]["consumed"] / secs == pytest.approx(mean, rel=0.05), item
    assert got["iron-plate"]["produced"] / secs > 0
