"""Lifecycle of the persistent world server (plan-phase11 §4): create, start, stop,
snapshot, connect. The server is detached (it outlives the command that started it),
LAN-visible on a pinned UDP port, RCON on 127.0.0.1 with a random password kept in
``server.json`` (the file the planner's session does not get). It never takes the
measurement lock: the world and one measurement server may run side by side (§7)."""

from __future__ import annotations

import json
import os
import secrets
import shutil
import signal
import time
from pathlib import Path
from typing import Any

from fgen.sim.server import REPO_CONFIG, HeadlessServer, ServerError
from fgen.world.state import World, WorldError, stamp, utc_now

DEFAULT_MAP_GEN = "ore-map-gen-settings.json"
DEFAULT_UDP = 34197
WORLD_SETTINGS = "world-server-settings.json"


def pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _server(w: World, info: dict[str, Any], password: str) -> HeadlessServer:
    return HeadlessServer(
        workdir=w.workdir,
        password=password,
        map_gen_settings=str(w.map_gen_file),
        run_save=w.save,
        resume=True,
        server_settings=str(Path(REPO_CONFIG) / WORLD_SETTINGS),
        udp_port=int(info.get("udp_port", DEFAULT_UDP)),
        detach=True,
        lock=False,
        startup_timeout=180.0,
    )


def create(
    name: str,
    *,
    seed: int | None = None,
    map_gen: str = DEFAULT_MAP_GEN,
    udp_port: int = DEFAULT_UDP,
    from_save: Path | None = None,
    root: Path | None = None,
) -> World:
    """Make the world directory, the map (``map_gen`` from ``config/`` with ``seed``
    swapped in, or a copy of ``from_save``) and start its server."""
    w = World(name, root)
    if w.exists():
        raise WorldError(f"world {name!r} already exists at {w.path}")
    w.path.mkdir(parents=True, exist_ok=True)
    src = Path(REPO_CONFIG) / map_gen
    mg = json.loads(src.read_text())
    if seed is None:
        seed = int(mg.get("seed") or 0) if from_save is not None else secrets.randbelow(2**31)
    mg["seed"] = seed
    w.map_gen_file.write_text(json.dumps(mg, indent=2) + "\n")
    if from_save is not None:
        shutil.copyfile(from_save, w.save)
    w.write_world(
        {
            "name": name,
            "created": utc_now(),
            "seed": seed,
            "map_gen": map_gen,
            "from_save": str(from_save) if from_save else None,
            "mods": list(HeadlessServer(workdir=w.workdir).mods),
            "udp_port": udp_port,
            "plan": "docs/plan-phase11.md",
        }
    )
    w.ledger_append(
        "create",
        seed=seed,
        map_gen=map_gen,
        from_save=str(from_save) if from_save else None,
        god="map generation",
    )
    start(w)
    return w


def start(w: World) -> dict[str, Any]:
    """Start (or restart from the live save) the world's server; write ``server.json``."""
    if not w.exists():
        raise WorldError(f"no world {w.name!r} at {w.path}")
    running = server_info(w)
    if running is not None:
        raise WorldError(f"world {w.name!r} is already running (pid {running['pid']})")
    info = w.read_world()
    password = secrets.token_hex(8)
    srv = _server(w, info, password)
    srv.start()
    assert srv.proc is not None
    rec = {
        "pid": srv.proc.pid,
        "rcon_port": srv.port,
        "password": password,
        "udp_port": srv.udp,
        "workdir": str(w.workdir),
        "save": str(w.save),
        "log": str(srv.log_path),
        "started": utc_now(),
    }
    w.write_server(rec)
    # the Popen handle dies with this process; the server does not (detached)
    srv.proc = None
    srv.rcon.close()
    w.ledger_append("start", pid=rec["pid"], tick=None)
    return rec


def server_info(w: World) -> dict[str, Any] | None:
    """``server.json`` if its pid is alive, else None (a stale file is removed)."""
    info = w.read_server()
    if info is None:
        return None
    if not pid_alive(int(info["pid"])):
        w.write_server(None)
        return None
    return info


def connect(w: World) -> HeadlessServer:
    info = server_info(w)
    if info is None:
        raise WorldError(f"world {w.name!r} is not running (fgen world start {w.name})")
    try:
        return HeadlessServer.attach(int(info["rcon_port"]), info["password"])
    except OSError as exc:
        raise WorldError(f"world {w.name!r}: RCON not answering ({exc})") from exc


def stop(w: World, timeout: float = 60.0) -> dict[str, Any]:
    """``/quit`` (saves into the live save) and wait for the process to exit."""
    info = server_info(w)
    if info is None:
        raise WorldError(f"world {w.name!r} is not running")
    pid = int(info["pid"])
    tick = None
    try:
        srv = connect(w)
        tick = srv.tick()
        srv.rcon.command("/quit")
        srv.rcon.close()
    except (WorldError, OSError, ServerError):
        os.kill(pid, signal.SIGTERM)
    deadline = time.monotonic() + timeout
    while pid_alive(pid) and time.monotonic() < deadline:
        time.sleep(0.2)
    if pid_alive(pid):
        os.kill(pid, signal.SIGKILL)
    w.write_server(None)
    return w.ledger_append("stop", pid=pid, tick=tick)


def is_paused(srv: HeadlessServer) -> bool:
    """``game.tick_paused`` of a running server."""
    return srv.rcon.lua("rcon.print(game.tick_paused and 'true' or 'false')").strip() == "true"


def _set_paused(
    w: World, value: bool, srv: HeadlessServer | None, fields: dict[str, Any]
) -> dict[str, Any] | None:
    own = srv is None
    s = connect(w) if srv is None else srv
    try:
        if is_paused(s) == value:
            return None
        s.rcon.lua(f"game.tick_paused = {'true' if value else 'false'}")
        tick = s.tick()
    finally:
        if own:
            s.rcon.close()
    return w.ledger_append(
        "pause" if value else "resume", tick=tick, god="game.tick_paused", **fields
    )


def pause(w: World, srv: HeadlessServer | None = None, **fields: Any) -> dict[str, Any] | None:
    """Stop the world's clock between rounds (plan-phase13 §2.4): ``game.tick_paused =
    true`` over RCON; one ``pause`` ledger line (``by=outer``, ``tick``, ``god``, plus
    ``fields``). Idempotent: an already paused world is left alone and **no** line is
    written (returns None), so the automatic pause after ``apply`` / ``wait`` does not
    litter the ledger. ``srv`` reuses an open connection (left open).

    Measured on 2.1.23 (VERIFY §23): with ``auto_pause: false`` the tick stops, RCON
    keeps answering, ``/server-save`` still writes, ``game.speed`` is kept but moves
    nothing; the flag is saved, so a restart from the live save comes up paused."""
    return _set_paused(w, True, srv, fields)


def resume(w: World, srv: HeadlessServer | None = None, **fields: Any) -> dict[str, Any] | None:
    """``game.tick_paused = false``; one ``resume`` line, none when already running
    (returns None). See :func:`pause`."""
    return _set_paused(w, False, srv, fields)


def snapshot(w: World, timeout: float = 60.0) -> Path:
    """``/server-save`` then copy the live save to ``snapshots/<UTC>.zip`` (what tests
    and measurements open as their own instance, §1.5). A paused world is saved as it
    is, without a tick passing (``/server-save`` writes under ``tick_paused``, VERIFY
    §23); the save carries the flag, and :func:`instance` clears it on the copy. The
    ledger line says ``paused``."""
    srv = connect(w)
    before = w.save.stat().st_mtime_ns if w.save.exists() else -1
    tick = srv.tick()
    paused = is_paused(srv)
    srv.rcon.command("/server-save")
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if w.save.exists() and w.save.stat().st_mtime_ns != before:
            break
        time.sleep(0.2)
    else:
        raise WorldError("the save did not change after /server-save")
    # the save may still be being written (non-blocking saving): wait for it to settle
    size = -1
    while time.monotonic() < deadline:
        s = w.save.stat().st_size
        if s == size:
            break
        size = s
        time.sleep(0.5)
    srv.rcon.close()
    w.snapshots.mkdir(parents=True, exist_ok=True)
    dest = w.snapshots / f"{stamp()}.zip"
    shutil.copyfile(w.save, dest)
    w.ledger_append("snapshot", tick=tick, file=str(dest.relative_to(w.path)), paused=paused)
    return dest


class _Instance(HeadlessServer):
    """A throwaway server that runs even when its save was taken while paused."""

    def start(self) -> _Instance:
        super().start()
        self.rcon.lua("game.tick_paused = false")
        return self


def instance(save: Path, **kw: Any) -> HeadlessServer:
    """A throwaway server on a copy of ``save`` (takes the measurement lock like any
    other test server). A save taken while the world was paused reopens paused
    (VERIFY §23); the instance clears ``game.tick_paused`` after start so dry runs,
    queries and measurements on it see a running game (a query reading the flag there
    sees false; the live world's flag is in ``fgen world status``)."""
    return _Instance(save=save, **kw)
