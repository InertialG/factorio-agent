"""Factorio headless server for tests and measurements.

Facts established against 2.0.76 and re-checked on 2.1.23 (headless, Linux):

- The binary is ``$FACTORIO_DIR/bin/x64/factorio``. We run it with ``-c <workdir>/config.ini``
  whose ``write-data`` points into the work directory (so logs, saves and
  ``player-data.json`` never touch the install) and ``--mod-directory <workdir>/mods``
  with a ``mod-list.json`` that enables exactly ``mods`` (default: base + space-age +
  quality + elevated-rails, the project's target set): the mod set changes prototypes
  (e.g. recipe categories), so it must be explicit and match the seed data.
- ``--create <save> --map-gen-settings F --map-settings F`` writes a new map in ~4 s and
  exits. ``water`` ``size`` 0 alone still leaves lakes; pinning
  ``property_expression_names.elevation`` to a constant removes them. Rocks are their
  own autoplace control (``rocks``) in 2.0.
- ``--start-server <save> --rcon-bind 127.0.0.1:<port> --rcon-password <pw>
  --server-settings F --port <udp>`` hosts the game. RCON is accepting connections once
  the log prints ``Starting RCON interface at IP ADDR:({127.0.0.1:<port>})``.
- With ``auto_pause: false`` the map keeps ticking with nobody connected.
- The **first** ``/sc`` after a map is loaded returns an empty response and runs
  nothing visible (the "commands disable achievements" confirmation); it has to be
  repeated. :meth:`HeadlessServer.start` primes this.
- ``/quit`` over RCON saves the map into the save file and exits cleanly (~0.3 s), so
  each start copies a pristine template save to a run save first. With ``FGEN_SAVE_DIR``
  set (or ``save_label`` given) that run save is kept there after :meth:`HeadlessServer.stop`,
  so a cloud session can hand a deployed map to a desktop client (``bin/publish-save.sh``).
- **One server at a time** (plan-phase10 §4; 10-fixes3 C5): :meth:`HeadlessServer.start`
  takes the machine-wide server lock (:func:`server_lock_path`, ``flock``) and
  :meth:`HeadlessServer.stop` releases it, so only the stretch a server is actually
  running queues behind other servers -- the offline work around it (solving, planning,
  routing) does not. Commands need not be wrapped in ``flock`` any more; one that is
  (the ``flock`` utility leaves its descriptor to the command) is recognised as already
  holding the lock.
"""

from __future__ import annotations

import atexit
import contextlib
import ctypes
import fcntl
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Self

from fgen.sim.rcon import RconClient, RconError

REPO_CONFIG = Path(__file__).resolve().parents[3] / "config"
READY_MARKER = "Starting RCON interface"
DEFAULT_MODS = ("base", "space-age", "quality", "elevated-rails", "recycler")
ALL_STOCK_MODS = ("base", "elevated-rails", "quality", "space-age", "recycler")  # 2.1 adds recycler


def factorio_dir() -> Path:
    return Path(os.environ.get("FACTORIO_DIR", Path.home() / "factorio")).expanduser()


def factorio_binary(fdir: Path | None = None) -> Path:
    return (fdir or factorio_dir()) / "bin" / "x64" / "factorio"


def binary_available(fdir: Path | None = None) -> bool:
    b = factorio_binary(fdir)
    return b.is_file() and os.access(b, os.X_OK)


def free_port(kind: int = socket.SOCK_STREAM) -> int:
    with socket.socket(socket.AF_INET, kind) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _die_with_parent() -> None:  # pragma: no cover - runs in the child
    """Ask Linux to SIGKILL the server if the Python process dies (no orphans)."""
    with contextlib.suppress(Exception):
        libc = ctypes.CDLL("libc.so.6", use_errno=True)
        pr_set_pdeathsig = 1
        libc.prctl(pr_set_pdeathsig, signal.SIGKILL)


class ServerError(RuntimeError):
    pass


# ---- the machine-wide server lock (plan-phase10 §4, 10-fixes3 C5) ---------------------------

LOCK_NAME = ".fgen-server.lock"


def main_checkout(root: Path) -> Path:
    """The main checkout a repository root belongs to: a worktree's ``.git`` is a file
    naming ``<main>/.git/worktrees/<name>``; a plain checkout is its own."""
    dotgit = root / ".git"
    if dotgit.is_file():
        text = dotgit.read_text(errors="replace").strip()
        if text.startswith("gitdir:"):
            gd = Path(text.split(":", 1)[1].strip())
            if not gd.is_absolute():
                gd = (root / gd).resolve()
            parts = gd.parts
            if ".git" in parts:
                return Path(*parts[: parts.index(".git")])
    return root


def server_lock_path() -> Path | None:
    """Where the server lock lives: ``$FGEN_SERVER_LOCK`` (an empty value: no lock),
    else ``.fgen-server.lock`` at the root of the **main** checkout, so every worktree on
    the machine queues behind the same file (the path plan-phase10 §4 names)."""
    env = os.environ.get("FGEN_SERVER_LOCK")
    if env is not None:
        return Path(env).expanduser() if env else None
    return main_checkout(Path(__file__).resolve().parents[3]) / LOCK_NAME


def lock_inherited(path: Path) -> bool:
    """Whether this process already holds ``path`` open through an inherited descriptor:
    the ``flock`` utility keeps the locked file open in the command it runs, so a
    command wrapped in ``flock LOCK ...`` owns the lock already and must not wait for it
    (it would wait for itself). Linux only (``/proc/self/fd``); elsewhere False."""
    try:
        target = path.resolve()
        fds = os.listdir("/proc/self/fd")
    except OSError:
        return False
    for fd in fds:
        try:
            if Path(os.readlink(f"/proc/self/fd/{fd}")).resolve() == target:
                return True
        except OSError:
            continue
    return False


class ServerLock:
    """An exclusive ``flock`` on the server lock file; ``path`` None means no lock."""

    def __init__(self, path: Path | None) -> None:
        self.path = path
        self.inherited = False
        self._fh = None  # type: ignore[var-annotated]

    @property
    def held(self) -> bool:
        return self._fh is not None or self.inherited

    def acquire(self) -> Self:
        if self.path is None or self.held:
            return self
        if lock_inherited(self.path):
            self.inherited = True
            return self
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fh = self.path.open("a")
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(
                f"waiting for the server lock {self.path} (another Factorio server is running)",
                file=sys.stderr,
            )
            fcntl.flock(fh, fcntl.LOCK_EX)
        self._fh = fh
        return self

    def release(self) -> None:
        fh, self._fh = self._fh, None
        self.inherited = False
        if fh is not None:
            with contextlib.suppress(OSError):
                fcntl.flock(fh, fcntl.LOCK_UN)
            fh.close()


class HeadlessServer:
    """Context manager: create the flat test map if needed, start, wait for RCON, stop.

    ``map_gen_settings`` names a file in ``config/`` (default: the flat field;
    ``ore-map-gen-settings.json`` is a normal map with resources, see plan-phase2 §3.5).

    ``with HeadlessServer() as srv: srv.rcon.lua("rcon.print(game.tick)")``
    """

    def __init__(
        self,
        factorio_dir_: Path | None = None,
        workdir: Path | None = None,
        port: int | None = None,
        password: str = "fgen",
        *,
        config_dir: Path = REPO_CONFIG,
        mods: tuple[str, ...] = DEFAULT_MODS,
        startup_timeout: float = 60.0,
        map_gen_settings: str = "test-map-gen-settings.json",
        save_label: str | None = None,
        save: Path | str | None = None,
        run_save: Path | str | None = None,
        resume: bool = False,
        server_settings: str = "test-server-settings.json",
        udp_port: int | None = None,
        detach: bool = False,
        lock: bool = True,
    ) -> None:
        """plan-phase11 §5 (the persistent world and instances opened from its save):
        ``save`` starts from an existing save zip instead of a map-gen template;
        ``run_save`` is where the live save lives (default: ``run.zip`` in the work
        directory) and with ``resume`` an existing one is kept instead of being
        overwritten from the template; ``server_settings`` names the settings file
        (relative to ``config_dir``, or absolute); ``udp_port`` pins the game port;
        ``detach`` lets the server outlive this process (its own session, no
        ``atexit`` stop); ``lock=False`` skips the machine-wide measurement lock."""
        self.factorio_dir = Path(factorio_dir_ or factorio_dir())
        self.binary = factorio_binary(self.factorio_dir)
        self._own_workdir = workdir is None
        self.workdir = Path(workdir or tempfile.mkdtemp(prefix="fgen-headless-"))
        self.port = port
        self.password = password
        self.config_dir = Path(config_dir)
        self.mods = mods
        self.startup_timeout = startup_timeout
        self.proc: subprocess.Popen[bytes] | None = None
        self.rcon: RconClient = None  # type: ignore[assignment]
        self.log_path = self.workdir / "server.log"
        self.map_gen_settings = map_gen_settings
        stem = Path(map_gen_settings).stem.removesuffix("-map-gen-settings")
        name = "flat" if stem == "test" else stem
        if save is not None:
            name = Path(save).stem
            self.template_save = Path(save)
        else:
            self.template_save = self.workdir / f"{name}-template.zip"
        self.run_save = Path(run_save) if run_save is not None else self.workdir / "run.zip"
        self.resume = resume
        self.server_settings = server_settings
        self.udp_port = udp_port
        self.udp: int | None = None
        self.detach = detach
        self.map_name = name
        self.save_label = save_label
        self.kept_save: Path | None = None
        self.lock = ServerLock(server_lock_path() if lock else None)

    # -- files ---------------------------------------------------------------
    def _prepare_workdir(self) -> None:
        self.workdir.mkdir(parents=True, exist_ok=True)
        (self.workdir / "config.ini").write_text(
            f"[path]\nread-data=__PATH__executable__/../../data\nwrite-data={self.workdir}\n"
        )
        mods_dir = self.workdir / "mods"
        mods_dir.mkdir(exist_ok=True)
        names = list(dict.fromkeys([*ALL_STOCK_MODS, *self.mods]))
        entries = ",".join(
            f'{{"name": "{n}", "enabled": {"true" if n in self.mods else "false"}}}' for n in names
        )
        (mods_dir / "mod-list.json").write_text(f'{{"mods": [{entries}]}}\n')

    def _base_args(self) -> list[str]:
        return [
            str(self.binary),
            "-c",
            str(self.workdir / "config.ini"),
            "--mod-directory",
            str(self.workdir / "mods"),
        ]

    def create_save(self) -> Path:
        if self.template_save.exists():
            return self.template_save
        self.template_save.parent.mkdir(parents=True, exist_ok=True)
        out = subprocess.run(
            [
                *self._base_args(),
                "--create",
                str(self.template_save),
                "--map-gen-settings",
                str(self.config_dir / self.map_gen_settings),
                "--map-settings",
                str(self.config_dir / "test-map-settings.json"),
            ],
            capture_output=True,
            timeout=300,
            check=False,
        )
        if out.returncode != 0 or not self.template_save.exists():
            tail = out.stdout.decode(errors="replace")[-2000:]
            raise ServerError(f"--create failed ({out.returncode}):\n{tail}")
        return self.template_save

    # -- lifecycle -----------------------------------------------------------
    def start(self) -> Self:
        if not binary_available(self.factorio_dir):
            raise ServerError(f"factorio binary not found at {self.binary}")
        if self.proc is not None:
            raise ServerError("server already started")
        self.lock.acquire()  # held from here until stop(): the stretch a server runs
        try:
            self._prepare_workdir()
            if not (self.resume and self.run_save.exists()):
                self.create_save()
                self.run_save.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(self.template_save, self.run_save)
            if self.port is None:
                self.port = free_port()
            udp = self.udp_port if self.udp_port is not None else free_port(socket.SOCK_DGRAM)
            self.udp = udp
        except BaseException:
            self.lock.release()
            raise
        log = self.log_path.open("wb")
        self.proc = subprocess.Popen(
            [
                *self._base_args(),
                "--start-server",
                str(self.run_save),
                "--rcon-bind",
                f"127.0.0.1:{self.port}",
                "--rcon-password",
                self.password,
                "--server-settings",
                str(self.config_dir / self.server_settings),
                "--port",
                str(udp),
            ],
            stdout=log,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            preexec_fn=os.setsid if self.detach else _die_with_parent,
        )
        log.close()
        if not self.detach:
            atexit.register(self.stop)
        try:
            self._wait_ready()
            self.rcon = RconClient("127.0.0.1", self.port, self.password)
            self.rcon.connect()
            self._prime()
        except BaseException:
            self.stop()
            raise
        return self

    def _wait_ready(self) -> None:
        deadline = time.monotonic() + self.startup_timeout
        while time.monotonic() < deadline:
            if self.proc is not None and self.proc.poll() is not None:
                raise ServerError(
                    f"server exited early ({self.proc.returncode}):\n{self.log_tail()}"
                )
            if READY_MARKER in self.log_path.read_text(errors="replace"):
                return
            time.sleep(0.05)
        raise ServerError(f"server not ready after {self.startup_timeout}s:\n{self.log_tail()}")

    def _prime(self) -> None:
        for _ in range(5):
            if self.rcon.lua('rcon.print("fgen-ready")').strip() == "fgen-ready":
                return
        raise ServerError("/sc never answered")

    def log_tail(self, n: int = 3000) -> str:
        try:
            return self.log_path.read_text(errors="replace")[-n:]
        except OSError:
            return ""

    def stop(self, timeout: float = 15.0) -> None:
        proc, self.proc = self.proc, None
        if proc is None:
            self.lock.release()
            return
        with contextlib.suppress(Exception):
            atexit.unregister(self.stop)
        if proc.poll() is None and self.rcon is not None:
            with contextlib.suppress(OSError, RconError):
                self.rcon.command("/quit")
        if self.rcon is not None:
            self.rcon.close()
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        self._keep_save()
        if self._own_workdir:
            shutil.rmtree(self.workdir, ignore_errors=True)
        self.lock.release()

    def _keep_save(self) -> None:
        """Copy the run save (written by ``/quit``) out of the work directory."""
        save_dir = os.environ.get("FGEN_SAVE_DIR")
        if (save_dir is None and self.save_label is None) or not self.run_save.exists():
            return
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        label = self.save_label or f"{self.map_name}-{stamp}"
        dest = Path(save_dir or "saves").expanduser().resolve() / f"{label}.zip"
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self.run_save, dest)
        self.kept_save = dest

    @classmethod
    def attach(cls, port: int, password: str, host: str = "127.0.0.1") -> HeadlessServer:
        """Wrap an already running server (not owned: :meth:`stop` leaves it alone)."""
        srv = cls(workdir=Path(tempfile.gettempdir()), port=port, password=password)
        srv._own_workdir = False
        srv._attached = True
        srv.rcon = RconClient(host, port, password)
        srv.rcon.connect()
        srv._prime()
        return srv

    _attached = False

    @property
    def running(self) -> bool:
        if self._attached:
            return True
        return self.proc is not None and self.proc.poll() is None

    @property
    def pid(self) -> int | None:
        return None if self.proc is None else self.proc.pid

    def __enter__(self) -> Self:
        return self.start()

    def __exit__(self, *exc: object) -> None:
        self.stop()

    # -- game helpers ----------------------------------------------------------
    def tick(self) -> int:
        return int(self.rcon.lua("rcon.print(game.tick)"))

    def set_speed(self, x: float) -> None:
        self.rcon.lua(f"game.speed = {float(x)!r}")

    def wait_ticks(self, n: int, poll: float = 0.02, timeout: float | None = None) -> int:
        """Block until ``game.tick`` has advanced by ``n`` (game time, not wall time)."""
        return self.wait_until_tick(self.tick() + n, poll=poll, timeout=timeout)

    def wait_until_tick(self, target: int, poll: float = 0.02, timeout: float | None = None) -> int:
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            t = self.tick()
            if t >= target:
                return t
            if deadline is not None and time.monotonic() > deadline:
                raise ServerError(f"tick {t} did not reach {target} in time")
            if not self.running:
                raise ServerError("server died while waiting for ticks")
            time.sleep(poll)
