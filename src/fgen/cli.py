"""Command line entry point: ``uv run fgen <cmd>`` (plan §4.8)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from fgen.blueprint import codec
from fgen.blueprint.export import unit_to_blueprint
from fgen.blueprint.import_ import blueprint_to_layout
from fgen.data.loader import load_dump, load_seed
from fgen.data.schema import GameData
from fgen.gen import throughput as tp
from fgen.gen.base import Infeasible
from fgen.gen.smelting_row import SmeltingRowParams, generate
from fgen.gen.sweep import describe, write_characterization
from fgen.layout.render import LEGEND, to_ascii
from fgen.layout.validate import validate


def _read_bp_arg(arg: str) -> str:
    p = Path(arg)
    if len(arg) < 4096 and p.exists():
        return p.read_text().strip()
    return arg.strip()


def _gd(args: argparse.Namespace) -> GameData:
    return load_dump(args.data) if getattr(args, "data", None) else load_seed()


def cmd_decode(args: argparse.Namespace) -> int:
    print(json.dumps(codec.decode(_read_bp_arg(args.blueprint)), indent=2, ensure_ascii=False))
    return 0


def cmd_encode(args: argparse.Namespace) -> int:
    print(codec.encode(json.loads(Path(args.json_file).read_text())))
    return 0


def cmd_render(args: argparse.Namespace) -> int:
    gd = _gd(args)
    layout = blueprint_to_layout(codec.decode(_read_bp_arg(args.blueprint)))
    print(to_ascii(layout, gd, rulers=args.rulers))
    print(LEGEND)
    return 0


def _picture_of(arg: str) -> Any:
    """A blueprint string, a file holding one, a blueprint JSON file, or a judge
    submission JSON (``entities`` with ``position: [x, y]``, ``inputs``/``outputs``)."""
    from fgen.layout.scene import Picture, picture_from_submission

    text = _read_bp_arg(arg)
    if text.startswith("{"):
        d = json.loads(text)
        ents = d.get("entities") or []
        if ents and isinstance(ents[0].get("position"), list):
            return picture_from_submission(d)
        return Picture(blueprint_to_layout(d))
    return Picture(blueprint_to_layout(codec.decode(text)))


def cmd_draw(args: argparse.Namespace) -> int:
    from fgen.layout.svg import to_html, to_svg

    gd = _gd(args)
    panels = []
    notes = {}
    for arg in args.inputs:
        pic = _picture_of(arg)
        name = Path(arg).name if len(arg) < 4096 and Path(arg).exists() else "blueprint"
        if args.check:
            ports = {q.tile for q in pic.ports}
            # a belt that ends at inserters is legal in game; not worth a red mark
            vs = [
                v
                for v in validate(pic.layout, gd, belt_terminals=ports)
                if v.code != "belt.discontinuous"
            ]
            for v in vs:
                for t in v.tiles:
                    pic.marks[t] = (pic.marks.get(t, "") + f"{v.code}: {v.message}\n").strip()
            notes[name] = f"validate: {len(vs)} violation(s)" + (
                " — " + "; ".join(sorted({v.code for v in vs})) if vs else ""
            )
        panels.append((name, pic))
    out = Path(args.out)
    if args.numbers:
        from fgen.layout.view import to_view_html

        if len(panels) != 1 or out.suffix not in (".html", ".png"):
            print("--numbers takes one input and an .html or .png output", file=sys.stderr)
            return 2
        data = json.loads(Path(args.numbers).read_text())
        if out.suffix == ".png":  # a still of the page: gauge, first scenario's frames
            try:
                from fgen.layout import raster
            except ImportError:
                print("PNG needs Pillow: uv run --extra draw fgen draw ...", file=sys.stderr)
                return 2
            raster.to_view_png(panels[0][1], gd, data, out)
        else:
            out.write_text(to_view_html(panels[0][1], gd, data, name=panels[0][0]))
        print(out)
        return 0
    if out.suffix in (".png", ".gif"):
        try:
            from fgen.layout import raster
        except ImportError:
            print("PNG/GIF need Pillow: uv run --extra draw fgen draw ...", file=sys.stderr)
            return 2
        if out.suffix == ".png":
            raster.to_png(panels, gd, out)
        else:
            raster.to_gif(panels, gd, out, seconds=args.seconds)
    elif out.suffix == ".svg":
        if len(panels) != 1:
            print("an .svg output takes one input; use .html for several", file=sys.stderr)
            return 2
        out.write_text(to_svg(panels[0][1], gd))
    else:
        out.write_text(to_html(panels, gd, title=args.title or out.stem, notes=notes))
    print(out)
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    gd = _gd(args)
    layout = blueprint_to_layout(codec.decode(_read_bp_arg(args.blueprint)))
    vs = validate(layout, gd)
    for v in vs:
        tiles = " ".join(f"({t.x},{t.y})" for t in sorted(v.tiles)[:6])
        print(f"{v.code}: {v.message} {tiles}".rstrip())
    print(f"{len(vs)} violation(s)")
    return 1 if vs else 0


def _smelting_params(args: argparse.Namespace) -> SmeltingRowParams:
    d = SmeltingRowParams()
    return SmeltingRowParams(
        recipe=args.recipe or d.recipe,
        furnace=args.furnace,
        target_rate=args.rate if args.rate is not None else d.target_rate,
        belt=args.belt or d.belt,
        inserter=args.inserter or d.inserter,
        pole=args.pole or d.pole,
        sides=args.sides,
        fuel_lane=not args.no_fuel_lane,
        fuel=args.fuel,
    )


def _mining_params(args: argparse.Namespace):  # -> (Case, MiningPatchParams)
    from dataclasses import replace

    from fgen.gen.mining_sweep import CASES

    case = next((c for c in CASES if c.name == args.case), None)
    if case is None:
        raise ValueError(f"unknown case {args.case!r}; one of {[c.name for c in CASES]}")
    over = {
        k: v
        for k, v in {
            "resource": args.resource,
            "drill": args.drill,
            "belt": args.belt,
            "pole": args.pole,
            "axis": args.axis,
            "flow": args.flow,
            "max_belts": args.max_belts,
            "min_ore_tiles_per_drill": args.min_ore,
        }.items()
        if v is not None
    }
    return case, replace(case.params, **over)


def cmd_gen_mining(args: argparse.Namespace) -> int:
    from fgen.gen.mining_patch import generate as generate_mining
    from fgen.gen.mining_patch import render
    from fgen.gen.mining_sweep import case_terrain
    from fgen.gen.sweep import format_interface
    from fgen.layout.render import TERRAIN_LEGEND

    gd = _gd(args)
    if args.simulate:
        print(
            "--simulate: mining units are measured by `fgen sweep mining --measure`",
            file=sys.stderr,
        )
        return 1
    case, params = _mining_params(args)
    patch, terrain = case_terrain(case)
    try:
        unit = generate_mining(params, gd, patch, terrain)
    except Infeasible as exc:
        print(f"infeasible: {exc.reason}", file=sys.stderr)
        for s in exc.suggestions:
            print(f"  try: {s}", file=sys.stderr)
        return 2
    m = unit.meta
    if args.json:
        meta = {k: v for k, v in m.items() if k != "dropped_drills"}
        print(json.dumps(meta, default=str, indent=2))
    else:
        print(f"{case.shape.describe()}: {patch.describe()}")
        print(render(unit, gd, terrain))
        print(LEGEND)
        print(TERRAIN_LEGEND)
        print("interfaces:")
        for i in unit.interfaces:
            print("  " + format_interface(i).replace("\n", "\n  "))
        a = m["anchor"]
        hours = a["est_depletion_s"] / 3600
        print(
            f"drills {a['drills']} x {m['drill_rate']:g}/s = {a['rate']:g}/s, poles {m['poles']}, "
            f"dropped {m['dropped_by_reason'] or '-'}, depletion ~{hours:.1f} h"
        )
        for s in m["suggestions"]:
            print(f"  suggestion: {s}")
        print()
    print(codec.encode(unit_to_blueprint(unit, gd, label=f"mining {case.name}")))
    return 0


def cmd_gen_direct_chain(args: argparse.Namespace) -> int:
    from fgen.gen.direct_chain import DirectChainParams
    from fgen.gen.direct_chain import generate as generate_chain
    from fgen.gen.direct_chain import predict as predict_chain
    from fgen.gen.sweep import format_interface

    gd = _gd(args)
    d = DirectChainParams()
    params = DirectChainParams(
        recipe=args.recipe or d.recipe,
        target_rate=args.rate if args.rate is not None else d.target_rate,
        machine=args.machine,
        inserter=args.inserter or d.inserter,
        belt=args.belt or d.belt,
        pole=args.pole or d.pole,
        layout=args.layout,
        time_limit=args.time_limit,
        extra_inserters=tuple(x for x in (args.extra_inserters or "").split(",") if x),
        backend=args.backend or d.backend,
        mirror=args.mirror,
        preset=args.preset,
        prove=args.prove,
        palette=args.palette,
        exclude=tuple(x for x in (args.exclude or "").split(",") if x),
    )
    try:
        unit = generate_chain(params, gd)
    except Infeasible as exc:
        print(f"infeasible: {exc.reason}", file=sys.stderr)
        for s in exc.suggestions:
            print(f"  try: {s}", file=sys.stderr)
        return 2
    pred = predict_chain(unit, gd)
    per = unit.meta["period"]
    if args.json:
        print(json.dumps({"predict": pred, "period": per}, default=str, indent=2))
    else:
        print(to_ascii(unit.layout, gd, rulers=True))
        print()
        print("interfaces:")
        for i in unit.interfaces:
            print("  " + format_interface(i).replace("\n", "\n  "))
        ratio = ":".join(map(str, unit.meta["ratio"]))
        print(
            f"period {per['width']}x{per['height']} ({per['layout']}, {ratio} "
            f"{' : '.join(unit.meta['stages'])}) x {unit.meta['periods']}; "
            f"{pred['machines']} machines, {pred['width']}x{pred['height']} = {pred['area']} "
            f"tiles, {pred['throughput']:g}/s (target {params.target_rate:g})"
        )
        if per["layout"] == "solver":
            proof = "proven" if per["proven"] else "not proven (time box)"
            print(
                f"solver: {per['seconds']:.2f} s, {proof}, phases {per['phases']}, preset "
                f"{per['preset']} {per['metrics']}, entities {per['entities']}"
            )
        print(LEGEND)
        print()
    label = f"direct-chain {params.recipe} {params.target_rate:g}/s"
    print(codec.encode(unit_to_blueprint(unit, gd, label=label)))
    if args.simulate:
        from fgen.gen.direct_chain_sweep import warmup_s

        _simulate(args, gd, unit, pred, lambda u: warmup_s(u, gd, args.warmup))
    return 0


def _simulate(args: argparse.Namespace, gd: GameData, unit: Any, pred: dict, warmup: Any) -> None:
    """``--simulate``: measure the unit in a headless server (README: when to)."""
    from fgen.data.runtime import RuntimeState
    from fgen.sim.measure import RconCharacterizer

    keep = getattr(args, "keep_save", None)
    with _server(args, save_label=keep) as srv:
        ch = RconCharacterizer(srv, gd)
        try:
            m = ch.measure(unit, warmup_s=warmup(unit), sample_s=10.0, samples=6, speed=64.0)
        finally:
            if not keep:
                ch.clear_all()
    if srv.kept_save:
        print(f"save kept: {srv.kept_save}", file=sys.stderr)
    rs = RuntimeState.from_json(m.get("runtime"))
    family = unit.meta.get("family")
    if family == "direct-chain":
        from fgen.gen.direct_chain import predict as predict_chain

        expect = predict_chain(unit, gd, rs)["throughput"]
    else:
        expect = tp.predict(unit, gd, rs)["throughput"]
    got = m.get("throughput_mean", m["throughput"])
    print(
        f"simulated: {got:g}/s measured, {expect:g}/s predicted under the measured force "
        f"state (contract {pred['throughput']:g}/s)",
        file=sys.stderr,
    )


def cmd_gen(args: argparse.Namespace) -> int:
    if args.family == "mining":
        return cmd_gen_mining(args)
    if args.family == "direct-chain":
        return cmd_gen_direct_chain(args)
    gd = _gd(args)
    params = _smelting_params(args)
    try:
        unit = generate(params, gd)
    except Infeasible as exc:
        print(f"infeasible: {exc.reason}", file=sys.stderr)
        for s in exc.suggestions:
            print(f"  try: {s}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps({"predict": tp.predict(unit, gd)}, default=str, indent=2))
    else:
        print(describe(unit, gd))
        print(LEGEND)
        print()
    label = f"smelting {params.recipe} {params.target_rate:g}/s"
    print(codec.encode(unit_to_blueprint(unit, gd, label=label)))
    if args.simulate:
        _simulate(args, gd, unit, tp.predict(unit, gd), lambda u: args.warmup)
    return 0


def cmd_sweep_mining(args: argparse.Namespace) -> int:
    from fgen.gen import mining_sweep

    gd = _gd(args)
    out = Path(args.out_dir)
    real = None
    if args.real_map:
        import json as _json

        from fgen.sim import mining
        from fgen.sim.server import REPO_CONFIG, HeadlessServer

        seed = _json.loads((REPO_CONFIG / mining.ORE_MAP).read_text()).get("seed")
        with HeadlessServer(map_gen_settings=mining.ORE_MAP) as srv:
            real = mining.real_map_row(srv, gd, seed=seed)
        print(
            f"real map: {real['shape']}; measured {real['measured']['sink_throughput']}",
            file=sys.stderr,
        )
    if args.measure:
        from fgen.sim import mining
        from fgen.sim.server import HeadlessServer

        with _server(args) as srv:
            measure = mining.painted_measurer(srv, gd)

            def logged(case, unit, terrain):
                m = measure(case, unit, terrain)
                print(f"measured {case.name}: {m['sink_throughput']}", file=sys.stderr)
                return m

            jsonl, md = mining_sweep.write(gd, out, logged, real)
    else:
        jsonl, md = mining_sweep.write(gd, out, None, real)
    print(f"wrote {jsonl} and {md}")
    return 0


def parse_budget(text: str) -> dict[str, float]:
    """``iron-ore=5,copper-ore=3`` -> ``{"iron-ore": 5.0, "copper-ore": 3.0}``."""
    out: dict[str, float] = {}
    for part in text.split(","):
        name, sep, value = part.strip().partition("=")
        if not sep or not name:
            raise ValueError(f"--ore-budget wants resource=items/s pairs, got {part!r}")
        v = float(value)
        if v < 0:
            raise ValueError(f"--ore-budget {name}: {v} < 0")
        out[name] = v
    return out


def site_demand(
    gd: GameData,
    product: str,
    rate: float,
    extra: dict[str, float] | None = None,
    stop: frozenset[str] = frozenset(),
    mined: bool = False,
) -> tuple[dict[str, float], dict]:
    """What a station of ``product`` at ``rate``/s wants from each mined resource, for
    any product the site families can make (plan-phase10 10C, 9-blind A2): the recipe
    tree's ore (:func:`fgen.site.decide.ore_demand` over every resource in the game
    data; only those the tree reaches appear), the rows' fuel included, plus the steam
    plant's fuel as a lower bound from the recipes (:func:`decide.power_estimate`).
    ``extra`` (plan-phase12): co-products the station also makes, items/s, summed in;
    ``stop`` (plan-phase13 §2.1): materials a deployed unit supplies, not walked below.
    ``mined`` (plan-phase15 §2.1, an outlet station): the product may be what a resource
    gives (its demand is then that resource at ``rate``).
    Nothing is planned or solved. Returns the demand and its parts."""
    from fgen.gen import site_sweep as ss
    from fgen.site import decide

    products = {product: rate, **(extra or {})}
    known: dict[str, Any] = dict.fromkeys(gd.resources) if mined else {}
    for m in products:
        if ss.supplier_family(gd, m, known) is None:
            raise ValueError(f"no site family makes {m} (no recipe a row or chain can craft)")
    resources = tuple(sorted(gd.resources))
    ore: dict[str, float] = {}
    power: dict[str, Any] = {}
    for m, r in products.items():
        for res, v in decide.ore_demand(gd, m, r, resources, stop).items():
            ore[res] = ore.get(res, 0.0) + float(v)
        pe = decide.power_estimate(gd, m, r, resources, stop)
        if not power:
            power = dict(pe)
        else:
            power["electric_w_lower_bound"] += pe["electric_w_lower_bound"]
            power["fuel_per_s_lower_bound"] += pe["fuel_per_s_lower_bound"]
    fuel_res = sorted(n for n, r in gd.resources.items() if r.product == power["fuel"])
    demand = dict(ore)
    for r in fuel_res[:1]:
        demand[r] = demand.get(r, 0.0) + power["fuel_per_s_lower_bound"]
    parts = {
        "recipes": ore,
        "power": power,
        "fuel_resource": fuel_res[0] if fuel_res else None,
        "meaning": "demand = the recipes' ore (smelting rows' fuel included) + the steam "
        "plant's fuel lower bound on the fuel's resource; no chain is solved",
    }
    return demand, parts


def plan_params(text: str | None, demand: dict[str, float]) -> dict:
    """The site variant parameters ``fgen ask site`` plans its station with (10G):
    ``--params`` (``SiteParams`` fields but ``product`` / ``rate``) over the defaults of
    a station without supply fixtures: ``power: steam``, ``water: pump``, every resource
    the recipes reach in ``resources``."""
    from fgen.compare.families import SiteParams

    given = dict(json.loads(text)) if text else {}
    fields = set(SiteParams.__dataclass_fields__) - {"product", "rate"}
    bad = sorted(set(given) - fields)
    if bad:
        raise ValueError(f"--params: not SiteParams fields (or set on the command line): {bad}")
    return {"power": "steam", "water": "pump", "resources": sorted(demand), **given}


def probe_radius(srv: Any, resource: str, radius: int, *, limit: int = 1200) -> dict:
    """The snapshot radius that holds the nearest ``resource`` (10G, B7): chunks are
    generated out to twice, four times ... the radius (at most ``limit``) and only that
    resource's entities are looked up (no snapshot); the radius is the nearest one's
    distance from the spawn (the larger coordinate) plus the margin the site clears
    around a patch, rounded up to 50."""
    import math

    from fgen.geom.vec import Tile
    from fgen.sim import lua
    from fgen.sim.terrain import RconTerrain
    from fgen.site import decide

    rt = RconTerrain(srv.rcon)
    r = radius
    while r < limit:
        r = min(limit, 2 * r)
        rt.generate((Tile(-r, -r), Tile(r - 1, r - 1)))
        got = srv.rcon.lua_json(
            lua.PRELUDE
            + f"local A = {lua.area_lit(((-r, -r), (r, r)))}\n"
            + "local best = -1\n"
            + f"local N = {lua.lit(resource)}\n"
            + "for _, e in pairs(S.find_entities_filtered{area=A, name=N}) do\n"
            + "  local d = math.max(math.abs(e.position.x), math.abs(e.position.y))\n"
            + "  if best < 0 or d < best then best = d end\n"
            + "end\n"
            + lua.emit("{d=best}")
        )
        d = float(got["d"])
        if d >= 0:
            want = int(math.ceil((d + decide.NEAR) / 50.0) * 50)
            return {"distance": round(d, 1), "radius": want, "searched": r}
    return {"distance": None, "radius": None, "searched": r}


DEFAULT_RADIUS = 300  # `fgen ask site`: the first snapshot's radius (grown when it misses)


def _snapshot(srv: Any, r: int) -> Any:
    from fgen.geom.vec import Tile
    from fgen.sim.terrain import RconTerrain

    return RconTerrain(srv.rcon).snapshot((Tile(-r, -r), Tile(r - 1, r - 1)))


def _missing(gd: Any, raw: Any, demand: dict[str, float]) -> list[str]:
    from fgen.site import decide

    out = []
    for res in sorted(demand):
        reach, least = decide.patch_rule(gd, res)
        if not decide.candidates(raw, res, least, reach):
            out.append(res)
    return out


def snapshot_for(
    srv: Any, gd: Any, demand: dict[str, float], radius: int | None
) -> tuple[Any, dict[str, dict], dict[str, Any]]:
    """The snapshot ``fgen ask site`` asks on (10-fixes3 C2, blind test B7 / C2): the
    first one at ``radius`` (``DEFAULT_RADIUS`` when none is given). When a needed
    resource has no candidate in it, the server is probed for that resource's nearest
    entity (:func:`probe_radius`) and, **unless the radius was given explicitly**, the
    snapshot is taken again at the largest radius probed -- on the same server, in the
    same run, so nobody has to ask twice. A pinned radius keeps today's behaviour: the
    hint goes into the resource's ``note`` for the asker to act on. Returns ``(terrain,
    hints by resource, snapshot facts)``; the facts (``radius``, ``grown_from``,
    ``bounds``, ``probed``) go into the question file."""
    r = radius or DEFAULT_RADIUS
    raw = _snapshot(srv, r)
    hints: dict[str, dict] = {}
    for res in _missing(gd, raw, demand):  # 10G B7: a needed resource the snapshot lacks
        hints[res] = probe_radius(srv, res, r)
        print(f"no {res} within radius {r}: {hints[res]}", file=sys.stderr)
    grown_from = None
    probed = dict(hints)  # what the server found (kept in the facts after the regrowth)
    want = max((h["radius"] for h in hints.values() if h.get("radius")), default=None)
    if want is not None and want > r and radius is None:
        print(
            f"growing the snapshot radius {r} -> {want} (the default radius missed)",
            file=sys.stderr,
        )
        grown_from, r = r, want
        raw = _snapshot(srv, r)
        hints = {res: hints.get(res) or {"radius": None} for res in _missing(gd, raw, demand)}
    lo, hi = raw.bounds()
    facts = {
        "radius": r,
        "grown_from": grown_from,
        "bounds": [[lo.x, lo.y], [hi.x, hi.y]],
        "probed": probed,
        "meaning": "the snapshot the candidates and the planned station come from; "
        f"`grown_from`: the default radius ({DEFAULT_RADIUS}) had no candidate for some "
        "needed resource and the snapshot was retaken at the probed radius (give --radius "
        "to pin it instead)",
    }
    return raw, hints, facts


def cmd_ask(args: argparse.Namespace) -> int:
    """Write the site's judgment questions (siting candidates with facts, placement
    preferences) for an agent to answer: a real-map snapshot, the station's demand per
    mined resource from the recipes (:func:`site_demand`: any product, nothing solved),
    then ``decide.questions``. ``chain``: the direct chain's period types with their
    facts (:func:`fgen.gen.chain_facts.chain_facts`), no server."""
    if args.what == "chain":
        return _ask_chain(args)
    from fgen.sim import mining, site_measure
    from fgen.sim.server import HeadlessServer

    gd = _gd(args)
    try:
        demand, parts = site_demand(gd, args.product, args.rate)
        site_params = plan_params(args.params, demand)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    with HeadlessServer(map_gen_settings=mining.ORE_MAP) as srv:
        # the facts are asked for the longest window a measurement runs (the warm-up
        # cap): how many drills a patch keeps when none may run dry within it
        q = questions_for(
            srv,
            gd,
            args.product,
            args.rate,
            demand,
            parts,
            site_params,
            args.radius,
            window=site_measure.WARMUP_CAP_S,
            ore_budget=args.ore_budget,
            plan=not args.no_plan,
            snapshot_out=args.snapshot_out,
        )
    Path(args.out).write_text(json.dumps(q, indent=1, sort_keys=True) + "\n")
    print(
        f"wrote {args.out}: "
        + ", ".join(f"{r} x{len(v['candidates'])}" for r, v in q["patches"].items())
    )
    return 0


def questions_for(
    srv: Any,
    gd: GameData,
    product: str,
    rate: float,
    demand: dict[str, float],
    parts: dict,
    site_params: dict,
    radius: int | None,
    *,
    window: float,
    ore_budget: str | None = None,
    plan: bool = True,
    snapshot_out: str | None = None,
) -> dict:
    """The question file of ``fgen ask site`` on the map ``srv`` runs (also a world's,
    plan-phase11 item 1: ``fgen world god NAME ask``): the snapshot, the ore budget's
    verdict, the station planned once (``plan``), then ``decide.questions``."""
    from fgen.site import decide

    raw, hints, snapshot = snapshot_for(srv, gd, demand, radius)
    if snapshot_out:
        # the same snapshot as a file, for `fgen compare` (mining / site) offline
        from fgen.terrain.model import save_terrain

        save_terrain(raw, snapshot_out)
        print(f"wrote {snapshot_out}", file=sys.stderr)
    goal = None
    if ore_budget:  # plan-phase9 F2: the task's ore budget and its verdict
        budget = parse_budget(ore_budget)
        goal = {
            "ore_budget": budget,
            "meaning": "items/s of each resource available to this station; the station "
            "is refused (task constraint) when its ore demand exceeds it, never shrunk",
            "verdict": decide.ore_budget(gd, product, rate, tuple(demand), budget),
        }
    planned = None
    if plan:  # 10G B2 / B14: the station as it would be built, planned once
        from fgen.gen.base import Infeasible

        try:
            planned = decide.plan_facts(gd, raw, product, rate, site_params)
        except (Infeasible, ValueError, RuntimeError, KeyError) as exc:
            reason = getattr(exc, "reason", None) or str(exc)
            planned = {"params": site_params, "error": f"{type(exc).__name__}: {reason}"}
        print(f"planned: {planned.get('error') or planned.get('contracts')}", file=sys.stderr)
    q = decide.questions(
        gd,
        raw,
        demand,
        window,
        product=product,
        goal=goal,
        planned=planned,
        radius_hints=hints,
        snapshot=snapshot,
    )
    q["rate"] = rate
    q["demand"] = parts
    return q


def _ask_chain(args: argparse.Namespace) -> int:
    from fgen.compare.variants import _typed, families
    from fgen.gen.chain_facts import chain_facts

    gd = _gd(args)
    values = dict(json.loads(args.params)) if args.params else {}
    if args.recipe:
        values["recipe"] = args.recipe
    values["target_rate"] = args.rate
    try:
        params = _typed(families()["direct-chain"], values)
        q = chain_facts(params, gd, static=not args.no_static)
    except (ValueError, Infeasible) as exc:
        print(f"error: {getattr(exc, 'reason', exc)}", file=sys.stderr)
        return 1
    Path(args.out).write_text(json.dumps(q, indent=1, sort_keys=True) + "\n")
    print(
        f"wrote {args.out}: {len(q['types'])} period types, {len(q['excluded'])} excluded "
        f"({q['recipe']} {q['target_rate']:g}/s)"
    )
    return 0


def cmd_compare(args: argparse.Namespace) -> int:
    """``fgen compare FILE``: every member of a variant file side by side, one table of
    hard metrics (plan-phase9 task B). Members are the parallelism: ``--procs`` forked
    processes, each with the member's own budget; the proof driver's own pool is off
    inside them."""
    import os

    from fgen.compare import runner, table
    from fgen.compare.variants import VariantSet

    gd = _gd(args)
    vset = VariantSet.load(args.file)
    if args.choose:
        return _compare_choose(args, vset)
    if args.rank:
        vset.rank = args.rank
    procs = args.procs if args.procs is not None else max(1, (os.cpu_count() or 1) // 2)
    only = set(args.only.split(",")) if args.only else None
    jsonl_path, _, part_path = table.paths(vset, args.out_dir)
    previous = table.load_rows(jsonl_path)
    resume = (table.load_rows(part_path) + previous) if args.resume else None
    done: list[dict[str, Any]] = []

    def progress(r: dict[str, Any]) -> None:
        per = r.get("period") or {}
        extra = ""
        if per:
            ff = per.get("first_feasible_s")
            extra = (
                f" first {ff:.1f} s," if ff is not None else ""
            ) + f" {per.get('width')}x{per.get('height')} {per.get('poles')} poles"
        if r["status"] != "ok":
            kind = (r.get("failure") or {}).get("kind")
            extra = (f" [{kind}]" if kind else "") + f" {r.get('reason', '')[:100]}"
        print(f"{r['variant']}: {r['status']} ({r['wall_s']} s){extra}", file=sys.stderr)
        done.append(r)
        table.write_partial(vset, done, args.out_dir)  # what --resume picks up

    built: dict[str, Any] | None = {} if procs <= 1 and args.measure else None
    groups: list[Any] | None = None if args.no_library else []
    rows, meta = runner.run(
        gd,
        vset,
        procs=procs,
        progress=progress,
        only=only,
        suggest=args.suggest,
        memo=args.memo,
        previous=resume,
        built=built,
        solutions=groups,
    )
    if resume:
        print(f"resumed {meta['resumed']} row(s)", file=sys.stderr)
    kept = runner.carry_measured(rows, previous)
    if kept:
        print(f"kept {kept} earlier measurement(s) of unchanged units", file=sys.stderr)
    if args.measure:
        table.write_partial(vset, rows, args.out_dir)
        names = runner.measure_finalists(
            gd,
            vset,
            rows,
            args.measure,
            lambda: _compare_measurer(args, gd, vset),
            built=built,
            progress=lambda s: print(s, file=sys.stderr),
        )
        print(f"measured {len(names)} finalist(s): {', '.join(names) or '-'}", file=sys.stderr)
    old_lib = new_lib = None
    if vset.library_rerank:  # F2: the library as it was before this run (read only)
        from fgen.blueprint import library as blib

        root = _library_dir(args)
        old_lib = blib.Library(root) if (root / blib.INDEX).exists() else None
    if groups is not None:
        ranks = {r["variant"]: r.get("rank") for r in rows}
        for g in groups:
            g.extra = {"rank": ranks.get(g.name)}
        _library_write(_library_dir(args), groups, str(jsonl_path), rows)
        if vset.library_rerank:
            new_lib = blib.Library(_library_dir(args))
    if vset.library_rerank:
        meta["library_rerank"] = runner.library_rerank(vset, rows, old_lib, new_lib, gd)
    jsonl, md = table.write(vset, rows, meta, gd, args.out_dir, previous=previous)
    w = meta.get("winner")
    print(f"winner by {vset.rank}: {w}" if w else "no feasible member", file=sys.stderr)
    for c in meta.get("changes") or []:
        print(f"changed: {c['variant']}: {c['change']}", file=sys.stderr)
    print(f"wrote {jsonl} and {md}")
    return 0 if w else 2


def _library_dir(args: argparse.Namespace) -> Path:
    import os

    return Path(getattr(args, "library", None) or os.environ.get("FGEN_LIBRARY") or "blueprints")


def _library_write(root: Path, groups: list[Any], table: str, rows: list[dict[str, Any]]) -> None:
    """plan-phase9 F1: the run's solutions into the blueprint library."""
    from fgen.blueprint import library

    c = library.write_groups(root, groups, table, rows)
    print(
        f"library {root}: {c['new']} new blueprint(s), {c['periods']} new period(s), "
        f"{c['sources']} new source(s), {c['measured']} measurement(s), "
        f"{c['skipped']} alternative(s) skipped; {c['entries']} in all",
        file=sys.stderr,
    )


def _compare_measurer(args: argparse.Namespace, gd: GameData, vset: Any):
    """Context manager: one headless server (the family's map) for every finalist,
    yielding ``measure(member, built)``; stopped on exit (an attached one is not)."""
    from contextlib import contextmanager, nullcontext

    from fgen.compare.families import MeasureOpts
    from fgen.compare.variants import families
    from fgen.sim.server import HeadlessServer

    fam = families()[vset.family]
    opts = MeasureOpts(args.warmup, args.sample_s, args.samples, args.speed)

    @contextmanager
    def cm():  # type: ignore[no-untyped-def]
        if getattr(args, "attach", None):
            ctx: Any = nullcontext(HeadlessServer.attach(int(args.attach), args.password))
        elif fam.map_gen:
            ctx = HeadlessServer(map_gen_settings=fam.map_gen)
        else:
            ctx = HeadlessServer()
        with ctx as srv:
            yield lambda m, b: fam.measure(srv, gd, m.params, dict(m.inputs), b, opts)

    return cm()


def _compare_choose(args: argparse.Namespace, vset: Any) -> int:
    """``--choose NAME``: write the row the choice rests on (and the question it
    answers) into the variant file's ``chosen``; nothing is generated."""
    import datetime

    from fgen.compare import table

    jsonl, _, _ = table.paths(vset, args.out_dir)
    rows = {r["variant"]: r for r in table.load_rows(jsonl)}
    r = rows.get(args.choose)
    if r is None:
        print(f"{jsonl}: no row {args.choose!r}", file=sys.stderr)
        return 1
    if r.get("status") != "ok":
        print(
            f"{args.choose}: {r.get('status')}, only a feasible row can be chosen", file=sys.stderr
        )
        return 1
    m = r.get("measured") or {}
    vset.chosen = {
        "variant": r["variant"],
        "blueprint_sha": r.get("blueprint_sha"),
        "table": str(jsonl),
        "question": vset.asked_by.get("question"),
        "rank": r.get("rank"),
        "key": r.get("key"),
        "measured_rate": m.get("measured_rate")
        if m.get("blueprint_sha") == r.get("blueprint_sha")
        else None,
        "by": args.by or "-",
        "date": datetime.date.today().isoformat(),
        **({"why": args.why} if args.why else {}),
    }
    p = vset.save()
    md = table.rerender(vset, _gd(args), args.out_dir)
    print(
        f"wrote chosen={r['variant']} ({r.get('blueprint_sha')}) into {p}"
        + (f" and {md}" if md else "")
    )
    return 0


def cmd_sweep_site(args: argparse.Namespace) -> int:
    from fgen.gen import site_sweep as ss
    from fgen.terrain.model import Terrain, area_tiles

    gd = _gd(args)
    only = set(args.only.split(",")) if args.only else None

    def wanted(case: str) -> bool:
        return only is None or case in only or case.split("-")[0] in only

    rows = []
    if wanted(ss.FLAT):
        if args.measure:
            from fgen.sim import site_measure

            with _server(args) as srv:
                row = site_measure.flat_row(srv, gd)
            print(f"flat: {row['judged']}", file=sys.stderr)
        else:
            plan = ss.flat_plan(gd, Terrain(buildable=area_tiles(ss.FLAT_AREA)))
            row, _ = ss.plan_row(ss.FLAT, plan, gd, note=_site_note())
        rows.append(row)
    if args.real_map:
        import json as _json

        from fgen.sim import mining, site_measure
        from fgen.sim.server import REPO_CONFIG, HeadlessServer
        from fgen.site.decide import Decisions

        seed = _json.loads((REPO_CONFIG / mining.ORE_MAP).read_text()).get("seed")
        keep = getattr(args, "keep_save", None)
        dec = Decisions.load(args.decisions) if getattr(args, "decisions", None) else None
        radius = args.radius if args.radius else (300 if dec else 150)
        rates = tuple(float(x) for x in args.rates.split(",")) if args.rates else None
        with HeadlessServer(map_gen_settings=mining.ORE_MAP, save_label=keep) as srv:
            if wanted(ss.REAL_MAP) and dec is None:
                row = site_measure.real_map_row(srv, gd, seed=seed)
                rows.append(row)
                print(f"real map: {row['judged']}", file=sys.stderr)
            for case, fn in (
                (ss.RED_SCIENCE, site_measure.red_science_rows),
                (ss.GREEN_SCIENCE, site_measure.green_science_rows),
            ):
                if not wanted(case):
                    continue
                last = case == ss.GREEN_SCIENCE or not wanted(ss.GREEN_SCIENCE)
                for row in fn(
                    srv,
                    gd,
                    rates,
                    seed=seed,
                    keep_last=bool(keep) and last,
                    decisions=dec,
                    radius=radius,
                ):
                    rows.append(row)
                    got = row.get("judged") or row.get("infeasible")
                    print(f"{row['case']}: {got}", file=sys.stderr)
        if srv.kept_save:
            print(f"save kept: {srv.kept_save}", file=sys.stderr)
    jsonl, md = ss.write(Path(args.out_dir), rows, gd)
    print(f"wrote {jsonl} and {md}")
    return 0


def _site_note() -> str:
    from fgen.sim.site_measure import FLAT_NOTE

    return FLAT_NOTE


def cmd_sweep_direct_chain(args: argparse.Namespace, fluid: bool = False, kind: str = "") -> int:
    from fgen.gen import direct_chain_sweep as dcs
    from fgen.gen import fluid_sweep, palette_sweep

    mod: Any = fluid_sweep if fluid else palette_sweep if kind == "palette" else dcs

    gd = _gd(args)
    out = Path(args.out_dir)
    if not args.measure:
        jsonl, md = mod.write(gd, out)
        print(f"wrote {jsonl} and {md}")
        return 0
    from fgen.gen.sweep import blueprint_sha
    from fgen.sim.measure import RconCharacterizer

    # --measure-missing: a unit whose blueprint the table has measured already keeps that
    # measurement (by blueprint sha, whichever row it was on); only the rest are measured
    kept: dict[str, dict[str, Any]] = {}
    if getattr(args, "measure_missing", False):
        table = "fluid_chain" if fluid else "palette" if kind == "palette" else "direct_chain"
        for r in dcs.load_previous(out / f"{table}.jsonl").values():
            if r and r.get("blueprint_sha"):
                kept[r["blueprint_sha"]] = r

    with _server(args) as srv:
        ch = RconCharacterizer(srv, gd)

        def measure(unit):
            old = kept.get(blueprint_sha(unit, gd))
            if old is not None:
                return dict(old)
            m = ch.measure(
                unit,
                warmup_s=dcs.warmup_s(unit, gd, args.warmup),
                sample_s=args.sample_s,
                samples=args.samples,
                speed=args.speed,
            )
            print(
                f"measured {unit.meta['params']['layout']} target "
                f"{unit.meta['target_rate']:g}/s: {m['throughput']:g}/s",
                file=sys.stderr,
            )
            return m

        try:
            jsonl, md = mod.write(gd, out, measure)
        finally:
            ch.clear_all()
    print(f"wrote {jsonl} and {md}")
    return 0


SWEEP_TABLES = {
    "smelting": "smelting_row",
    "mining": "mining_patch",
    "site": "site",
    "direct-chain": "direct_chain",
    "fluid": "fluid_chain",
    "palette": "palette",
    "solver-time": "solver_time",
}


def cmd_sweep(args: argparse.Namespace) -> int:
    """A characterization sweep; every solution its rows produced goes to the blueprint
    library (plan-phase9 F1), with the table's measurements once it is written."""
    if getattr(args, "no_library", False):
        return _cmd_sweep(args)
    from fgen.blueprint import library

    with library.collecting() as col:
        code = _cmd_sweep(args)
    table = Path(args.out_dir) / f"{SWEEP_TABLES[args.family]}.jsonl"
    rows = []
    if table.exists():
        rows = [json.loads(ln) for ln in table.read_text().splitlines() if ln.strip()]
    _library_write(_library_dir(args), col.groups, str(table), rows)
    return code


def _blueprint_plans(args: argparse.Namespace) -> int:
    """plan-phase14 §3.1: the site records. ``plans``: the index (``--recipe`` filters by
    product); ``plan SHA``: the record's summary, or with ``--string`` its export as a
    blueprint string."""
    from fgen.blueprint import siterecord as sr

    lib = _library_dir(args)
    if args.action == "plans":
        rows = [r for r in sr.listing(lib) if not args.recipe or r["product"] == args.recipe]
        print("| sha | ok | product | rate | entities | units | date | sources |")
        print("| --- " * 8 + "|")
        for r in rows:
            src = "; ".join(
                " ".join(f"{k}={v}" for k, v in sorted(x.items())) for x in r["sources"]
            )
            print(
                f"| {r['sha']} | {'yes' if r['ok'] else 'unfinished'} | {r['product']} | "
                f"{r['rate']:g} | {r['entities']} | {r['units']} | {r['date']} | {src} |"
            )
        print(f"{len(rows)} site record(s) in {lib}", file=sys.stderr)
        return 0
    if not args.sha:
        raise ValueError("blueprint plan needs a sha (or a prefix of one)")
    try:
        if args.string:
            print(sr.blueprint(sr.load(args.sha, lib), _gd(args)))
        else:
            print(json.dumps(sr.summary(args.sha, lib), ensure_ascii=False, indent=1))
    except sr.RecordError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


def cmd_blueprint(args: argparse.Namespace) -> int:
    """``fgen blueprint show|ls|rerank``: the blueprint library (plan-phase9 F1)."""
    from fgen.blueprint import library

    if args.action in ("plans", "plan"):
        return _blueprint_plans(args)
    lib = library.Library(_library_dir(args))
    if args.action == "show":
        if not args.sha:
            raise ValueError("blueprint show needs a sha (or a prefix of one)")
        e = lib.find(args.sha)
        print(json.dumps(e, sort_keys=True, indent=2))
        print(lib.blueprint(e))
        return 0
    if args.action == "periods":
        return _blueprint_periods(args, lib)
    if args.action == "tile":
        return _blueprint_tile(args, lib)
    if args.action == "ls":
        rows = lib.select(args.family, args.recipe)
        print(
            "| sha | family | recipe | rate | type / level | area | machines | poles | "
            "inserters | cost | kinds | winner in | sources | measured/s |"
        )
        print("| --- " * 14 + "|")
        for e in rows:
            print(_library_line(e))
        print(f"{len(rows)} blueprint(s) in {lib.root}", file=sys.stderr)
        return 0
    if not args.rank:
        raise ValueError("blueprint rerank needs --rank PRESET")
    from fgen.solve.preset import UNIT_PRESETS

    allowed = tuple(n for n in (args.allowed or "").split(",") if n)
    c = library.Constraints(args.max_area, args.max_machines, allowed)
    groups = lib.rerank(args.rank, args.family, args.recipe, c, gd=_gd(args) if allowed else None)
    terms = library.RATE_TERMS if args.rank == "rate" else UNIT_PRESETS[args.rank]
    if c.active():
        print(f"constraints: {c}", file=sys.stderr)
    for q in sorted(set(lib.excluded) - set(groups), key=str):
        print(
            f"## {' '.join(map(str, q))}: no solution meets the constraints "
            f"({lib.excluded[q]} excluded)"
        )
        print()
    for (fam, recipe, rate), ranked in sorted(groups.items(), key=lambda kv: str(kv[0])):
        dropped = lib.excluded.get((fam, recipe, rate), 0)
        print(
            f"## {fam} {recipe} {rate} ({len(ranked)} solutions, by {args.rank}: "
            f"{', '.join(terms)}"
            + (f"; {dropped} excluded by the constraints" if dropped else "")
            + ")"
        )
        print()
        print("| # | sha | key | type / level | winner in | sources |")
        print("| --- | --- | --- | --- | --- | --- |")
        for i, (key, e) in enumerate(ranked, 1):
            k = ", ".join("-" if v == float("inf") else f"{v:g}" for v in key)
            wins = sum(1 for s in e["sources"] if s.get("winner"))
            tl = f"{e.get('type') or '-'} / {e.get('level') or '-'}"
            print(f"| {i} | {e['sha']} | {k} | {tl} | {wins} | {len(e['sources'])} |")
        print()
    return 0


def _blueprint_periods(args: argparse.Namespace, lib: Any) -> int:
    """``fgen blueprint periods [--rate X] [--rank PRESET]`` (plan-phase9 F3): the stored
    periods, each with the ``k`` copies that meet the rate and the unit metrics of those
    copies; no solving."""
    from fgen.blueprint import library
    from fgen.solve.preset import UNIT_PRESETS

    allowed = tuple(n for n in (args.allowed or "").split(",") if n)
    c = library.Constraints(args.max_area, args.max_machines, allowed)
    rank = args.rank if args.rank != "rate" else None
    rows = lib.match_periods(
        args.rate, args.family, args.recipe, rank, c, gd=_gd(args) if allowed else None
    )
    if c.active():
        print(f"constraints: {c}", file=sys.stderr)
    what = f"{args.rate:g}/s" if args.rate is not None else "one copy"
    key = f"; key: {', '.join(UNIT_PRESETS[rank])}" if rank else ""
    print(f"## periods for {what}{key}")
    print()
    print(
        "| # | period sha | recipe | type / level | rate/period | k_max | k | area | machines | "
        "poles | inserters | cost | kinds | units | sources |"
    )
    print("| --- " * 15 + "|")

    def g(x: Any) -> str:
        return "-" if x is None else f"{x:g}" if isinstance(x, float) else str(x)

    for i, (_, k, m, pe) in enumerate(rows, 1):
        units = ", ".join(f"x{u['k']} {u['sha'][:8]}" for u in pe["units"])
        print(
            f"| {i} | {pe['sha']} | {pe.get('recipe') or '-'} | {pe.get('type') or '-'} / "
            f"{pe.get('level') or '-'} | {g(pe.get('rate'))} | {g(pe.get('k_max'))} | {g(k)} | "
            f"{g(m.get('area'))} | {g(m.get('machines'))} | {g(m.get('poles'))} | "
            f"{g(m.get('inserters'))} | {g(m.get('cost'))} | {g(m.get('kinds'))} | {units} | "
            f"{len(pe['sources'])} |"
        )
    dropped = sum(lib.excluded.values())
    print(
        f"{len(rows)} period(s) in {lib.root}"
        + (f"; {dropped} excluded by the constraints" if dropped else ""),
        file=sys.stderr,
    )
    return 0


def _blueprint_tile(args: argparse.Namespace, lib: Any) -> int:
    """``fgen blueprint tile PSHA (--rate X | --k K)`` (plan-phase9 F3): ``k`` copies of a
    stored period as the generator would build them; the blueprint string on stdout."""
    from fgen.blueprint import library
    from fgen.gen.sweep import blueprint_sha

    if not args.sha:
        raise ValueError("blueprint tile needs a period sha (or a prefix of one)")
    pe = lib.find_period(args.sha)
    if args.k is None and args.rate is None:
        raise ValueError("blueprint tile needs --rate X or --k K")
    k = args.k if args.k is not None else library.k_for(pe, args.rate)
    if pe.get("k_max") is not None and k > pe["k_max"]:
        raise ValueError(f"{k} copies overload a lane: this period carries at most {pe['k_max']}")
    if pe["family"] != "direct-chain":
        raise ValueError(f"no generator re-tiles family {pe['family']!r}")
    from fgen.gen import direct_chain as dc

    gd = _gd(args)
    unit = dc.retile(lib.period_data(pe), k, pe["params"], gd, target_rate=args.rate)
    sha = blueprint_sha(unit, gd)
    known = next((u for u in pe["units"] if u["sha"] == sha), None)
    m = library.unit_metrics(unit, gd)
    print(
        f"{pe['sha']} x{k}: {pe.get('type')} at {pe['rate'] * k:g}/s, area {m['area']}, "
        f"machines {m['machines']}, poles {m['poles']}, inserters {m['inserters']}, "
        f"cost {m['cost']}; blueprint {sha}"
        + (" (in the library)" if known else " (not in the library: a new tiling)"),
        file=sys.stderr,
    )
    print(library.blueprint_string(unit, gd))
    return 0


def _library_line(e: dict[str, Any]) -> str:
    m = e.get("metrics") or {}
    meas = e.get("measured") or {}
    rate = meas.get("measured_rate", meas.get("throughput"))
    wins = sum(1 for s in e["sources"] if s.get("winner"))

    def g(x: Any) -> str:
        return "-" if x is None else f"{x:g}" if isinstance(x, float) else str(x)

    return (
        f"| {e['sha']} | {e['family']} | {e.get('recipe') or '-'} | {g(e.get('rate'))} | "
        f"{e.get('type') or '-'} / {e.get('level') or '-'} | {g(m.get('area'))} | "
        f"{g(m.get('machines'))} | {g(m.get('poles'))} | {g(m.get('inserters'))} | "
        f"{g(m.get('cost'))} | {g(m.get('kinds'))} | {wins} | {len(e['sources'])} | "
        f"{g(rate) if not isinstance(rate, list) else g(sum(rate))} |"
    )


def _cmd_sweep(args: argparse.Namespace) -> int:
    if args.family == "mining":
        return cmd_sweep_mining(args)
    if args.family == "direct-chain":
        return cmd_sweep_direct_chain(args)
    if args.family == "fluid":
        return cmd_sweep_direct_chain(args, fluid=True)
    if args.family == "palette":
        return cmd_sweep_direct_chain(args, kind="palette")
    if args.family == "site":
        return cmd_sweep_site(args)
    if args.family == "solver-time":
        from fgen.gen import solver_time_sweep

        only = tuple(x for x in (args.only or "").split(",") if x)
        procs = tuple(int(x) for x in args.procs.split(","))
        jsonl, md = solver_time_sweep.write(_gd(args), Path(args.out_dir), only, procs, sys.stderr)
        print(f"wrote {jsonl} and {md}")
        return 0
    gd = _gd(args)
    if not args.measure:
        jsonl, md = write_characterization(gd, Path(args.out_dir))
        print(f"wrote {jsonl} and {md}")
        return 0
    from fgen.sim.measure import RconCharacterizer

    with _server(args) as srv:
        ch = RconCharacterizer(srv, gd)

        def measure(unit):
            m = ch.measure(
                unit,
                warmup_s=args.warmup,
                sample_s=args.sample_s,
                samples=args.samples,
                speed=args.speed,
            )
            print(
                f"measured {unit.meta['machine']} x{m['machines']} "
                f"target {unit.meta['target_rate']:g}/s: {m['throughput']:g}/s",
                file=sys.stderr,
            )
            return m

        try:
            jsonl, md = write_characterization(gd, Path(args.out_dir), measure)
        finally:
            ch.clear_all()
    print(f"wrote {jsonl} and {md}")
    return 0


def _server(args: argparse.Namespace, save_label: str | None = None):
    """Context manager yielding a HeadlessServer (an attached one is never stopped)."""
    from contextlib import nullcontext

    from fgen.sim.server import HeadlessServer

    if getattr(args, "attach", None):
        return nullcontext(HeadlessServer.attach(int(args.attach), args.password))
    return HeadlessServer(save_label=save_label)


def cmd_notes(args: argparse.Namespace) -> int:
    """The planner's notebook (``fgen.world.notes``): per-world entries, general lessons
    and scaffold requests; ``ls`` / ``search`` / ``show`` / ``add`` / ``set``."""
    from fgen.world import notes as nb
    from fgen.world.state import World, WorldError

    try:
        stores = []
        if args.world:
            w = World(args.world)
            if not w.path.is_dir():
                raise WorldError(f"no world {args.world!r}")
            stores.append(nb.world_store(w))
        if args.general:
            stores.append(nb.general_store())
        if args.scaffold:
            stores.append(nb.scaffold_store())
        if not stores:
            raise WorldError("give --world NAME, --general and/or --scaffold")
        act = args.action
        if act in ("ls", "search"):
            hits = nb.search(
                stores,
                args.words if act == "search" else None,
                kind=args.kind,
                topic=args.topic,
                request=args.request,
                status=args.status,
            )
            for n in hits:
                print(n.text() if args.full else n.line())
            return 0
        if act == "show":
            for ref in args.words:
                print(nb.find(stores, ref)[1].text())
            return 0
        if len(stores) != 1:
            raise WorldError(f"{act}: one store at a time")
        store = stores[0]
        if act == "add":
            if not (args.kind and args.title):
                raise WorldError("add: --kind and --title")
            body = sys.stdin.read() if args.body in (None, "-") else args.body
            n = nb.add(
                store,
                kind=args.kind,
                title=args.title,
                body=body,
                topics=[t for t in (args.topic or "").split(",") if t],
                requests=[args.request] if args.request is not None else None,
                by=args.by,
                slug=args.slug,
            )
            print(f"{n.store}/{n.id}\t{n.path}")
            return 0
        if not args.words or not args.status:
            raise WorldError("set: ID and --status")
        _, n = nb.find(stores, args.words[0])
        nb.update(store, n, status=args.status, resolution=args.resolution)
        print(n.line())
        return 0
    except WorldError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def cmd_world(args: argparse.Namespace) -> int:
    """The persistent world (plan-phase11 §4): ``new`` / ``start`` / ``stop`` /
    ``snapshot`` / ``ledger`` run the server and its books; ``status`` is the read-only
    reconciler, on the live world or on a save opened as a throwaway instance."""
    from fgen.world import reconcile, run
    from fgen.world.state import World, WorldError, list_worlds

    try:
        return _world(args, reconcile, run, World, WorldError, list_worlds)
    except WorldError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _world(args, reconcile, run, World, WorldError, list_worlds) -> int:  # type: ignore[no-untyped-def]
    act = args.action
    if args.radius is None:
        args.radius = 150 if act in ("god", "ask") else 300
    if act == "ls":
        for w in list_worlds():
            info = run.server_info(w)
            state = f"running (pid {info['pid']}, udp {info['udp_port']})" if info else "stopped"
            print(f"{w.name}\t{state}\t{w.path}")
        return 0
    if act == "status" and args.save:
        return _world_status_save(args, reconcile, run, World)
    if not args.name:
        print("error: a world NAME is required", file=sys.stderr)
        return 2
    if act == "new":
        w = run.create(
            args.name,
            seed=args.seed,
            map_gen=args.map_gen,
            udp_port=args.port,
            from_save=Path(args.save) if args.save else None,
        )
        info = run.server_info(w)
        print(
            f"world {w.name}: seed {w.read_world()['seed']}, server pid {info['pid']}, "
            f"game port udp/{info['udp_port']}, save {w.save}",
            file=sys.stderr,
        )
        return 0
    w = World(args.name)
    if act == "start":
        rec = run.start(w)
        print(f"world {w.name}: started pid {rec['pid']}, udp/{rec['udp_port']}", file=sys.stderr)
        return 0
    if act == "stop":
        e = run.stop(w)
        print(f"world {w.name}: stopped at tick {e.get('tick')}", file=sys.stderr)
        return 0
    if act == "snapshot":
        p = run.snapshot(w)
        print(str(p))
        return 0
    if act in ("pause", "resume"):
        e = (run.pause if act == "pause" else run.resume)(w)
        state = "paused" if act == "pause" else "running"
        if e is None:
            print(f"world {w.name}: already {state} (no ledger line)", file=sys.stderr)
        else:
            print(f"world {w.name}: {state} at tick {e['tick']}", file=sys.stderr)
        return 0
    if act == "ledger":
        for e in w.ledger():
            print(json.dumps(e, sort_keys=True, ensure_ascii=False))
        return 0
    if act == "status":
        gd = _gd(args)
        srv = run.connect(w)
        try:
            rep = reconcile.reconcile(srv.rcon, gd, w.records(), radius=args.radius, world=w)
        finally:
            srv.rcon.close()
        w.ledger_append("status", tick=rep.tick, deviations=rep.deviations, by="reader")
        return _print_report(rep, gd, args.json)
    if act == "god":
        args.what = args.what[0] if args.what else None
        return _world_god(args, w, run)
    if act == "query":
        return _world_query(args, w, run)
    if act == "ports":
        return _world_ports(args, w)
    if act == "readout":
        return _world_readout(args, w)
    if act == "ask":
        return _world_ask(args, w, run)
    if act == "request":
        return _world_request(args, w)
    if act == "apply":
        return _world_apply(args, w)
    if act == "do":
        return _world_do(args, w)
    raise WorldError(f"unknown action {act!r}")


def _world_readout(args, w) -> int:  # type: ignore[no-untyped-def]
    """plan-phase18 §1.1: the belt readout of every deployed station (read only)."""
    from fgen.site import readout

    got = readout.world_rows(w, _gd(args))
    if args.json:
        print(json.dumps(got, indent=1, sort_keys=True))
        return 0
    print(
        f"{'station':12} {'product':24} {'class':5} {'links':>5} {'path':>5} {'detour':>6} "
        f"{'turns':>5} {'ugs':>4} {'cross':>5} {'beside':>6}"
    )
    worst = []
    for st in got:
        for cls in ("short", "long"):
            t = st["summary"][cls]
            if not t["links"]:
                continue
            print(
                f"{st['station']!s:12} {st['product']!s:24} {cls:5} {t['links']:5} "
                f"{t['path']:5} {t['detour']:6.2f} {t['turns']:5} {t['undergrounds']:4} "
                f"{t['crossings']:5} {t['beside']:6}"
            )
        worst += [(r["detour"], st["station"], r) for r in st["rows"]]
    print(f"\nshort links (<= {readout.SHORT} apart) by detour, worst first:")
    for d, station, r in sorted(
        (x for x in worst if x[2]["manhattan"] <= readout.SHORT), key=lambda x: -x[0]
    )[:10]:
        print(
            f"  {station}: {r['link']} ({r['material']}) {r['manhattan']} apart, path "
            f"{r['path']}, detour {d:.2f}, turns {r['turns']}, undergrounds "
            f"{r['undergrounds']}, crossings {r['crossings']}, beside {r['beside']}"
        )
    return 0


def _world_ports(args, w) -> int:  # type: ignore[no-untyped-def]
    """plan-phase17 §2.2: every open port and pole of the world's records (read only)."""
    from fgen.world import god

    op = god.open_ports(w)
    if args.json:
        print(json.dumps(op, indent=1, sort_keys=True))
        return 0

    def at(x: dict) -> str:
        t = x.get("tile")
        return f"({t[0]}, {t[1]})" if t else "?"

    print("spare outputs (supplies: {MATERIAL: PORT}):")
    for x in op["outputs"] or [{"port": "none"}]:
        if "material" in x:
            print(
                f"  {x['port']:32} {x['material']:24} free {x['free']:g}/s  at {at(x)}"
                f"  grid {x['grid']}"
            )
        else:
            print("  none")
    print("open inputs (deliver: PORT):")
    for x in op["inputs"] or [{"port": "none"}]:
        if "material" in x:
            print(
                f"  {x['port']:32} {x['material']:24} accepts {x['accepts']:g}/s  at {at(x)}"
                f"  grid {x['grid']}"
            )
        else:
            print("  none")
    print("plants (grid: PLANT):")
    for x in op["plants"]:
        print(
            f"  {x['plant']}: capacity {x['capacity_w'] / 1e6:.2f} MW, booked "
            f"{x['drawn_w'] / 1e6:.2f} MW, free {x['free_w'] / 1e6:.2f} MW by the books "
            "(grid_basis: measured reads the grid instead)"
        )
    print("power ports (grid_at: RECORD):")
    for x in op["poles"]:
        print(f"  {x['record']:32} {x['entity']:24} at {at(x)}  grid {x['grid']}")
    return 0


def _world_ask(args, w, run) -> int:  # type: ignore[no-untyped-def]
    """plan-phase12 §6: the planner's siting questions, on a throwaway instance of a
    snapshot (never the live world); the question file goes under
    ``world/NAME/decisions/`` for the planner to answer."""
    from fgen.world import god
    from fgen.world import query as wq

    gd = _gd(args)
    params = json.loads(args.params) if args.params else None
    snap = wq.latest_snapshot(w) if args.snapshot in ("latest", "new") else Path(args.snapshot)
    out = Path(args.out or (w.path / "decisions" / f"questions-{args.product}-{args.rate:g}.json"))
    with run.instance(snap) as srv:
        q = god.write_questions(
            w,
            srv,
            gd,
            product=args.product,
            rate=args.rate,
            params=params,
            radius=args.radius,
            out=out,
            by="planner",
            extra=_co_products(srv, gd, args),
        )
    found = ", ".join(f"{r} x{len(v['candidates'])}" for r, v in q["patches"].items())
    print(f"wrote {out}: {found}")
    return 0


def _packs(args) -> tuple[str, ...] | None:  # type: ignore[no-untyped-def]
    """``--packs a,b``: every pack the labs' technologies take (the product among them)."""
    if not getattr(args, "packs", None):
        return None
    got = tuple(x for x in args.packs.split(",") if x)
    return tuple(sorted({*got, args.product}))


def _buffers(args) -> dict[str, dict[str, Any]]:  # type: ignore[no-untyped-def]
    """``--buffer MATERIAL[:GROW]`` (repeatable; holo 2026-11-11)."""
    out: dict[str, dict[str, Any]] = {}
    for text in getattr(args, "buffer", None) or []:
        m, _, grow = str(text).partition(":")
        out[m] = {} if not grow else {"grow_to": float(grow) or None}
    return out


def _mines(args) -> dict[str, dict[str, Any]]:  # type: ignore[no-untyped-def]
    """``--mine MATERIAL`` (repeatable; holo 2026-11-11): the whole patch, one outlet."""
    return {str(m): {} for m in getattr(args, "mine", None) or []}


def _outlet(args) -> dict[str, Any] | None:  # type: ignore[no-untyped-def]
    """``--outlet N`` (plan-phase15 §2.1): the product leaves by N spare ports, no labs."""
    n = getattr(args, "outlet", None)
    return None if n is None else {"ports": int(n)}


def _anchors(args) -> dict[str, dict[str, Any]]:  # type: ignore[no-untyped-def]
    """``--anchor MATERIAL:SPARE[:RESERVE]`` (repeatable, plan-phase13 §2.1)."""
    out: dict[str, dict[str, Any]] = {}
    for text in getattr(args, "anchor", None) or []:
        parts = str(text).split(":")
        if len(parts) not in (2, 3):
            raise ValueError(f"--anchor {text!r}: want MATERIAL:SPARE[:RESERVE]")
        out[parts[0]] = {
            "spare": int(parts[1]),
            "reserve": float(parts[2]) if len(parts) == 3 else 0.0,
        }
    return out


def _supplies(args) -> dict[str, str]:  # type: ignore[no-untyped-def]
    """``--from MATERIAL=RECORD#PORT`` (repeatable, plan-phase13 §2.1)."""
    out: dict[str, str] = {}
    for text in getattr(args, "supply", None) or []:
        m, sep, ref = str(text).partition("=")
        if not sep or not m or not ref:
            raise ValueError(f"--from {text!r}: want MATERIAL=RECORD#PORT")
        out[m] = ref
    return out


def _co_products(srv, gd, args) -> dict[str, float] | None:  # type: ignore[no-untyped-def]
    """The other packs at the technologies' ratio, from the game (``god.lab_params``)."""
    from fgen.world import god

    packs = _packs(args)
    if not packs:
        return None
    techs = god.pack_technologies(srv.rcon, gd, args.product, packs)
    return god.co_products(god.lab_params(techs, args.rate, args.product))


def _world_request(args, w) -> int:  # type: ignore[no-untyped-def]
    """List the requests and their verdicts; with an id, print that request and its result."""
    from fgen.world import request as wr

    if args.what:
        rid = int(args.what[0])
        req = wr.load(w, rid)
        shown = {
            "request": rid,
            "note": req.note,
            "items": [{"index": i.index, "kind": i.kind, **i.body} for i in req.items],
            "result": wr.answered(w, rid),
        }
        print(json.dumps(shown, indent=1, ensure_ascii=False, default=str))
        return 0
    rows = wr.listing(w)
    if args.json:
        print(json.dumps(rows, indent=1))
        return 0
    if not rows:
        print(f"world {w.name}: no requests yet ({wr.requests_dir(w)})")
    for r in rows:
        state = ", ".join(r["verdicts"]) if r["answered"] else "pending"
        bad = f"  ERROR {r['error']}" if r["error"] else ""
        print(f"{r['id']:03d}\t{' '.join(r['kinds']) or '-'}\t{state}{bad}")
    return 0


def _world_apply(args, w) -> int:  # type: ignore[no-untyped-def]
    """The outer agent's verdicts on one request: refuse by index with a reason, grant
    ``other`` items with what was done by hand, execute the rest; result file + ledger."""
    from fgen.world import request as wr

    if not args.what:
        print("error: apply wants a request id", file=sys.stderr)
        return 2
    rid = int(args.what[0])
    only = {int(x) for x in args.only.split(",") if x} if args.only else None
    out = wr.apply(
        w,
        _gd(args),
        rid,
        refuse=wr.parse_marks(args.refuse),
        grant=wr.parse_marks(args.grant),
        only=only,
        snapshot_after=not args.no_snapshot,
        pause_after=not args.no_pause,
    )
    for v in out.verdicts:
        why = f": {v.reason}" if v.reason else ""
        print(f"[{v.index}] {v.kind}: {v.verdict}{why}", file=sys.stderr)
    print(
        f"result {wr.result_path(w, rid)}; snapshot {out.snapshot}; paused {out.paused}",
        file=sys.stderr,
    )
    return 0 if all(v.verdict != "failed" for v in out.verdicts) else 1


def _world_do(args, w) -> int:  # type: ignore[no-untyped-def]
    """plan-phase16 (direct play): run the items of a JSON file (a request body) now, as
    the player; filed as the next request, ``by: player`` in the ledger, no verdicts."""
    from fgen.world import request as wr

    if not args.what:
        print("error: do wants a JSON file (a request body)", file=sys.stderr)
        return 2
    src = args.what[0]
    raw = json.loads(sys.stdin.read() if src == "-" else Path(src).read_text())
    kw = {"snapshot_after": not args.no_snapshot, "pause_after": not args.no_pause}
    if args.rehearse:
        from fgen.world import rehearse, run

        snap = {"latest": None, "new": None}.get(args.snapshot, Path(args.snapshot))
        if args.snapshot == "new":
            snap = run.snapshot(w)
        c, rid, out = rehearse.rehearse(w, _gd(args), raw, snapshot=snap, **kw)
        print(f"rehearsal in {c.path} (server log {c.workdir / 'server.log'})", file=sys.stderr)
        w = c
    else:
        rid, out = wr.do(w, _gd(args), raw, **kw)
    for v in out.verdicts:
        why = f": {v.reason}" if v.reason else ""
        print(f"[{v.index}] {v.kind}: {v.verdict}{why}", file=sys.stderr)
    print(
        f"result {wr.result_path(w, rid)}; snapshot {out.snapshot}; paused {out.paused}",
        file=sys.stderr,
    )
    return 0 if all(v.verdict != "failed" for v in out.verdicts) else 1


def _world_query(args, w, run) -> int:  # type: ignore[no-untyped-def]
    """plan-phase11 §9: the planner's questions, answered from a snapshot on a throwaway
    instance; never the live world. No queries: list what a name resolves to."""
    from fgen.world import query as wq
    from fgen.world.state import WorldError

    if not args.what and not args.lua:
        for name, f in wq.available(w):
            desc = wq.describe(wq.resolve(name, w)).splitlines()
            print(f"{name}\t{f}\n  {desc[0] if desc else ''}")
        return 0
    qs = [wq.resolve(spec, w) for spec in args.what]
    if args.lua:
        qs.append(wq.inline(args.lua))
    gd = _gd(args)
    a = {
        "lane_full": gd.constant("belt_items_per_tile") / gd.constant("belt_lanes"),
        "ticks_per_second": gd.constant("ticks_per_second"),
        **wq.parse_args(args.arg),
    }
    if args.snapshot == "latest":
        snap = wq.latest_snapshot(w)
    elif args.snapshot == "new":
        snap = run.snapshot(w)
    else:
        snap = Path(args.snapshot)
        if not snap.exists():
            raise WorldError(f"no save at {snap}")
    kw = {"max_bytes": args.max_bytes} if args.max_bytes else {}
    res = wq.run(snap, qs, a, world=w, **kw)
    print(json.dumps(res.to_json(), ensure_ascii=False, indent=None if args.json else 1))
    return 0 if res.ok else 1


def _world_god(args, w, run) -> int:  # type: ignore[no-untyped-def]
    """plan-phase11 item 1: ``ask`` (the question file on the world's map), ``deploy``
    (the station with its labs; ``--dry-run`` plans only), ``research`` (queue what
    the pack researches). Every act is on the ledger."""
    from fgen.gen.base import Infeasible
    from fgen.site.build import ContractUnmet
    from fgen.site.decide import Decisions
    from fgen.world import god
    from fgen.world.state import WorldError

    what = args.what or "deploy"
    if what not in ("ask", "deploy", "research"):
        raise WorldError(f"god: unknown act {what!r} (ask / deploy / research)")
    gd = _gd(args)
    params = json.loads(args.params) if args.params else None
    lab = json.loads(args.lab) if args.lab else None
    srv = run.connect(w)
    try:
        if what == "ask":
            out = Path(
                args.out or (w.path / "decisions" / f"questions-{args.product}-{args.rate:g}.json")
            )
            q = god.write_questions(
                w,
                srv,
                gd,
                product=args.product,
                rate=args.rate,
                params=params,
                radius=args.radius,
                out=out,
                extra=_co_products(srv, gd, args),
            )
            print(
                f"wrote {out}: "
                + ", ".join(f"{r} x{len(v['candidates'])}" for r, v in q["patches"].items())
            )
            return 0
        if what == "research":
            rep = god.research(w, srv, gd, args.product, trigger=args.trigger, packs=_packs(args))
            print(json.dumps(rep, sort_keys=True))
            return 0
        dec = Decisions.load(args.decisions) if args.decisions else None
        try:
            rep = god.deploy_station(
                w,
                srv,
                gd,
                product=args.product,
                rate=args.rate,
                decisions=dec,
                params=params,
                radius=args.radius,
                margin=args.margin,
                window_s=args.window,
                trigger=args.trigger,
                dry_run=args.dry_run,
                lab=lab,
                station=args.station,
                packs=_packs(args),
                anchors=_anchors(args),
                buffers=_buffers(args),
                mines=_mines(args),
                blocks=list(getattr(args, "block", None) or []),
                outlet=_outlet(args),
                supplies=god.resolve_supplies(w, _supplies(args)),
            )
        except (Infeasible, ContractUnmet) as exc:
            reason = getattr(exc, "reason", None) or str(exc)
            print(f"error: {type(exc).__name__}: {reason}", file=sys.stderr)
            return 1
    finally:
        srv.rcon.close()
    if args.json:
        print(json.dumps(rep, sort_keys=True, default=str))
        return 0
    if rep.get("render"):
        print(rep["render"])
    units = ", ".join(f"{n} ({f})" for n, f in rep["units"].items())
    print(f"units: {units}", file=sys.stderr)
    if "labs" in rep:
        print(f"labs: {rep['labs']} for {', '.join(rep['order'])}", file=sys.stderr)
    else:  # an outlet station (plan-phase15 §2.1)
        spare = [p for a in rep["anchors"].values() for p in a["spare_ports"]]
        print(f"outlet: {rep['product']} at {', '.join(spare)}", file=sys.stderr)
    if rep["dry_run"]:
        print("dry run: nothing built, nothing written", file=sys.stderr)
        return 0
    b = rep["built"]
    research = (
        f"; research queue: {rep['research']['queue']}; "
        f"waits on: {sorted(rep['waits_on']) or 'nothing'}"
        if "research" in rep
        else ""
    )
    print(
        f"built {b['entities']} entities ({b['revived']} revived, {len(b['failed'])} failed), "
        f"sha {rep['blueprint_sha']}; recipes unlocked: {rep['recipes_unlocked'] or 'none'}"
        + research,
        file=sys.stderr,
    )
    return 0


def _world_status_save(args, reconcile, run, World) -> int:  # type: ignore[no-untyped-def]
    """The reconciler on a save: a throwaway instance (measurement lock), the records
    of ``--world`` if given, nothing written anywhere."""
    gd = _gd(args)
    records = World(args.name).records() if args.name else []
    with run.instance(Path(args.save)) as srv:
        rep = reconcile.reconcile(srv.rcon, gd, records, radius=args.radius)
    return _print_report(rep, gd, args.json)


def _print_report(rep, gd, as_json: bool) -> int:  # type: ignore[no-untyped-def]
    from fgen.world.reconcile import sentences

    if as_json:
        print(json.dumps(rep.to_json(), sort_keys=True, default=str))
    else:
        for line in sentences(rep, gd):
            print(line)
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    from fgen.sim import verify

    ids = [int(x) for x in args.ids.split(",")] if args.ids else None
    gd = _gd(args)
    with _server(args) as srv:
        results = verify.run(srv, gd, ids, speed=args.speed)
    for r in results:
        print(json.dumps(r, sort_keys=True, default=str))
    for r in results:
        mark = {True: "holds", False: "DIFFERS", None: "n/a"}[r["holds"]]
        print(f"[{r['id']}] {mark}: {r['item']}: {r['conclusion']}", file=sys.stderr)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="fgen", description="Factorio blueprint generator")
    parser.add_argument("--data", help="data-raw-dump.json to use instead of the seed data")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("decode", help="blueprint string (or file) -> pretty JSON")
    p.add_argument("blueprint")
    p.set_defaults(fn=cmd_decode)

    p = sub.add_parser("encode", help="JSON file -> blueprint string")
    p.add_argument("json_file")
    p.set_defaults(fn=cmd_encode)

    p = sub.add_parser("render", help="blueprint string (or file) -> ASCII")
    p.add_argument("blueprint")
    p.add_argument("--rulers", action="store_true")
    p.set_defaults(fn=cmd_render)

    p = sub.add_parser(
        "draw",
        help="blueprints / judge submissions -> SVG or an HTML page (one panel each)",
    )
    p.add_argument(
        "inputs", nargs="+", help="blueprint string, or a file: string, JSON, submission"
    )
    p.add_argument(
        "-o",
        "--out",
        required=True,
        help="NAME.html / .png / .gif (any number, stacked) or NAME.svg (one); "
        "png and gif need --extra draw",
    )
    p.add_argument("--seconds", type=float, default=2.4, help="GIF loop length (about)")
    p.add_argument(
        "--numbers",
        default=None,
        help="JSON with per-entity / per-lane numbers by scenario (fgen.layout.view): "
        "an animated page with hover and speed control (.html), or a still of it (.png)",
    )
    p.add_argument("--title", default=None)
    p.add_argument(
        "--check",
        action="store_true",
        help="mark validate()'s violations in red (dead-end belts are not marked)",
    )
    p.set_defaults(fn=cmd_draw)

    p = sub.add_parser("validate", help="blueprint string (or file) -> violations")
    p.add_argument("blueprint")
    p.set_defaults(fn=cmd_validate)

    d = SmeltingRowParams()
    p = sub.add_parser("gen", help="run a generator (mining: on a painted case, see --case)")
    p.add_argument("family", choices=["smelting", "mining", "direct-chain"])
    p.add_argument("--rate", type=float, default=None, help=f"default {d.target_rate:g}")
    p.add_argument("--recipe", default=None, help=f"default {d.recipe} (direct-chain: circuit)")
    p.add_argument("--furnace", default=d.furnace)
    p.add_argument("--belt", default=None, help=f"default {d.belt}")
    p.add_argument("--inserter", default=None, help=f"default {d.inserter}")
    p.add_argument("--machine", default="assembling-machine-1", help="direct-chain")
    p.add_argument(
        "--layout", choices=["solver", "baseline"], default="solver", help="direct-chain"
    )
    p.add_argument("--time-limit", type=float, default=60.0, help="direct-chain: solver seconds")
    p.add_argument(
        "--backend",
        choices=["auto", "exhaustive", "cpsat"],
        default=None,
        help="direct-chain: period solver (auto = cpsat if OR-Tools is installed)",
    )
    p.add_argument(
        "--extra-inserters", default=None, help="direct-chain: comma list of tiers to mix in"
    )
    p.add_argument("--pole", default=None, help=f"default {d.pole}")
    p.add_argument("--mirror", action="store_true", help="direct-chain: mirror the machines")
    p.add_argument(
        "--preset",
        choices=["compact", "cheap", "simple"],
        default="compact",
        help="direct-chain: objective after the hard constraints",
    )
    p.add_argument(
        "--prove", action="store_true", help="direct-chain: prove the best (slow; default anytime)"
    )
    p.add_argument(
        "--palette",
        choices=["full", "given"],
        default="full",
        help="direct-chain: every tier in the data (default) or only the given ones",
    )
    p.add_argument(
        "--exclude", default=None, help="direct-chain: comma list to drop from the palette"
    )
    p.add_argument(
        "--simulate",
        action="store_true",
        help="smelting/direct-chain: also measure the unit in headless (off by default)",
    )
    p.add_argument("--warmup", type=float, default=60.0, help="--simulate: warm-up, game seconds")
    p.add_argument(
        "--keep-save",
        metavar="LABEL",
        help="--simulate: leave the unit in the map and keep the save as saves/LABEL.zip "
        "(or $FGEN_SAVE_DIR/LABEL.zip); publish it with bin/publish-save.sh",
    )
    p.add_argument("--attach", metavar="PORT", help="--simulate: use a running server's RCON port")
    p.add_argument("--password", default="fgen", help="RCON password with --attach")
    p.add_argument("--case", default="rect-2belt", help="mining: painted case name")
    p.add_argument("--resource", default=None, help="mining")
    p.add_argument("--drill", default=None, help="mining")
    p.add_argument("--axis", choices=["x", "y"], default=None, help="mining")
    p.add_argument("--flow", choices=["+", "-"], default=None, help="mining")
    p.add_argument("--max-belts", type=int, default=None, help="mining")
    p.add_argument("--min-ore", type=int, default=None, help="mining: min_ore_tiles_per_drill")
    p.add_argument("--sides", type=int, default=d.sides)
    p.add_argument("--fuel", default=d.fuel)
    p.add_argument("--no-fuel-lane", action="store_true")
    p.add_argument("--json", action="store_true", help="print predict() as JSON")
    p.set_defaults(fn=cmd_gen)

    p = sub.add_parser("sweep", help="parameter sweep -> characterization/")
    p.add_argument(
        "family",
        choices=["smelting", "mining", "site", "direct-chain", "fluid", "palette", "solver-time"],
    )
    p.add_argument("--procs", default="1,4", help="solver-time: process counts to run")
    p.add_argument(
        "--real-map", action="store_true", help="mining/site: end-to-end run on the ore map"
    )
    p.add_argument("--out-dir", default="characterization")
    p.add_argument("--measure", action="store_true", help="measure each unit in headless")
    p.add_argument(
        "--measure-missing",
        action="store_true",
        help="with --measure (direct-chain, fluid, palette): keep the measurement of every "
        "blueprint the table has measured, measure only the others",
    )
    p.add_argument("--warmup", type=float, default=60.0, help="warm-up, game seconds")
    p.add_argument("--sample-s", type=float, default=10.0, help="sample period, game seconds")
    p.add_argument("--samples", type=int, default=6)
    p.add_argument("--speed", type=float, default=64.0, help="game.speed while measuring")
    p.add_argument("--attach", metavar="PORT", help="use a running server's RCON port")
    p.add_argument("--password", default="fgen", help="RCON password with --attach")
    p.add_argument(
        "--only",
        default=None,
        help="site / solver-time: comma list of cases to run (site: flat, real-map, red-science, "
        "green-science; solver-time: case names); the others keep their old rows",
    )
    p.add_argument(
        "--keep-save",
        metavar="LABEL",
        help="site --real-map: leave the last science site in the map and keep the save "
        "as saves/LABEL.zip (or $FGEN_SAVE_DIR/LABEL.zip); publish it with bin/publish-save.sh",
    )
    p.add_argument(
        "--decisions",
        metavar="FILE",
        help="site --real-map: answer file (config/decisions/*.json) for the siting and "
        "placement questions; rows are named <case>@<name>",
    )
    p.add_argument(
        "--radius",
        type=int,
        default=None,
        help="site --real-map: snapshot radius for candidate patches (default 150, or "
        "300 with --decisions)",
    )
    p.add_argument(
        "--rates",
        default=None,
        help="site --real-map: comma list of science-station tiers to run (default all)",
    )
    p.add_argument(
        "--library",
        metavar="DIR",
        default=None,
        help="blueprint library to add every solution to (default $FGEN_LIBRARY or blueprints)",
    )
    p.add_argument("--no-library", action="store_true", help="do not write the blueprint library")
    p.set_defaults(fn=cmd_sweep)

    p = sub.add_parser(
        "ask", help="write judgment questions for an agent (site: siting; chain: period types)"
    )
    p.add_argument("what", choices=["site", "chain"])
    p.add_argument("--product", default="logistic-science-pack")
    p.add_argument("--rate", type=float, default=1.0)
    p.add_argument("--recipe", default=None, help="chain: the recipe (default: circuit)")
    p.add_argument(
        "--params",
        default=None,
        help="chain: further DirectChainParams fields as a JSON object (a variant file's "
        "`base`: belt_inputs, intermediates, palette, exclude, max_lane_consumers, ...); "
        "site: the SiteParams fields the station is planned with (chains, mining, power, "
        "water, window_s, headroom, resources; default power steam, water pump, every "
        "resource the recipes reach), as the site variant file's `base` will have them",
    )
    p.add_argument(
        "--no-plan",
        action="store_true",
        help="site: skip planning the station once on the default patches (the question's "
        "`planned` facts; it solves the chains, offline after the snapshot: about 1 min for "
        "red 1/s (46 s), 4-6 min for blue 0.5/s (236 s with AM2 chains, 364 s with AM3 / "
        "AM3 / AM2; docs/scripts.md))",
    )
    p.add_argument(
        "--no-static",
        action="store_true",
        help="chain: skip the static refutations (reach and per-level facts; they take "
        "seconds to minutes on recipes with many period types)",
    )
    p.add_argument(
        "--radius",
        type=int,
        default=None,
        help="site: snapshot radius for candidates (default 300; when a needed resource has "
        "no candidate in it the snapshot is retaken at the probed radius in the same run -- "
        "give a number to pin it: then the question only notes the radius to ask for)",
    )
    p.add_argument("--out", default="questions.json")
    p.add_argument(
        "--snapshot-out",
        default=None,
        help="also write the terrain snapshot (before clearing) to this file (.json or "
        ".json.gz), the `terrain` of mining / site variant files",
    )
    p.add_argument(
        "--ore-budget",
        default=None,
        metavar="RES=X,...",
        help="site: items/s available per resource (iron-ore=5,copper-ore=3); written as the "
        "question's `goal` with its verdict: the largest rate it allows (plan-phase9 F2)",
    )
    p.set_defaults(fn=cmd_ask)

    p = sub.add_parser(
        "compare",
        help="run every member of a variant file side by side -> compare/<name>.{jsonl,md}",
    )
    p.add_argument("file", help="variant file (config/variants/*.json)")
    p.add_argument(
        "--procs",
        type=int,
        default=None,
        help="processes (members run side by side; default half the cores: a CP-SAT model "
        "takes about 1.5 cores)",
    )
    p.add_argument("--out-dir", default="compare")
    p.add_argument("--only", default=None, help="comma list of variant names to run")
    p.add_argument(
        "--rank",
        choices=["compact", "cheap", "simple", "fewest", "first", "rate"],
        default=None,
        help="override the file's rank (rate: the largest predicted product rate first)",
    )
    p.add_argument(
        "--suggest",
        action="store_true",
        help="let infeasible members re-solve for suggestions (off by default: minutes each)",
    )
    p.add_argument(
        "--memo",
        action="store_true",
        help="share solved specs between members of a worker (rows that hit it are `(memo)`, "
        "their wall seconds are not their cost); default: every member from an empty memo",
    )
    p.add_argument(
        "--resume",
        action="store_true",
        help="reuse rows of an interrupted (<name>.partial.jsonl) or earlier run whose variant "
        "name and parameters are unchanged; build only the rest",
    )
    p.add_argument(
        "--measure",
        type=int,
        default=0,
        metavar="TOP_K",
        help="after building every member, measure the TOP_K best feasible rows in headless "
        "Factorio (one server; never while solving)",
    )
    p.add_argument("--warmup", type=float, default=60.0, help="--measure: warm-up, game seconds")
    p.add_argument("--sample-s", type=float, default=10.0, help="--measure: sample period")
    p.add_argument("--samples", type=int, default=6, help="--measure: samples")
    p.add_argument("--speed", type=float, default=64.0, help="--measure: game.speed")
    p.add_argument("--attach", metavar="PORT", help="--measure: use a running server's RCON port")
    p.add_argument("--password", default="fgen", help="RCON password with --attach")
    p.add_argument(
        "--choose",
        metavar="VARIANT",
        help="write this row of the table (and the question) into the file's `chosen`; "
        "generates nothing",
    )
    p.add_argument("--by", help="--choose: who chose")
    p.add_argument("--why", help="--choose: one sentence why")
    p.add_argument(
        "--library",
        metavar="DIR",
        default=None,
        help="blueprint library to add every solution to (default $FGEN_LIBRARY or blueprints)",
    )
    p.add_argument("--no-library", action="store_true", help="do not write the blueprint library")
    p.set_defaults(fn=cmd_compare)

    p = sub.add_parser(
        "blueprint",
        help="the blueprint library: show SHA / ls / rerank --rank PRESET / periods --rate X / "
        "tile PSHA --rate X (no solving)",
    )
    p.add_argument("action", choices=["show", "ls", "rerank", "periods", "tile", "plans", "plan"])
    p.add_argument(
        "sha", nargs="?", default=None, help="show / tile / plan: a sha or a unique prefix"
    )
    p.add_argument("--string", action="store_true", help="plan: the blueprint string")
    p.add_argument("--family", default=None, help="ls / rerank / periods: only this family")
    p.add_argument(
        "--recipe", default=None, help="ls / rerank / periods: only this recipe / product"
    )
    # plan-phase9 F3: the minimal unit, tiled to the rate
    p.add_argument(
        "--rate",
        type=float,
        default=None,
        help="periods / tile: the rate to meet; k = ceil(rate / period rate)",
    )
    p.add_argument("--k", type=int, default=None, help="tile: the copies (instead of --rate)")
    p.add_argument(
        "--rank",
        choices=["compact", "cheap", "simple", "fewest", "rate"],
        default=None,
        help="rerank: the preset whose terms order each question's solutions (rate: per "
        "recipe across rates, the largest rate first; plan-phase9 F2)",
    )
    # plan-phase9 F2: task-level constraints the stored solutions must meet
    p.add_argument("--max-area", type=int, default=None, help="rerank: unit area at most")
    p.add_argument("--max-machines", type=int, default=None, help="rerank: machines at most")
    p.add_argument(
        "--allowed",
        default=None,
        help="rerank: comma list of the inserters / poles / belts / underground belts a "
        "solution may use (read off its blueprint)",
    )
    p.add_argument(
        "--library",
        metavar="DIR",
        default=None,
        help="the library (default $FGEN_LIBRARY or blueprints)",
    )
    p.set_defaults(fn=cmd_blueprint)

    p = sub.add_parser(
        "world",
        help="the persistent world (plan-phase11/12/13): new / start / stop / snapshot / "
        "pause / resume / status / ledger / ls / god / query / ask / request / apply",
    )
    p.add_argument(
        "action",
        choices=[
            "new",
            "start",
            "stop",
            "snapshot",
            "pause",
            "resume",
            "status",
            "ports",
            "readout",
            "ledger",
            "ls",
            "god",
            "query",
            "ask",
            "request",
            "apply",
            "do",
        ],
    )
    p.add_argument("name", nargs="?", default=None, help="world name (world/<name>/)")
    p.add_argument(
        "what",
        nargs="*",
        default=[],
        help="god: ask (question file on the world's map) / deploy (the station, default) / "
        "research (queue the pack's technologies); query: query names (world/NAME/queries/, "
        "config/queries/) or .lua paths, none lists them; request / apply: a request id; "
        "do: a JSON file of request items (or -), run now as the player",
    )
    p.add_argument(
        "--refuse",
        action="append",
        default=[],
        metavar="K:REASON",
        help="apply: refuse item K of the request with this reason; repeatable",
    )
    p.add_argument(
        "--grant",
        action="append",
        default=[],
        metavar="K:TEXT",
        help="apply: an 'other' item K done by hand, TEXT says what; repeatable",
    )
    p.add_argument("--only", default=None, help="apply: execute only these item indices (k,k)")
    p.add_argument(
        "--no-snapshot", action="store_true", help="apply: do not snapshot the world after"
    )
    p.add_argument(
        "--rehearse",
        action="store_true",
        help="do: run the items on a copy of the world (.cache/rehearse/) served from a "
        "snapshot (--snapshot); the live world and world/NAME/ are not touched; item kind "
        "'lua' runs only here",
    )
    p.add_argument(
        "--no-pause",
        action="store_true",
        help="apply: leave the world running after (default: paused when nobody is online)",
    )
    p.add_argument(
        "--snapshot",
        default="latest",
        help="query / ask / do --rehearse: latest (default), new (save the live world first) "
        "or a save path",
    )
    p.add_argument(
        "--arg",
        action="append",
        default=[],
        metavar="K=V",
        help="query: ARGS.K = V (JSON if it parses, else a string); repeatable",
    )
    p.add_argument("--lua", default=None, help="query: an inline query (Lua returning a table)")
    p.add_argument(
        "--max-bytes", type=int, default=None, help="query: refuse larger outputs (256 KB)"
    )
    p.add_argument(
        "--product", default="automation-science-pack", help="god: the station's product"
    )
    p.add_argument("--rate", type=float, default=0.5, help="god: items/s of the product")
    p.add_argument("--decisions", default=None, help="god deploy: answer file (siting, placement)")
    p.add_argument("--params", default=None, help="god: SiteParams fields as JSON (see ask site)")
    p.add_argument("--lab", default=None, help="god deploy: LabBankParams fields as JSON")
    p.add_argument(
        "--packs",
        default=None,
        metavar="A,B",
        help="god deploy / research, ask: every pack the labs' technologies take (the "
        "product among them); the station makes the others too",
    )
    p.add_argument(
        "--station",
        default=None,
        help="god deploy: name of this station when the world already holds one "
        "(records become <station>.<unit>)",
    )
    p.add_argument(
        "--anchor",
        action="append",
        default=[],
        metavar="MATERIAL:SPARE[:RESERVE]",
        help="god deploy: put an anchor unit on the material with SPARE free output ports "
        "and RESERVE items/s made for them (repeatable)",
    )
    p.add_argument(
        "--buffer",
        action="append",
        default=[],
        metavar="MATERIAL[:GROW]",
        help="god deploy: put a chest buffer on the material's way out of its producer; "
        "GROW = the rate its reserved ground is kept for (default: one belt; 0: none) "
        "(repeatable)",
    )
    p.add_argument(
        "--mine",
        action="append",
        default=[],
        metavar="MATERIAL",
        help="god deploy: mine the material's whole patch, one outlet, whatever this "
        "station takes (repeatable)",
    )
    p.add_argument(
        "--block",
        action="append",
        default=[],
        metavar="MATERIAL",
        help="god deploy: smelt the material in a double-row block (repeatable)",
    )
    p.add_argument(
        "--outlet",
        type=int,
        default=None,
        metavar="PORTS",
        help="god deploy: an outlet station -- no labs, the product (any material the "
        "station can make) leaves through PORTS spare ports for later stations",
    )
    p.add_argument(
        "--from",
        dest="supply",
        action="append",
        default=[],
        metavar="MATERIAL=RECORD#PORT",
        help="god deploy: take the material from a deployed unit's free port, e.g. "
        "iron-plate=red.iron-anchor#3 (repeatable)",
    )
    p.add_argument(
        "--out", default=None, help="god ask: question file (default under world/NAME/decisions/)"
    )
    p.add_argument(
        "--margin", type=int, default=45, help="god deploy: tiles cleared around the patches"
    )
    p.add_argument(
        "--window", type=float, default=7200.0, help="god deploy: no drill runs dry within it (s)"
    )
    p.add_argument(
        "--trigger", action="store_true", help="god: mark trigger prerequisites researched"
    )
    p.add_argument("--dry-run", action="store_true", help="god deploy: plan and route only")
    p.add_argument("--seed", type=int, default=None, help="new: map seed (default random)")
    p.add_argument(
        "--map-gen",
        default="ore-map-gen-settings.json",
        help="new: map-gen settings file in config/ (seed swapped in)",
    )
    p.add_argument("--port", type=int, default=34197, help="new: the game's UDP port")
    p.add_argument(
        "--save",
        default=None,
        help="new: start from this save instead of a fresh map; status: reconcile this save "
        "on a throwaway instance (with NAME: against that world's records)",
    )
    p.add_argument(
        "--radius",
        type=int,
        default=None,
        help="status: tiles around the spawn (300); god / ask: 150",
    )
    p.add_argument("--json", action="store_true", help="status / god: JSON instead of sentences")
    p.set_defaults(fn=cmd_world)

    p = sub.add_parser(
        "notes",
        help="the planner's notebook: per-world entries, general lessons, scaffold requests",
    )
    p.add_argument("action", choices=["ls", "search", "show", "add", "set"])
    p.add_argument("words", nargs="*", help="search: words (all must occur); show / set: ids")
    p.add_argument("--world", metavar="NAME", help="the world's own notes")
    p.add_argument("--general", action="store_true", help="lessons that hold on any save")
    p.add_argument("--scaffold", action="store_true", help="requests to change the scaffold")
    p.add_argument("--kind", help="filter / the new entry's kind")
    p.add_argument("--topic", help="filter by one topic / add: comma separated topics")
    p.add_argument("--request", type=int, help="filter by / attach a request number")
    p.add_argument("--status", help="filter (or 'all') / set: the new status")
    p.add_argument("--full", action="store_true", help="ls / search: print the entries")
    p.add_argument("--title", help="add: one line")
    p.add_argument("--body", help="add: the text ('-' or absent: stdin)")
    p.add_argument("--slug", help="add: ascii words for the file name")
    p.add_argument("--by", default="planner", help="add: who writes (planner / outer)")
    p.add_argument("--resolution", help="set: what was done about it (commit, reason)")
    p.set_defaults(fn=cmd_notes)

    p = sub.add_parser("verify", help="run the in-game VERIFY.md checks (needs headless)")
    p.add_argument("--ids", help="comma separated check ids (default: all)")
    p.add_argument("--speed", type=float, default=10.0, help="game.speed while checking")
    p.add_argument("--attach", metavar="PORT", help="use a running server's RCON port")
    p.add_argument("--password", default="fgen", help="RCON password with --attach")
    p.set_defaults(fn=cmd_verify)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.fn(args)
    except (ValueError, KeyError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
