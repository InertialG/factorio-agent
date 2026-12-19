"""plan-phase11 item 0, offline: the world directory and its books, record round trips,
the reconciler's matching and sentences on hand-made entity lists, and the server
options the world needs (no server is started)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fgen.geom.vec import Direction, Tile, Vec2
from fgen.layout.model import Layout, Placement
from fgen.sim.server import HeadlessServer
from fgen.world import reconcile
from fgen.world.state import UnitRecord, World, WorldError, list_worlds, record_from_layout

E, N = Direction.E, Direction.N


def P(name, x, y, d=N, **extra):
    return Placement(name, Vec2(x, y), d, extra)


def entity(p: Placement, **over):
    """What ``lua.read_entities`` reports for a placement at world coordinates."""
    e = {
        "name": p.name,
        "type": "x",
        "position": {"x": p.position.x, "y": p.position.y},
        "direction": int(p.direction),
        "unit_number": 1,
    }
    e["settings"] = dict(p.extra)  # the reader gives settings in blueprint form
    e.update(over)
    return e


def small_layout() -> Layout:
    return Layout(
        [
            P("transport-belt", 0.5, 0.5, E),
            P("transport-belt", 1.5, 0.5, E),
            P("inserter", 2.5, 1.5, Direction.S),
            P("assembling-machine-1", 2.5, 3.5, recipe="iron-gear-wheel"),
            P("small-electric-pole", 4.5, 1.5),
        ]
    )


# ---- directory and books -----------------------------------------------------------------------


def test_world_dir_books_and_records(tmp_path: Path):
    w = World("alpha", tmp_path)
    assert not w.exists()
    with pytest.raises(WorldError):
        w.read_world()
    w.write_world({"name": "alpha", "seed": 7})
    assert w.exists() and w.read_world()["seed"] == 7
    e1 = w.ledger_append("create", seed=7)
    e2 = w.ledger_append("status", by="reader", tick=120)
    assert [e["act"] for e in w.ledger()] == ["create", "status"]
    assert e1["by"] == "outer" and e2["by"] == "reader" and e2["tick"] == 120
    w.write_server({"pid": 1, "password": "x"})
    assert w.read_server()["pid"] == 1
    assert (w.server_json.stat().st_mode & 0o777) == 0o600
    w.write_server(None)
    assert w.read_server() is None
    rec = record_from_layout("gears", "test", small_layout(), Tile(10, -5), sha="abc")
    w.write_record(rec)
    (back,) = w.records()
    assert back.name == "gears" and back.meta == {"sha": "abc"}
    assert [p.position for p in back.placements] == [
        Vec2(p.position.x + 10, p.position.y - 5) for p in small_layout().placements
    ]
    assert back.placements[3].extra == {"recipe": "iron-gear-wheel"}
    assert back.placements[2].direction == Direction.S
    assert [x.name for x in list_worlds(tmp_path)] == ["alpha"]
    assert w.remove_record("gears") and w.records() == []
    for bad in ("", "a/b", ".hidden"):
        with pytest.raises(WorldError):
            World(bad, tmp_path)


def test_record_json_is_plain(tmp_path: Path):
    rec = record_from_layout("u", "fam", small_layout(), Tile(0, 0))
    d = json.loads(json.dumps(rec.to_json()))
    again = UnitRecord.from_json(d)
    assert again.placements == rec.placements and again.family == "fam"


# ---- matching -----------------------------------------------------------------------------------


def test_match_all_present_no_deviation(gd):
    rec = record_from_layout("u", "fam", small_layout(), Tile(3, 4))
    ents = [entity(p) for p in rec.placements]
    checks, extra = reconcile.match([rec], ents, gd)
    assert len(checks) == 1 and checks[0].ok and checks[0].present == 5
    assert extra == []


def test_match_reports_missing_changed_and_unrecorded(gd):
    rec = record_from_layout("u", "fam", small_layout(), Tile(0, 0))
    ents = [entity(p) for p in rec.placements]
    ents.pop(0)  # a belt is gone
    ents[2]["settings"]["recipe"] = "copper-cable"  # the assembler's recipe was changed
    ents[1]["direction"] = int(Direction.N)  # the inserter turned
    ents.append(entity(P("transport-belt", 40.5, 40.5, E)))  # somebody built elsewhere
    ents.append(entity(P("stone-furnace", 41.0, 42.0)))
    checks, extra = reconcile.match([rec], ents, gd)
    (c,) = checks
    assert c.present == 4 and [p.name for p in c.missing] == ["transport-belt"]
    assert sorted(a.name for a, _ in c.changed) == ["assembling-machine-1", "inserter"]
    assert sorted(p.name for p in extra) == ["stone-furnace", "transport-belt"]
    cl = reconcile.clusters(extra)
    assert len(cl) == 1 and cl[0].count == 2
    assert cl[0].bounds == (Tile(40, 40), Tile(41, 42))
    assert "stone-furnace x1" in cl[0].describe()


def test_match_ignores_directions_the_game_drops(gd):
    """An item-only assembler reads back as N whatever was placed (layout.compare)."""
    rec = UnitRecord("u", "fam", [P("assembling-machine-1", 2.5, 2.5, E, recipe="iron-gear-wheel")])
    ents = [entity(rec.placements[0], direction=int(N))]
    checks, extra = reconcile.match([rec], ents, gd)
    assert checks[0].ok and not extra


def test_match_sees_a_splitter_priority_change(gd):
    """World alpha, 2026-11-08: holo set the coal splitter from left priority to balanced
    by hand; the reconciler compared only recipe and direction and reported nothing."""
    rec = UnitRecord("split", "junction", [P("splitter", 2.0, 1.5, E, output_priority="left")])
    same = [entity(rec.placements[0])]
    assert reconcile.match([rec], same, gd)[0][0].ok
    turned = [entity(rec.placements[0], settings={})]
    (c,) = reconcile.match([rec], turned, gd)[0]
    assert not c.ok and len(c.changed) == 1 and c.changed[0][1].extra == {}
    rep = reconcile.Report(tick=1, units=[c], unrecorded=[], probes={"overview": {"tick": 1}})
    assert any(
        "1 changed (e.g. splitter at (2,1.5): output_priority)" in s
        for s in reconcile.sentences(rep, gd)
    )


def test_match_skips_the_crash_site(gd):
    """The freeplay wreck is on the player force but nobody built it (world alpha, tick
    125830: it was the only "unrecorded" entity)."""
    ents = [entity(P("crash-site-spaceship", -5.0, -6.0)), entity(P("stone-furnace", 8.0, 8.0))]
    checks, extra = reconcile.match([], ents, gd)
    assert checks == [] and [p.name for p in extra] == ["stone-furnace"]


def test_clusters_split_far_groups():
    a = [P("transport-belt", x + 0.5, 0.5, E) for x in range(5)]
    b = [P("transport-belt", 100.5 + x, 100.5, E) for x in range(3)]
    cl = reconcile.clusters(a + b)
    assert [c.count for c in cl] == [5, 3]


def test_sentences_cover_everything(gd):
    rec = record_from_layout("u", "fam", small_layout(), Tile(0, 0))
    ents = [entity(p) for p in rec.placements]
    ents.pop(0)
    ents.append(entity(P("stone-furnace", 50.0, 50.0)))
    checks, extra = reconcile.match([rec], ents, gd)
    nat = {
        "area": [[-10, -10], [9, 9]],
        "patches": {
            "iron-ore": [
                {"tiles": 30, "amount": 3000, "bounds": [[0, 0], [5, 5]], "centroid": [2.5, 2.5]}
            ]
        },
        "obstacles": {"tree": 12, "water_tiles": 40},
    }
    before = {
        "patches": {
            "iron-ore": [
                {"tiles": 31, "amount": 3400, "bounds": [[0, 0], [5, 5]], "centroid": [2.5, 2.5]}
            ]
        }
    }
    rep = reconcile.Report(
        tick=7200,
        units=checks,
        unrecorded=reconcile.clusters(extra),
        probes={
            "overview": {
                "tick": 7200,
                "speed": 1,
                "online": ["holo"],
                "researched": 2,
                "technologies": 200,
                "current_research": "automation",
                "research_progress": 0.25,
                "consumed": {"automation-science-pack": 12, "iron-plate": 400},
            },
            "electric": {"networks": 1, "poles": 1, "consumers": 2, "short": {"inserter": 1}},
            "labs": {"working": 2},
            "nature": nat,
        },
        nature_before=before,
    )
    text = "\n".join(reconcile.sentences(rep, gd))
    assert rep.deviations == 2
    assert "online: holo" in text and "2 of 200 technologies" in text
    assert "automation (25%)" in text and "automation-science-pack 12" in text
    assert "iron-plate" not in text  # only packs are science
    assert "labs: working x2" in text and "short of power: inserter x1" in text
    assert "unit u (fam): 4 of 5 entities in place; 1 missing (transport-belt x1)" in text
    assert "unrecorded: 1 player entities in 1 cluster(s)" in text
    assert "iron-ore 1 patch(es)" in text and "(was 3400: 400 mined)" in text
    assert "obstacles: tree x12; water tiles: 40" in text
    assert json.loads(json.dumps(rep.to_json()))["deviations"] == 2


def test_sentences_without_records(gd):
    rep = reconcile.Report(tick=0, units=[], unrecorded=[], probes={"overview": {"tick": 0}})
    assert any("records: none" in s for s in reconcile.sentences(rep, gd))


# ---- the server options the world uses -------------------------------------------------------


def test_server_options_for_the_world(tmp_path: Path):
    save = tmp_path / "some-world.zip"
    save.write_bytes(b"PK")
    srv = HeadlessServer(
        workdir=tmp_path / "w",
        save=save,
        run_save=tmp_path / "live.zip",
        resume=True,
        server_settings=str(tmp_path / "settings.json"),
        udp_port=34197,
        detach=True,
        lock=False,
    )
    assert srv.template_save == save and srv.map_name == "some-world"
    assert srv.create_save() == save  # an existing save is the template, nothing generated
    assert srv.run_save == tmp_path / "live.zip" and srv.resume and srv.detach
    assert srv.lock.path is None and srv.udp_port == 34197
    assert srv.config_dir / srv.server_settings == tmp_path / "settings.json"
    plain = HeadlessServer(workdir=tmp_path / "p")
    assert plain.lock.path is not None and plain.server_settings == "test-server-settings.json"
    assert plain.run_save == tmp_path / "p" / "run.zip" and not plain.detach
