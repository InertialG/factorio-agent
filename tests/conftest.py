from pathlib import Path

import pytest

from fgen.data.loader import load_seed
from fgen.data.schema import GameData


@pytest.fixture(scope="session")
def gd() -> GameData:
    return load_seed()


@pytest.fixture(autouse=True)
def _library_dir(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch):
    """Commands under test write their blueprint library (plan-phase9 F1) to a fresh
    directory, never to the repository's ``blueprints/``."""
    lib = tmp_path_factory.mktemp("blueprints")
    monkeypatch.setenv("FGEN_LIBRARY", str(lib))
    monkeypatch.setenv("FGEN_SOLVE_CACHE", "")  # tests always solve (plan-phase14 §3.4)
    return lib


# ---- headless ----------------------------------------------------------------------
# Tests marked ``headless`` share one flat template save (created once per session) and
# get one server per test module; modules run one after another, so at most one server
# instance exists at any time.


SLOW_LIST = Path(__file__).with_name("slow.txt")


@pytest.hookimpl(tryfirst=True)  # before `-m` deselects
def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    from fgen.sim.server import binary_available

    lines = SLOW_LIST.read_text().splitlines() if SLOW_LIST.exists() else []
    slow = {ln.strip() for ln in lines if ln.strip() and not ln.startswith("#")}
    for item in items:
        if item.nodeid in slow:
            item.add_marker(pytest.mark.slow)
    if binary_available():
        return
    skip = pytest.mark.skip(reason="Factorio headless binary not found ($FACTORIO_DIR)")
    for item in items:
        if "headless" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(scope="session")
def headless_workdir(tmp_path_factory: pytest.TempPathFactory):
    return tmp_path_factory.mktemp("headless")


@pytest.fixture(scope="module")
def server(headless_workdir):
    from fgen.sim.server import HeadlessServer

    srv = HeadlessServer(workdir=headless_workdir)
    srv.start()
    try:
        yield srv
    finally:
        srv.stop()


@pytest.fixture(scope="module")
def ore_server(headless_workdir):
    """A normally generated map (``config/ore-map-gen-settings.json``), one per module."""
    from fgen.sim.server import HeadlessServer

    srv = HeadlessServer(workdir=headless_workdir, map_gen_settings="ore-map-gen-settings.json")
    srv.start()
    try:
        yield srv
    finally:
        srv.stop()
