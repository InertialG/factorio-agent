"""Plan-phase10 10G (the fix round after the blind test): one reproducing test per
defect that has no better home (``docs/experiments/10-fixes2.md``)."""

from __future__ import annotations

from types import SimpleNamespace

from fgen.compare import runner, table
from fgen.geom.vec import Tile
from fgen.terrain.model import Terrain, area_tiles


class _Rcon:
    """Records the Lua sent; answers like a server that does what it is told."""

    def __init__(self) -> None:
        self.sent: list[str] = []

    def lua(self, code: str) -> None:
        self.sent.append(code)

    def lua_json(self, code: str):  # type: ignore[no-untyped-def]
        self.sent.append(code)
        rows = code.count("}, {") + 1 if "local rows = {" in code else 0
        return {"created": rows, "failed": 0, "destroyed": 0}


def test_a_measurement_puts_back_the_ore_it_mined(gd, monkeypatch) -> None:
    """``sweep site`` shared-save depletion (plan-phase10 §6): one server measures every
    rate and scenario, and the drills of one row left the patches poorer for the next
    one, planned on the snapshot from before (green 1/s short of iron). After 10G every
    measurement that clears its site also paints the snapshot's resources in that area
    back to their snapshot amounts (and leaves the rest of the map alone)."""
    from fgen.gen import site_sweep as ss
    from fgen.sim import site_measure as sm

    res = {Tile(x, y): ("iron-ore", 1000 + x) for x in range(3) for y in range(2)}
    res[Tile(50, 50)] = ("copper-ore", 7)  # outside the site's area: untouched
    terrain = Terrain(area_tiles((Tile(-5, -5), Tile(60, 60))), res)
    plan = SimpleNamespace(terrain=terrain)
    area = (Tile(-2, -2), Tile(10, 10))
    calls: list[str] = []
    monkeypatch.setattr(ss, "plan_and_connect", lambda plan, gd: ("site", "conn", []))
    monkeypatch.setattr(ss, "plan_row", lambda case, site, gd, **kw: ({"case": case}, "conn"))
    monkeypatch.setattr(ss, "judge", lambda row, m, site, gd: {})
    monkeypatch.setattr(sm, "site_area", lambda site, conn, gd: area)
    monkeypatch.setattr(sm, "warmup_for", lambda srv, gd, plan, mo: (mo, {"seconds": 1}))
    monkeypatch.setattr(sm, "measure", lambda srv, gd, site, conn, **mo: {"mined": True})
    monkeypatch.setattr(sm, "clear_site", lambda srv, a: calls.append("clear"))
    monkeypatch.setattr(sm, "explain", lambda row: "")
    srv = SimpleNamespace(rcon=_Rcon())
    row = sm._measure_plan(srv, gd, "c", plan, {})
    assert calls == ["clear"]
    assert row["measured"]["restored_resources"] == 6
    painted = "".join(srv.rcon.sent)
    assert "create_entity" in painted and "{2, 1, 1, 1002}" in painted
    assert "{50, 50" not in painted
    # a kept save keeps its site on the map: nothing cleared, nothing painted
    srv2 = SimpleNamespace(rcon=_Rcon())
    row2 = sm._measure_plan(srv2, gd, "c", plan, {}, keep=True)
    assert "restored_resources" not in row2["measured"] and srv2.rcon.sent == []


def test_classify_lists_each_period_type() -> None:
    """B8: a direct chain with several types and no period: the failure lists every
    type with its own kind and its levels' kinds (the blind run's AM3 advanced-circuit
    row strung 16 types x 3 levels into one reason)."""
    stats = "(timed out; 20.1 s (unproven); nodes: cp_branches 1; pruned: lane_capacity 0)"
    reason = " | ".join(
        [
            f"1:2:4 x1 direct: reach: solver found no 7-machine period {stats}",
            f"no-underground: solver found no 7-machine period {stats}",
            "full: solver found no 7-machine period (no period within the search bounds; 3 s)",
            f"1:2:4 x1 lanes=electronic-circuit: solver found no 7-machine period {stats}",
            "1:1:2 x2: lane capacity: 3/s onto one lane",
        ]
    )
    got = runner.classify("Infeasible", reason)
    assert got["kind"] == "time-box"
    assert got["parts"] == ["time-box", "time-box", "proven", "time-box", "rejected"]
    assert got["types"] == [
        {
            "type": "1:2:4 x1 direct",
            "levels": {"reach": "time-box", "no-underground": "time-box", "full": "proven"},
            "kind": "time-box",
        },
        {"type": "1:2:4 x1 lanes=electronic-circuit", "levels": {}, "kind": "time-box"},
        {"type": "1:1:2 x2", "levels": {}, "kind": "rejected"},
    ]
    assert "types" not in runner.classify("Infeasible", "a: solver found no period (1 s)")
    md = "\n".join(table.failed_types_md([{"variant": "am3", "failure": got}]))
    assert "`am3`: 3 types: time-box 2, rejected 1" in md
    assert (
        "`1:2:4 x1 direct`: time-box (reach time-box, no-underground time-box, full proven)" in md
    )


def test_failure_lines_of_a_chain_without_a_period_name_the_full_type(gd) -> None:
    """B8: two kinds of plans() share a base name (``1:2:4 x1``); with no period
    anywhere the portfolio's failure lines lead with each type's full name."""
    from fgen.gen import direct_chain as dc
    from fgen.gen import portfolio

    p = dc.DirectChainParams(
        recipe="advanced-circuit", target_rate=0.75, machine="assembling-machine-3"
    )
    pls = dc.plans(p, gd)
    bases = [dc.type_base(pl) for pl in pls]
    dup = next(b for b in bases if bases.count(b) > 1)
    idx = [i for i, b in enumerate(bases) if b == dup]
    lines = [(i, f"{dup}: reach: solver found no period (timed out)") for i in idx]
    named = portfolio._named(p, gd, lines)
    assert len(set(named)) == len(idx)
    assert [ln.split(": ", 1)[0] for ln in named] == [dc.type_name(pls[i]) for i in idx]


def test_the_same_snapshot_is_the_same_file_under_any_name(tmp_path) -> None:
    """Item 4: ``blind-red-r300.json.gz`` and ``ore-map-r300.json.gz`` held the same
    snapshot but differed as files (gzip wrote the file name and the time into its
    header), so a duplicate was not visible as one (phase 9 A9)."""
    from fgen.terrain.model import load_terrain, save_terrain

    t = Terrain(area_tiles((Tile(0, 0), Tile(9, 9))), {Tile(1, 1): ("iron-ore", 5)})
    a, b = tmp_path / "a.json.gz", tmp_path / "other-name.json.gz"
    save_terrain(t, a)
    save_terrain(t, b)
    assert a.read_bytes() == b.read_bytes()
    assert load_terrain(b) == t


def test_ask_site_plans_with_the_site_variant_fields() -> None:
    """``fgen ask site --params``: SiteParams fields over the defaults of a station
    without supply fixtures; anything else is refused (a typo is a default otherwise)."""
    import pytest

    from fgen.cli import plan_params

    demand = {"iron-ore": 1.0, "coal": 0.5}
    assert plan_params(None, demand) == {
        "power": "steam",
        "water": "pump",
        "resources": ["coal", "iron-ore"],
    }
    got = plan_params('{"water": "fixture", "headroom": 0.1}', demand)
    assert got["water"] == "fixture" and got["headroom"] == 0.1 and got["power"] == "steam"
    with pytest.raises(ValueError, match="rate"):
        plan_params('{"rate": 2}', demand)
    with pytest.raises(ValueError, match="powr"):
        plan_params('{"powr": "steam"}', demand)


def test_the_radius_probe_doubles_until_it_finds_the_resource() -> None:
    """B7: the probe generates chunks out to 2x, 4x ... the radius and asks the server
    for the nearest entity of the resource; the radius to ask for is its distance plus
    the margin a site clears, rounded up to 50."""
    from fgen.cli import probe_radius
    from fgen.site import decide

    answers = iter([{"d": -1}, {"d": 512.5}])
    sent: list[str] = []

    class Rcon:
        def lua_json(self, code: str):  # type: ignore[no-untyped-def]
            sent.append(code)
            return {"ok": True} if "request_to_generate_chunks" in code else next(answers)

    hint = probe_radius(SimpleNamespace(rcon=Rcon()), "crude-oil", 300)
    assert hint["distance"] == 512.5 and hint["searched"] == 1200
    assert hint["radius"] == 600 and hint["radius"] >= 512.5 + decide.NEAR
    assert sum("request_to_generate_chunks" in c for c in sent) == 2
    none = iter([{"d": -1}])

    class Empty(Rcon):
        def lua_json(self, code: str):  # type: ignore[no-untyped-def]
            return {"ok": True} if "request_to_generate_chunks" in code else next(none)

    assert probe_radius(SimpleNamespace(rcon=Empty()), "x", 700) == {
        "distance": None,
        "radius": None,
        "searched": 1200,
    }
