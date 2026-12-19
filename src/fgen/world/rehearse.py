"""Rehearsals (plan-phase17 §2.1): run the items of ``fgen world do`` against a copy.

The copy is ``.cache/rehearse/<world>-<stamp>/``: the committed part of the world
directory (records, ledger, requests, notes, queries, decisions), the latest snapshot as
its live save, and a copy of the blueprint library (``$FGEN_LIBRARY`` points there for
the run). A server is started on that save for the copy -- not detached, any free ports,
no measurement lock (like a world server) -- and written into the copy's
``server.json``, so every executor (``deploy`` included) talks to it exactly as it would
to the live world. Result files and ledger lines land in the copy; the live world, its
directory in the repository and the library are not touched.

The rehearsal world's ``world.json`` carries ``rehearsal``: there (and only there) the
item kind ``lua`` runs a chunk on the server, for checking what is downstream of a new
part (put ore in a wagon, fill a chest) -- never in the live world.

Phase 16 rehearsed the rail line with a hand-written script of this shape: it caught two
problems before the live world, and the three failed deploys 007-009 would all have shown
in it.
"""

from __future__ import annotations

import os
import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from fgen.data.loader import GameData
from fgen.world.state import World, WorldError, stamp, utc_now

REPO = Path(__file__).resolve().parents[3]
DEFAULT_DIR = REPO / ".cache" / "rehearse"
SKIP = ("save.zip", "server.json", "snapshots", "work", "_autosave*.zip")


def copy_world(w: World, dest_root: Path, snap: Path) -> World:
    """The committed part of ``w`` under ``dest_root/<name>``, ``snap`` as its live save
    (and its only snapshot); ``world.json`` marks it a rehearsal."""
    c = World(w.name, dest_root)
    shutil.copytree(w.path, c.path, ignore=shutil.ignore_patterns(*SKIP))
    shutil.copyfile(snap, c.save)
    c.snapshots.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(snap, c.snapshots / snap.name)
    info = c.read_world()
    info["rehearsal"] = {"of": str(w.path), "snapshot": snap.name, "utc": utc_now()}
    c.write_world(info)
    return c


def is_rehearsal(w: World) -> bool:
    try:
        return bool(w.read_world().get("rehearsal"))
    except (OSError, ValueError):
        return False


@contextmanager
def serving(c: World, *, startup_timeout: float = 180.0) -> Iterator[Any]:
    """A server for the rehearsal world ``c`` on its live save; ``server.json`` while it
    runs, removed after. Stopped (``/quit``-free: the copy's save is not needed after) on
    exit."""
    from fgen.sim.server import REPO_CONFIG, HeadlessServer
    from fgen.world.run import WORLD_SETTINGS

    srv = HeadlessServer(
        workdir=c.workdir,
        password="rehearse",
        map_gen_settings=str(c.map_gen_file),
        run_save=c.save,
        resume=True,
        server_settings=str(Path(REPO_CONFIG) / WORLD_SETTINGS),
        lock=False,
        startup_timeout=startup_timeout,
    )
    srv.start()
    assert srv.proc is not None
    c.write_server(
        {
            "pid": srv.proc.pid,
            "rcon_port": srv.port,
            "password": srv.password,
            "udp_port": srv.udp,
            "workdir": str(c.workdir),
            "save": str(c.save),
            "log": str(srv.log_path),
            "started": utc_now(),
            "rehearsal": True,
        }
    )
    srv.rcon.close()
    try:
        yield srv
    finally:
        srv.stop()
        c.write_server(None)


@contextmanager
def _library(lib: Path) -> Iterator[None]:
    old = os.environ.get("FGEN_LIBRARY")
    os.environ["FGEN_LIBRARY"] = str(lib)
    try:
        yield
    finally:
        if old is None:
            os.environ.pop("FGEN_LIBRARY", None)
        else:
            os.environ["FGEN_LIBRARY"] = old


def rehearse(
    w: World,
    gd: GameData,
    items: Any,
    *,
    snapshot: Path | None = None,
    root: Path | None = None,
    library: Path | None = None,
    **kw: Any,
) -> tuple[World, int, Any]:
    """Copy ``w`` (with ``snapshot``, default the latest) under ``root`` (default
    ``.cache/rehearse/<name>-<stamp>``), serve it, and run ``items`` there as
    :func:`fgen.world.request.do` would. Returns the copy, the request id and the
    outcome; the copy is kept for reading (results, ledger, ``work/server.log``)."""
    from fgen.blueprint import siterecord
    from fgen.world import query as wq
    from fgen.world import request as wr

    if not w.exists():
        raise WorldError(f"no world {w.name!r} at {w.path}")
    if is_rehearsal(w):
        raise WorldError(f"{w.path} is itself a rehearsal; rehearse the world it copies")
    snap = Path(snapshot) if snapshot is not None else wq.latest_snapshot(w)
    base = Path(root) if root is not None else DEFAULT_DIR / f"{w.name}-{stamp()}"
    if base.exists() and any(base.iterdir()):
        raise WorldError(f"rehearsal directory {base} is not empty")
    base.mkdir(parents=True, exist_ok=True)
    c = copy_world(w, base, snap)
    lib = base / "blueprints"
    shutil.copytree(Path(library) if library is not None else siterecord.root(), lib)
    c.ledger_append("rehearse", by="player", of=str(w.path), snapshot=snap.name)
    with _library(lib), serving(c):
        rid, out = wr.do(c, gd, items, **kw)
    return c, rid, out


__all__ = ["DEFAULT_DIR", "copy_world", "is_rehearsal", "rehearse", "serving"]
