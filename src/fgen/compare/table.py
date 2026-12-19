"""The comparison table: ``compare/<set>.jsonl`` (one row per member, member order)
and ``compare/<set>.md`` (the header with the machine state, the hard-metric table
with the winner and the chosen row marked, what changed since the previous table,
the finalists' measurements, every feasible member's render and contract).

The ``.md`` is for reading and choosing; the ``.jsonl`` is what a committed choice
points at (``blueprint_sha`` identifies the member's unit; ``fgen compare FILE --choose
NAME`` writes it into the variant file's ``chosen``). Both are generated; do not edit
them by hand. While a run is going, finished rows go to ``<set>.partial.jsonl``
(what ``--resume`` picks up after an interruption); the finished table replaces it.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fgen.compare.variants import VariantSet, dumps
from fgen.data.schema import GameData
from fgen.layout.render import LEGEND, TERRAIN_LEGEND
from fgen.solve.preset import PRESETS


def paths(vset: VariantSet, out_dir: str | Path) -> tuple[Path, Path, Path]:
    out = Path(out_dir)
    return out / f"{vset.name}.jsonl", out / f"{vset.name}.md", out / f"{vset.name}.partial.jsonl"


def load_rows(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def write_partial(vset: VariantSet, rows: list[dict[str, Any]], out_dir: str | Path) -> Path:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    _, _, part = paths(vset, out)
    part.write_text("".join(dumps(r, sort_keys=True) + "\n" for r in rows))
    return part


def diff(previous: list[dict[str, Any]], rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What changed against the previous table: members added and removed, status and
    solution (blueprint) changes, rank changes of feasible rows. Also marks each changed
    row's ``since_previous``."""
    old = {r["variant"]: r for r in previous}
    new = {r["variant"]: r for r in rows}
    out: list[dict[str, Any]] = []
    for r in rows:
        r.pop("since_previous", None)
        o = old.get(r["variant"])
        what: list[str] = []
        if o is None:
            what.append("new member")
        else:
            if o.get("status") != r.get("status"):
                what.append(f"status {o.get('status')} -> {r.get('status')}")
            elif o.get("blueprint_sha") != r.get("blueprint_sha"):
                what.append(f"solution {o.get('blueprint_sha')} -> {r.get('blueprint_sha')}")
            if o.get("rank") != r.get("rank") and (o.get("rank") or r.get("rank")):
                what.append(f"rank {o.get('rank') or '-'} -> {r.get('rank') or '-'}")
        if what:
            r["since_previous"] = "; ".join(what)
            out.append({"variant": r["variant"], "change": r["since_previous"]})
    for name in old:
        if name not in new:
            out.append({"variant": name, "change": "removed"})
    return out


def write(
    vset: VariantSet,
    rows: list[dict[str, Any]],
    meta: dict[str, Any],
    gd: GameData,
    out_dir: str | Path,
    previous: list[dict[str, Any]] | None = None,
) -> tuple[Path, Path]:
    """The finished table. ``previous`` (default: the table on disk) is what the
    "changes" section compares against; the partial file is removed."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    jsonl, md, part = paths(vset, out)
    if previous is None:
        previous = load_rows(jsonl)
    meta["changes"] = diff(previous, rows) if previous else None
    jsonl.write_text("".join(dumps(r, sort_keys=True) + "\n" for r in rows))
    _write_md(md, vset, rows, meta, gd)
    part.unlink(missing_ok=True)
    return jsonl, md


META = "<!-- fgen-compare-meta "


def _write_md(
    md: Path, vset: VariantSet, rows: list[dict[str, Any]], meta: dict[str, Any], gd: GameData
) -> None:
    # the run's meta rides along so `--choose` can re-render without re-running
    tail = META + dumps(meta, sort_keys=True) + " -->"
    md.write_text("\n".join([*render_md(vset, rows, meta, gd), tail]) + "\n")


def rerender(vset: VariantSet, gd: GameData, out_dir: str | Path) -> Path | None:
    """Re-render ``<set>.md`` from the table on disk (after ``--choose``); None when the
    table has no recorded meta."""
    jsonl, md, _ = paths(vset, out_dir)
    if not md.exists():
        return None
    lines = [ln for ln in md.read_text().splitlines() if ln.startswith(META)]
    if not lines:
        return None
    meta = json.loads(lines[-1][len(META) : -len(" -->")])
    _write_md(md, vset, load_rows(jsonl), meta, gd)
    return md


def _cells(*xs: Any) -> str:
    return "| " + " | ".join(str(x) for x in xs) + " |"


def _g(x: Any, fmt: str = "{:g}") -> str:
    return "-" if x is None else fmt.format(x)


FAILURE = {
    "time-box": "time box ran out",
    "wall-clock": "wall clock stopped a model",
    "proven": "no period exists in the bounds",
    "rejected": "rejected by the parameter / capacity checks",
    "contract": "contract unmet",
    "route": "could not route",
    # plan-phase9 F2: task-level constraints (member fields)
    "constraint": "a task constraint rules it out (decided before solving, or the minimum is "
    "proven)",
    "over-budget": "no period within the area budget in the time box (plan-phase10 10A: the "
    "budget bounds the solver's widths; before it, every period the box saw broke it); one "
    "is not ruled out",
}


def status_cell(r: dict[str, Any]) -> str:
    status = r.get("status") or "-"
    f = r.get("failure")
    if f:
        status += f" ({f['kind']})"
    if (r.get("period") or {}).get("wall_capped"):
        status += " (wall-capped)"  # may differ on a rerun (plan-phase9 C2)
    return status


def render_md(
    vset: VariantSet, rows: list[dict[str, Any]], meta: dict[str, Any], gd: GameData
) -> list[str]:
    asked = vset.asked_by
    resumed = meta.get("resumed") or 0
    head = [
        f"# compare: {vset.name}",
        "",
        f"Generated by `uv run --extra solver fgen compare {vset.source or vset.name}`; do not "
        f"edit by hand. Family `{vset.family}`, game data {gd.source} {gd.version}. "
        f"{meta.get('members')} members in {meta.get('procs')} process(es) on "
        f"{meta.get('nproc')} cores, 1-minute load {meta.get('load_before')} -> "
        f"{meta.get('load_after')}, {meta.get('wall_s')} s wall"
        + (f" ({resumed} rows resumed from an earlier run)" if resumed else "")
        + f". Rank: `{vset.rank}` "
        + (
            "(fewest seconds to the first period)."
            if vset.rank == "first"
            else "(the largest predicted product rate, then the `fewest` unit terms)."
            if vset.rank == "rate"
            else f"(the `{vset.rank}` unit preset's terms: the unit's machines, then the "
            "period terms times the period count for the direct chain)."
            if vset.rank not in PRESETS
            else f"(the `{vset.rank}` preset's terms over the family's metrics: the period "
            "metrics for the direct chain, area / poles / inserters otherwise)."
        ),
        "",
        "Costs: "
        + (
            "suggestions on (an infeasible member re-solves for them). "
            if meta.get("suggest")
            else "suggestions off (an infeasible member is not re-solved for a faster belt or a "
            "smaller target). "
        )
        + (
            "Shared memo: a member whose spec its worker already solved is `(memo)`, its wall "
            "seconds are not its cost."
            if meta.get("memo")
            else "Every member starts from an empty memo: each row's wall seconds are its own cost."
        ),
    ]
    if asked:
        head += [
            "",
            "Question: "
            + (asked.get("question") or "-")
            + f" (asked by {asked.get('who', '-')}, {asked.get('date', '-')}).",
        ]
    ch = vset.chosen
    by_name = {r["variant"]: r for r in rows}
    if ch:
        r = by_name.get(ch.get("variant"))
        now = (
            "not in this table"
            if r is None
            else (
                "same unit"
                if r.get("blueprint_sha") == ch.get("blueprint_sha")
                else f"**this table gives {r.get('blueprint_sha') or r.get('status')}**"
            )
        )
        head += [
            "",
            f"Chosen: **{ch.get('variant')}** (`{ch.get('blueprint_sha')}`, by "
            f"{ch.get('by', '-')}, {ch.get('date', '-')}): {now}.",
        ]
    base = ", ".join(f"{k}={v!r}" for k, v in sorted(vset.base.items()))
    head += ["", f"Base: `{base or '-'}`", ""]
    has_period = any(r.get("period") for r in rows)
    has_measured = any(r.get("measured") for r in rows)
    cols = ["rank", "variant", "status", "wall s"]
    chain = vset.family == "direct-chain"  # E1: which period type and level each unit used
    if chain:
        cols += ["type / level"]
    if has_period:
        cols += [
            "first feasible s",
            "solve s (proven)",
            "periods",
            "period WxH",
            "poles/ins/pipes",
            "cost",
            "kinds",
        ]
    cols += ["unit area", "machines", "predicted/s"]
    if has_measured:
        cols += ["measured/s"]
    lib = any("library" in r for r in rows)  # plan-phase9 F1: solutions kept per row
    if lib:
        cols += ["in library"]
    cols += ["blueprint", "reason / note"]
    lines = [*head, "## Members", "", _cells(*cols), _cells(*["---"] * len(cols))]
    for r in rows:
        rk = r.get("rank")
        mark = "**1**" if rk == 1 else (rk or "-")
        if ch and r["variant"] == ch.get("variant"):
            mark = f"{mark} (chosen)"
        wall = _g(r["wall_s"]) + (" (memo)" if r.get("memoised") else "")
        if r.get("resumed"):
            wall += " (resumed)"
        cells: list[Any] = [mark, r["variant"], status_cell(r), wall]
        per, pred = r.get("period") or {}, r.get("predicted") or {}
        if chain:
            cells.append(f"{per['type']} / {per.get('level')}" if per.get("type") else "-")
        if has_period:
            mt = per.get("metrics") or {}
            if per:
                cells += [
                    _g(per.get("first_feasible_s"), "{:.1f}"),
                    f"{_g(per.get('seconds'), '{:.1f}')} ({'yes' if per.get('proven') else 'no'})",
                    _g(per.get("periods")),
                    f"{per.get('width')}x{per.get('height')}",
                    f"{per.get('poles')}/{per.get('inserters')}/{per.get('pipes') or 0}",
                    _g(mt.get("cost_units")),
                    _g(mt.get("kinds")),
                ]
            else:
                cells += ["-"] * 7
        cells += [
            _g(pred.get("area")),
            _g(pred.get("machines")),
            _g(pred.get("throughput"), "{:.4g}"),
        ]
        if has_measured:
            m = r.get("measured") or {}
            cell = _g(m.get("measured_rate"), "{:.4g}")
            if m and m.get("blueprint_sha") != r.get("blueprint_sha"):
                cell += " (other unit)"
            cells.append(cell)
        if lib:
            cells.append(_g(r.get("library")))
        cells += [
            r.get("blueprint_sha") or "-",
            (r.get("reason") or r.get("note") or "")[:120],
        ]
        lines.append(_cells(*cells))
    lines += [""]
    if lib:
        lines += [
            "`in library`: distinct blueprints of the row (its unit, and for the direct chain "
            "every feasible period its solves saw, losing and cancelled portfolio members "
            "included) written to the blueprint library (`fgen blueprint ls`).",
            "",
        ]
    if any(r.get("memoised") for r in rows):
        lines += [
            "`(memo)`: the worker had already solved this member's spec for an earlier member; "
            "its wall seconds are not a measurement (the solver columns are the earlier "
            "solve's). Run without `--memo` (the default) or alone (`--only`) to time it.",
            "",
        ]
    inf = [r for r in rows if r.get("failure")]
    if inf:
        kinds = sorted({r["failure"]["kind"] for r in inf})
        lines += [
            "Failure kinds: " + "; ".join(f"`{k}` = {FAILURE.get(k, k)}" for k in kinds) + ".",
            "",
        ]
    w = meta.get("winner")
    if w:
        lines += [f"Winner by `{vset.rank}`: **{w}**.", ""]
    else:
        lines += ["No feasible member.", ""]
    lines += frontier_md(meta.get("frontier"))
    lines += max_rate_md(rows)
    lines += site_chains_md(rows)
    lines += failed_types_md(rows)
    if vset.library_rerank:
        lines += rerank_md(meta.get("library_rerank"), vset.rank)
    changes = meta.get("changes")
    if changes is not None:
        lines += ["## Changes since the previous table", ""]
        if changes:
            lines += [f"- `{c['variant']}`: {c['change']}" for c in changes]
        else:
            lines += ["None: same members, statuses, units and ranks."]
        lines.append("")
    meas = [r for r in rows if r.get("measured") or r.get("measure_error")]
    if meas:
        lines += [
            "## Finalists measured",
            "",
            "Measured in headless Factorio after every member was built (game time in ticks; "
            "rates are items per second of game time over the sampled window). The prediction "
            "is re-done under the force state the measurement ran with.",
            "",
            _cells(
                "variant", "rank", "measured/s", "predicted/s (runtime)", "window ticks", "unit"
            ),
            _cells(*["---"] * 6),
        ]
        for r in sorted(meas, key=lambda r: r.get("rank") or 1e9):
            m = r.get("measured") or {}
            same = (
                "same"
                if m.get("blueprint_sha") == r.get("blueprint_sha")
                else (f"other: {m.get('blueprint_sha')}")
            )
            lines.append(
                _cells(
                    r["variant"],
                    r.get("rank") or "-",
                    _g(m.get("measured_rate"), "{:.4g}"),
                    _g(m.get("predicted_throughput"), "{:.4g}"),
                    m.get("window_ticks") or "-",
                    same if m else r.get("measure_error", "-"),
                )
            )
        lines.append("")
    sug = [r for r in rows if r.get("status") == "infeasible" and r.get("suggestions")]
    if sug:
        lines += ["## Suggestions on infeasible members", ""]
        for r in sug:
            lines.append(f"- `{r['variant']}`: " + "; ".join(f"`{s}`" for s in r["suggestions"]))
        lines.append("")
    oks = [r for r in rows if r.get("render")]
    if oks:
        legend = LEGEND + "  u pipe-to-ground"
        if vset.family in ("mining", "site"):
            legend += "\n" + TERRAIN_LEGEND
        lines += ["## Units", "", legend, ""]
        for r in oks:
            lines += [
                f"### {r['variant']}" + (f" ({r['case']})" if r.get("case") else ""),
                "",
                "```",
                r["render"],
                *r.get("interfaces", []),
                "```",
                "",
            ]
    return lines


def frontier_md(fr: list[dict[str, Any]] | None) -> list[str]:
    """plan-phase9 F2: the rate sweep's largest feasible rate per constraint set."""
    if not fr:
        return []
    out = [
        "## Largest feasible rate",
        "",
        "Per group of members equal but for the rate (`target_rate`): the largest rate tried "
        "that has a unit. `exact`: every larger rate tried failed provably (constraint, "
        "proven, rejected); `lower bound`: a larger one failed for want of time or unproven; "
        "`largest tried`: nothing larger was tried. Only the rates tried are known.",
        "",
        _cells(
            "constraints",
            "tried",
            "feasible",
            "largest feasible",
            "variant",
            "predicted/s",
            "larger rates",
            "bound",
            "monotone",
        ),
        _cells(*["---"] * 9),
    ]
    for g in fr:
        above = ", ".join(f"{a['value']:g} ({a['kind'] or a['status']})" for a in g["above"])
        out.append(
            _cells(
                g["group"],
                " ".join(f"{x:g}" for x in g["tried"]),
                " ".join(f"{x:g}" for x in g["feasible"]) or "-",
                _g(g["max_feasible"]),
                g["variant"] or "-",
                _g(g["throughput"], "{:.4g}"),
                above or "-",
                g["bound"],
                "yes" if g["monotone"] else "**no**",
            )
        )
    return [*out, ""]


def max_rate_md(rows: list[dict[str, Any]]) -> list[str]:
    """plan-phase10 10A: the members with ``maximize_rate``: the candidate rates the
    limits allow, each try from the largest down, the rate found and its bound."""
    mrs = [r for r in rows if r.get("max_rate") or (r.get("params") or {}).get("maximize_rate")]
    if not mrs:
        return []
    out = [
        "## Maximized rate",
        "",
        "Members with `maximize_rate`: the candidate rates are every period type's capacity "
        "(k x its period's rate) within the member's limits, at or above its `target_rate`, "
        "from the data; they are generated from the largest down and the first unit is kept. "
        "`exact`: every larger candidate failed provably (constraint, proven, rejected); "
        "`lower bound`: one failed for want of time or unproven.",
        "",
        _cells("variant", "limits", "candidates", "tries (rate: status, wall s)", "rate", "bound"),
        _cells(*["---"] * 6),
    ]
    for r in mrs:
        mr = r.get("max_rate") or {}
        tries = "; ".join(
            f"{t['rate']:g}: {t.get('kind') or t['status']}, {t['wall_s']:g}"
            for t in mr.get("tried", [])
        )
        out.append(
            _cells(
                r["variant"],
                mr.get("limits") or "-",
                " ".join(f"{c:g}" for c in mr.get("candidates", [])) or "-",
                tries or (r.get("failure") or {}).get("kind") or "-",
                _g(mr.get("rate")),
                mr.get("bound") or "none feasible",
            )
        )
    return [*out, ""]


def failed_types_md(rows: list[dict[str, Any]]) -> list[str]:
    """plan-phase10 10G (B8): every infeasible member with several period types, one
    line per type: its full name, its kind and each level's kind (the row's reason
    strings them all together)."""
    have = [r for r in rows if (r.get("failure") or {}).get("types")]
    if not have:
        return []
    out = [
        "## Infeasible members by period type",
        "",
        "Each period type of an infeasible member and why it has no period (`time-box`: its "
        "members each used their whole `time_limit` deterministic box, nothing proven; "
        "`proven` / `constraint` / `rejected`: ruled out). The row's `reason` has the solver "
        "statistics.",
        "",
    ]
    for r in have:
        ts = r["failure"]["types"]
        counts: dict[str, int] = {}
        for t in ts:
            counts[t["kind"]] = counts.get(t["kind"], 0) + 1
        tally = ", ".join(f"{k} {n}" for k, n in sorted(counts.items(), key=lambda kv: -kv[1]))
        out.append(f"- `{r['variant']}`: {len(ts)} types: {tally}")
        for t in ts:
            lv = ", ".join(f"{k} {v}" for k, v in t["levels"].items())
            out.append(f"  - `{t['type']}`: {t['kind']}" + (f" ({lv})" if lv else ""))
    return [*out, ""]


def site_chains_md(rows: list[dict[str, Any]]) -> list[str]:
    """plan-phase10 10G (B4): the direct chains inside each feasible site row, with the
    rate each was solved at and its ``blueprint_sha`` (``fgen blueprint show SHA``)."""
    have = [r for r in rows if (r.get("site") or {}).get("chains")]
    if not have:
        return []
    out = [
        "## Chains inside each site",
        "",
        "Every direct chain a site row placed, solved at the rate the site asked of it (the "
        "product's chain at the row's rate x (1 + headroom), an intermediate's at its "
        "consumers' contracts); `blueprint` is the chain unit's own `blueprint_sha` (the "
        "blueprint library's key).",
        "",
        _cells(
            "variant", "unit", "recipe", "rate", "machine", "type / level", "machines", "blueprint"
        ),
        _cells(*["---"] * 8),
    ]
    for r in have:
        for c in r["site"]["chains"]:
            out.append(
                _cells(
                    r["variant"],
                    c.get("unit"),
                    c.get("recipe"),
                    _g(c.get("rate")),
                    c.get("machine") or "-",
                    f"{c.get('type')} / {c.get('level')}",
                    c.get("machines"),
                    f"`{c.get('blueprint_sha')}`",
                )
            )
    return [*out, ""]


def rerank_md(rows: list[dict[str, Any]] | None, how: str) -> list[str]:
    """plan-phase9 F2: per member, the library's earlier solutions of its question (its
    constraints, the set's rank, no solving) beside the member's re-solved unit, both
    keyed by the library's unit metrics; empty cells: not available (no library, no
    earlier solution, an infeasible row)."""
    out = [
        "## Re-rank old solutions vs re-solve",
        "",
        f"`old`: the best of the blueprint library's solutions of the same question from "
        f"before this run, filtered by the member's constraints and ranked by `{how}` over "
        "the library's unit metrics (`fgen blueprint rerank`, no solving); `re-solved`: this "
        "run's row, keyed the same way. `-`: nothing to show (no library, no earlier "
        "solution, or no row).",
        "",
        _cells(
            "variant",
            "old solutions",
            "excluded",
            "old best",
            "old key",
            "re-solved",
            "re-solved key",
            "verdict",
        ),
        _cells(*["---"] * 8),
    ]
    for r in rows or []:
        out.append(
            _cells(
                r["variant"],
                _g(r.get("old_n")),
                _g(r.get("excluded")),
                r.get("old_sha") or "-",
                _key(r.get("old_key")),
                r.get("new_sha") or "-",
                _key(r.get("new_key")),
                r.get("verdict") or "-",
            )
        )
    if not rows:
        out.append(_cells(*["-"] * 8))
    return [*out, ""]


def _key(k: list[Any] | None) -> str:
    if not k:
        return "-"
    return ", ".join("-" if v is None or v == float("inf") else f"{v:g}" for v in k)


__all__ = ["diff", "load_rows", "paths", "render_md", "write", "write_partial"]
