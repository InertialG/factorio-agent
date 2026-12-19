"""Plan-phase9 task B: ``fgen compare --measure TOP_K`` against headless Factorio (own
module: one server at a time). The flat-map families only; the site family's finals
need the ore map (``fgen compare config/variants/green-site.json --measure K`` in the
main session, see docs/experiments/9-compare.md)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fgen.cli import main

pytestmark = pytest.mark.headless

ROOT = Path(__file__).parent.parent


def test_compare_measures_the_best_member(server, gd, tmp_path: Path) -> None:
    """The smoke set's proven 19x7 circuit chain is the compact winner; measured through
    the attached server it makes its target (game time in ticks)."""
    out = tmp_path / "out"
    argv = [
        "compare",
        str(ROOT / "config" / "variants" / "circuit-smoke.json"),
        "--procs",
        "1",
        "--only",
        "solver,baseline",
        "--measure",
        "1",
        "--attach",
        str(server.port),
        "--password",
        server.password,
        "--out-dir",
        str(out),
    ]
    assert main(argv) == 0
    rows = {
        r["variant"]: r
        for r in (json.loads(x) for x in (out / "circuit-smoke.jsonl").read_text().splitlines())
    }
    best = next(r for r in rows.values() if r.get("rank") == 1)
    m = best["measured"]
    assert m["blueprint_sha"] == best["blueprint_sha"]
    assert m["window_ticks"][1] > m["window_ticks"][0]
    target = best["params"]["target_rate"]
    assert m["measured_rate"] == pytest.approx(target, rel=0.05)
    assert all(not r.get("measured") for r in rows.values() if r is not best)
    assert "## Finalists measured" in (out / "circuit-smoke.md").read_text()


def test_compare_measures_a_painted_mine(server, gd, tmp_path: Path) -> None:
    out = tmp_path / "out"
    argv = [
        "compare",
        str(ROOT / "config" / "variants" / "mining-smoke.json"),
        "--procs",
        "1",
        "--only",
        "axis=x;flow=+;pole=medium-electric-pole",
        "--measure",
        "1",
        "--attach",
        str(server.port),
        "--password",
        server.password,
        "--out-dir",
        str(out),
    ]
    assert main(argv) == 0
    (row,) = [json.loads(x) for x in (out / "mining-smoke.jsonl").read_text().splitlines()]
    m = row["measured"]
    assert m["blueprint_sha"] == row["blueprint_sha"]
    assert m["within_tolerance"], m
