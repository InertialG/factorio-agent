"""plan-phase17 §2.1: ``fgen world do --rehearse`` runs the items on a copy of the world
served from a snapshot; the live world's directory is not touched; ``lua`` items run
only there."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fgen.sim.server import binary_available
from fgen.world import rehearse
from fgen.world import request as wr
from fgen.world.state import World, WorldError


def _world(tmp_path: Path, snap: bytes | Path = b"zip") -> World:
    w = World("t", tmp_path / "world")
    w.write_world({"name": "t"})
    w.ledger_append("start", tick=None)
    (w.path / "units").mkdir()
    (w.path / "units" / "a.json").write_text("{}")
    w.snapshots.mkdir()
    s = w.snapshots / "20261111T000000Z.zip"
    if isinstance(snap, Path):
        s.write_bytes(snap.read_bytes())
    else:
        s.write_bytes(snap)
    w.save.write_bytes(b"live")
    w.write_server({"pid": 1, "rcon_port": 1, "password": "x"})
    (w.workdir).mkdir()
    (w.workdir / "server.log").write_text("live log")
    return w


def _tree(p: Path) -> dict[str, bytes]:
    return {str(f.relative_to(p)): f.read_bytes() for f in sorted(p.rglob("*")) if f.is_file()}


def test_the_copy_keeps_the_records_and_drops_the_live_parts(tmp_path: Path):
    w = _world(tmp_path)
    before = _tree(w.path)
    c = rehearse.copy_world(
        w, tmp_path / "r", rehearse_snap := w.snapshots / "20261111T000000Z.zip"
    )
    assert _tree(w.path) == before
    assert rehearse.is_rehearsal(c) and not rehearse.is_rehearsal(w)
    assert (c.path / "units" / "a.json").exists()
    assert c.save.read_bytes() == rehearse_snap.read_bytes()  # the snapshot, not the live save
    assert c.read_server() is None and not c.workdir.exists()
    assert [p.name for p in c.snapshots.iterdir()] == [rehearse_snap.name]
    assert c.ledger() == w.ledger()


def test_lua_items_are_refused_outside_a_rehearsal(tmp_path: Path):
    w = _world(tmp_path)
    with pytest.raises(WorldError, match="only in a rehearsal"):
        wr.exec_lua(w, None, wr.Item(0, "lua", {"lua": "rcon.print(1)"}))
    wr.requests_dir(w).mkdir()
    wr.request_path(w, 1).write_text(json.dumps([{"kind": "lua", "lua": "x"}]))
    assert wr.load(w, 1).items[0].kind == "lua"


def test_a_rehearsal_of_a_rehearsal_is_refused(tmp_path: Path):
    w = _world(tmp_path)
    c = rehearse.copy_world(w, tmp_path / "r", w.snapshots / "20261111T000000Z.zip")
    with pytest.raises(WorldError, match="itself a rehearsal"):
        rehearse.rehearse(c, None, [{"kind": "snapshot"}])


@pytest.mark.headless
@pytest.mark.skipif(not binary_available(), reason="no factorio binary")
def test_rehearse_runs_on_the_copy(tmp_path: Path, gd):
    from fgen.sim.server import HeadlessServer

    tmpl = HeadlessServer(workdir=tmp_path / "tmpl")
    tmpl._prepare_workdir()
    save = tmpl.create_save()
    w = _world(tmp_path, save)
    w.write_server(None)
    before = _tree(w.path)
    lib = tmp_path / "lib"
    lib.mkdir()
    items = [
        {
            "kind": "lua",
            "lua": "game.surfaces[1].create_entity{name='wooden-chest', "
            "position={3.5, 3.5}, force='player'} rcon.print('ok')",
        },
        {"kind": "wait", "ticks": 60},
        {
            "kind": "query",
            "lua": "return {n = game.surfaces[1].count_entities_filtered{name='wooden-chest'}}",
        },
    ]
    c, rid, out = rehearse.rehearse(w, gd, items, root=tmp_path / "r", library=lib)
    assert [v.verdict for v in out.verdicts] == ["granted"] * 3, out.to_json()
    assert out.verdicts[0].result["output"].strip() == "ok"
    assert out.verdicts[1].result["ticks"] >= 60
    # the query read a snapshot taken after the moving items, in the copy
    (ans,) = out.verdicts[2].result["answers"]
    assert ans["result"] == {"n": 1}, ans
    assert out.verdicts[2].result["snapshot"].startswith(str(c.snapshots))
    assert wr.result_path(c, rid).exists() and c.read_server() is None
    assert _tree(w.path) == before  # the live world's directory is as it was
    acts = [e["act"] for e in c.ledger()]
    assert acts[-1] == "done" and "rehearse" in acts and "lua" in acts
