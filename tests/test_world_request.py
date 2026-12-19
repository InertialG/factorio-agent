"""plan-phase12 §3: the request channel without a game — files, verdicts, ledger lines,
refusals and the rule that an ``other`` item needs the outer agent's decision."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fgen.world import request as wr
from fgen.world.state import World, WorldError


def _world(tmp_path: Path) -> World:
    w = World("beta", tmp_path)
    w.path.mkdir(parents=True)
    return w


def _write(w: World, rid: int, body) -> None:
    wr.requests_dir(w).mkdir(exist_ok=True)
    wr.request_path(w, rid).write_text(json.dumps(body))


def _fake(w: World, gd, item: wr.Item):
    w.ledger_append("fake." + item.kind, tick=100 + item.index, god="pretend")
    return {"echo": item.body}


FAKES = {k: _fake for k in wr.KINDS if k != "other"}
FAKES["snapshot"] = lambda w, gd, it: {"snapshot": "snapshots/x.zip"}


def test_load_accepts_list_or_items_and_rejects_bad_kinds(tmp_path: Path):
    w = _world(tmp_path)
    assert wr.ids(w) == [] and wr.next_id(w) == 1
    _write(w, 1, [{"kind": "snapshot"}])
    _write(w, 2, {"items": [{"kind": "other", "text": "please"}], "note": "hi"})
    req = wr.load(w, 2)
    assert req.note == "hi" and req.items[0].kind == "other"
    assert req.items[0].body == {"text": "please"}
    assert wr.ids(w) == [1, 2] and wr.next_id(w) == 3
    _write(w, 3, [{"kind": "teleport"}])
    with pytest.raises(WorldError, match="use 'other'"):
        wr.load(w, 3)
    _write(w, 4, [])
    with pytest.raises(WorldError, match="non-empty"):
        wr.load(w, 4)
    with pytest.raises(WorldError, match="no request"):
        wr.load(w, 9)


def test_apply_writes_result_ledger_and_snapshot(tmp_path: Path):
    w = _world(tmp_path)
    _write(w, 1, [{"kind": "plan", "specs": [{"rate": 0.5}]}, {"kind": "wait", "ticks": 10}])
    out = wr.apply(w, None, 1, executors=FAKES)
    assert [v.verdict for v in out.verdicts] == ["granted", "granted"]
    assert out.verdicts[0].result == {"echo": {"specs": [{"rate": 0.5}]}}
    assert out.snapshot == "snapshots/x.zip"
    res = json.loads(wr.result_path(w, 1).read_text())
    assert res["request"] == 1 and [i["kind"] for i in res["items"]] == ["plan", "wait"]
    acts = [(e["act"], e["by"]) for e in w.ledger()]
    assert acts[0] == ("request", "planner:1") and acts[-1] == ("judge", "outer")
    god = [e for e in w.ledger() if e.get("god")]
    assert god and all(e["request"] == 1 for e in god)  # god lines carry the request id
    assert w.extra == {}  # the id does not leak into later lines
    assert out.tick == 101
    with pytest.raises(WorldError, match="already has a result"):
        wr.apply(w, None, 1, executors=FAKES)
    rows = wr.listing(w)
    assert rows[0]["answered"] and rows[0]["verdicts"] == ["granted", "granted"]


def test_refuse_grant_and_other_need_a_decision(tmp_path: Path):
    w = _world(tmp_path)
    _write(w, 1, [{"kind": "other", "text": "give me research_all"}, {"kind": "snapshot"}])
    with pytest.raises(WorldError, match="decide it"):
        wr.apply(w, None, 1, executors=FAKES)
    out = wr.apply(w, None, 1, refuse={0: "that is the goal itself"}, executors=FAKES)
    assert out.verdicts[0].verdict == "refused" and out.verdicts[0].reason.startswith("that")
    assert out.verdicts[1].verdict == "granted" and out.snapshot == "snapshots/x.zip"
    _write(w, 2, [{"kind": "other", "text": "clear the trees east of spawn"}])
    out = wr.apply(w, None, 2, grant={0: "cleared by hand, ledger fix.clear"}, executors=FAKES)
    assert out.verdicts[0].verdict == "granted" and "by hand" in out.verdicts[0].reason
    judge = [e for e in w.ledger() if e["act"] == "judge"]
    assert judge[-1]["verdicts"] == {"0": "granted"}
    with pytest.raises(WorldError, match="no item 5"):
        _write(w, 3, [{"kind": "snapshot"}])
        wr.apply(w, None, 3, refuse={5: "x"}, executors=FAKES)


def test_failed_items_go_in_the_result_and_only_limits(tmp_path: Path):
    w = _world(tmp_path)

    def boom(w, gd, item):
        raise WorldError("no snapshot yet")

    _write(w, 1, [{"kind": "query", "names": ["flows"]}, {"kind": "research", "product": "x"}])
    out = wr.apply(w, None, 1, only={0}, executors={**FAKES, "query": boom}, snapshot_after=False)
    assert len(out.verdicts) == 1
    assert out.verdicts[0].verdict == "failed" and "no snapshot yet" in out.verdicts[0].reason
    assert out.snapshot is None
    res = json.loads(wr.result_path(w, 1).read_text())
    assert res["items"][0]["verdict"] == "failed" and res["snapshot"] is None


def test_parse_marks_and_resolve_decisions(tmp_path: Path):
    assert wr.parse_marks(["0:nope", "2: because: reasons"]) == {0: "nope", 2: "because: reasons"}
    with pytest.raises(WorldError):
        wr.parse_marks(["nope"])
    w = _world(tmp_path)
    (w.path / "decisions").mkdir()
    (w.path / "decisions" / "mine.json").write_text("{}")
    got = wr.resolve_decisions(w, {"decisions": "mine"})["decisions"]
    assert got.endswith("decisions/mine.json")
    assert wr.resolve_decisions(w, {"rate": 1}) == {"rate": 1}
    with pytest.raises(WorldError, match="no answer file"):
        wr.resolve_decisions(w, {"decisions": "nothing"})


# ---- plan-phase13 §2.4: pause between rounds (no game: a fake server) ----------------------


class _Rcon:
    def __init__(self, game):
        self.game = game

    def lua(self, code: str) -> str:
        if "game.tick_paused =" in code:
            self.game.paused = code.rstrip().endswith("true")
            return ""
        if "rcon.print(game.tick_paused" in code:
            return "true" if self.game.paused else "false"
        raise AssertionError(code)

    def lua_json(self, code: str):
        return {"ok": False}

    def close(self) -> None:
        self.game.closed += 1


class _Game:
    """Ticks advance 10 per read unless paused; ``online`` is who is connected."""

    def __init__(self, paused=False, online=()):
        self.t, self.paused, self.online = 1000, paused, list(online)
        self.speeds: list[float] = []
        self.closed = 0
        self.rcon = _Rcon(self)

    def tick(self) -> int:
        if not self.paused:
            self.t += 10
        return self.t

    def set_speed(self, x: float) -> None:
        self.speeds.append(x)


@pytest.fixture
def game(monkeypatch):
    from fgen.world import probe, run

    g = _Game()
    monkeypatch.setattr(run, "connect", lambda w: g)
    monkeypatch.setattr(
        probe, "overview", lambda rcon: {"online": list(g.online), "paused": g.paused}
    )
    return g


def test_pause_and_resume_write_one_line_and_are_idempotent(tmp_path: Path, game):
    from fgen.world import run

    w = _world(tmp_path)
    e = run.pause(w)
    assert game.paused and e["act"] == "pause" and e["by"] == "outer"
    assert e["god"] == "game.tick_paused" and e["tick"] == game.t
    assert run.pause(w) is None  # already paused: no line
    e = run.resume(w)
    assert not game.paused and e["act"] == "resume" and e["god"] == "game.tick_paused"
    assert run.resume(w) is None
    assert [x["act"] for x in w.ledger()] == ["pause", "resume"]


def test_apply_pauses_after_the_round_unless_someone_is_online(tmp_path: Path, game):
    w = _world(tmp_path)
    _write(w, 1, [{"kind": "query", "names": ["flows"]}])
    out = wr.apply(w, None, 1, executors=FAKES)
    assert game.paused and out.paused == game.t
    pause = [e for e in w.ledger() if e["act"] == "pause"]
    assert len(pause) == 1 and pause[0]["request"] == 1  # carries the request id
    acts = [e["act"] for e in w.ledger()]
    assert acts.index("pause") < acts.index("judge")
    assert json.loads(wr.result_path(w, 1).read_text())["paused"] == game.t

    _write(w, 2, [{"kind": "query", "names": ["flows"]}])
    out = wr.apply(w, None, 2, executors=FAKES)
    assert out.paused == "already" and len([e for e in w.ledger() if e["act"] == "pause"]) == 1

    game.paused, game.online = False, ["holo"]
    _write(w, 3, [{"kind": "query", "names": ["flows"]}])
    out = wr.apply(w, None, 3, executors=FAKES)
    assert not game.paused and out.paused == {"online": ["holo"]}

    game.online = []
    _write(w, 4, [{"kind": "query", "names": ["flows"]}])
    out = wr.apply(w, None, 4, executors=FAKES, pause_after=False)
    assert not game.paused and out.paused is None


def test_apply_records_a_pause_that_could_not_happen(tmp_path: Path, monkeypatch):
    from fgen.world import run

    def down(w):
        raise WorldError("world 'beta' is not running")

    monkeypatch.setattr(run, "connect", down)
    w = _world(tmp_path)
    _write(w, 1, [{"kind": "snapshot"}])
    out = wr.apply(w, None, 1, executors=FAKES)
    assert out.paused.startswith("failed: ") and "not running" in out.paused


def test_wait_resumes_first_and_pauses_after_when_nobody_is_online(tmp_path: Path, game):
    w = _world(tmp_path)
    game.paused = True
    rep = wr.exec_wait(w, None, wr.Item(0, "wait", {"ticks": 30}))
    assert rep["resumed"] and rep["paused_after"] and game.paused
    assert rep["ticks"] >= 30
    assert game.speeds[0] == wr.MAX_SPEED and game.speeds[-1] == 1.0
    acts = [e["act"] for e in w.ledger()]
    assert acts == ["resume", "pause", "wait"]
    note = w.ledger()[-1]["god"]
    assert "tick_paused false at the start" in note and "tick_paused true after" in note
    assert f"game.speed {wr.MAX_SPEED:g}" in note


def test_wait_with_someone_online_neither_pauses_nor_speeds_up(tmp_path: Path, game):
    w = _world(tmp_path)
    game.paused, game.online = True, ["holo"]
    rep = wr.exec_wait(w, None, wr.Item(0, "wait", {"ticks": 30}))
    assert rep["resumed"] and not rep["paused_after"] and not game.paused
    assert game.speeds == []
    assert [e["act"] for e in w.ledger()] == ["resume", "wait"]
    assert w.ledger()[-1]["god"] == "game.tick_paused false at the start"


def test_status_sentence_says_paused(gd):
    from fgen.world import reconcile

    def first(paused):
        rep = reconcile.Report(
            tick=7200,
            units=[],
            unrecorded=[],
            probes={"overview": {"tick": 7200, "speed": 1, "paused": paused, "online": []}},
        )
        return reconcile.sentences(rep, gd)[0]

    assert "speed 1, paused, nobody online" in first(True)
    assert "speed 1, running, nobody online" in first(False)


def test_a_failed_route_carries_the_terrain_around_the_failure(gd):
    """plan-phase13 (beta round 10): the planner cannot generate far chunks, so a failed
    plan shows it the map where the route gave up."""
    from fgen.geom.vec import Tile
    from fgen.route.belt import RouteError
    from fgen.site.model import Site

    from .test_power import red_terrain

    terrain, _pt = red_terrain()
    exc = RouteError("coal>iron-row", "no belt path (gave up after 400001 expansions)", Tile(40, 5))
    exc.site = Site(terrain, [], [])  # type: ignore[attr-defined]
    exc.attempts = []  # type: ignore[attr-defined]
    out = wr._failed_placement(exc, gd)
    t = out["terrain_at_failure"]
    hw, hh = wr.FAILURE_WINDOW
    assert t["where"] == [40, 5] and t["window"] == [[40 - hw, 5 - hh], [40 + hw, 5 + hh]]
    rows = t["render"].splitlines()
    assert any("~" in r for r in rows) and any("?" in r for r in rows)  # water, the spot
    assert any(r.lstrip().startswith("-15 ") for r in rows)  # rulers
    plain = RouteError("x", "unreachable")
    plain.site = Site(terrain, [], [])  # type: ignore[attr-defined]
    assert "terrain_at_failure" not in wr._failed_placement(plain, gd)


def test_a_failed_deploy_stops_the_rest_of_the_request(tmp_path: Path):
    """beta round 14: the waits and the research queue after a deploy that built nothing
    ran anyway and only burned 180k ticks of world time; now they are refused unrun. A
    failed item of another kind does not stop the request."""
    w = _world(tmp_path)

    def boom(w, gd, item):
        raise WorldError("built 0 ghosts")

    _write(
        w,
        1,
        [
            {"kind": "query", "names": ["flows"]},
            {"kind": "deploy", "product": "x"},
            {"kind": "wait", "ticks": 10},
            {"kind": "research", "product": "x"},
        ],
    )
    out = wr.apply(w, None, 1, executors={**FAKES, "deploy": boom}, snapshot_after=False)
    assert [v.verdict for v in out.verdicts] == ["granted", "failed", "refused", "refused"]
    assert "not run" in out.verdicts[2].reason and "item 1" in out.verdicts[2].reason
    _write(w, 2, [{"kind": "query", "names": ["flows"]}, {"kind": "wait", "ticks": 10}])
    out = wr.apply(w, None, 2, executors={**FAKES, "query": boom}, snapshot_after=False)
    assert [v.verdict for v in out.verdicts] == ["failed", "granted"]


def test_a_query_after_moving_items_gets_a_fresh_snapshot_first(tmp_path: Path):
    """beta round 16: the planner's closing `query` answered from the snapshot taken
    before the request (research 49 while the world stood at 62). Now a query after a
    deploy / research / wait snapshots first, and the request does not snapshot again
    when nothing moved after that."""
    w = _world(tmp_path)
    calls: list[str] = []

    def snap(w, gd, item):
        calls.append(f"snapshot@{item.index}")
        return {"snapshot": f"snapshots/{len(calls)}.zip"}

    def query(w, gd, item):
        calls.append("query")
        return {"answers": []}

    ex = {**FAKES, "snapshot": snap, "query": query}
    _write(w, 1, [{"kind": "wait", "ticks": 10}, {"kind": "query", "names": ["research"]}])
    out = wr.apply(w, None, 1, executors=ex)
    assert calls == ["snapshot@1", "query"] and out.snapshot == "snapshots/1.zip"
    calls.clear()
    # a query first reads the latest snapshot as before; the end snapshot still comes
    _write(w, 2, [{"kind": "query", "names": ["research"]}, {"kind": "wait", "ticks": 10}])
    out = wr.apply(w, None, 2, executors=ex)
    assert calls == ["query", "snapshot@-1"] and out.snapshot == "snapshots/2.zip"


class _Queue:
    """A research queue of ``cap`` slots over ``techs``; one technology finishes every
    ``every`` reads of the queue. ``stuck`` are never accepted (a prerequisite outside)."""

    def __init__(self, techs, cap=3, every=2, stuck=()):
        self.left, self.queue, self.cap, self.every = list(techs), [], cap, every
        self.stuck, self.reads = set(stuck), 0

    def state(self, rcon, names=None):
        self.reads += 1
        if self.queue and self.reads % self.every == 0:
            self.left.remove(self.queue.pop(0))
        return {"queue": list(self.queue), "left": [n for n in names or [] if n in self.left]}

    def add(self, rcon, order):
        added = []
        for n in order:
            ok = n in self.left and n not in self.queue and n not in self.stuck
            if ok and len(self.queue) < self.cap:
                self.queue.append(n)
                added.append(n)
        return {"added": added, "refused": [], "queue": list(self.queue)}


def _research_fakes(monkeypatch, q):
    from fgen.world import god

    monkeypatch.setattr(wr, "POLL_S", 0.0)
    monkeypatch.setattr(god, "research_state", q.state)
    monkeypatch.setattr(god, "queue_research", q.add)


def test_research_until_done_refills_the_queue_until_everything_is_researched(
    tmp_path: Path, game, monkeypatch
):
    """beta rounds 2, 7, 16-18 were hand-written wait / research pairs around the
    game's short queue; one item now keeps it filled."""
    w = _world(tmp_path)
    names = [f"t{i}" for i in range(8)]
    q = _Queue(names)
    _research_fakes(monkeypatch, q)
    game.rcon.lua_json = lambda code: {"miss": []}
    body = {"technologies": names, "until_done": True, "max_ticks": 100000}
    rep = wr.exec_research(w, None, wr.Item(0, "research", body))
    kept = rep["kept"]
    assert kept["stopped"] == "done" and kept["left"] == [] and q.left == []
    assert [n for t in kept["topups"] for n in t["added"]] == names[3:]  # 3 went in first
    acts = [e["act"] for e in w.ledger()]
    assert acts.count("wait") == 1 and acts.count("research.queue") == 1 + len(kept["topups"])
    assert game.paused and w.ledger()[-1]["why"] == "research until_done"


def test_research_until_done_stops_when_nothing_left_can_be_queued(
    tmp_path: Path, game, monkeypatch
):
    w = _world(tmp_path)
    q = _Queue(["a", "b", "c"], stuck=["c"])
    _research_fakes(monkeypatch, q)
    game.rcon.lua_json = lambda code: {"miss": []}
    body = {"technologies": ["a", "b", "c"], "until_done": True, "max_ticks": 100000}
    kept = wr.exec_research(w, None, wr.Item(0, "research", body))["kept"]
    assert kept["stopped"] == "blocked" and kept["left"] == ["c"]


def test_research_until_done_gives_up_at_max_ticks(tmp_path: Path, game, monkeypatch):
    w = _world(tmp_path)
    q = _Queue(["a", "b"], every=10**9)  # the labs never finish anything
    _research_fakes(monkeypatch, q)
    game.rcon.lua_json = lambda code: {"miss": []}
    body = {"technologies": ["a", "b"], "until_done": True, "max_ticks": 50}
    kept = wr.exec_research(w, None, wr.Item(0, "research", body))["kept"]
    assert kept["stopped"] == "max_ticks" and kept["ticks"] >= 50


def test_do_files_the_items_and_runs_them_as_the_player(tmp_path: Path):
    w = _world(tmp_path)
    rid, out = wr.do(w, None, [{"kind": "plan", "specs": [{"rate": 0.5}]}], executors=FAKES)
    assert rid == 1 and [v.verdict for v in out.verdicts] == ["granted"]
    assert wr.result_path(w, 1).exists()
    acts = [(e["act"], e["by"]) for e in w.ledger()]
    assert acts[0] == ("request", "player") and acts[-1] == ("done", "player")
    # plan-phase17 §2: the god lines under the player's request are the player's too
    assert ("fake.plan", "player") in acts and w.acting is None
    with pytest.raises(WorldError):
        wr.do(w, None, [{"kind": "nope"}], executors=FAKES)
    assert wr.ids(w) == [1]  # a bad body is not filed


def test_a_deploy_can_leave_the_research_queue_alone():
    """plan-phase17 §2: ``queue: false`` -- the station does not queue its pack set's
    technologies (phase 16 researched turrets and armour nobody asked for)."""
    assert wr._station_kwargs({"product": "automation-science-pack"}).get("queue") is None
    kw = wr._station_kwargs({"product": "automation-science-pack", "queue": False})
    assert kw["queue"] is False
