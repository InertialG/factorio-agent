"""plan-phase11 §1.5: a server opened from an existing save (``save=``) carries what
was built; a live save kept in place (``run_save`` + ``resume``) too. Own module: it
starts its own servers one after another (never two at once)."""

from __future__ import annotations

import shutil

import pytest

from fgen.geom.vec import Tile
from fgen.sim import lua
from fgen.sim.server import HeadlessServer

pytestmark = pytest.mark.headless


def _furnaces(srv: HeadlessServer) -> int:
    out = srv.rcon.lua_json(
        lua.PRELUDE
        + "local n = #S.find_entities_filtered{name='stone-furnace', area={{-10, -10}, {10, 10}}}\n"
        + lua.emit("{n=n}")
    )
    return int(out["n"])


def test_save_and_resume_carry_the_map(tmp_path, monkeypatch):
    monkeypatch.setenv("FGEN_SAVE_DIR", str(tmp_path / "kept"))
    with HeadlessServer(workdir=tmp_path / "a", save_label="first") as a:
        a.rcon.lua(
            lua.PRELUDE
            + "S.create_entity{name='stone-furnace', position={0, 0}, force=F}\n"
            + lua.emit("{ok=true}")
        )
        assert _furnaces(a) == 1
    kept = a.kept_save
    assert kept is not None and kept.exists()

    # a throwaway instance on a copy of that save
    with HeadlessServer(workdir=tmp_path / "b", save=kept) as b:
        assert b.map_name == "first"
        assert _furnaces(b) == 1
        assert b.run_save == tmp_path / "b" / "run.zip"
    assert kept.stat().st_size > 0  # the copy was written to, not the original

    # a live save in place: resume keeps it, the template is never consulted
    live = tmp_path / "live" / "save.zip"
    live.parent.mkdir()
    shutil.copyfile(kept, live)
    c = HeadlessServer(workdir=tmp_path / "c", run_save=live, resume=True)
    assert not c.template_save.exists()
    with c:
        assert _furnaces(c) == 1
        c.rcon.lua(
            lua.PRELUDE
            + "S.create_entity{name='stone-furnace', position={2, 2}, force=F}\n"
            + lua.emit("{ok=true}")
        )
    assert not c.template_save.exists()  # resume: no map was generated
    with HeadlessServer(workdir=tmp_path / "d", save=live) as d:
        assert _furnaces(d) == 2  # /quit saved into the live save
    assert Tile(0, 0) == Tile(0, 0)


def test_a_paused_save_reopens_paused_and_an_instance_runs(tmp_path):
    """VERIFY §23: ``game.tick_paused`` is saved with the map (a restart of a paused
    world comes up paused); :func:`fgen.world.run.instance` clears it on the copy."""
    import time

    from fgen.world import run

    def paused(srv: HeadlessServer) -> bool:
        return run.is_paused(srv)

    live = tmp_path / "live" / "save.zip"
    with HeadlessServer(workdir=tmp_path / "a", run_save=live) as a:
        a.rcon.lua("game.tick_paused = true")
        t0 = a.tick()
    with HeadlessServer(workdir=tmp_path / "b", run_save=live, resume=True) as b:
        assert paused(b) and b.tick() == t0  # /quit saved it paused
        time.sleep(0.5)
        assert b.tick() == t0
    with run.instance(live, workdir=tmp_path / "c") as c:
        assert not paused(c)
        assert c.wait_ticks(10, timeout=10) >= t0 + 10
