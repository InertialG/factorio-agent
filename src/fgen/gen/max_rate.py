"""The rate as the objective of a direct chain (plan-phase10 task 10A).

``DirectChainParams.maximize_rate``: the largest product rate a unit can be generated for
under the task's limits (``max_machines``, ``max_area`` / ``max_period_area``), instead
of a given ``target_rate`` (then a floor: only rates at or above it are considered).

The rates a chain can have are a finite set given the limits (``docs/experiments/
10-constraints.md`` §0.3): a period type of :func:`fgen.gen.direct_chain.plans` is ``b``
final machines plus its intermediates' machines, ``k`` periods; its capacity is ``k``
times the period's rate. A type within ``max_machines`` has ``k x`` its period's
machines at most that; within an area budget, ``k x`` its machines' footprint at most
the budget (a necessary condition: machines never overlap). :func:`candidates` lists
every such capacity, from the data, without solving. Any rate ``r`` has a unit only if
some type of ``plans(r)`` has a period; that type's capacity ``c >= r`` is a candidate,
and ``plans(c)`` holds the same type with the same ``k``, so the largest feasible rate
is the largest feasible candidate; a rate above every candidate needs a type beyond the
limits (a ``task constraint``, decided before solving).

:func:`generate` tries the candidates from the largest down, each one an ordinary
generation (the same parameters at ``target_rate = c``: the portfolio driver, the area
bound in the model, its own deterministic budget, so each try is what that rate alone
would give), and keeps the first unit. ``bound``: ``exact`` when every larger candidate
failed provably (``constraint`` / ``proven`` / ``rejected`` / ``contract``, the
failure kinds of :func:`fgen.compare.runner.classify`), else ``lower bound``. Rejected
alternatives (paper): a model that picks the type (model size x types), bisection over
the rate (feasibility is not monotone in the rate).
"""

from __future__ import annotations

import time
from dataclasses import replace
from typing import Any

from fgen.data.schema import GameData
from fgen.gen.base import CONSTRAINT, Infeasible
from fgen.gen.throughput import machine_rate
from fgen.geom import footprint
from fgen.layout.model import Unit

_EPS = 1e-9
_DIGITS = 6  # candidate rates are rounded to this many decimals (float products)


def _limits(p: Any) -> str:
    return ", ".join(
        f"{f}={getattr(p, f)}"
        for f in ("max_machines", "max_area", "max_period_area")
        if getattr(p, f) is not None
    )


def candidates(p: Any, gd: GameData) -> list[tuple[float, str]]:
    """Every capacity ``k x`` period rate of a period type within the limits, at or above
    ``p.target_rate``, largest first, each with the first type (plans() order) giving it:
    ``[(rate, type name x k)]``. Raises ``Infeasible`` (rejected) without a limit."""
    from fgen.gen import direct_chain as dc

    if p.max_machines is None and p.max_area is None:
        # no limit, or a period bound alone (it does not bound k: every rate has k
        # copies of a small period)
        raise Infeasible(
            "maximize_rate needs max_machines or max_area (a unit limit): without one "
            "every rate has a period type",
            ["max_machines=<N>", "max_area=<tiles>"],
        )
    one = machine_rate(gd, p.recipe, p.machine)
    # final machines a unit can have at most: every final machine is a machine, and
    # its footprint is in the area (the probe target reaches every b of plans(), also
    # for one-stage chains whose b range grows with the target)
    w, h = footprint.size(gd, p.machine)
    most = []
    if p.max_machines is not None:
        most.append(p.max_machines)
    for a in (p.max_area, p.max_period_area):
        if a is not None:
            most.append(a // (w * h))
    probe = replace(p, maximize_rate=False, target_rate=max(1, min(most)) * one)
    out: dict[float, str] = {}
    for pl in dc.plans(probe, gd):
        m = pl.spec.machines()
        tiles = dc.machine_tiles(pl, gd) // pl.periods
        if p.max_period_area is not None and tiles > p.max_period_area:
            continue
        k = 1
        while (p.max_machines is None or k * m <= p.max_machines) and (
            p.max_area is None or k * tiles <= p.max_area
        ):
            r = round(k * pl.rate, _DIGITS)
            if r >= p.target_rate - _EPS:
                out.setdefault(r, dc.type_name(replace(pl, periods=k)))
            k += 1
    return sorted(out.items(), key=lambda rt: -rt[0])


def generate(p: Any, gd: GameData) -> Unit:
    """The unit at the largest feasible candidate rate (module docstring), its meta's
    ``max_rate`` recording every candidate, each try's outcome and the bound."""
    from fgen.compare.runner import PROVEN_KINDS, classify
    from fgen.gen import direct_chain as dc

    cands = candidates(p, gd)
    if not cands:
        raise Infeasible(
            f"{CONSTRAINT} maximize_rate: no period type within {_limits(p)} reaches "
            f"target_rate={p.target_rate:g}"
        )
    tried: list[dict[str, Any]] = []
    reasons: list[str] = []
    for rate, why in cands:
        q = replace(p, maximize_rate=False, target_rate=rate)
        t0 = time.monotonic()
        try:
            unit = dc.generate(q, gd, suggest=False)
        except Infeasible as exc:
            f = classify(type(exc).__name__, exc.reason)
            tried.append(
                {
                    "rate": rate,
                    "type": why,
                    "status": "infeasible",
                    "kind": f["kind"],
                    "wall_s": round(time.monotonic() - t0, 3),
                }
            )
            reasons.append(f"rate {rate:g}: {exc.reason}")
            continue
        tried.append(
            {"rate": rate, "type": why, "status": "ok", "wall_s": round(time.monotonic() - t0, 3)}
        )
        exact = all(t["kind"] in PROVEN_KINDS for t in tried[:-1])
        meta = dict(unit.meta)
        meta["params"] = dc.params_json(p)
        meta["max_rate"] = {
            "rate": rate,
            "bound": "exact" if exact else "lower bound",
            "limits": _limits(p),
            "floor": p.target_rate,
            "candidates": [r for r, _ in cands],
            "tried": tried,
        }
        return replace(unit, meta=meta)
    raise Infeasible(" | ".join(reasons))
