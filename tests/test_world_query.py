"""plan-phase11 §9: the planner's queries resolve, wrap and parse without a game; the
starters are well-formed files with a description."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fgen.world import query as wq
from fgen.world.state import World, WorldError


class FakeRcon:
    """Answers ``lua_json`` with a tick and ``lua`` with a canned string."""

    def __init__(self, out: str) -> None:
        self.out, self.sent = out, []

    def lua_json(self, code):
        return {"t": 42}

    def lua(self, code):
        self.sent.append(code)
        return self.out


STARTERS = ("flows", "research", "power", "ore", "belts", "entities")


def test_starters_resolve_and_describe():
    names = [n for n, _ in wq.available()]
    assert set(STARTERS) <= set(names)
    for n in STARTERS:
        q = wq.resolve(n)
        assert q.source and q.source.endswith(f"{n}.lua")
        assert wq.describe(q).startswith(f"{n}:"), n
        assert "return" in q.code
        # the Lua carries names and defines only: no engine numbers live in a query
        assert "lane_full" in q.code or n != "belts"


def test_world_queries_shadow_starters(tmp_path: Path):
    w = World("q", tmp_path)
    (w.path / "queries").mkdir(parents=True)
    (w.path / "queries" / "flows.lua").write_text("-- flows: mine\nreturn {mine = true}")
    (w.path / "queries" / "own.lua").write_text("-- own: the planner's\nreturn {}")
    assert wq.resolve("flows", w).source == str(w.path / "queries" / "flows.lua")
    assert wq.resolve("flows").source == str(wq.STARTER_DIR / "flows.lua")
    names = dict(wq.available(w))
    assert names["own"] == w.path / "queries" / "own.lua"
    assert names["flows"] == w.path / "queries" / "flows.lua"
    with pytest.raises(WorldError, match="no query"):
        wq.resolve("nothing", w)
    f = tmp_path / "q.lua"
    f.write_text("return {1}")
    assert wq.resolve(str(f)).name == "q"


def test_wrap_puts_args_and_prints_json():
    code = wq.wrap(wq.inline("return {a = ARGS.k}"), {"k": 3, "area": [[0, 0], [1, 1]]})
    assert code.startswith("local S = game.surfaces[1]")
    assert "local ARGS = {" in code and "3" in code and "area" in code
    assert "local function query()" in code and "rcon.print(helpers.table_to_json(v))" in code
    assert 'if type(v) ~= "table" then v = {value = v} end' in code


def test_ask_parses_limits_and_errors():
    q = wq.inline("return {x = 1}")
    ok = wq.ask(FakeRcon('{"x":1}'), q, {})
    assert ok.error is None and ok.result == {"x": 1} and ok.tick == 42 and ok.bytes == 7
    big = wq.ask(FakeRcon("[" + "1," * 100 + "1]"), q, {}, max_bytes=50)
    assert big.error and "aggregate in Lua" in big.error
    bad = wq.ask(FakeRcon("not json"), q, {})
    assert bad.error and bad.error.startswith("not JSON")
    empty = wq.ask(FakeRcon(""), q, {})
    assert empty.error == "the query printed nothing"
    d = ok.to_json()
    assert set(d) == {"name", "tick", "ms", "bytes", "result"}
    assert "error" in bad.to_json() and "result" not in bad.to_json()


def test_parse_args_json_or_string():
    a = wq.parse_args(["window=one_minute", "n=3", "area=[[0,0],[1,1]]", "flag=true"])
    assert a == {"window": "one_minute", "n": 3, "area": [[0, 0], [1, 1]], "flag": True}
    with pytest.raises(WorldError, match="k=v"):
        wq.parse_args(["oops"])


def test_latest_snapshot(tmp_path: Path):
    w = World("q", tmp_path)
    with pytest.raises(WorldError, match="no snapshot"):
        wq.latest_snapshot(w)
    w.snapshots.mkdir(parents=True)
    (w.snapshots / "20260101T000000Z.zip").write_bytes(b"a")
    (w.snapshots / "20260102T000000Z.zip").write_bytes(b"b")
    assert wq.latest_snapshot(w).name == "20260102T000000Z.zip"


def test_run_json_shape(tmp_path: Path):
    r = wq.Run(tmp_path / "s.zip", [wq.Answer("a", 1, 2, 3, result={"v": 1})])
    assert r.ok
    d = json.loads(json.dumps(r.to_json()))
    assert d["answers"][0]["result"] == {"v": 1}
    r.answers.append(wq.Answer("b", 1, 2, 0, error="lua: boom"))
    assert not r.ok
