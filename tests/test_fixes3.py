"""Plan-phase10 §9 C1-C7 fix round (``docs/experiments/10-fixes3.md``): the reproducing
tests that have no better home. No server, no solver."""

from __future__ import annotations

import fcntl
import subprocess
import sys
from pathlib import Path

from fgen.sim import server

PROBE = (
    "import fcntl, sys\n"
    "f = open(sys.argv[1], 'a')\n"
    "try:\n"
    "    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
    "    print('free')\n"
    "except BlockingIOError:\n"
    "    print('busy')\n"
)


def _other_process_sees(lock: Path) -> str:
    out = subprocess.run(
        [sys.executable, "-I", "-c", PROBE, str(lock)], capture_output=True, text=True, check=True
    )
    return out.stdout.strip()


def test_the_server_lock_is_the_main_checkouts_file(tmp_path, monkeypatch) -> None:
    """C5 / C1: the lock plan-phase10 §4 names is one file for the whole machine; a
    worktree's ``.git`` is a file pointing into the main checkout, so every worktree
    resolves to the same lock. ``$FGEN_SERVER_LOCK`` overrides it, empty disables it."""
    main = tmp_path / "main"
    (main / ".git" / "worktrees" / "wt").mkdir(parents=True)
    wt = tmp_path / "wt"
    wt.mkdir()
    (wt / ".git").write_text(f"gitdir: {main / '.git' / 'worktrees' / 'wt'}\n")
    assert server.main_checkout(wt) == main
    assert server.main_checkout(main) == main
    plain = tmp_path / "plain"
    (plain / ".git").mkdir(parents=True)
    assert server.main_checkout(plain) == plain
    monkeypatch.delenv("FGEN_SERVER_LOCK", raising=False)
    assert server.server_lock_path() is not None
    assert server.server_lock_path().name == server.LOCK_NAME
    monkeypatch.setenv("FGEN_SERVER_LOCK", str(tmp_path / "x.lock"))
    assert server.server_lock_path() == tmp_path / "x.lock"
    monkeypatch.setenv("FGEN_SERVER_LOCK", "")
    assert server.server_lock_path() is None
    assert not server.ServerLock(None).acquire().held


def test_the_server_lock_queues_other_processes_and_is_released(tmp_path) -> None:
    """C5: ``HeadlessServer.start`` takes the lock itself and ``stop`` releases it, so
    only the stretch a server runs is serialised -- a ``compare --measure`` finalist's
    20 minutes of offline regeneration no longer keep others from the server."""
    lock = tmp_path / "srv.lock"
    lk = server.ServerLock(lock).acquire()
    assert lk.held and not lk.inherited
    assert _other_process_sees(lock) == "busy"
    lk.release()
    assert not lk.held
    assert _other_process_sees(lock) == "free"
    # acquiring twice is idempotent; releasing an unheld lock is harmless
    lk.acquire().acquire()
    assert lk.held
    lk.release()
    lk.release()


def test_a_command_wrapped_in_flock_already_holds_the_lock(tmp_path) -> None:
    """C1 / C5: ``flock LOCK cmd`` leaves the locked descriptor to the command; a server
    started inside must not wait for the lock it already owns."""
    lock = tmp_path / "outer.lock"
    with lock.open("a") as outer:
        fcntl.flock(outer, fcntl.LOCK_EX)  # the ``flock`` utility's descriptor
        assert server.lock_inherited(lock)
        lk = server.ServerLock(lock).acquire()  # would block forever without the check
        assert lk.held and lk.inherited
        lk.release()
    assert not server.lock_inherited(lock)


def test_start_releases_the_lock_when_it_fails_before_the_server_runs(
    tmp_path, monkeypatch
) -> None:
    lock = tmp_path / "s.lock"
    monkeypatch.setenv("FGEN_SERVER_LOCK", str(lock))
    monkeypatch.setattr(server, "binary_available", lambda fdir=None: True)
    srv = server.HeadlessServer(workdir=tmp_path / "wd")
    assert srv.lock.path == lock

    def boom() -> None:
        assert srv.lock.held  # taken before any file of the server is touched
        raise RuntimeError("no save")

    monkeypatch.setattr(srv, "create_save", boom)
    try:
        srv.start()
    except RuntimeError:
        pass
    else:  # pragma: no cover
        raise AssertionError("start() should have failed")
    assert not srv.lock.held
    assert _other_process_sees(lock) == "free"
    # stop() on a server that never ran releases too (attach() never takes it)
    srv.lock.acquire()
    srv.stop()
    assert not srv.lock.held
