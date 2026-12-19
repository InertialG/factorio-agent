"""Plan-phase9 task B (rest): suggestions off, memo per member, resume, finals, the
mining and site families, table differences and `chosen` (no server)."""

from __future__ import annotations

import json
from contextlib import contextmanager
from pathlib import Path

import pytest

from fgen.cli import main
from fgen.compare import families as fams
from fgen.compare import runner, table
from fgen.compare.variants import VariantSet
from fgen.gen import direct_chain as dc
from fgen.gen.base import Infeasible
from fgen.geom.vec import Tile
from fgen.site import decide
from fgen.terrain import paint
from fgen.terrain.model import Terrain, load_terrain, patches, save_terrain

ROOT = Path(__file__).parent.parent


def _write(tmp_path: Path, d: dict) -> Path:
    p = tmp_path / f"{d['name']}.json"
    p.write_text(json.dumps(d))
    return p


def _rows(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]


SMELT = {
    "name": "rows",
    "family": "smelting",
    "base": {"target_rate": 7.5},
    "grid": {"furnace": ["stone-furnace", "steel-furnace"]},
    "asked_by": {"who": "test", "date": "2026-11-05", "question": "which furnace"},
}


# ---- suggestions -----------------------------------------------------------------------


def test_generate_without_suggestions_skips_the_resolves(gd, monkeypatch) -> None:
    """An infeasible chain re-solves for a faster belt and a smaller target only when
    asked: the comparison runner never asks (the first green table paid minutes)."""
    calls: list[object] = []

    def spy(p, gd):  # type: ignore[no-untyped-def]
        calls.append(p)
        return [{"belt": "fast-transport-belt"}]

    monkeypatch.setattr(dc, "_belt_suggestions", spy)
    p = dc.DirectChainParams(backend="exhaustive", target_rate=1000.0)
    with pytest.raises(Infeasible) as on:
        dc.generate(p, gd)
    assert len(calls) == 1 and "belt='fast-transport-belt'" in on.value.suggestions
    with pytest.raises(Infeasible) as off:
        dc.generate(p, gd, suggest=False)
    assert len(calls) == 1  # not called again
    assert off.value.reason == on.value.reason
    assert not any("belt=" in s or "target_rate=" in s for s in off.value.suggestions)


def test_runner_rows_say_why_a_member_failed(gd, tmp_path: Path, monkeypatch) -> None:
    called: list[bool] = []
    monkeypatch.setattr(dc, "_belt_suggestions", lambda p, gd: called.append(True) or [])
    vs = VariantSet.load(
        _write(
            tmp_path,
            {
                "name": "x",
                "family": "direct-chain",
                "base": {"backend": "exhaustive"},
                "variants": [
                    {"name": "too-fast", "params": {"target_rate": 1000.0}},
                    {"name": "bad", "params": {"machine": "stone-furnace"}},
                ],
            },
        )
    )
    rows, meta = runner.run(gd, vs)
    assert not called and meta["suggest"] is False
    by = {r["variant"]: r for r in rows}
    assert by["too-fast"]["status"] == "infeasible" and by["too-fast"]["suggest"] is False
    assert by["too-fast"]["failure"]["kind"] == "rejected"  # capacity checks, no solve
    md = "\n".join(table.render_md(vs, rows, meta, gd))
    assert "infeasible (rejected)" in md and "Failure kinds:" in md
    assert "suggestions off" in md


@pytest.mark.parametrize(
    ("kind", "reason", "want", "parts"),
    [
        (
            "Infeasible",
            "1:2 x1: solver found no 3-machine period (timed out; 54.02 s (unproven); nodes: "
            "cp_branches 15403, cp_wall_capped 0; pruned: ) | lane: solver found no 9-machine "
            "period (no period within the search bounds; 3.1 s (proven); nodes: ; pruned: )",
            "time-box",
            ["time-box", "proven"],
        ),
        (
            "Infeasible",
            "a x1: solver found no 3-machine period (timed out; 9 s (unproven); nodes: "
            "cp_wall_capped 2; pruned: )",
            "wall-clock",
            ["wall-clock"],
        ),
        (
            "Infeasible",
            "a: solver found no 3-machine period (no period within the search bounds; 1 s)",
            "proven",
            ["proven"],
        ),
        ("Infeasible", "stone-furnace is not an assembling machine", "rejected", ["rejected"]),
        ("ContractUnmet", "iron-row#0 MinRate(5.5)", "contract", ["contract"]),
        ("RouteError", "no route", "route", ["route"]),
    ],
)
def test_classify(kind: str, reason: str, want: str, parts: list[str]) -> None:
    got = runner.classify(kind, reason)
    assert got["kind"] == want and got["parts"] == parts


# ---- memo ------------------------------------------------------------------------------


def test_every_member_starts_from_an_empty_memo(gd, tmp_path: Path) -> None:
    vs = VariantSet.load(_write(tmp_path, SMELT))
    m = vs.members()[0]
    dc._SOLVED[("sentinel",)] = None  # type: ignore[assignment]
    runner.build_row(gd, vs, m, memo=True)
    assert ("sentinel",) in dc._SOLVED
    runner.build_row(gd, vs, m)
    assert ("sentinel",) not in dc._SOLVED


# ---- resume ----------------------------------------------------------------------------


def test_resume_skips_rows_with_the_same_name_and_params(gd, tmp_path: Path, monkeypatch) -> None:
    vs = VariantSet.load(_write(tmp_path, SMELT))
    rows, _ = runner.run(gd, vs)
    fam = fams.registry()["smelting"]

    def boom(*a, **k):  # type: ignore[no-untyped-def]
        raise AssertionError("resumed members must not be built")

    monkeypatch.setattr(type(fam), "build", boom)
    again, meta = runner.run(gd, vs, previous=rows)
    assert meta["resumed"] == 2 and all(r["resumed"] for r in again)
    assert [r["blueprint_sha"] for r in again] == [r["blueprint_sha"] for r in rows]
    # a changed parameter is a new row, even under the same name
    d = {**SMELT, "base": {"target_rate": 5.0}}
    vs2 = VariantSet.load(_write(tmp_path, d))
    monkeypatch.undo()
    fresh, meta2 = runner.run(gd, vs2, previous=rows)
    assert meta2["resumed"] == 0 and not any(r.get("resumed") for r in fresh)


def test_cli_resume_picks_up_an_interrupted_run(gd, tmp_path: Path, monkeypatch) -> None:
    p = _write(tmp_path, SMELT)
    out = tmp_path / "out"
    fam = fams.registry()["smelting"]
    real = type(fam).build
    seen: list[str] = []

    def flaky(self, params, inputs, gd, *, suggest):  # type: ignore[no-untyped-def]
        seen.append(params.furnace)
        if params.furnace == "steel-furnace":
            raise KeyboardInterrupt  # the machine was needed for something else
        return real(self, params, inputs, gd, suggest=suggest)

    monkeypatch.setattr(type(fam), "build", flaky)
    with pytest.raises(KeyboardInterrupt):
        main(["compare", str(p), "--procs", "1", "--out-dir", str(out)])
    part = out / "rows.partial.jsonl"
    assert [r["variant"] for r in _rows(part)] == ["furnace=stone-furnace"]
    assert not (out / "rows.jsonl").exists()
    monkeypatch.setattr(type(fam), "build", real)
    seen.clear()
    assert main(["compare", str(p), "--procs", "1", "--out-dir", str(out), "--resume"]) == 0
    rows = _rows(out / "rows.jsonl")
    assert [r["variant"] for r in rows] == ["furnace=stone-furnace", "furnace=steel-furnace"]
    assert rows[0]["resumed"] is True and not rows[1].get("resumed")
    assert not part.exists()
    assert "(resumed)" in (out / "rows.md").read_text()


# ---- table differences and chosen --------------------------------------------------------


def test_diff_shows_added_removed_and_changed_solutions() -> None:
    old = [
        {"variant": "a", "status": "ok", "blueprint_sha": "1", "rank": 1},
        {"variant": "b", "status": "ok", "blueprint_sha": "2", "rank": 2},
        {"variant": "gone", "status": "ok", "blueprint_sha": "3", "rank": 3},
    ]
    new = [
        {"variant": "a", "status": "ok", "blueprint_sha": "1", "rank": 1},
        {"variant": "b", "status": "ok", "blueprint_sha": "9", "rank": 2},
        {"variant": "c", "status": "infeasible"},
    ]
    ch = {c["variant"]: c["change"] for c in table.diff(old, new)}
    assert ch == {"b": "solution 2 -> 9", "c": "new member", "gone": "removed"}
    assert "since_previous" not in new[0] and new[1]["since_previous"] == "solution 2 -> 9"


def test_cli_table_changes_and_choose(gd, tmp_path: Path) -> None:
    p = _write(tmp_path, SMELT)
    out = tmp_path / "out"
    assert main(["compare", str(p), "--procs", "1", "--out-dir", str(out)]) == 0
    md = (out / "rows.md").read_text()
    assert "Changes since the previous table" not in md  # nothing to compare with
    # add a member and rerun: the table says what changed
    d = {**SMELT, "grid": {"furnace": ["stone-furnace", "steel-furnace", "electric-furnace"]}}
    p.write_text(json.dumps(d))
    assert main(["compare", str(p), "--procs", "1", "--out-dir", str(out)]) == 0
    md = (out / "rows.md").read_text()
    assert "## Changes since the previous table" in md
    assert "`furnace=electric-furnace`: new member" in md
    # choose a row: the variant file records it with the question, the md marks it
    rows = {r["variant"]: r for r in _rows(out / "rows.jsonl")}
    pick = "furnace=steel-furnace"
    argv = ["compare", str(p), "--out-dir", str(out), "--choose", pick, "--by", "test"]
    assert main(argv) == 0
    ch = json.loads(p.read_text())["chosen"]
    assert ch["variant"] == pick and ch["blueprint_sha"] == rows[pick]["blueprint_sha"]
    assert ch["question"] == "which furnace" and ch["by"] == "test"
    assert ch["table"].endswith("rows.jsonl")
    vs = VariantSet.load(p)
    assert vs.chosen["variant"] == pick  # round-trips
    md = (out / "rows.md").read_text()
    assert "(chosen)" in md and f"Chosen: **{pick}**" in md and "same unit" in md
    assert main(["compare", str(p), "--out-dir", str(out), "--choose", "nope"]) == 1


# ---- finals ----------------------------------------------------------------------------


def _fake_measure(log: list[str]):  # type: ignore[no-untyped-def]
    @contextmanager
    def cm():  # type: ignore[no-untyped-def]
        log.append("server up")

        def measure(m, b):  # type: ignore[no-untyped-def]
            log.append(m.name)
            return {"throughput": 7.25, "window_ticks": [3600, 7200], "runtime": None}

        yield measure
        log.append("server down")

    return cm


def test_measure_finalists_measures_the_top_k_once(gd, tmp_path: Path) -> None:
    vs = VariantSet.load(_write(tmp_path, SMELT))
    rows, _ = runner.run(gd, vs)
    log: list[str] = []
    names = runner.measure_finalists(gd, vs, rows, 1, _fake_measure(log))
    best = next(r for r in rows if r["rank"] == 1)
    assert names == [best["variant"]] and log == ["server up", best["variant"], "server down"]
    m = best["measured"]
    assert m["blueprint_sha"] == best["blueprint_sha"] and m["measured_rate"] == 7.25
    assert all(not r.get("measured") for r in rows if r is not best)
    # a measurement of the same unit is kept: no server at all the second time
    log.clear()
    assert runner.measure_finalists(gd, vs, rows, 1, _fake_measure(log)) == [] and log == []
    # and carried into a regenerated table while the blueprint is unchanged
    fresh, _ = runner.run(gd, vs)
    assert runner.carry_measured(fresh, rows) == 1


def test_cli_measure_builds_everything_before_the_server(gd, tmp_path: Path, monkeypatch) -> None:
    """``--measure TOP_K`` up to the server: every member is built, the finalists are
    rebuilt and checked, then the (here faked) server measures them."""
    import fgen.cli as cli

    log: list[str] = []
    monkeypatch.setattr(cli, "_compare_measurer", lambda args, gd, vset: _fake_measure(log)())
    p = _write(tmp_path, SMELT)
    out = tmp_path / "out"
    assert main(["compare", str(p), "--procs", "2", "--out-dir", str(out), "--measure", "2"]) == 0
    assert log[0] == "server up" and log[-1] == "server down" and len(log) == 4
    rows = _rows(out / "rows.jsonl")
    assert all(r["measured"]["blueprint_sha"] == r["blueprint_sha"] for r in rows)
    md = (out / "rows.md").read_text()
    assert "## Finalists measured" in md and "measured/s" in md


# ---- families: mining ------------------------------------------------------------------


def test_terrain_snapshot_round_trips(tmp_path: Path) -> None:
    res = paint.to_resources(paint.rectangle(3, 4, 6, 5, 1234), "iron-ore")
    t = Terrain.from_resources(res, margin=4, water=[Tile(0, 0)], blocked=[Tile(1, 0)])
    t = Terrain(t.buildable, t.resources, t.water, frozenset({Tile(2, 2)}))
    for name in ("t.json", "t.json.gz"):
        save_terrain(t, tmp_path / name)
        assert load_terrain(tmp_path / name) == t
    empty = Terrain(frozenset())
    save_terrain(empty, tmp_path / "e.json")
    assert load_terrain(tmp_path / "e.json") == empty


def test_mining_family_on_a_snapshot_file_and_a_painted_case(gd, tmp_path: Path) -> None:
    """The mining family takes a terrain (snapshot file or ``painted:<case>``) and a patch
    (``decide.patch_id``); the same patch gives the same unit either way."""
    from fgen.gen import mining_sweep as ms

    case = next(c for c in ms.CASES if c.name == "rect-1belt")
    patch, terrain = ms.case_terrain(case)
    snap = tmp_path / "snap.json.gz"
    save_terrain(terrain, snap)
    pid = decide.patch_id(patch)
    d = {
        "name": "mine",
        "family": "mining",
        "base": {"max_belts": 1},
        "variants": [
            {"name": "painted", "params": {"terrain": "painted:rect-1belt"}},
            {"name": "file", "params": {"terrain": str(snap), "patch": pid}},
            {"name": "file-default", "params": {"terrain": str(snap)}},
            {"name": "wrong-patch", "params": {"terrain": str(snap), "patch": "iron-ore@(0,0)"}},
        ],
    }
    vs = VariantSet.load(_write(tmp_path, d))
    assert vs.members()[1].inputs == {"terrain": str(snap), "patch": pid}
    rows, meta = runner.run(gd, vs)
    by = {r["variant"]: r for r in rows}
    assert by["painted"]["status"] == by["file"]["status"] == "ok"
    assert by["painted"]["blueprint_sha"] == by["file"]["blueprint_sha"]
    assert by["file"]["patch"]["id"] == pid and by["file"]["inputs"]["patch"] == pid
    assert by["file"]["predicted"]["machines"] > 0 and by["file"]["predicted"]["throughput"] > 0
    assert by["file-default"]["status"] == "ok"
    assert by["wrong-patch"]["status"] == "error" and "no candidate" in by["wrong-patch"]["reason"]
    assert meta["winner"] in by
    # the shipped smoke set
    vs = VariantSet.load(ROOT / "config" / "variants" / "mining-smoke.json")
    rows, meta = runner.run(gd, vs)
    assert all(r["status"] == "ok" for r in rows) and meta["winner"]


def test_inputs_are_not_parameters(tmp_path: Path) -> None:
    d = {"name": "x", "family": "mining", "variants": [{"name": "a", "params": {"terain": "x"}}]}
    with pytest.raises(ValueError, match="inputs"):
        VariantSet.load(_write(tmp_path, d))


# ---- families: site --------------------------------------------------------------------


def _two_iron_terrain() -> Terrain:
    res = {}
    res.update(paint.to_resources(paint.rectangle(0, 0, 20, 16, 3000), "iron-ore"))
    res.update(paint.to_resources(paint.rectangle(60, 10, 16, 16, 3000), "copper-ore"))
    res.update(paint.to_resources(paint.rectangle(-20, 60, 20, 16, 3000), "iron-ore"))
    return Terrain.from_resources(res, margin=50)


@pytest.mark.skipif(
    not __import__("fgen.solve.cpsat", fromlist=["available"]).available(),
    reason="needs OR-Tools (uv run --extra solver)",
)
def test_site_family_answer_files_by_chain_params(gd, tmp_path: Path) -> None:
    """A site comparison in one table: two answer files (default, the far iron patch) x
    two chain parameter sets, planned and routed offline on a snapshot file; case names
    keep the ``@<answer>`` suffix of ``fgen sweep site``."""
    terrain = _two_iron_terrain()
    snap = tmp_path / "snap.json"
    save_terrain(terrain, snap)
    _near, far = sorted(patches(terrain, "iron-ore"), key=lambda p: p.bounds[0].y)
    answer = tmp_path / "far.json"
    answer.write_text(json.dumps({"name": "far", "patches": {"iron-ore": decide.patch_id(far)}}))
    chain = {"recipe": "automation-science-pack", "time_limit": 5}
    d = {
        "name": "red-site",
        "family": "site",
        "base": {
            "terrain": str(snap),
            "product": "automation-science-pack",
            "rate": 1.0,
            "resources": ["iron-ore", "copper-ore"],
            "window_s": 300,
        },
        "grid": {
            "decisions": [
                {"name": "default", "value": None},
                {"name": "far", "value": str(answer)},
            ],
            "chains": [
                {"name": "small", "value": {"automation-science-pack": chain}},
                {
                    "name": "medium",
                    "value": {"automation-science-pack": {**chain, "pole": "medium-electric-pole"}},
                },
            ],
        },
    }
    vs = VariantSet.load(_write(tmp_path, d))
    names = [m.name for m in vs.members()]
    assert names == [
        "chains=small;decisions=default",
        "chains=small;decisions=far",
        "chains=medium;decisions=default",
        "chains=medium;decisions=far",
    ]
    rows, meta = runner.run(gd, vs, procs=2)
    by = {r["variant"]: r for r in rows}
    assert all(r["status"] == "ok" for r in rows), [r.get("reason") for r in rows]
    assert by["chains=small;decisions=default"]["case"] == "red-science-1"
    assert by["chains=small;decisions=far"]["case"] == "red-science-1@far"
    # the answer moved the iron mine: another site
    a, b = by["chains=small;decisions=default"], by["chains=small;decisions=far"]
    assert a["blueprint_sha"] != b["blueprint_sha"]
    assert a["site"]["anchors"]["iron-mine"] != b["site"]["anchors"]["iron-mine"] or (
        a["render"] != b["render"]
    )
    for r in rows:
        assert r["predicted"]["throughput"] == pytest.approx(1.0)
        assert r["site"]["warnings"] == [] and r["key"][0] == r["predicted"]["area"]
    assert meta["winner"] in by
    md = "\n".join(table.render_md(vs, rows, meta, gd))
    assert "(red-science-1@far)" in md
    # 10G B4: every chain inside the site, with its own blueprint sha
    for r in rows:
        (c,) = r["site"]["chains"]
        assert c["unit"] == "science" and c["recipe"] == "automation-science-pack"
        assert c["rate"] == pytest.approx(1.0) and len(c["blueprint_sha"]) == 16
        assert c["type"] and c["machines"] > 0
    assert "## Chains inside each site" in md
    assert f"`{a['site']['chains'][0]['blueprint_sha']}`" in md


def test_shipped_site_set_loads_without_its_snapshot() -> None:
    vs = VariantSet.load(ROOT / "config" / "variants" / "green-site.json")
    ms = vs.members()
    assert len(ms) == 4 and all(isinstance(m.params, fams.SiteParams) for m in ms)
    assert {m.inputs.get("decisions") for m in ms} == {None, "config/decisions/haiku-green.json"}
    assert all(m.params.resources == ("iron-ore", "copper-ore") for m in ms)


def test_portfolio_cores_share_the_machine():
    from fgen.compare.runner import portfolio_cores
    from fgen.gen import portfolio

    assert portfolio_cores(4, nproc=16) == 4
    assert portfolio_cores(2, nproc=4) == 2
    assert portfolio_cores(8, nproc=4) == 1
    # a member's slots x members never exceed the machine's cores / cores-per-model
    assert portfolio.slots(portfolio_cores(4, nproc=16)) * 4 <= portfolio.slots(16)


def _strict(text: str) -> object:
    def bad(c: str) -> None:
        raise ValueError(f"non-standard JSON constant {c}")

    return json.loads(text, parse_constant=bad)


def test_choose_writes_standard_json(gd, tmp_path: Path) -> None:
    """plan-phase10 10E (9-blind A8): a row without a cost term has ``inf`` in its key;
    ``--choose`` and the table wrote it as ``Infinity`` (not JSON). Now ``null``, and an
    old file with ``Infinity`` still loads and is written back standard."""
    p = _write(tmp_path, SMELT)
    out = tmp_path / "out"
    assert main(["compare", str(p), "--procs", "1", "--out-dir", str(out)]) == 0
    jsonl = out / "rows.jsonl"
    rows = _rows(jsonl)
    pick = rows[0]["variant"]
    rows[0]["key"] = [rows[0]["key"][0], float("inf")]  # an old table (site rows)
    jsonl.write_text("".join(json.dumps(r) + "\n" for r in rows))
    assert "Infinity" in jsonl.read_text()
    assert main(["compare", str(p), "--out-dir", str(out), "--choose", pick, "--by", "t"]) == 0
    ch = _strict(p.read_text())["chosen"]
    assert ch["key"][-1] is None and ch["key"][0] == rows[0]["key"][0]
    # an old variant file with Infinity in chosen loads and saves standard
    old = json.loads(p.read_text())
    old["chosen"]["key"] = [1, float("inf")]
    p.write_text(json.dumps(old))
    vs = VariantSet.load(p)
    vs.save()
    assert _strict(p.read_text())["chosen"]["key"] == [1, None]
    # the table writer: a row key with inf is written as null
    table.write(vs, [{**rows[0], "key": [1, float("inf")]}], {}, gd, out, previous=[])
    assert _strict(jsonl.read_text().splitlines()[0])["key"] == [1, None]
