"""plan-phase11 item 0 (c), headless: deploy a small layout, record it, reconcile: zero
deviations; destroy an entity: one missing; build one more: one unrecorded cluster."""

from __future__ import annotations

import pytest

from fgen.geom.vec import Direction, Tile, Vec2
from fgen.layout.model import Layout, Placement
from fgen.sim import lua
from fgen.sim.deployer import RconDeployer
from fgen.world import probe, reconcile
from fgen.world.state import World, record_from_layout

pytestmark = pytest.mark.headless

E, N, S = Direction.E, Direction.N, Direction.S


def P(name, x, y, d=N, **extra):
    return Placement(name, Vec2(x, y), d, extra)


def layout() -> Layout:
    return Layout(
        [
            P("transport-belt", 0.5, 0.5, E),
            P("transport-belt", 1.5, 0.5, E),
            P("inserter", 2.5, 1.5, S),
            P("assembling-machine-1", 2.5, 3.5, recipe="iron-gear-wheel"),
            P("small-electric-pole", 4.5, 1.5),
        ]
    )


def test_reconcile_round_trip(server, gd, tmp_path):
    dep = RconDeployer(server.rcon, gd)
    origin = Tile(20, 20)
    dep.clear((Tile(-60, -60), Tile(60, 60)))
    dep.place_layout(layout(), origin)
    w = World("t", tmp_path)
    w.write_world({"name": "t"})
    w.write_record(record_from_layout("gears", "test", layout(), origin))

    rep = reconcile.reconcile(server.rcon, gd, w.records(), radius=50, world=w)
    assert rep.deviations == 0, reconcile.sentences(rep, gd)
    (u,) = rep.units
    assert u.present == 5 and u.ok
    assert rep.probes["electric"]["poles"] == 1 and rep.probes["electric"]["networks"] == 1
    assert rep.probes["overview"]["technologies"] > 0
    assert w.read_nature() is not None  # the nature probe was stored for next time
    text = "\n".join(reconcile.sentences(rep, gd))
    assert "unit gears (test): all 5 entities in place" in text

    # the first belt is gone, and somebody built a furnace far away
    server.rcon.lua(
        lua.PRELUDE
        + "local e = S.find_entity('transport-belt', {20.5, 20.5}); e.destroy()\n"
        + "S.create_entity{name='stone-furnace', position={-30, -30}, force=F}\n"
        + lua.emit("{ok=true}")
    )
    rep = reconcile.reconcile(server.rcon, gd, w.records(), radius=50, world=w)
    assert rep.deviations == 2
    (u,) = rep.units
    assert [p.name for p in u.missing] == ["transport-belt"] and u.present == 4
    assert len(rep.unrecorded) == 1 and rep.unrecorded[0].names == {"stone-furnace": 1}
    text = "\n".join(reconcile.sentences(rep, gd))
    assert "4 of 5 entities in place; 1 missing (transport-belt x1)" in text
    assert "stone-furnace x1" in text

    # without records everything deployed is unrecorded, in one cluster each
    rep = reconcile.reconcile(server.rcon, gd, [], radius=50)
    assert sum(c.count for c in rep.unrecorded) == 5
    assert len(rep.unrecorded) == 2

    # the flat test map has no resources and no obstacles
    nat = probe.nature(server.rcon, probe.square(50))
    assert nat["patches"] == {}
    dep.clear((Tile(-60, -60), Tile(60, 60)))


def test_research_queue_on_the_force(server, gd):
    """plan-phase11 item 1: the technologies the red pack alone researches, read from
    the game (unit time in ticks over the tick rate), queued prerequisites first; the
    trigger prerequisite the queue waits on, granted (god) and queued again."""
    from fgen.world import god

    PACK = "automation-science-pack"
    techs = god.pack_technologies(server.rcon, gd, PACK)
    names = {t.name for t in techs}
    assert {"automation", "logistics", "military", "heavy-armor"} <= names
    tps = float(gd.constant("ticks_per_second"))
    auto = next(t for t in techs if t.name == "automation")
    assert auto.amount >= 1 and auto.count > 0
    raw = server.rcon.lua_json(
        lua.PRELUDE + lua.emit("{e=F.technologies['automation'].research_unit_energy}")
    )
    assert auto.unit_time_s == pytest.approx(float(raw["e"]) / tps)
    order = god.research_order(techs)
    assert order.index("military") < order.index("heavy-armor")
    waits = god.outside_prerequisites(server.rcon, techs)
    q = god.queue_research(server.rcon, order)
    if waits:  # a prerequisite the game grants on a trigger: the queue refuses its dependants
        assert all(v.get("trigger") for v in waits.values()), waits
        assert q["refused"], q
        granted = god.grant_technologies(server.rcon, sorted(waits))
        assert sorted(granted) == sorted(waits)
        assert god.outside_prerequisites(server.rcon, techs) == {}
        q = god.queue_research(server.rcon, order)
    # the queue holds a fixed number of entries (VERIFY §19): the rest is refused for now
    # and queued by a later `research` act; what is in holds prerequisites first
    assert set(q["added"]) | set(q["refused"]) == names and q["added"]
    assert q["queue"] == order[: len(q["queue"])]
    again = god.queue_research(server.rcon, order)
    assert again["added"] == [] and again["queue"] == q["queue"]  # nothing queued twice
    lp = god.lab_params(techs, 0.5, PACK)
    assert lp.unit_time_s == pytest.approx(min(t.unit_time_s for t in techs))


def test_starter_queries_answer(server, gd):
    """plan-phase11 §9: every starter query returns a table on a live instance (here the
    flat test server stands in for a snapshot's throwaway instance); an inline scalar is
    wrapped; a Lua error and an oversized output come back as errors, not exceptions."""
    from fgen.world import query as wq

    dep = RconDeployer(server.rcon, gd)
    dep.clear((Tile(-60, -60), Tile(60, 60)))
    dep.place_layout(layout(), Tile(10, 10))
    args = {
        "lane_full": gd.constant("belt_items_per_tile") / gd.constant("belt_lanes"),
        "area": [[0, 0], [30, 30]],
    }
    for name in ("flows", "research", "power", "ore", "belts", "entities"):
        a = wq.ask(server.rcon, wq.resolve(name), args)
        assert a.error is None, (name, a.error)
        assert isinstance(a.result, dict) and a.result["tick"] >= 0, name
    ents = wq.ask(server.rcon, wq.resolve("entities"), args).result
    assert ents["names"].get("assembling-machine-1") == 1 and ents["count"] >= 5
    belts = wq.ask(server.rcon, wq.resolve("belts"), args).result
    assert belts["lines"] == 2 * 2 and belts["lane_full"] == args["lane_full"]
    research = wq.ask(server.rcon, wq.resolve("research"), args).result
    assert "automation-science-pack" in research["packs"]  # labs' inputs, not item types
    scalar = wq.ask(server.rcon, wq.inline("return game.tick"), args)
    assert scalar.result == {"value": scalar.result["value"]} and scalar.result["value"] >= 0
    bad = wq.ask(server.rcon, wq.inline("return nothing.here"), args)
    assert bad.error and bad.error.startswith("lua:")
    big = wq.ask(
        server.rcon,
        wq.inline("local t = {} for i = 1, 500 do t[i] = i end return t"),
        args,
        max_bytes=100,
    )
    assert big.error and "aggregate" in big.error


def _attached_world(server, tmp_path) -> World:
    """A world directory whose ``server.json`` points at the test server (its live save
    linked in as ``save.zip``), so :mod:`fgen.world.run` drives it like a world."""
    w = World("t", tmp_path)
    w.write_world({"name": "t"})
    w.write_server({"pid": server.pid, "rcon_port": server.port, "password": server.password})
    w.save.symlink_to(server.run_save)
    return w


def test_pause_stops_the_clock_and_the_world_still_answers(server, gd, tmp_path):
    """plan-phase13 §2.4 / VERIFY §23: ``game.tick_paused`` on a headless server with
    ``auto_pause: false``: no tick passes, RCON answers, a save is written, a blueprint
    deploys, ``game.speed`` moves nothing."""
    import time

    from fgen.world import run

    w = _attached_world(server, tmp_path)
    try:
        e = run.pause(w)
        assert e is not None and e["act"] == "pause" and e["god"] == "game.tick_paused"
        assert run.pause(w) is None  # idempotent, no second line
        t0 = server.tick()
        time.sleep(1.0)
        assert server.tick() == t0
        server.set_speed(8.0)
        time.sleep(0.5)
        assert server.tick() == t0  # speed is kept but moves nothing
        server.set_speed(1.0)
        ov = probe.overview(server.rcon)
        assert ov["paused"] is True and ov["tick"] == t0

        snap = run.snapshot(w)
        assert snap.exists() and snap.stat().st_size > 0
        assert w.ledger()[-1]["act"] == "snapshot" and w.ledger()[-1]["paused"] is True
        assert server.tick() == t0 and run.is_paused(server)

        # god deploys (script-built, no tick needed) work on a paused world
        dep = RconDeployer(server.rcon, gd)
        dep.clear((Tile(-60, -60), Tile(60, 60)))
        rep = dep.place_layout(layout(), Tile(20, 20))
        assert rep.entities == 5 and not rep.failed
        assert server.tick() == t0

        e = run.resume(w)
        assert e is not None and e["act"] == "resume"
        assert server.wait_ticks(10, timeout=10) >= t0 + 10
        assert probe.overview(server.rcon)["paused"] is False
        assert [x["act"] for x in w.ledger()] == ["pause", "snapshot", "resume"]
    finally:
        server.rcon.lua("game.tick_paused = false")
        server.set_speed(1.0)
        dep = RconDeployer(server.rcon, gd)
        dep.clear((Tile(-60, -60), Tile(60, 60)))
