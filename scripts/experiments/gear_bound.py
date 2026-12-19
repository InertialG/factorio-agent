"""Experiment 28: a lower bound on the box area of the iron-gear block that holds for every
layout the task allows (``28-gear/task.json``); the proofs are in ``28-gear/bound.md``.

``cd fgen-kernel && uv run --extra solver python <this file> bound RATE ...``
``... <this file> window`` (the local optimum behind the pole lemma, with a witness)
``... <this file> check`` (every lemma against every measured passing layout)

Nothing here searches layouts. The two optimisations are parts of proofs: ``window`` finds
the most active inserters one pole can power (a 7x7 integer programme), ``bound`` picks the
machine mix (machines, feed and out inserters per machine) that minimises the sum of the
lemmas' tile counts (a small integer programme over machine types).

**Lemmas** (``bound.md`` §3; the tile classes are disjoint, so the counts add):

* L1 ports: ``p = ceil(2R/belt) + ceil(R/belt)`` port tiles, plain belts on the box edge.
* L2 machines and inserters: machine ``i`` with ``k_i`` feed and ``o_i`` out inserters
  makes at most ``min(full, k_i c_in / ppg, o_i c_out)``; the machines make ``R (1 - tol)``.
* L3 logistic tiles (belt-type tiles and tiles with items on the ground): ``F + O <= 3 T``.
* L4 poles: ``F + O <= X P`` with ``X`` from :func:`window`.
* L5 the box: ``W H >= L`` with integer ``W, H >= msize``.

**Two rule sets.** ``A`` (verified): ``c_out`` is the swing between two fixed points (seed;
measured in two configurations), ``c_in`` has no cap (one feed inserter per running
machine). ``B``: adds ``c_in`` = the near-lane rate measured off a yellow belt (VERIFY §38)
as a cap for every source -- unverified for undergrounds, splitters and the ground.
"""

from __future__ import annotations

import argparse
import json
import math
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any

from fgen.solve.circuit_strata import Numbers

from fgen import judge
from fgen.data.loader import load_seed
from fgen.data.schema import GameData
from fgen.geom import inserter as ins_geom
from fgen.solve import bound as count_bound

TASK = Path(__file__).resolve().parents[2] / "docs/experiments/28-gear"
EPS = 1e-9

# Measured in 2.1.23 (VERIFY §38): a basic inserter taking iron plates off the near lane of
# a yellow belt into an assembling machine 1 moves 0.938 items/s (far lane 0.866). Used
# only by rule set B, as a cap for every source.
NEAR_LANE = 0.938

# Measured, passing layouts (gear task, rate claimed -> file, measured rate, area).
LAYOUTS = [
    (5.0, "model-check/search-5.json", 5.298, 126),
    (7.5, "model-check/search-7.5.json", 7.477, 189),
    (10.0, "model-check/search-10.json", 10.165, 234),
    (12.0, "model-check/search-12.json", 12.487, 273),
    (15.0, "run-rowstack-351.json", 14.997, 351),
    (15.0, "unit-3x15.txt", 15.000, 360),
    # the shape check (another agent's files, read only: 28-gear/shape-results.jsonl)
    (5.0, "shape-check/pole-5.json", 5.000, 120),
    (10.0, "shape-check/pole-10.json", 10.000, 225),
    (12.0, "shape-check/pole-12.json", 12.000, 270),
    (15.0, "shape-check/pole-15.json", 15.000, 360),
    (15.0, "shape-check/split-15-338.json", 14.963, 338),
    (15.0, "shape-check/split-15-325.json", 14.947, 325),
]


@dataclass(frozen=True)
class Rules:
    rate: float  # claimed rate R
    target: float  # R (1 - tolerance): what the judge accepts
    full: float  # gears/s of a machine at full speed
    ppg: float  # plates per gear
    belt: float  # items/s of a whole belt
    c_out: float  # gears/s of one out inserter
    c_in: float | None  # plates/s of one feed inserter (None: no cap)
    msize: int
    supply: int  # tiles a pole powers beyond its own on each side
    ports: int


def rules(gd: GameData, rate: float, kind: str) -> Rules:
    n = Numbers.of(TASK, gd, rate)
    task = json.loads((TASK / "task.json").read_text())
    tol = float(task["measure"]["tolerance"])
    belt = 2 * n.lane
    ports = math.ceil(n.raw_rate[n.raw[0]] / belt - EPS) + math.ceil(rate / belt - EPS)
    return Rules(
        rate=rate,
        target=rate * (1 - tol),
        full=n.full[n.final],
        ppg=n.ingredients[n.final][n.raw[0]] / n.amount[n.final],
        belt=belt,
        c_out=count_bound.swing_rate(gd, n),
        c_in=None if kind == "A" else NEAR_LANE,
        msize=n.msize,
        supply=n.supply,
        ports=ports,
    )


# ---------------------------------------------------------------- L4: one pole's window


def window(msize: int, supply: int) -> tuple[int, list[str]]:
    """Most active inserters inside one pole's supply square, and a witness drawing.

    Tiles ``-supply..supply`` around the pole at the origin; the ring one tile further out
    is free to hold the neighbours of the edge inserters. Every counted inserter has a
    machine tile on one side and a logistic tile (belt-type or items on the ground) on the
    opposite side, in line (its drop and pickup tiles). Machines are ``msize`` squares and
    do not overlap; a tile holds one thing. Inserters in the outer ring are not counted.
    """
    from ortools.sat.python import cp_model

    s, r = supply, supply + 1
    E = [(x, y) for x in range(-r, r + 1) for y in range(-r, r + 1)]
    W = [(x, y) for (x, y) in E if max(abs(x), abs(y)) <= s and (x, y) != (0, 0)]
    m = cp_model.CpModel()
    anchors = {
        (ax, ay): m.NewBoolVar(f"a{ax}_{ay}")
        for ax in range(-r - msize + 1, r + 1)
        for ay in range(-r - msize + 1, r + 1)
    }
    cover: dict[tuple[int, int], list[Any]] = {t: [] for t in E}
    for (ax, ay), v in anchors.items():
        for dx in range(msize):
            for dy in range(msize):
                t = (ax + dx, ay + dy)
                if t in cover:
                    cover[t].append(v)
    mach = {t: m.NewBoolVar(f"m{t}") for t in E}
    log = {t: m.NewBoolVar(f"l{t}") for t in E}
    ins = {t: m.NewBoolVar(f"i{t}") for t in E}
    for t in E:
        m.Add(sum(cover[t]) == mach[t])
        busy = mach[t] + log[t] + ins[t]
        m.Add(busy == 0 if t == (0, 0) else busy <= 1)
    for t in E:
        if t not in W:
            continue
        dirs = []
        for d in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            z = m.NewBoolVar(f"z{t}{d}")
            m.AddImplication(z, mach[(t[0] + d[0], t[1] + d[1])])
            m.AddImplication(z, log[(t[0] - d[0], t[1] - d[1])])
            dirs.append(z)
        m.Add(sum(dirs) == ins[t])
    m.Maximize(sum(ins[t] for t in W))
    solver = cp_model.CpSolver()
    solver.parameters.num_workers = 1
    solver.parameters.max_time_in_seconds = 60
    st = solver.Solve(m)
    if st != cp_model.OPTIMAL:
        raise RuntimeError("window: not proved optimal")
    best = round(solver.ObjectiveValue())
    pic = []
    for y in range(-r, r + 1):
        row = ""
        for x in range(-r, r + 1):
            t = (x, y)
            if t == (0, 0):
                row += "P"
            elif solver.Value(mach[t]):
                row += "#"
            elif solver.Value(ins[t]) and t in W:
                row += "i"
            elif solver.Value(log[t]):
                row += "="
            else:
                row += "."
        pic.append(row)
    return best, pic


# ---------------------------------------------------------------- L2 + L3 + L4 together


def machine_types(ru: Rules, ins_max: int) -> list[tuple[int, int, Fraction]]:
    """(feed, out, rate cap) of the machine kinds worth using, rates as exact fractions
    rounded up (the bound may only get weaker by rounding)."""

    def up(x: float) -> Fraction:
        return Fraction(math.ceil(x * 10**6 - EPS), 10**6)

    out = []
    for k in range(1, ins_max + 1):
        for o in range(1, ins_max + 1 - k):
            y = min(ru.full, o * ru.c_out)
            if ru.c_in is not None:
                y = min(y, k * ru.c_in / ru.ppg)
            out.append((k, o, up(y)))
    # drop dominated kinds (no faster for the same or more inserters)
    keep = []
    for k, o, y in out:
        if not any((k2 + o2 <= k + o and y2 >= y and (k2, o2) != (k, o)) for k2, o2, y2 in out):
            keep.append((k, o, y))
    return sorted(keep)


def least_box(L: int, msize: int) -> tuple[int, int, int]:
    """Smallest W*H >= L with integers W, H >= msize (L5)."""
    a = L
    while True:
        for w in range(msize, math.isqrt(a) + 1):
            if a % w == 0 and a // w >= msize:
                return a, w, a // w
        a += 1


def bound(gd: GameData, rate: float, kind: str, X: int) -> dict[str, Any]:
    """The joint minimum of machines + inserters + logistic tiles + poles (L2-L4)."""
    from ortools.sat.python import cp_model

    ru = rules(gd, rate, kind)
    perim = 4 * ru.msize  # inserter places around a machine
    types = machine_types(ru, perim)
    target = Fraction(math.floor(ru.target * 10**6 + EPS), 10**6)
    scale = 10**6
    m = cp_model.CpModel()
    top = math.ceil(float(target) / min(float(y) for _, _, y in types)) + 1
    n = [m.NewIntVar(0, top, f"n{k}_{o}") for k, o, _ in types]
    m.Add(
        sum(int(y * scale) * v for (_, _, y), v in zip(types, n, strict=False))
        >= int(target * scale)
    )
    feed = sum(k * v for (k, _, _), v in zip(types, n, strict=False))
    outs = sum(o * v for (_, o, _), v in zip(types, n, strict=False))
    T = m.NewIntVar(0, 10**4, "T")
    P = m.NewIntVar(0, 10**4, "P")
    m.Add(feed + outs <= 3 * T)
    m.Add(feed + outs <= X * P)
    machines = sum(n)
    area = ru.msize**2 * machines + feed + outs + T + P
    m.Minimize(area)
    solver = cp_model.CpSolver()
    solver.parameters.num_workers = 1
    solver.parameters.max_time_in_seconds = 60
    st = solver.Solve(m)
    if st != cp_model.OPTIMAL:
        raise RuntimeError(f"bound {rate} {kind}: not proved optimal")
    mix = {
        f"{k}+{o}": solver.Value(v)
        for (k, o, _), v in zip(types, n, strict=False)
        if solver.Value(v)
    }
    L = int(solver.ObjectiveValue())
    box = least_box(L, ru.msize)
    # each lemma alone (each one minimised on its own)
    alone = _alone(ru, types, target, X)
    return {
        "rate": rate,
        "rules": kind,
        "target": float(target),
        "ports": ru.ports,
        "c_in": ru.c_in,
        "c_out": round(ru.c_out, 4),
        "mix": mix,
        "machines": solver.Value(machines),
        "feed": solver.Value(feed),
        "out": solver.Value(outs),
        "logistic": solver.Value(T),
        "poles": solver.Value(P),
        "sum": L,
        "box": box[0],
        "alone": alone,
    }


def _alone(ru: Rules, types: list, target: Fraction, X: int) -> dict[str, int]:
    """Fewest machines; fewest machine+inserter tiles; fewest inserters (each on its own)."""
    from ortools.sat.python import cp_model

    res = {}
    for name in ("machines", "machine+inserter tiles", "inserters"):
        m = cp_model.CpModel()
        n = [m.NewIntVar(0, 200, "n") for _ in types]
        m.Add(
            sum(int(y * 10**6) * v for (_, _, y), v in zip(types, n, strict=False))
            >= int(target * 10**6)
        )
        ins = sum((k + o) * v for (k, o, _), v in zip(types, n, strict=False))
        if name == "machines":
            m.Minimize(sum(n))
        elif name == "inserters":
            m.Minimize(ins)
        else:
            m.Minimize(ru.msize**2 * sum(n) + ins)
        s = cp_model.CpSolver()
        s.parameters.num_workers = 1
        s.Solve(m)
        res[name] = int(s.ObjectiveValue())
    res["logistic (L3 at fewest inserters)"] = math.ceil(res["inserters"] / 3)
    res["poles (L4 at fewest inserters)"] = math.ceil(res["inserters"] / X)
    return res


# ---------------------------------------------------------------- the measured layouts


def _unit_layout(path: Path, copies: int) -> dict[str, Any]:
    """The 360 baseline is drawn as a 3-wide unit (``unit-3x15.txt``) repeated 8 times;
    read the drawing into tile classes (inserter directions from the rows)."""
    rows = [ln[3:] for ln in path.read_text().splitlines()[1:] if ln.startswith("   ") and ln[3:4]]
    rows = [r for r in rows if not r.startswith("lanes")]
    cells: dict[tuple[int, int], str] = {}
    for y, r in enumerate(rows):
        for c in range(copies):
            for x, ch in enumerate(r):
                cells[(c * len(r) + x, y)] = ch
    return {"cells": cells, "width": copies * len(rows[0]), "height": len(rows)}


def classify(gd: GameData, file: Path) -> dict[str, Any]:
    """Tile classes of a layout and its active inserters: machine, feed (drops into a
    machine, picks from a logistic tile), out (picks from a machine, drops on one), and
    which logistic tile each uses; feed count per machine and out count per machine."""
    if file.suffix == ".txt":
        u = _unit_layout(file, 8)
        cells = u["cells"]
        mach, logi, poles, inserters = set(), set(), set(), []
        for t, ch in cells.items():
            if ch == "#":
                mach.add(t)
            elif ch in "><^v":
                logi.add(t)
            elif ch == "o":
                poles.add(t)
        # machines: 3x3 blocks of '#'; ids by the block's top-left tile
        mid = {}
        for x, y in sorted(mach, key=lambda t: (t[1], t[0])):
            if (x, y) in mid:
                continue
            for dx in range(3):
                for dy in range(3):
                    mid[(x + dx, y + dy)] = (x, y)
        for t, ch in cells.items():
            if ch in "48":
                up, down = (t[0], t[1] - 1), (t[0], t[1] + 1)
                # the drawing's digits: the inserter sits between a belt row and a machine row
                m_t = up if up in mid else down
                l_t = down if m_t == up else up
                kind = "feed" if (ch == "4") == (m_t == down) else "out"
                inserters.append((t, kind, mid[m_t], l_t))
        W, H = u["width"], u["height"]
    else:
        sub = judge.Submission.from_json(json.loads(file.read_text()))
        lo, hi = sub.layout.bounds(gd)
        W, H = hi.x - lo.x + 1, hi.y - lo.y + 1
        mid, logi, poles, inserters = {}, set(), set(), []
        ins_list = []
        for k, q in enumerate(sub.layout.placements):
            ty = gd.entity(q.name).type
            ts = q.tiles(gd)
            if ty == "assembling-machine":
                for t in ts:
                    mid[(t.x, t.y)] = k
            elif ty in ("transport-belt", "underground-belt", "splitter"):
                logi |= {(t.x, t.y) for t in ts}
            elif ty == "electric-pole":
                poles |= {(t.x, t.y) for t in ts}
            elif ty == "inserter":
                ins_list.append(q)
        for q in ins_list:
            (t,) = q.tiles(gd)
            pk = ins_geom.pickup_tile(gd, q.name, q.position, q.direction)
            dr = ins_geom.drop_tile(gd, q.name, q.position, q.direction)
            pk, dr = (pk.x, pk.y), (dr.x, dr.y)
            if dr in mid and pk in logi:
                inserters.append(((t.x, t.y), "feed", mid[dr], pk))
            elif pk in mid and dr in logi:
                inserters.append(((t.x, t.y), "out", mid[pk], dr))
            else:
                inserters.append(((t.x, t.y), "other", None, None))
    machines = sorted(set(mid.values()))
    per = {m: [0, 0] for m in machines}
    for _, kind, mm, _ in inserters:
        if kind == "feed":
            per[mm][0] += 1
        elif kind == "out":
            per[mm][1] += 1
    return {
        "W": W,
        "H": H,
        "machines": len(machines),
        "per_machine": per,
        "inserters": inserters,
        "logistic": logi,
        "poles": poles,
    }


def check(gd: GameData, X: int) -> list[dict[str, Any]]:
    out = []
    for rate, rel, measured, area in LAYOUTS:
        c = classify(gd, TASK / rel)
        act = [i for i in c["inserters"] if i[1] in ("feed", "out")]
        F = sum(1 for i in act if i[1] == "feed")
        n_out = len(act) - F
        T = len(c["logistic"])
        P = len(c["poles"])
        # L3 per tile: inserter sides used (at most 4 - logistic neighbours)
        uses: dict[tuple[int, int], int] = {}
        for _, _, _, lt in act:
            uses[lt] = uses.get(lt, 0) + 1
        # L4 per pole: active inserters in the supply square
        s = 2
        per_pole = [
            sum(1 for t, *_ in act if abs(t[0] - p[0]) <= s and abs(t[1] - p[1]) <= s)
            for p in c["poles"]
        ]
        unpowered = [
            t
            for t, *_ in act
            if not any(max(abs(t[0] - p[0]), abs(t[1] - p[1])) <= s for p in c["poles"])
        ]
        row: dict[str, Any] = {
            "layout": rel,
            "rate": rate,
            "measured": measured,
            "area": area,
            "box": c["W"] * c["H"],
            "machines": c["machines"],
            "feed": F,
            "out": n_out,
            "other_inserters": len(c["inserters"]) - len(act),
            "logistic": T,
            "poles": P,
            "L3_holds": F + n_out <= 3 * T,
            "max_inserters_per_logistic_tile": max(uses.values()) if uses else 0,
            "logistic_tiles_used_by_an_inserter": len(uses),
            "max_inserters_per_pole": max(per_pole) if per_pole else 0,
            "L4_holds": (max(per_pole) if per_pole else 0) <= X and not unpowered,
        }
        for kind in ("A", "B"):
            ru = rules(gd, rate, kind)
            cap = 0.0
            for k, o in c["per_machine"].values():
                y = min(ru.full, o * ru.c_out)
                if ru.c_in is not None:
                    y = min(y, k * ru.c_in / ru.ppg)
                cap += y if k > 0 and o > 0 else 0.0
            b = bound(gd, rate, kind, X)
            row[f"L2_capacity_{kind}"] = round(cap, 3)
            row[f"L2_holds_{kind}"] = cap + 1e-6 >= min(measured, ru.target)
            row[f"bound_{kind}"] = b["box"]
            row[f"bound_le_area_{kind}"] = b["box"] <= area
        out.append(row)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("bound")
    b.add_argument("rates", nargs="+", type=float)
    sub.add_parser("window")
    sub.add_parser("check")
    a = ap.parse_args()
    gd = load_seed()
    ru = rules(gd, 15.0, "A")
    X, pic = window(ru.msize, ru.supply)
    if a.cmd == "window":
        print(f"X = {X} active inserters in one pole's supply square")
        print("(P pole, # machine, i counted inserter, = logistic tile, . anything)")
        print("\n".join(pic))
    elif a.cmd == "bound":
        print(f"X (L4) = {X}")
        for r in a.rates:
            for kind in ("A", "B"):
                print(json.dumps(bound(gd, r, kind, X), ensure_ascii=False))
    else:
        for row in check(gd, X):
            print(json.dumps(row, ensure_ascii=False))


if __name__ == "__main__":
    main()
