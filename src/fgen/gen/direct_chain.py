"""Generator family 3: direct-insertion chain (plan-phase4a §1.2).

A recipe whose ingredient the same machine can also craft (electronic circuit <- copper
cable) is built as a row of **periods**: each period holds ``a`` producer machines and
``b`` consumer machines, the intermediate goes machine to machine through inserters
and never touches a belt, the raw materials come in on belts and the product leaves on
a belt. The period is the leaf: :func:`fgen.solve.cycle.solve` searches it (or
:func:`fgen.gen.direct_chain_baseline.baseline_period` writes the classic one by hand,
``layout="baseline"``), the unit is ``k`` copies along the belts.

Numbers (all from ``GameData``):

- the exact ratio ``a : b`` from crafting speeds and recipe amounts
  (:func:`fgen.solve.period.ratio`, 3:2 for circuits); a period may instead use
  ``b' < b`` consumers with ``a' = ceil(b' * a / b)`` producers (slight surplus of the
  intermediate, written into ``assumptions``);
- the period type and count ``k``: fewest machines with ``k * b' * rate >= target``;
- lane capacity for ``k`` periods sharing each lane: passed to the solver
  (``repeats``), so a mixed belt is only chosen while its lanes keep up.

Contract (phase 6a fields): one input port per raw material at the west end of its belt
(lane, per-lane rate, ``MinRate`` for the target, the belt's lane materials on its port
group), one output port at the east end of the product belt, one power port (first
pole). Input belts end at ``belt_terminals``.

Task-level constraints (plan-phase9 F2, fields ``max_area`` / ``max_period_area`` /
``max_machines`` / ``allowed_entities``; unset = none): the machine cap and the area
budget's footprint bound filter the period types after :func:`plans` (:func:`constrain`,
``plans()`` untouched); the area budget picks among the periods an unchanged solve
returned or saw (:func:`period_for`); the allowed entities narrow :func:`palette`. A
constraint that cannot be met raises with a ``task constraint:`` (provable) or ``over
budget:`` (unproven) reason, never relaxed.
"""

from __future__ import annotations

import hashlib
import math
import os
import pickle
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from fractions import Fraction
from pathlib import Path
from typing import Any, Literal

from fgen.blueprint import library
from fgen.data.runtime import NO_RESEARCH, RuntimeState
from fgen.data.schema import GameData
from fgen.gen import throughput as tp
from fgen.gen.base import CONSTRAINT, OVER_BUDGET, Infeasible
from fgen.geom import belt as beltgeom
from fgen.geom import footprint, inserter
from fgen.geom.vec import Tile
from fgen.layout import belt_run
from fgen.layout.model import (
    Interface,
    LaneMaterial,
    Layout,
    MinRate,
    PortGroup,
    PortSpace,
    Predicate,
    RateProfile,
    Role,
    Unit,
)
from fgen.layout.validate import Violation, validate_unit
from fgen.solve import cpsat, cycle
from fgen.solve import preset as presets
from fgen.solve.period import (
    FLOW,
    CycleSpec,
    Period,
    Stage,
    check_period,
    flows,
    period_from_json,
    period_json,
    tile,
)
from fgen.solve.preset import UNIT_PRESETS

_EPS = 1e-9
MAX_CONSUMERS = 4  # search-size bound on consumers per period (not a game number)
BACKENDS = ("auto", "exhaustive", "cpsat")


def resolve_backend(p: DirectChainParams) -> DirectChainParams:
    """``auto`` -> CP-SAT when installed; the exhaustive search (and the hand-written
    baseline) only take the given tiers and always prove (phase-4a behaviour)."""
    if p.backend == "auto":
        p = replace(p, backend="cpsat" if cpsat.available() else "exhaustive")
    if p.backend == "exhaustive" or p.layout == "baseline":
        p = replace(p, palette="given", prove=True)
    return p


MAX_LANE_CONSUMERS = 12  # search-size bound for lane periods (not a game number)


@dataclass(frozen=True)
class DirectChainParams:
    recipe: str = "electronic-circuit"
    target_rate: float = 2.0  # products per second
    machine: str = "assembling-machine-1"
    inserter: str = "fast-inserter"
    belt: str = "transport-belt"
    pole: str = "small-electric-pole"
    extra_inserters: tuple[str, ...] = ()  # solver: further tiers it may mix in
    layout: Literal["solver", "baseline"] = "solver"
    time_limit: float = 60.0  # solver, seconds per period
    # solver backend (plan-phase4b): "auto" = CP-SAT when OR-Tools is installed, else the
    # exhaustive search (the core install has no third-party dependency)
    backend: Literal["auto", "exhaustive", "cpsat"] = "auto"
    belt_inputs: tuple[str, ...] = ()  # craftable ingredients that come on belts anyway
    max_consumers: int = MAX_CONSUMERS  # final machines per period at most (search size)
    intermediates: Literal["auto", "direct", "lane"] = "auto"  # period kinds to consider
    max_lane_consumers: int = MAX_LANE_CONSUMERS  # lane periods: final machines at most
    # fluids (plan-phase5a): pipe entities, the machines' blueprint mirror flag
    pipe: str = "pipe"
    pipe_to_ground: str | None = "pipe-to-ground"
    mirror: bool = False
    # plan-phase4c: the objective preset after the hard constraints (compact / cheap /
    # simple, fgen.solve.preset); prove: the proving driver (characterization), else the
    # anytime one within time_limit; palette "full": every inserter, pole, belt and
    # underground belt of the data (minus ``exclude``) with inserter/pole/belt as the
    # primary tiers, "given": exactly inserter + extra_inserters, pole, belt
    preset: Literal["compact", "cheap", "simple"] = "compact"
    prove: bool = False
    palette: Literal["full", "given"] = "full"
    exclude: tuple[str, ...] = ()
    # plan-phase9 E1 (member selection, :func:`select_plans`; empty = every one): period
    # types by name (:func:`type_name`, or its base ``"1:5 x2"`` = every kind of that
    # ratio and count), sub-palette levels (``reach`` / ``no-underground`` / ``full``,
    # :func:`fgen.gen.portfolio.levels`), exact members ``"<type> <level>"``; and how
    # period types are compared: ``"plans"`` = the first type in plans() order with a
    # period (phase 9 A), or a unit preset of :data:`fgen.solve.preset.UNIT_PRESETS`
    period_types: tuple[str, ...] = ()
    levels: tuple[str, ...] = ()
    members: tuple[str, ...] = ()
    type_rank: str = "plans"
    # plan-phase9 F2 (task-level constraints, :func:`constrain`; None / () = none): the
    # unit's area (k x the period's area) and the period's own, the unit's machines, and
    # the inserters / poles / belts / underground belts the palette may use (a whitelist
    # on :func:`palette`; machines and pipes are not in it)
    max_area: int | None = None
    max_period_area: int | None = None
    max_machines: int | None = None
    allowed_entities: tuple[str, ...] = ()
    # plan-phase10 10A: the rate as the objective (:mod:`fgen.gen.max_rate`): the
    # largest rate (>= target_rate, a floor then) some period type within max_machines
    # / the area budget has a unit for; False: target_rate is the rate, as before
    maximize_rate: bool = False


# the E1 selection fields at the values that select everything (the phase-9 A behaviour):
# left out of the params a row or a unit's meta records (:func:`params_json`), so tables
# written before them keep their bytes and their keys
SELECTION_DEFAULTS: dict[str, Any] = {
    "period_types": (),
    "levels": (),
    "members": (),
    "type_rank": "plans",
}


# the F2 constraint fields at the values that constrain nothing: left out likewise
KNOB_DEFAULTS: dict[str, Any] = {
    "max_area": None,
    "max_period_area": None,
    "max_machines": None,
    "allowed_entities": (),
    "maximize_rate": False,  # plan-phase10 10A
}
# the entity types ``allowed_entities`` is about: the palette's four tiers
PALETTE_TYPES = ("inserter", "electric-pole", "transport-belt", "underground-belt")


def params_json(p: DirectChainParams) -> dict[str, Any]:
    """``asdict(p)`` without the selection and constraint fields at their defaults."""
    d = asdict(p)
    for k, v in {**SELECTION_DEFAULTS, **KNOB_DEFAULTS}.items():
        if d.get(k) == v:
            del d[k]
    return d


# DirectChainParams fields added after phase 4b (5a: pipes, mirror; 4c: preset, prove,
# palette) at the values that reproduce the earlier behaviour: sweeps key earlier
# measurements on the params without them
LEGACY = {
    "pipe": "pipe",
    "pipe_to_ground": "pipe-to-ground",
    "mirror": False,
    "preset": "compact",
    "prove": True,
    "palette": "given",
    "exclude": [],
    # plan-phase9 E1: the selection fields select everything (rows record them only when set)
    **{k: list(v) if isinstance(v, tuple) else v for k, v in SELECTION_DEFAULTS.items()},
    # plan-phase9 F2: the constraint fields constrain nothing
    **{k: list(v) if isinstance(v, tuple) else v for k, v in KNOB_DEFAULTS.items()},
}


@dataclass(frozen=True)
class ChainPlan:
    spec: CycleSpec  # one period
    periods: int  # k
    exact: tuple[int, int]  # exact producer : consumer ratio
    rate: float  # product per period
    product: str
    intermediate: str  # the first intermediate (the only one for one-level chains)
    intermediates: tuple[str, ...] = ()


def _names_of_type(gd: GameData, type_: str) -> list[str]:
    return sorted(n for n, e in gd.entities.items() if e.type == type_)


def palette(p: DirectChainParams, gd: GameData) -> dict[str, tuple[str, ...]]:
    """The tiers the solver may use (primary first): ``given`` the params' own; ``full``
    every entity of the type in the data the period can use (electric 1x1 inserters,
    all poles, all belts, the underground belt of each belt's speed), minus
    ``exclude``. ``allowed_entities`` (plan-phase9 F2), when set, keeps only the listed
    inserters, poles, belts and underground belts in either palette (a primary tier left
    out: the first remaining name, as ``exclude`` does)."""
    allowed = set(p.allowed_entities)

    def keep(n: str) -> bool:
        return not allowed or n in allowed

    if p.palette == "given":
        given = (p.inserter, *(i for i in p.extra_inserters if i != p.inserter))
        return {
            "inserters": tuple(n for n in given if keep(n)),
            "poles": tuple(n for n in (p.pole,) if keep(n)),
            "belts": tuple(n for n in (p.belt,) if keep(n)),
            "undergrounds": (),
        }

    def pick(type_: str, ok: Any = lambda e: True) -> list[str]:
        return [
            n
            for n in _names_of_type(gd, type_)
            if n not in p.exclude and keep(n) and ok(gd.entity(n))
        ]

    ins = pick("inserter", lambda e: e.is_electric and footprint.size(gd, e.name) == (1, 1))
    belts = pick("transport-belt")
    speeds = {gd.entity(b).speed for b in belts}
    ugs = pick("underground-belt", lambda e: e.speed in speeds)

    def primary(first: str, names: list[str]) -> tuple[str, ...]:
        return (first, *(n for n in names if n != first)) if first in names else tuple(names)

    return {
        "inserters": primary(p.inserter, ins),
        "poles": primary(p.pole, pick("electric-pole")),
        "belts": primary(p.belt, belts),
        "undergrounds": tuple(ugs),
    }


def _check_names(p: DirectChainParams, gd: GameData) -> None:
    def need(name: str, type_: str, field: str) -> None:
        e = gd.entities.get(name)
        if e is None or e.type != type_:
            opts = ", ".join(f"{field}={o!r}" for o in _names_of_type(gd, type_))
            raise Infeasible(f"{field}={name!r} is not a {type_}", [opts] if opts else [])

    if p.recipe not in gd.recipes:
        raise Infeasible(f"unknown recipe {p.recipe!r}")
    need(p.machine, "assembling-machine", "machine")
    need(p.belt, "transport-belt", "belt")
    need(p.inserter, "inserter", "inserter")
    need(p.pole, "electric-pole", "pole")
    if _fluids(p, gd):
        need(p.pipe, "pipe", "pipe")
        if p.pipe_to_ground is not None:
            need(p.pipe_to_ground, "pipe-to-ground", "pipe_to_ground")
        if not gd.entity(p.machine).fluid_boxes:
            raise Infeasible(f"{p.machine} has no fluid boxes for {p.recipe}")
    for n in p.extra_inserters:
        need(n, "inserter", "extra_inserters")
    if p.preset not in ("compact", "cheap", "simple"):
        raise Infeasible(
            f"preset={p.preset!r}", ["preset='compact'", "preset='cheap'", "preset='simple'"]
        )
    if p.palette not in ("full", "given"):
        raise Infeasible(f"palette={p.palette!r}", ["palette='full'", "palette='given'"])
    from fgen.gen.portfolio import LEVELS

    for lv in (*p.levels, *(split_member(e)[1] for e in p.members)):
        if lv not in LEVELS:
            raise Infeasible(
                f"level {lv!r} (levels / members) is not one of {list(LEVELS)}",
                [f"levels=({n!r},)" for n in LEVELS],
            )
    if p.type_rank != "plans" and p.type_rank not in UNIT_PRESETS:
        opts = ["plans", *UNIT_PRESETS]
        raise Infeasible(f"type_rank={p.type_rank!r}", [f"type_rank={o!r}" for o in opts])
    _check_constraints(p, gd)
    pal = palette(p, gd)
    if not pal["inserters"] or not pal["poles"] or not pal["belts"]:
        if p.allowed_entities:  # F2: the whitelist is the task's: a constraint, not a typo
            empty = [k for k in ("inserters", "poles", "belts") if not pal[k]]
            raise Infeasible(
                f"{CONSTRAINT} allowed_entities={list(p.allowed_entities)} leaves no "
                f"{' / '.join(empty)} in the {p.palette} palette"
            )
        raise Infeasible(f"exclude={p.exclude!r} leaves an empty palette")
    if not p.target_rate > 0:
        raise Infeasible("target_rate must be positive")
    if not set(gd.recipe(p.recipe).categories) & set(gd.entity(p.machine).crafting_categories):
        raise Infeasible(f"{p.machine} cannot craft {p.recipe}")
    if not all(gd.entity(n).is_electric for n in pal["inserters"]):
        raise Infeasible(
            "inserters between machines would never receive fuel",
            [f"inserter={n!r}" for n in _names_of_type(gd, "inserter") if gd.entity(n).is_electric],
        )
    if p.layout not in ("solver", "baseline"):
        raise Infeasible(f"layout={p.layout!r}", ["layout='solver'", "layout='baseline'"])
    if p.backend not in BACKENDS:
        raise Infeasible(f"backend={p.backend!r}", [f"backend={b!r}" for b in BACKENDS])
    if p.layout == "solver" and p.backend == "cpsat" and not cpsat.available():
        raise Infeasible(cpsat.INSTALL_HINT, ["backend='exhaustive'"], [{"backend": "exhaustive"}])


def _check_constraints(p: DirectChainParams, gd: GameData) -> None:
    """The F2 fields' values: positive integer budgets; ``allowed_entities`` names
    entities of the palette's four types (a typo is ``rejected``, with the names)."""
    for f in ("max_area", "max_period_area", "max_machines"):
        v = getattr(p, f)
        if v is not None and (isinstance(v, bool) or not isinstance(v, int) or v <= 0):
            raise Infeasible(f"{f}={v!r} must be a positive integer (or unset)")
    bad = [
        n
        for n in p.allowed_entities
        if not isinstance(n, str) or n not in gd.entities or gd.entity(n).type not in PALETTE_TYPES
    ]
    if bad:
        opts = [n for t in PALETTE_TYPES for n in _names_of_type(gd, t)]
        raise Infeasible(
            f"allowed_entities {bad} are not {' / '.join(PALETTE_TYPES)} entities",
            [f"allowed_entities may name: {', '.join(opts)}"],
        )


def machine_tiles(pl: ChainPlan, gd: GameData) -> int:
    """Tiles the unit's machines cover (they never overlap): a lower bound on its area."""
    return pl.periods * sum(
        st.count * math.prod(footprint.size(gd, st.machine)) for st in pl.spec.stages
    )


def unit_machines(pl: ChainPlan) -> int:
    """The unit's machines: the spec's stage counts times the period count."""
    return pl.spec.machines() * pl.periods


def constrain(
    p: DirectChainParams, gd: GameData, options: list[tuple[int, ChainPlan]]
) -> tuple[list[tuple[int, ChainPlan]], list[tuple[int, str]]]:
    """plan-phase9 F2: the period types ``options`` (``(index into plans(), plan)``) that
    the task-level constraints decided before solving leave, and a ``task constraint:``
    line for each one they rule out (``max_machines``: the type's machines; ``max_area``
    / ``max_period_area``: the machines' own footprint already exceeds it). No
    constraint set: ``options`` unchanged, no lines. ``plans()`` itself is untouched."""
    kept: list[tuple[int, ChainPlan]] = []
    out: list[tuple[int, str]] = []
    for i, pl in options:
        why = []
        n = unit_machines(pl)
        if p.max_machines is not None and n > p.max_machines:
            why.append(f"max_machines={p.max_machines}: needs {n} machines")
        lo = machine_tiles(pl, gd)
        if p.max_area is not None and lo > p.max_area:
            why.append(f"max_area={p.max_area}: its machines alone cover {lo} tiles")
        lo1 = lo // pl.periods
        if p.max_period_area is not None and lo1 > p.max_period_area:
            why.append(f"max_period_area={p.max_period_area}: its machines cover {lo1} tiles")
        if not why:  # plan-phase10 10E: the solver's own size bound, before any process
            why = floor_reasons(p, pl, gd)
        if why:
            out.append((i, f"{type_name(pl)}: {CONSTRAINT} " + "; ".join(why)))
        else:
            kept.append((i, pl))
    return kept, out


def solver_period_floor(spec: CycleSpec, gd: GameData) -> int | None:
    """plan-phase10 10E: the smallest period area the CP-SAT solve of ``spec`` searches
    (``None``: it searches none). Its models never go below the size bound
    ``cpsat._bounds`` (belt rows, machine tiles, fewest inserters and one pole fit the
    rows) at any height and skeleton, nor below its loose sizes; a sub-period tiling is
    ``g`` copies of the smaller spec's own floor. Static: no model, no row enumeration
    (milliseconds)."""
    import inspect

    from fgen.solve.period import belt_sets, input_lanes_ok

    sig = inspect.signature(cpsat.solve).parameters
    max_w, max_h = sig["max_width"].default, sig["max_height"].default

    def one(sp: CycleSpec, width: int) -> int | None:
        f = flows(sp, gd)
        if f.fluid_inputs or f.fluid_outputs:  # pipe models: no floor claimed here
            return None
        und, _ = cpsat.undominated(sp, gd)
        try:
            ctx = cpsat._Ctx(und, gd, 1)
        except ValueError:  # a spec the solver refuses itself: no floor claimed here
            return None
        sks = [
            bs
            for bs in belt_sets(ctx.flows, ctx.lanes, und.lane_items)
            if input_lanes_ok(bs, ctx.flows, ctx.lane_cap, ctx.lanes, 1)
        ]
        mh = max(h for _, h in ctx.msize)
        areas = [
            h * cpsat._bounds(ctx, h, b, width)
            for h in range(mh + 1, max_h + 1)
            for b in sks
            if cpsat._bounds(ctx, h, b, width) <= width
        ]
        areas += [w * h for b in sks for w, h in cpsat.loose_sizes(ctx, b, width, max_h)]
        return min(areas, default=None)

    out = one(spec, max_w)
    g = math.gcd(*(st.count for st in spec.stages))
    if g > 1:  # the sub-period tiling (cpsat.solve): g copies of the smaller spec's period
        sub = replace(spec, stages=tuple(replace(st, count=st.count // g) for st in spec.stages))
        f = one(sub, max_w // g)
        if f is not None:
            out = g * f if out is None else min(out, g * f)
    return out


def floor_reasons(p: DirectChainParams, pl: ChainPlan, gd: GameData) -> list[str]:
    """plan-phase10 10E: the area budgets a type cannot meet because the solver's
    smallest period (:func:`solver_period_floor`, ``k`` copies for the unit) already
    exceeds them; only for the CP-SAT solve (the exhaustive search and the hand-written
    period have other sizes) and only when a budget is set (nothing set: no work)."""
    if not has_area_budget(p) or p.layout != "solver" or resolve_backend(p).backend != "cpsat":
        return []
    lo1 = solver_period_floor(pl.spec, gd)
    if lo1 is None:
        return []
    why = []
    if p.max_area is not None and lo1 * pl.periods > p.max_area:
        why.append(
            f"max_area={p.max_area}: the solver's smallest period is {lo1} tiles "
            f"(x{pl.periods} = {lo1 * pl.periods})"
        )
    if p.max_period_area is not None and lo1 > p.max_period_area:
        why.append(f"max_period_area={p.max_period_area}: the solver's smallest period is {lo1}")
    return why


def has_area_budget(p: DirectChainParams) -> bool:
    return p.max_area is not None or p.max_period_area is not None


def within_budget(per: Period, pl: ChainPlan, p: DirectChainParams) -> bool:
    """The period (and its ``k`` copies) within the area budgets."""
    if p.max_period_area is not None and per.area > p.max_period_area:
        return False
    return p.max_area is None or per.area * pl.periods <= p.max_area


def _budget_text(p: DirectChainParams) -> str:
    return ", ".join(
        f"{f}={getattr(p, f)}" for f in ("max_area", "max_period_area") if getattr(p, f)
    )


def _fluids(p: DirectChainParams, gd: GameData) -> bool:
    """The recipe takes or makes a fluid (pipes in the period)."""
    r = gd.recipe(p.recipe)
    return any(gd.is_fluid(n) for n, _ in (*r.ingredients, *r.results))


def _producer(gd: GameData, item: str, machine: str, exclude: str) -> str | None:
    cats = set(gd.entity(machine).crafting_categories)
    # phase 10: a recipe that takes or makes a fluid is never an intermediate stage (the
    # seed gained ``sulfur``, water + gas, which the chemical plant would otherwise chain
    # into sulfuric acid); its product comes on a belt from its own unit
    names = sorted(
        r
        for r, rp in gd.recipes.items()
        if r != exclude
        and rp.results
        and rp.results[0][0] == item
        and set(rp.categories) & cats
        and not any(gd.is_fluid(n) for n, _ in (*rp.ingredients, *rp.results))
    )
    return names[0] if names else None


def tree(p: DirectChainParams, gd: GameData) -> list[tuple[str, str]]:
    """``(item, recipe)`` for every ingredient (at any depth) the machine can craft,
    except ``belt_inputs``: the intermediates the chain makes itself. A fluid is never
    an intermediate (it comes on a pipe: the period model has no fluid made and used
    inside it); phase 10 seeded ``light-oil-cracking``, which the chemical plant can
    craft and whose product is the plastic recipe's petroleum gas."""
    raw = set(p.belt_inputs)
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    queue = [p.recipe]
    while queue:
        for n, _ in gd.recipe(queue.pop(0)).ingredients:
            if n in raw or n in seen or gd.is_fluid(n):
                continue
            r = _producer(gd, n, p.machine, p.recipe)
            if r is not None:
                seen.add(n)
                out.append((n, r))
                queue.append(r)
    return out


def exact_counts(p: DirectChainParams, gd: GameData) -> dict[str, Fraction]:
    """Machines of each intermediate recipe per final machine, both at full speed
    (copper cable per circuit machine: 3/2)."""
    inter = tree(p, gd)
    q: dict[str, Fraction] = {p.recipe: Fraction(1)}
    pending = list(inter)
    while pending:
        for item, r in list(pending):
            users = [rr for rr in q if item in dict(gd.recipe(rr).ingredients)]
            if any(item in dict(gd.recipe(r2).ingredients) and r2 not in q for _, r2 in pending):
                continue  # a consumer of this item has no count yet
            need = sum(
                (q[u] * Fraction(tp.ingredient_rates(gd, u, p.machine)[item]) for u in users),
                Fraction(0),
            )
            q[r] = (need / Fraction(tp.machine_rate(gd, r, p.machine))).limit_denominator(1000)
            pending.remove((item, r))
    return {r: v for r, v in q.items() if r != p.recipe}


def plans(p: DirectChainParams, gd: GameData) -> list[ChainPlan]:
    """Every period type with the count ``k`` that meets the target, fewest machines
    first (ties: direct insertion before lanes, then closer to the exact ratio).

    A type is ``b'`` final machines plus ``ceil(b' * exact)`` machines per intermediate
    recipe, of one of these kinds: **direct** (intermediates machine to machine, ``b' <=
    max_consumers``) or **lane** (intermediates dropped onto a lane of an input belt
    upstream of their consumers, ``b' <= max_lane_consumers``; the fallback when one
    producer would have to reach more consumers than inserters can): first only the
    final recipe's own ingredients on lanes, then every intermediate. ``intermediates``
    restricts the kinds."""
    p = resolve_backend(p)
    _check_names(p, gd)
    inter = tree(p, gd)
    # plan-phase10 10D: a one-stage chain of an item recipe is asked for by naming its
    # belt inputs (the chemical-science pack with engines and advanced circuits on
    # belts); without them a recipe with nothing to make inside stays refused
    if not inter and not _fluids(p, gd) and not p.belt_inputs:
        raise Infeasible(
            f"no ingredient of {p.recipe} can be made by {p.machine}: nothing to chain"
        )
    q = exact_counts(p, gd)
    rate = tp.machine_rate(gd, p.recipe, p.machine)
    product = tp.main_product(gd, p.recipe)[0]
    den = math.lcm(*(v.denominator for v in q.values()))
    if not inter:
        # one stage (a fluid recipe without intermediates): b' machines per period,
        # no more than the target needs
        den = max(1, math.ceil(p.target_rate / rate - _EPS))
    kinds: list[tuple[int, tuple[str, ...], int]] = []  # (rank, lane items, most b')
    if p.intermediates in ("auto", "direct"):
        kinds.append((0, (), min(den, p.max_consumers)))
    if p.intermediates in ("auto", "lane"):
        # the final recipe's own intermediates on lanes (deeper ones machine to machine),
        # then every intermediate on a lane
        final_ings = {n for n, _ in gd.recipe(p.recipe).ingredients}
        for lane_items in (
            tuple(i for i, _ in inter if i in final_ings),
            tuple(i for i, _ in inter),
        ):
            if lane_items and all(lane_items != li for _, li, _ in kinds):
                kinds.append((len(kinds), lane_items, min(den, p.max_lane_consumers)))
    options = []
    pal = palette(p, gd)
    for rank, lane_items, most in kinds:
        for b in range(1, most + 1):
            counts = {r: math.ceil(b * v - _EPS) for r, v in q.items()}
            k = max(1, math.ceil(p.target_rate / (b * rate) - _EPS))
            spec = CycleSpec(
                (
                    Stage(p.recipe, p.machine, b),
                    *(Stage(r, p.machine, counts[r]) for _, r in inter),
                ),
                pal["inserters"][0],
                pal["poles"][0],
                pal["belts"][0],
                pal["inserters"][1:],
                lane_items,
                p.pipe,
                p.pipe_to_ground,
                p.mirror,
                pal["poles"][1:],
                pal["belts"][1:],
                pal["undergrounds"],
            )
            exact: tuple[int, ...]
            if not inter:
                exact = (1,)
            elif len(inter) == 1:
                v = q[inter[0][1]]
                exact = (v.numerator, v.denominator)
            else:
                exact = (*(int(x * den) for x in q.values()), den)
            options.append(
                (
                    (k * (b + sum(counts.values())), rank, -b),
                    ChainPlan(
                        spec,
                        k,
                        exact,
                        b * rate,
                        product,
                        inter[0][0] if inter else "",
                        tuple(i for i, _ in inter),
                    ),
                )
            )
    return [pl for _, pl in sorted(options, key=lambda o: o[0])]


def _tag(spec: CycleSpec) -> str:
    """Machine counts, intermediates first, the final stage last (``3:2``)."""
    return ":".join(str(st.count) for st in (*spec.stages[1:], spec.stages[0]))


def type_base(pl: ChainPlan) -> str:
    """``"<machine counts> x<k>"`` (``"1:5 x2"``): the ratio and the period count. Several
    kinds of :func:`plans` can share it (direct insertion, lanes)."""
    return f"{_tag(pl.spec)} x{pl.periods}"


def type_name(pl: ChainPlan) -> str:
    """The period type's name, unique within :func:`plans`: :func:`type_base` plus its
    kind, ``" direct"`` (every intermediate machine to machine: ``"3:2 x1 direct"``) or
    ``" lanes=<item>+<item>"`` (the spec's lane intermediates, in their order:
    ``"1:1:1:6 x1 lanes=inserter+transport-belt"``). The base alone selects every kind."""
    lanes = pl.spec.lane_items
    return type_base(pl) + (f" lanes={'+'.join(lanes)}" if lanes else " direct")


def type_matches(selector: str, pl: ChainPlan) -> bool:
    """A selector names a type by its :func:`type_name` or every kind of a
    :func:`type_base`."""
    return selector in (type_name(pl), type_base(pl))


def split_member(entry: str) -> tuple[str, str]:
    """``"<type selector> <level>"`` -> (selector, level)."""
    sel, _, level = entry.rpartition(" ")
    return sel, level


def selects_all(p: DirectChainParams) -> bool:
    """No selection field set: every period type and level (the phase-9 A behaviour)."""
    return not (p.period_types or p.levels or p.members)


def select_plans(p: DirectChainParams, gd: GameData) -> list[tuple[int, ChainPlan]]:
    """``(index into plans(), plan)`` of the period types ``p`` selects (``period_types``
    and the types named in ``members``; nothing set: all of them), in plans() order. A
    selector naming no type of :func:`plans` raises (a typo would otherwise select
    nothing)."""
    options = plans(p, gd)
    sels = list(p.period_types)
    msel = [split_member(e)[0] for e in p.members]
    for s in (*sels, *msel):
        if not any(type_matches(s, pl) for pl in options):
            names = [type_name(pl) for pl in options]
            raise Infeasible(
                f"period type {s!r} is not one of plans(): {names}",
                [f"period_types=({n!r},)" for n in names[:5]],
            )
    return [
        (i, pl)
        for i, pl in enumerate(options)
        if (not sels or any(type_matches(s, pl) for s in sels))
        and (not msel or any(type_matches(s, pl) for s in msel))
    ]


def level_selected(p: DirectChainParams, pl: ChainPlan, covers: tuple[str, ...]) -> bool:
    """Whether the member of type ``pl`` at the level covering the level names ``covers``
    (equal specs merge under the fuller name, :func:`fgen.gen.portfolio.level_covers`)
    is selected by ``levels`` and ``members``."""
    if p.levels and not set(p.levels) & set(covers):
        return False
    if p.members:
        return any(
            type_matches(sel, pl) and level in covers for sel, level in map(split_member, p.members)
        )
    return True


def plan(p: DirectChainParams, gd: GameData) -> ChainPlan:
    """The preferred period type (see :func:`plans`)."""
    return plans(p, gd)[0]


def _capacity_problems(pl: ChainPlan, p: DirectChainParams, gd: GameData) -> list[str]:
    """Rates one belt cannot carry whatever the period looks like."""
    f = flows(pl.spec, gd)
    fast = max(pl.spec.belts, key=lambda b: beltgeom.items_per_second(gd, b))
    full = beltgeom.items_per_second(gd, fast)
    out = []
    for m, r in sorted({**f.input_rate, **f.output_rate}.items()):
        if gd.is_fluid(m):
            continue  # pipes: no rate limit inside a segment (VERIFY §13); extent below
        if r * pl.periods > full + _EPS:
            out.append(f"{m} {r * pl.periods:g}/s exceeds one {fast} ({full:g}/s)")
    return out


def lane_repeats(per: Period, gd: GameData) -> int:
    """How many copies of ``per`` one belt's lanes carry (the period's own lane loads)."""
    k = 10**6
    for b in per.belts:
        cap = tp.belt_lane_capacity(gd, b.belt or per.spec.belt)
        for _, v in b.rates:
            if v > _EPS:
                k = min(k, math.floor(cap / v + _EPS))
    return k


def _belt_suggestions(p: DirectChainParams, gd: GameData) -> list[dict[str, Any]]:
    """A faster belt that carries the target, and the largest target this belt carries
    with the single-period layouts the solver finds."""
    cur = beltgeom.items_per_second(gd, p.belt)
    faster = sorted(
        (n for n in _names_of_type(gd, "transport-belt") if beltgeom.items_per_second(gd, n) > cur),
        key=lambda n: beltgeom.items_per_second(gd, n),
    )
    out: list[dict[str, Any]] = []
    for n in faster:
        q = replace(p, belt=n)
        pl = plan(q, gd)
        if _capacity_problems(pl, q, gd):
            continue
        try:
            res = solve_period(pl.spec, gd, 1, p.time_limit, p.backend, p.preset, p.prove)
        except Infeasible:
            continue
        if res.best is not None and lane_repeats(res.best, gd) >= pl.periods:
            out.append({"belt": n})
            break
    best = None
    for pl in plans(replace(p, target_rate=1e-9), gd):
        if p.layout == "baseline":
            from fgen.gen.direct_chain_baseline import baseline_period

            try:
                per: Period | None = baseline_period(pl.spec, gd)
            except Infeasible:
                per = None
        else:
            try:
                per = solve_period(pl.spec, gd, 1, p.time_limit, p.backend, p.preset, p.prove).best
            except Infeasible:
                per = None
        if per is not None:
            r = lane_repeats(per, gd) * pl.rate
            best = r if best is None else max(best, r)
    if best is not None and best < p.target_rate - _EPS:
        out.append({"target_rate": best})
    return out


def _fmt(change: dict[str, Any]) -> str:
    return ", ".join(
        f"{k}={v:g}" if isinstance(v, float) else f"{k}={v!r}" for k, v in change.items()
    )


_SOLVED: dict[tuple[Any, ...], cycle.SolveResult] = {}
TABLE_CANDIDATES = 3  # candidates listed in the unit's solver meta (the tables' column)


def _memo_key(
    spec: CycleSpec,
    gd: GameData,
    repeats: int,
    time_limit: float,
    backend: str,
    preset: str,
    prove: bool,
    max_area: int | None = None,
) -> tuple[Any, ...]:
    """:data:`_SOLVED`'s key; an area bound in the model (10A) is one more element, so
    without one the key is the tuple it always was."""
    key = (spec, id(gd), repeats, time_limit, backend, preset, prove)
    return key if max_area is None else (*key, ("max_area", max_area))


def period_cap(pl: ChainPlan, p: DirectChainParams) -> int | None:
    """plan-phase10 10A: the period area bound the task's budgets give a type of ``k``
    periods (the unit's area is ``k`` x the period's: ``max_area // k``, and
    ``max_period_area``), for the CP-SAT backend's model; None without a budget or
    with another backend (the exhaustive search proves the smallest area, so F2's filter
    is exact there; the hand-written baseline has one period)."""
    if p.backend != "cpsat" or p.layout != "solver" or not has_area_budget(p):
        return None
    caps = [p.max_period_area] if p.max_period_area is not None else []
    if p.max_area is not None:
        caps.append(p.max_area // pl.periods)
    return min(caps)


def solve_period(
    spec: CycleSpec,
    gd: GameData,
    repeats: int,
    time_limit: float,
    backend: str = "exhaustive",
    preset: str = "compact",
    prove: bool = True,
    max_area: int | None = None,
) -> cycle.SolveResult:
    """The solver (``backend``: exhaustive search or CP-SAT, same interface; the
    exhaustive one always proves, compact), memoised per process (generators and sweeps
    call it repeatedly). ``max_area`` (plan-phase10 10A, CP-SAT only): the period's area
    bound in the model (:func:`fgen.solve.cpsat.solve`); None: the call as before."""
    if spec.lane_items and backend != "cpsat":
        raise Infeasible("lane intermediates need the CP-SAT backend", ["backend='cpsat'"])
    fl = flows(spec, gd)
    if (fl.fluid_inputs or fl.fluid_outputs) and backend != "cpsat":
        raise Infeasible(
            "fluids (pipes in the period) need the CP-SAT backend", ["backend='cpsat'"]
        )
    if max_area is not None and backend != "cpsat":
        raise ValueError("an area bound in the model needs the CP-SAT backend")
    key = _memo_key(spec, gd, repeats, time_limit, backend, preset, prove, max_area)
    if key not in _SOLVED:
        disk = _disk_path(spec, gd, key[2:])
        if disk is not None and disk.exists():
            _SOLVED[key] = pickle.loads(disk.read_bytes())
            return _SOLVED[key]
        if backend == "cpsat":
            kw: dict[str, Any] = {} if max_area is None else {"max_area": max_area}
            _SOLVED[key] = cpsat.solve(
                spec, gd, repeats=repeats, time_limit=time_limit, preset=preset, prove=prove, **kw
            )
        else:
            _SOLVED[key] = cycle.solve(spec, gd, repeats=repeats, time_limit=time_limit)
        if disk is not None:
            disk.parent.mkdir(parents=True, exist_ok=True)
            tmp = disk.with_suffix(f".{os.getpid()}.tmp")
            tmp.write_bytes(pickle.dumps(_SOLVED[key]))
            tmp.replace(disk)
    return _SOLVED[key]


# plan-phase14 §3.4: the per-process memo above, kept across processes. Off unless a
# caller opens it (the world's planning does: every request re-solved the same chains,
# 14-pin.md batch 0); the sweeps and the tests always solve. A file is named by the
# question (spec, game data, the call's knobs) and by the solver's own source, so a
# change to either is a miss, and a hit is the result the same call returned before
# (the default driver is deterministic) -- stats and candidates included.
_DISK: list[Path] = []
_PRINTS: dict[int, str] = {}


@contextmanager
def solve_cache(directory: Path | str | None) -> Iterator[None]:
    """Keep :func:`solve_period`'s results under ``directory`` inside the block
    (None: no change)."""
    if directory is None:
        yield
        return
    _DISK.append(Path(directory))
    try:
        yield
    finally:
        _DISK.pop()


def _disk_path(spec: CycleSpec, gd: GameData, knobs: tuple[Any, ...]) -> Path | None:
    if not _DISK:
        return None
    if id(gd) not in _PRINTS:
        _PRINTS[id(gd)] = hashlib.sha256(pickle.dumps(gd)).hexdigest()
    if 0 not in _PRINTS:
        h = hashlib.sha256(sys.version.encode())
        for f in sorted(Path(cycle.__file__).parent.glob("*.py")):
            h.update(f.read_bytes())
        try:
            import ortools

            h.update(ortools.__version__.encode())
        except ImportError:
            pass
        _PRINTS[0] = h.hexdigest()
    q = repr((spec, _PRINTS[id(gd)], knobs, _PRINTS[0]))
    return _DISK[-1] / (hashlib.sha256(q.encode()).hexdigest()[:32] + ".pickle")


def _solver_info(res: cycle.SolveResult, repeats: int, backend: str) -> dict[str, Any]:
    st = res.stats
    return {
        "layout": "solver",
        "backend": backend,
        "solved_for_repeats": repeats,
        "seconds": round(st.seconds, 3),
        "timed_out": st.timed_out,
        # models stopped by the wall clock, not the deterministic box: the period may
        # differ on a rerun (plan-phase9 C2)
        "wall_capped": st.nodes.get("cp_wall_capped", 0),
        "proven": st.proven,
        "unproven_infeasible": st.unproven_infeasible,
        "phases": dict(st.phases),
        "nodes": dict(st.nodes),
        "pruned": dict(st.pruned),
        "variables": dict(st.variables),
        "sizes_tried": len(st.sizes),
        # the first TABLE_CANDIDATES of the solver's candidates (a display cap: the
        # solver keeps every one, plan-phase9 F1; the tables keep their bytes)
        "candidates": [
            {
                "width": c.width,
                "height": c.height,
                "area": c.area,
                "poles": c.meta["poles"],
                "inserters": c.meta["inserters"],
            }
            for c in res.periods[:TABLE_CANDIDATES]
        ],
    }


def period_for(pl: ChainPlan, p: DirectChainParams, gd: GameData) -> tuple[Period, dict[str, Any]]:
    """The period for ``pl``: hand-written (``layout="baseline"``) or solved. The solver
    first runs for one period; only when ``k`` copies of that would overload a lane is
    it run again with the lanes checked for ``k`` (``repeats``), which can only drop
    candidates, so a fitting single-period answer is also the smallest for ``k``."""
    if p.layout == "baseline":
        from fgen.gen.direct_chain_baseline import baseline_period

        per = baseline_period(pl.spec, gd)
        if lane_repeats(per, gd) < pl.periods:
            raise Infeasible(f"{pl.periods} baseline periods overload a {p.belt} lane")
        if has_area_budget(p) and not within_budget(per, pl, p):
            raise Infeasible(
                f"{CONSTRAINT} {_budget_text(p)}: the hand-written period is {per.area} "
                f"tiles (x{pl.periods} = {per.area * pl.periods})"
            )
        return per, {"layout": "baseline"}
    cap = period_cap(pl, p)  # 10A: None without a budget (the calls as before)
    res = solve_period(pl.spec, gd, 1, p.time_limit, p.backend, p.preset, p.prove, cap)
    reps = 1
    if res.best is not None and lane_repeats(res.best, gd) < pl.periods:
        res = solve_period(pl.spec, gd, pl.periods, p.time_limit, p.backend, p.preset, p.prove, cap)
        reps = pl.periods
    if res.best is None and cap is not None:
        _no_period_within(res, pl, p, cap)
    if res.best is None:
        st = res.stats
        why = (
            "timed out"
            if st.timed_out
            else "unproven: nothing within the time box"
            if st.unproven_infeasible
            else "no period within the search bounds"
        )
        raise Infeasible(
            f"solver found no {pl.spec.machines()}-machine period ({why}; {st.summary()})"
        )
    if has_area_budget(p):  # F2: filter what the solve saw (10A: the bound was in it)
        return _budgeted(res, reps, pl, p, gd, cap)
    return res.best, _solver_info(res, reps, p.backend)


def _no_period_within(
    res: cycle.SolveResult, pl: ChainPlan, p: DirectChainParams, cap: int
) -> None:
    """plan-phase10 10A: the honest failure of a solve with the area bound in its model
    and no period: ``task constraint:`` when every (height, skeleton) closed (proven: no
    period of at most ``cap`` tiles), ``over budget:`` when the box ran out first."""
    st = res.stats
    k = pl.periods
    what = f"{pl.spec.machines()}-machine period of at most {cap} tiles (x{k} = {cap * k})"
    if st.proven:
        raise Infeasible(f"{CONSTRAINT} {_budget_text(p)}: proven: no {what} ({st.summary()})")
    raise Infeasible(
        f"{OVER_BUDGET} {_budget_text(p)}: no {what} within the time box; one is not "
        f"ruled out ({st.summary()})"
    )


def _budgeted(
    res: cycle.SolveResult,
    reps: int,
    pl: ChainPlan,
    p: DirectChainParams,
    gd: GameData,
    cap: int | None = None,
) -> tuple[Period, dict[str, Any]]:
    """The area budget over a finished solve (plan-phase9 F2): the best period when it
    fits (the unconstrained answer, unchanged); else the smallest preset key among every
    period the solve returned or saw (``periods``, ``seen``) that fits and passes what
    the best passed (boundary conditions, ``k`` copies on a lane); else an honest
    failure: ``task constraint:`` when the smallest period area is proven (the
    exhaustive search, or a proven ``compact`` solve), ``over budget:`` otherwise.
    ``cap`` (10A): the period bound the solve had in its model (every period it returns
    fits, so the best is taken; ``binding`` cannot be known and is left out)."""
    info = _solver_info(res, reps, p.backend)
    best = res.best
    assert best is not None
    k = pl.periods
    seen = [*res.periods, *res.seen]
    note = {
        "budget": {f: getattr(p, f) for f in ("max_area", "max_period_area") if getattr(p, f)},
        "best_area": best.area,
        "periods_seen": len(seen),
    }
    if cap is not None:
        note["in_model"] = {"period_cap": cap}
    if within_budget(best, pl, p):
        binding = {} if cap is not None else {"binding": False}
        info["area_budget"] = {**note, "chosen_area": best.area, **binding}
        return best, info
    fits = [
        q
        for q in seen
        if within_budget(q, pl, p) and not check_period(q, gd) and lane_repeats(q, gd) >= k
    ]
    if fits:
        names = sorted(
            {
                q.name
                for f in fits
                for q in f.placements
                if gd.entity(q.name).type not in presets.MACHINE_TYPES
            }
        )
        w = max(f.width for f in fits)
        h = max(f.height for f in fits)
        sc = presets.scale_for(gd, names, w, h)
        pick = min(fits, key=lambda f: sc.key(p.preset, presets.metrics(f, gd, sc)))
        info["area_budget"] = {
            **note,
            "chosen_area": pick.area,
            "binding": True,
            "fitting": len(fits),
        }
        return pick, info
    small = min(q.area for q in seen)
    st = res.stats
    sizes = f"smallest {small} tiles, x{k} = {small * k}"
    if st.proven and (p.backend == "exhaustive" or p.preset == "compact"):
        raise Infeasible(
            f"{CONSTRAINT} {_budget_text(p)}: the smallest {pl.spec.machines()}-machine period "
            f"is proven to be {best.area} tiles ({best.width}x{best.height}, x{k} = "
            f"{best.area * k})"
        )
    raise Infeasible(
        f"{OVER_BUDGET} {_budget_text(p)}: none of the {len(seen)} "
        f"{pl.spec.machines()}-machine periods the solve saw fits ({sizes}); a smaller one "
        f"is not ruled out ({st.summary()})"
    )


def _lane(lanes: list[str]) -> Any:
    return lanes[0] if len(lanes) == 1 else "both"


def _buffer(layout: Layout, gd: GameData, tile: Tile, role: Role, lane: Any) -> float:
    """``Interface.buffer_items`` of an item port: the period rows are irregular enough
    (undergrounds, rows starting at the first drop) to count off the tiled layout."""
    return beltgeom.run_items(gd, belt_run.run_tiles(layout, gd, tile, role), lane)  # type: ignore[arg-type]


def build_unit(per: Period, pl: ChainPlan, p: DirectChainParams, gd: GameData) -> Unit:
    k, w = pl.periods, per.width
    layout: Layout = tile(per, k)
    f = flows(pl.spec, gd)
    ifaces: list[Interface] = []
    groups: list[PortGroup] = []
    terminals: list[Tile] = []
    target = p.target_rate
    scale = target / (pl.rate * k)  # share of the chain's capacity the target needs
    for b in per.belts:
        g = f"{b.role}-y{b.y}"
        lanes = dict(b.rates)
        belt = b.belt or per.spec.belt
        if b.role == "input":
            terminals.append(Tile(k * w - 1, b.y))
            mats = sorted(set(b.materials()))
            reqs: list[Predicate] = []
            if len(mats) > 1:
                reqs = [LaneMaterial(ln, m) for ln, m in b.lanes]  # type: ignore[arg-type]
            groups.append(PortGroup(g, tuple(reqs)))
            for m in mats:
                if m in pl.spec.lane_items:
                    continue  # made inside the period: the feeder leaves this lane empty
                lns = sorted(ln for ln, mm in b.lanes if mm == m)
                rates = {ln: lanes[ln] * k for ln in lns}
                total = sum(rates.values())
                ifaces.append(
                    Interface(
                        "item",
                        m,
                        Tile(0, b.y),
                        FLOW,
                        _lane(lns),
                        total,
                        "input",
                        [f"{belt} enters from the west, {m} on lane(s) {'/'.join(lns)}"],
                        rate_profile=RateProfile.fixed(total, rates),  # type: ignore[arg-type]
                        requires=(MinRate(total * scale),),
                        entity=belt,
                        port_group=g,
                        space=PortSpace.item("both"),
                        buffer_items=_buffer(layout, gd, Tile(0, b.y), "input", _lane(lns)),
                    )
                )
        else:
            groups.append(PortGroup(g))
            lns = sorted(lanes)
            rates = {ln: lanes[ln] * k for ln in lns}
            total = sum(rates.values())
            note = [f"{pl.product} on lane(s) {'/'.join(lns)}; downstream must keep it moving"]
            for bb in per.belts:
                for ln, item in bb.lanes:
                    if item in pl.spec.lane_items:
                        note.append(
                            f"{item} rides the {ln} lane of the input belt at y={bb.y}: made "
                            "in every period upstream of its pickups; the feeder leaves that "
                            "lane empty, surplus backs it up to the belt end"
                        )
            for item, s in f.surplus.items():
                if s > _EPS:
                    sup, dem = f.internal[item]
                    note.append(
                        f"{item}: {sup:g}/s made per period, {dem:g}/s used (approximate "
                        f"{_tag(pl.spec)} ratio, exact {':'.join(map(str, pl.exact))}); "
                        "producers idle the rest"
                    )
            ifaces.append(
                Interface(
                    "item",
                    pl.product,
                    Tile(k * w - 1, b.y),
                    FLOW,
                    _lane(lns),
                    total,
                    "output",
                    note,
                    rate_profile=RateProfile.fixed(total, rates),  # type: ignore[arg-type]
                    entity=belt,
                    port_group=g,
                    space=PortSpace.item("direct"),
                    buffer_items=_buffer(layout, gd, Tile(k * w - 1, b.y), "output", _lane(lns)),
                )
            )
    fluids = {
        c * len(per.placements) + i: fl
        for c in range(k)
        for i, fl in enumerate(per.fluid_of)
        if fl is not None
    }
    for c in per.pipes:
        extent = _segment_extent(layout, fluids, c.fluid, gd)
        total = c.rate * k
        out = c.role == "output"
        ifaces.append(
            Interface(
                "fluid",
                c.fluid,
                Tile(k * w - 1, c.y) if out else Tile(0, c.y),
                FLOW if out else FLOW.opposite,
                None,
                total,
                c.role,
                [
                    f"{p.pipe} at the {'east' if out else 'west'} end of the {c.fluid} pipes; "
                    f"the segment spans {extent} tiles of the unit (limit "
                    f"{gd.constant('pipeline_extent'):g} with the link)"
                ],
                rate_profile=RateProfile.fixed(total),
                requires=() if out else (MinRate(total * scale),),
                entity=p.pipe,
                temperature=gd.fluids[c.fluid].default_temperature,
                segment_extent=extent,
            )
        )
    poles = [q for q in layout.placements if gd.entity(q.name).type == "electric-pole"]
    first = min(poles, key=lambda q: (q.position.x, q.position.y))
    ifaces.append(
        Interface(
            "power",
            None,
            first.position.floor(),
            FLOW,
            None,
            None,
            "input",
            [f"connect a {first.name}-compatible wire to this pole"],
            entity=first.name,
            position=first.position,
        )
    )
    meta = {
        "belt_terminals": terminals,
        "fluids": fluids,
        "recipe": p.recipe,
        "machine": p.machine,
        "target_rate": p.target_rate,
        "icon": pl.product,
    }
    return Unit(layout, ifaces, meta, tuple(groups))


def _segment_extent(layout: Layout, fluids: dict[int, str], fl: str, gd: GameData) -> int:
    """Longest side (tiles) of the bounding box of the unit's ``fl`` pipes."""
    ts = [t for i, f in fluids.items() if f == fl for t in layout.placements[i].tiles(gd)]
    return (
        max(
            max(t.x for t in ts) - min(t.x for t in ts), max(t.y for t in ts) - min(t.y for t in ts)
        )
        + 1
    )


def predict(unit: Unit, gd: GameData, rs: RuntimeState = NO_RESEARCH) -> dict[str, Any]:
    """Analytic throughput of a chain from its contract and period meta; the output
    inserters' capacity (per final machine, capped at its rate) is counted under the
    force state ``rs`` (hand size bonus)."""
    m = unit.meta
    w, h = unit.layout.size(gd)
    # the force's recipe productivity adds products per craft (plastic +10% at full
    # research): the same path as the smelting row (``fgen.gen.throughput``)
    prod = tp.productivity_factor(m["recipe"], rs)
    rate = m["period"]["rate"] * m["periods"] * prod
    limits = {"machines": rate}
    finals = [q for q in unit.layout.placements if q.extra.get("recipe") == m["recipe"]]
    machine_tiles = [q.tiles(gd) for q in unit.layout.placements if q.extra.get("recipe")]
    every = set().union(*machine_tiles) if machine_tiles else set()
    per_machine = tp.machine_rate(gd, m["recipe"], m["machine"], rs)
    out_cap = 0.0
    for q in finals:
        ts = q.tiles(gd)
        cap = 0.0
        for e in unit.layout.placements:
            if gd.entity(e.name).type != "inserter":
                continue
            pu = inserter.pickup_tile(gd, e.name, e.position, e.direction)
            dr = inserter.drop_tile(gd, e.name, e.position, e.direction)
            if pu in ts and dr not in every:
                cap += tp.inserter_throughput_estimate(gd, e.name, rs)
        out_cap += min(per_machine, cap)
    if gd.is_fluid(m["icon"]):
        out_cap = rate  # a fluid product leaves through the machines' own ports
    limits["output_inserters"] = out_cap
    for i in unit.interfaces:
        if i.kind != "item" or i.role != "output" or i.entity is None:
            continue
        lanes = 1 if i.lane in ("left", "right") else int(gd.constant("belt_lanes"))
        limits["output_belt"] = tp.belt_lane_capacity(gd, i.entity) * lanes
    limits = {k: round(v, 9) for k, v in limits.items()}
    bottleneck = min(limits, key=lambda k: limits[k])
    machines = sum(
        1 for q in unit.layout.placements if gd.entity(q.name).type == "assembling-machine"
    )
    return {
        "area": w * h,
        "width": w,
        "height": h,
        "machines": machines,
        "throughput": limits[bottleneck],
        "bottleneck": bottleneck,
        "limits": limits,
        "target_rate": m["target_rate"],
        "product": m["icon"],
        "runtime": rs.to_json(),
    }


def _extent_problem(unit: Unit, gd: GameData) -> str:
    """A fluid segment longer than the engine lets flow (empty: none)."""
    limit = gd.constant("pipeline_extent")
    for i in unit.interfaces:
        if i.kind == "fluid" and (i.segment_extent or 0) >= limit:
            return (
                f"{i.material} pipes span {i.segment_extent} tiles, a fluid segment stops "
                f"flowing beyond {limit:g} (VERIFY §13)"
            )
    return ""


LIBRARY_FAMILY = "direct-chain"  # the blueprint library's directory (compare's family name)


def _memo_results(pl: ChainPlan, p: DirectChainParams, gd: GameData) -> list[cycle.SolveResult]:
    """The memoised solves :func:`period_for` made for ``pl`` (one period, then ``k``)."""
    out = []
    for reps in dict.fromkeys((1, pl.periods)):
        key = _memo_key(
            pl.spec, gd, reps, p.time_limit, p.backend, p.preset, p.prove, period_cap(pl, p)
        )
        if key in _SOLVED:
            out.append(_SOLVED[key])
    return out


def period_record(
    per: Period,
    pl: ChainPlan,
    level: str,
    p: DirectChainParams,
    gd: GameData,
    params: dict[str, Any],
) -> library.PeriodRecord:
    """plan-phase9 F3: the period behind a solution, as the library keeps it: one copy's
    blueprint sha and metrics, the per-period rates, how many copies a lane carries
    (``k_max``), and the file (:func:`fgen.solve.period.period_json` plus the plan
    fields :func:`retile` needs)."""
    one = replace(pl, periods=1)
    unit1 = build_unit(per, one, p, gd)
    f = flows(pl.spec, gd)
    reps = lane_repeats(per, gd)
    data = {
        "family": LIBRARY_FAMILY,
        "period": period_json(per),
        "plan": {
            "exact": list(pl.exact),
            "rate": pl.rate,
            "product": pl.product,
            "intermediate": pl.intermediate,
            "intermediates": list(pl.intermediates),
        },
    }
    return library.PeriodRecord(
        sha=library.string_sha(library.blueprint_string(unit1, gd)),
        data=data,
        family=LIBRARY_FAMILY,
        recipe=p.recipe,
        rate=pl.rate,
        k_max=None if reps >= 10**6 else reps,
        inputs={**f.input_rate, **{c.fluid: c.rate for c in per.pipes if c.role == "input"}},
        outputs={**f.output_rate, **{c.fluid: c.rate for c in per.pipes if c.role == "output"}},
        metrics=library.unit_metrics(unit1, gd),
        entities=sorted({q.name for q in per.placements}),
        params=params,
        type=type_name(one),
        level=level,
        preset=p.preset,
        period_metrics=per.meta.get("metrics"),
    )


def retile(
    data: dict[str, Any],
    k: int,
    params: dict[str, Any],
    gd: GameData,
    target_rate: float | None = None,
) -> Unit:
    """plan-phase9 F3: ``k`` copies of a library period (its file ``data`` and the
    entry's ``params``) as the generator would have built them, passing what a winner
    passes (boundary conditions, ``k`` copies on a lane, pipe extent, invariants); else
    :class:`Infeasible`. ``target_rate`` (default ``k`` x the period rate) only sets the
    contract's minimum rates, not the blueprint."""
    per = period_from_json(data["period"])
    plan = data["plan"]
    p = DirectChainParams(
        **{k_: tuple(v) if isinstance(v, list) else v for k_, v in params.items()}
    )
    p = replace(p, target_rate=plan["rate"] * k if target_rate is None else target_rate)
    pl = ChainPlan(
        per.spec,
        k,
        tuple(plan["exact"]),
        plan["rate"],
        plan["product"],
        plan["intermediate"],
        tuple(plan["intermediates"]),
    )
    bad = check_period(per, gd)
    if bad:
        raise Infeasible(f"period breaks its boundary conditions: {bad[:3]}")
    reps = lane_repeats(per, gd)
    if reps < k:
        raise Infeasible(f"{k} copies overload a {per.spec.belt} lane (at most {reps})")
    unit = build_unit(per, pl, p, gd)
    long = _extent_problem(unit, gd)
    if long:
        raise Infeasible(long)
    violations = validate_unit(unit, gd)
    if violations:
        detail = "; ".join(f"{v.code}: {v.message}" for v in violations[:5])
        raise Infeasible(f"{k} copies violate invariants: {detail}")
    return unit


def _alternative(
    per: Period,
    pl: ChainPlan,
    level: str,
    p: DirectChainParams,
    gd: GameData,
    params: dict[str, Any],
    origin: str,
    member: str,
    chosen: bool = False,
) -> library.Solution | None:
    """The unit of ``k`` copies of an alternative period, if it passes what the winner
    passed (boundary conditions, ``k`` copies on a lane, pipe extent, invariants)."""
    if check_period(per, gd) or lane_repeats(per, gd) < pl.periods:
        return None
    unit = build_unit(per, pl, p, gd)
    if _extent_problem(unit, gd) or validate_unit(unit, gd):
        return None
    return library.from_unit(
        unit,
        gd,
        family=LIBRARY_FAMILY,
        params=params,
        chosen=chosen,
        origin=origin,
        member=member,
        type=type_name(pl),
        level=level,
        periods=pl.periods,
        preset=p.preset,
        period_metrics=per.meta.get("metrics"),
        period=period_record(per, pl, level, p, gd, params),
    )


def offer_periods(
    p: DirectChainParams,
    gd: GameData,
    items: list[tuple[ChainPlan, str, Period, str, str]],
    chosen: Period | None = None,
) -> None:
    """Offer ``(plan, level, period, origin, member)`` alternatives to the blueprint
    library (built only if a row claims them; ``chosen``: the generator's pick)."""
    params = params_json(p)
    seen: set[int] = set()
    for pl, level, per, origin, member in items:
        if id(per) in seen:
            continue
        seen.add(id(per))

        def thunk(  # bound now, built at claim time
            per: Period = per,
            pl: ChainPlan = pl,
            level: str = level,
            origin: str = origin,
            member: str = member,
        ) -> library.Solution | None:
            return _alternative(per, pl, level, p, gd, params, origin, member, chosen=per is chosen)

        library.offer(thunk)


def solver_items(
    pl: ChainPlan, level: str, member: str, results: list[cycle.SolveResult]
) -> list[tuple[ChainPlan, str, Period, str, str]]:
    """A solve's candidates, then its side record."""
    out = []
    for res in results:
        out += [(pl, level, q, "candidate", member) for q in res.periods]
        out += [(pl, level, q, "seen", member) for q in res.seen]
    return out


def portfolio_items(
    out: Any, p: DirectChainParams, gd: GameData
) -> list[tuple[ChainPlan, str, Period, str, str]]:
    """Every member's periods: its solves' candidates and side record (in the memo once
    it finished), then what it reported (a cancelled or killed member's only trace)."""
    items = []
    for r in out.members:
        m = r.member
        items += solver_items(m.pl, m.level, m.name, _memo_results(m.pl, p, gd))
        items += [(m.pl, m.level, q, "reported", m.name) for q in r.seen]
    return items


def offer_solutions(
    p: DirectChainParams,
    gd: GameData,
    unit: Unit,
    won: tuple[ChainPlan, str, Period],
    tried: list[ChainPlan],
    out: Any = None,
) -> None:
    """The generated unit and every alternative the solves saw (plan-phase9 F1)."""
    pl, level, per = won
    params = params_json(p)
    library.offer(
        lambda: library.from_unit(
            unit,
            gd,
            family=LIBRARY_FAMILY,
            params=params,
            chosen=True,
            origin="winner",
            member=type_name(pl) if out is None else f"{type_name(pl)} {level}",
            type=type_name(pl),
            level=level,
            periods=pl.periods,
            preset=p.preset,
            period_metrics=per.meta.get("metrics"),
            period=period_record(per, pl, level, p, gd, params),
        )
    )
    items = portfolio_items(out, p, gd) if out is not None else []
    for q in tried:
        items += solver_items(q, "full", type_name(q), _memo_results(q, p, gd))
    offer_periods(p, gd, [it for it in items if it[2] is not per], None)


class DirectChain:
    family = "direct-chain"

    def generate(self, params: DirectChainParams, gd: GameData, *, suggest: bool = True) -> Unit:
        """``suggest=False``: an infeasible chain raises without re-solving for the
        suggestions (a faster belt, the largest target this belt carries); a comparison
        table does not need them and pays minutes for them (plan-phase9 task B)."""
        p = resolve_backend(params)
        if p.maximize_rate:  # plan-phase10 10A: the rate as the objective
            from fgen.gen import max_rate

            return max_rate.generate(p, gd)
        indexed = list(enumerate(plans(p, gd))) if selects_all(p) else select_plans(p, gd)
        indexed, ruled = constrain(p, gd, indexed)  # F2: nothing set -> unchanged, no lines
        options = [pl for _, pl in indexed]
        failures: list[str] = [line for _, line in ruled]
        found: tuple[ChainPlan, Period, dict[str, Any]] | None = None
        level = "full"  # the sequential driver solves the spec as it is
        from fgen.gen import portfolio

        tried: list[ChainPlan] = []  # solved one after another (their memo: the library)
        out = None
        if portfolio.ENABLED and p.layout == "solver" and p.backend == "cpsat" and not p.prove:
            # plan-phase9 A: the period types x sub-palette levels side by side
            out = portfolio.run(p, gd)
            failures = out.failures
            if out.winner is not None:
                w = out.winner
                assert w.period is not None and w.info is not None
                found = (w.member.pl, w.period, {**w.info, "portfolio": out.summary()})
                level = w.member.level
            options = []  # nothing left to try one after another
        elif p.levels or p.members:
            # only the full level runs outside the portfolio driver (E1)
            kept = []
            for pl in options:
                _, _, covers = portfolio.level_covers(pl.spec, gd)[-1]  # the full level
                if level_selected(p, pl, covers):
                    kept.append(pl)
                else:
                    failures.append(
                        f"{type_name(pl)}: the selected levels need the portfolio driver "
                        "(backend cpsat, anytime); here only the full level runs"
                    )
            options = kept
        across: list[tuple[tuple[Any, ...], int, ChainPlan, Period, dict[str, Any]]] = []
        for i, pl in enumerate(options):
            problems = _capacity_problems(pl, p, gd)
            if problems:
                failures.append(f"{_tag(pl.spec)}: " + "; ".join(problems))
                continue
            tried.append(pl)
            try:
                per, info = period_for(pl, p, gd)
            except Infeasible as exc:
                tag = f"{_tag(pl.spec)} x{pl.periods}"
                failures.append(f"{tag}: {exc.reason}")
                continue
            if p.type_rank == "plans":
                found = (pl, per, info)
                break
            # E1: every selected type runs; the smallest unit key wins (ties: plans order)
            sc = cpsat.palette_scale(pl.spec, gd)
            um = presets.unit_metrics(per, pl.periods, gd, sc)
            across.append((presets.unit_key(p.type_rank, um), i, pl, per, info))
        if across:
            _, _, pl, per, info = min(across, key=lambda a: (a[0], a[1]))
            found = (pl, per, {**info, "type_rank": p.type_rank})
        if found is None:
            changes = _belt_suggestions(p, gd) if suggest else []
            if p.backend != "cpsat" and (
                _fluids(p, gd) or any(pl.spec.lane_items for pl in plans(p, gd))
            ):
                changes.insert(0, {"backend": "cpsat"})
            if out is not None and out.named_failures:  # 10G B8: the full type names
                failures = out.named_failures
            raise Infeasible(" | ".join(failures), [_fmt(c) for c in changes], changes)
        pl, per, info = found
        info["rejected"] = failures
        bad = check_period(per, gd)
        if bad:
            raise Infeasible(f"period breaks its boundary conditions: {bad[:3]}")
        unit = build_unit(per, pl, p, gd)
        long = _extent_problem(unit, gd)
        if long:
            raise Infeasible(long, [f"target_rate={p.target_rate / 2:g}"])
        meta = {
            **unit.meta,
            "family": self.family,
            "params": params_json(p),
            "periods": pl.periods,
            "period_type": type_name(pl),  # E1: the names the selection fields take
            "level": level,
            "ratio": [*(st.count for st in pl.spec.stages[1:]), pl.spec.stages[0].count],
            "stages": [st.recipe for st in (*pl.spec.stages[1:], pl.spec.stages[0])],
            "exact_ratio": list(pl.exact),
            "intermediate": pl.intermediate,
            "intermediates": list(pl.intermediates),
            "period": {
                "width": per.width,
                "height": per.height,
                "area": per.area,
                "rate": pl.rate,
                "machines": pl.spec.machines(),
                "inserters": per.meta["inserters"],
                "poles": per.meta["poles"],
                **({"pipes": per.meta["pipes"]} if per.meta.get("pipes") else {}),
                "links": per.meta["links"],
                "preset": p.preset,
                "metrics": per.meta.get("metrics"),
                "entities": sorted({q.name for q in per.placements}),
                **info,
            },
        }
        unit = replace(unit, meta=meta)
        violations = self.invariants(unit, gd)
        if violations:
            detail = "; ".join(f"{v.code}: {v.message}" for v in violations[:5])
            raise Infeasible(f"generated layout violates invariants: {detail}")
        if library.active() is not None:  # plan-phase9 F1: every solution, kept
            offer_solutions(p, gd, unit, (pl, level, per), tried, out)
        return unit

    def invariants(self, unit: Unit, gd: GameData) -> list[Violation]:
        return validate_unit(unit, gd)


def generate(params: DirectChainParams, gd: GameData, *, suggest: bool = True) -> Unit:
    return DirectChain().generate(params, gd, suggest=suggest)
