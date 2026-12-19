"""The planner's notebook: entry files, the three stores' vocabularies, search."""

from __future__ import annotations

from pathlib import Path

import pytest

from fgen.world import notes as nb
from fgen.world.state import World, WorldError


def _stores(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("FGEN_PLANNER_NOTES", str(tmp_path / "general"))
    monkeypatch.setenv("FGEN_SCAFFOLD_REQUESTS", str(tmp_path / "scaffold"))
    w = World("beta", tmp_path)
    w.path.mkdir(parents=True)
    return nb.world_store(w), nb.general_store(), nb.scaffold_store()


def test_add_numbers_entries_and_round_trips(tmp_path: Path, monkeypatch):
    ws, _, _ = _stores(tmp_path, monkeypatch)
    a = nb.add(
        ws, kind="fact", title="spawn iron is shared", body="3.5/s left", topics=["iron-ore"]
    )
    b = nb.add(ws, kind="action", title="blue station", body="west", requests=[15], slug="blue")
    assert (a.id, b.id) == ("001", "002-blue") and a.head["status"] == "current"
    back = nb.load(ws)
    assert [n.id for n in back] == ["001", "002-blue"]
    assert back[1].items("requests") == ["015"] and back[0].body == "3.5/s left"
    assert nb.find([ws], "2")[1].id == "002-blue"
    with pytest.raises(WorldError, match="kind is one of"):
        nb.add(ws, kind="bug", title="x", body="y")
    with pytest.raises(WorldError, match="needs a body"):
        nb.add(ws, kind="fact", title="x", body=" ")


def test_search_takes_every_word_and_the_field_filters(tmp_path: Path, monkeypatch):
    ws, _, _ = _stores(tmp_path, monkeypatch)
    nb.add(
        ws, kind="fact", title="oil fields", body="south field has a shore", topics=["crude-oil"]
    )
    nb.add(ws, kind="lesson", title="split items", body="one verdict per item", requests=[12])
    old = nb.add(ws, kind="fact", title="oil is far", body="nothing within 150")
    nb.update(ws, old, status="superseded")
    assert [n.id for n in nb.search([ws], ["OIL", "shore"])] == ["001"]
    assert [n.id for n in nb.search([ws], kind="lesson")] == ["002"]
    assert [n.id for n in nb.search([ws], request=12)] == ["002"]
    assert [n.id for n in nb.search([ws], topic="crude-oil")] == ["001"]
    assert [n.id for n in nb.search([ws], ["oil"])] == ["001"]  # superseded hidden
    assert [n.id for n in nb.search([ws], ["oil"], status="all")] == ["001", "003"]


def test_general_lessons_show_once_accepted_and_scaffold_requests_while_open(
    tmp_path: Path, monkeypatch
):
    _, gs, ss = _stores(tmp_path, monkeypatch)
    g = nb.add(gs, kind="lesson", title="gate the waits", body="a wait after a deploy")
    assert g.head["status"] == "proposed" and nb.search([gs]) == []
    nb.update(gs, g, status="accepted")
    assert [n.id for n in nb.search([gs])] == ["001"]
    r = nb.add(ss, kind="ergonomics", title="plan cache", body="the same spec re-plans")
    assert [n.id for n in nb.search([ss])] == ["001"]
    nb.update(ss, r, status="done", resolution="abc1234")
    assert nb.search([ss]) == [] and nb.load(ss)[0].head["resolution"] == "abc1234"
    with pytest.raises(WorldError, match="status is one of"):
        nb.update(ss, r, status="accepted")


def test_a_malformed_entry_is_named(tmp_path: Path, monkeypatch):
    ws, _, _ = _stores(tmp_path, monkeypatch)
    ws.path.mkdir()
    (ws.path / "001.md").write_text("no header\n")
    with pytest.raises(WorldError, match=r"001\.md"):
        nb.load(ws)
