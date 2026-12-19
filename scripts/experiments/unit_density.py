"""Densest repeating smelting unit under a given mechanism table (experiment 28).

A strip H tiles high whose contents repeat every P tiles along x.  CP-SAT maximises
the number of stone furnaces in one period.  Everything the model does not check
(belt sources and sinks, lane loads beyond --target's lane count, pole wiring) is left
out, so the model is a relaxation:
a count it proves optimal is an upper bound on furnaces per period for any layout of
this form that the mechanism table allows.

Mechanism table (flags):
  base       inserters pick from / drop onto plain belts only
  --ug-ends  inserters may also pick from / drop onto underground entrances and exits
  --splitters  inserters may pick from either half of a splitter; the half off the line
             needs no belt before or after it, but it still outputs: a piece ahead of it
             that takes items must carry the same items (found by the game, gear 10x8)
  --long     long-handed inserters as well (shown a b c e for N E S W; 8 6 4 2 are the
             ordinary ones)
  --split    plates may only be dropped on plate lanes (no ore lane shared with plates)
  --pure-feed  inserters feed only from belts carrying one item on both lanes
  --mirror   no drops along the belt axis, so the mirror image of a unit is also valid
  --center   ore lines flow west and plate lines east: a strip fed from the centre
  --pure-out a belt that carries the product carries nothing else (found by the game: coal
             on a plate line arrives at the output)
Lane materials: A = ore (plates may be dropped on it unless --split), C = coal, P = plate.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from importlib import resources
from itertools import product

from ortools.sat.python import cp_model

DIRS = ((0, -1), (1, 0), (0, 1), (-1, 0))  # N E S W, y grows downward
KINDS = "BIOSTXY"  # belt, underground in/out, splitter halves (S, T on the line; X, Y idle)


def seed() -> dict:
    raw = json.loads(resources.files("fgen.data.seed").joinpath("vanilla-2.0.json").read_text())
    ent = raw.get("entity", raw)

    def find(o, name):
        if isinstance(o, dict):
            if (
                name in o
                and isinstance(o[name], dict)
                and o[name].get("name") == name
                and "collision_box" in o[name]
            ):
                return o[name]
            for v in o.values():
                r = find(v, name)
                if r:
                    return r
        return None

    fur = find(ent, "stone-furnace")
    box = fur["collision_box"]
    return {
        "furnace": math.ceil(box[1][0] - box[0][0]),
        "ug": find(ent, "underground-belt")["max_distance"],
        "pole": int(find(ent, "small-electric-pole")["supply_area_distance"]),
        "long": abs(int(find(ent, "long-handed-inserter")["pickup_position"][1])),
    }


def recipe_config(name: str, target: float) -> dict:
    """What the unit model needs to know about a recipe; numbers from the seed.

    ``needs``: feeding inserters per machine for each input lane letter; ``takes``:
    inserters taking the product; ``min_lanes``: lanes of each letter that must run on
    through the strip for ``target`` machines (lane capacity over the flow per machine).
    """
    S = seed()
    if name == "furnace":
        return {
            "size": S["furnace"],
            "mats": "ACP",
            "needs": {"A": 1, "C": 1},
            "takes": 1,
            "product": "P",
            "sushi": "A",
            "powered": False,
            "min_lanes": {},
        }
    from fgen.data.loader import load_seed
    from fgen.gen import throughput as tp

    gd = load_seed()
    recipe, machine, letters = {
        "gear": ("iron-gear-wheel", "assembling-machine-1", {"iron-plate": "I"}),
        "cable": ("copper-cable", "assembling-machine-1", {"copper-plate": "I"}),
    }[name]
    arm = tp.inserter_throughput_estimate(gd, "inserter")
    cap = tp.belt_lane_capacity(gd, "transport-belt")
    rate = tp.machine_rate(gd, recipe, machine)
    ing = tp.ingredient_rates(gd, recipe, machine)
    box = gd.entity(machine).collision_box
    eps = 1e-9
    return {
        "size": math.ceil(box[1][0] - box[0][0]),
        "mats": "".join(letters.values()) + "G",
        "needs": {letters[i]: math.ceil(r / arm - eps) for i, r in ing.items()},
        "takes": math.ceil(rate / arm - eps),
        "product": "G",
        "sushi": "",
        "powered": True,
        "exact_inputs": True,
        "min_lanes": {
            **{letters[i]: math.ceil(target * r / cap - eps) for i, r in ing.items()},
            "G": math.ceil(target * rate / cap - eps),
        },
    }


def left(d: int) -> int:
    return (d - 1) % 4


def solve(
    P: int,
    H: int,
    ug_ends: bool,
    torus_y: bool,
    limit: float,
    workers: int,
    floor: int = 0,
    long: bool = False,
    splitters: bool = False,
    split: bool = False,
    mirror: bool = False,
    center: bool = False,
    pure_feed: bool = False,
    rc: dict | None = None,
    pure_out: bool = False,
):
    rc = rc or recipe_config("furnace", 0)
    PROD = rc["product"]
    plate_ok = PROD if split else PROD + rc["sushi"]
    S = seed()
    F, UG, PR = rc["size"], S["ug"], S["pole"]
    MATS = rc["mats"]
    m = cp_model.CpModel()
    cells = [(x, y) for y in range(H) for x in range(P)]

    def at(x, y):
        x %= P
        if torus_y:
            y %= H
        return (x, y) if 0 <= y < H else None

    lanes = list(product(MATS, MATS))
    fa = {c: m.NewBoolVar(f"f{c}") for c in cells if torus_y or c[1] + F <= H}
    reaches = (1, S["long"]) if long else (1,)
    NI = 4 * len(reaches)
    ins = {(c, d): m.NewBoolVar(f"i{c}{d}") for c in cells for d in range(NI)}
    pole = {c: m.NewBoolVar(f"p{c}") for c in cells}
    belt = {
        (c, k, d, ln): m.NewBoolVar(f"b{c}{k}{d}{ln}")
        for c in cells
        for k in KINDS
        for d in range(4)
        for ln in lanes
    }

    def fcover(c):
        out = []
        for dx in range(F):
            for dy in range(F):
                a = at(c[0] - dx, c[1] - dy)
                if a in fa and (torus_y or a[1] == c[1] - dy):
                    out.append(fa[a])
        return out

    isf = {}
    for c in cells:
        cov = fcover(c)
        isf[c] = cov
        m.AddAtMostOne(
            cov
            + [ins[c, d] for d in range(NI)]
            + [pole[c]]
            + [v for (cc, *_), v in belt.items() if cc == c]
        )
    bl = {
        c: [(k, d, ln, belt[c, k, d, ln]) for k in KINDS for d in range(4) for ln in lanes]
        for c in cells
    }

    def acc(c):  # belt-like tiles an inserter may use
        return [
            (k, d, ln, v)
            for k, d, ln, v in bl[c]
            if k == "B" or (k in "IO" and ug_ends) or (k in "STXY" and splitters)
        ]

    # inserters: provide[c_furnace_anchor] lists
    gives = {a: {**{k: [] for k in rc["needs"]}, "out": []} for a in fa}
    for c in cells:
        for dd in range(NI):
            v = ins[c, dd]
            d, r = dd % 4, reaches[dd // 4]
            src, dst = (
                at(c[0] - r * DIRS[d][0], c[1] - r * DIRS[d][1]),
                at(c[0] + r * DIRS[d][0], c[1] + r * DIRS[d][1]),
            )
            if src is None or dst is None:
                m.Add(v == 0)
                continue
            # powered
            cover = [
                pole[a]
                for dx in range(-PR, PR + 1)
                for dy in range(-PR, PR + 1)
                if (a := at(c[0] + dx, c[1] + dy)) is not None
            ]
            m.AddBoolOr(cover).OnlyEnforceIf(v)
            # role: feed (belt -> furnace) or take (furnace -> belt)
            feed, take = m.NewBoolVar(""), m.NewBoolVar("")
            m.Add(feed + take == 1).OnlyEnforceIf(v)
            m.AddImplication(feed, v)
            m.AddImplication(take, v)
            # feed: src belt, dst furnace
            m.AddBoolOr(isf[dst]).OnlyEnforceIf(feed) if isf[dst] else m.Add(feed == 0)
            m.AddBoolOr(
                [b for _, _, ln, b in acc(src) if not pure_feed or ln[0] == ln[1]]
            ).OnlyEnforceIf(feed)
            for mat in rc["needs"]:
                g = m.NewBoolVar("")
                m.AddImplication(g, feed)
                m.AddBoolOr([b for _, _, ln, b in acc(src) if mat in ln]).OnlyEnforceIf(g)
                for dx in range(F):
                    for dy in range(F):
                        a = at(dst[0] - dx, dst[1] - dy)
                        if a in fa and (torus_y or a[1] == dst[1] - dy):
                            w = m.NewBoolVar("")
                            m.AddImplication(w, g)
                            m.AddImplication(w, fa[a])
                            gives[a][mat].append(w)
            # take: src furnace, dst belt with far lane A or P
            m.AddBoolOr(isf[src]).OnlyEnforceIf(take) if isf[src] else m.Add(take == 0)
            ok = []
            for _k, bd, ln, b in acc(dst):
                if _k in "STXY":  # pick only from splitters
                    continue
                # inserter sits on side -DIRS[d] of the belt; far lane is on side d
                if d == left(bd):
                    good = ln[0] in plate_ok
                elif d == (bd + 1) % 4:
                    good = ln[1] in plate_ok
                else:  # along the belt axis: the belt's right lane (measured, VERIFY 37)
                    good = ln[1] in plate_ok and not mirror
                if good:
                    ok.append(b)
            m.AddBoolOr(ok).OnlyEnforceIf(take) if ok else m.Add(take == 0)
            for dx in range(F):
                for dy in range(F):
                    a = at(src[0] - dx, src[1] - dy)
                    if a in fa and (torus_y or a[1] == src[1] - dy):
                        w = m.NewBoolVar("")
                        m.AddImplication(w, take)
                        m.AddImplication(w, fa[a])
                        gives[a]["out"].append(w)
    for a in fa:
        for key, need in {**rc["needs"], "out": rc["takes"]}.items():
            m.Add(sum(gives[a][key]) >= need * fa[a])
        if rc["powered"]:  # a pole whose supply area overlaps the machine
            near = [
                pole[q]
                for dx in range(-PR, F + PR)
                for dy in range(-PR, F + PR)
                if (q := at(a[0] + dx, a[1] + dy)) is not None
            ]
            m.AddBoolOr(near).OnlyEnforceIf(fa[a])

    def takers(n, d, ln):
        """Pieces on tile ``n`` that take items from a splitter half facing ``d``.

        ``ln=None``: all of them; else only those that take lanes ``ln`` unchanged.
        """
        out = []
        for kk, nd, nl, b in bl[n]:
            rel = (nd - d) % 4  # 0 straight on, 2 head on, 1 or 3 from the side
            if rel == 2 or (kk in "STXY" and rel) or (kk == "O" and not rel):
                continue
            if ln is None:
                out.append(b)
            elif rel == 0 and kk in "ISTXY":
                if nl == ln:
                    out.append(b)
            elif ln[0] == ln[1] and nl == ln:  # belts can change shape; uniform only
                out.append(b)
        return out

    # belts: every belt-like tile has a consistent downstream and an upstream
    for c in cells:
        for k, d, ln, v in bl[c]:
            n = at(c[0] + DIRS[d][0], c[1] + DIRS[d][1])
            back = at(c[0] - DIRS[d][0], c[1] - DIRS[d][1])
            if k in "STXY":
                if not splitters:
                    m.Add(v == 0)
                    continue
                side = left(d) if k in "SY" else (d + 1) % 4  # where the other half is
                o = at(c[0] + DIRS[side][0], c[1] + DIRS[side][1])
                other = {"S": "X", "X": "T", "T": "Y", "Y": "S"}[k]
                if k in "XY":
                    other = "S" if k == "X" else "T"
                    side = (d + 1) % 4 if k == "X" else left(d)
                    o = at(c[0] + DIRS[side][0], c[1] + DIRS[side][1])
                else:
                    other = "X" if k == "S" else "Y"
                m.AddImplication(v, belt[o, other, d, ln]) if o else m.Add(v == 0)
                if k in "XY":
                    # the idle half still outputs (found by the game, gear 10x8: iron
                    # side-loaded onto the gear line).  It needs nothing ahead (blocked is
                    # fine), but a piece ahead that takes items must take these lanes
                    # without changing material: straight into an underground entrance or
                    # a splitter with the same lanes, or one item on both lanes into a belt
                    # or a side-load onto an underground piece carrying only that item.
                    if n is not None:
                        m.Add(sum(takers(n, d, None)) <= sum(takers(n, d, ln))).OnlyEnforceIf(v)
                    continue
                ups = [belt[back, kk, d, ln] for kk in "BOST"] if back else []
                m.AddBoolOr(ups).OnlyEnforceIf(v) if ups else m.Add(v == 0)
            if k == "I":  # entrance: an exit ahead within reach, fed straight from behind
                outs = [
                    belt[a, "O", d, ln]
                    for j in range(1, UG + 1)
                    if (a := at(c[0] + j * DIRS[d][0], c[1] + j * DIRS[d][1])) is not None
                    and a != c
                ]
                m.AddBoolOr(outs).OnlyEnforceIf(v) if outs else m.Add(v == 0)
                ups = [belt[back, kk, d, ln] for kk in "BOST"] if back else []
                m.AddBoolOr(ups).OnlyEnforceIf(v) if ups else m.Add(v == 0)
                continue
            if k == "O":
                ents = [
                    belt[a, "I", d, ln]
                    for j in range(1, UG + 1)
                    if (a := at(c[0] - j * DIRS[d][0], c[1] - j * DIRS[d][1])) is not None
                    and a != c
                ]
                m.AddBoolOr(ents).OnlyEnforceIf(v) if ents else m.Add(v == 0)
            if n is None:
                m.Add(v == 0)
                continue
            down = [belt[n, kk, d, ln] for kk in "BIST"]
            for nd in (left(d), (d + 1) % 4):
                down.append(belt[n, "B", nd, ln])  # curve keeps lanes
                if ln[0] == ln[1]:  # side-load: lands on the near lane of the target
                    # source is at n - DIRS[d]; it is on the target's left iff -d == left(nd)
                    near_left = (d + 2) % 4 == left(nd)
                    for tl in lanes:
                        if tl[0 if near_left else 1] == ln[0] and tl != ln:
                            down.append(belt[n, "B", nd, tl])
            m.AddBoolOr(down).OnlyEnforceIf(v)
            if k == "B" and ln != (PROD, PROD):  # something feeds it (inserters may feed plates)
                ups = []
                for sd in range(4):
                    if sd == (d + 2) % 4:
                        continue
                    s = at(c[0] - DIRS[sd][0], c[1] - DIRS[sd][1])
                    if s is not None:
                        ups += [belt[s, kk, sd, sl] for kk in "BOST" for sl in lanes]
                m.AddBoolOr(ups).OnlyEnforceIf(v) if ups else m.Add(v == 0)

    # no sourceless loops: every belt line must run on around the strip in one sense.
    # phi rises by one per step; a line of class east may cross the seam only eastward
    # (class west only westward), so a closed loop that does not wind around is impossible.
    L = P * H + 1
    wraps_of: dict = {}
    chosen: dict = {}  # (exit tile, direction) -> the entrances that picked it as partner
    phi = {c: m.NewIntVar(0, L, f"phi{c}") for c in cells}
    east = {c: m.NewBoolVar(f"cls{c}") for c in cells}

    def link(c, n, d, wraps, lits):
        m.Add(east[n] == east[c]).OnlyEnforceIf(lits)
        if wraps and d == 1:  # only a line of class east may cross the seam eastward
            m.AddBoolOr([x.Not() for x in lits] + [east[c]])
        elif wraps and d == 3:
            m.AddBoolOr([x.Not() for x in lits] + [east[c].Not()])
        else:
            m.Add(phi[n] >= phi[c] + 1).OnlyEnforceIf(lits)

    for c in cells:
        for d in range(4):
            n = at(c[0] + DIRS[d][0], c[1] + DIRS[d][1])
            if n is not None:
                anyv = m.NewBoolVar("")
                m.Add(anyv == sum(belt[c, k, d, ln] for k in "BOST" for ln in lanes))
                link(c, n, d, not 0 <= c[0] + DIRS[d][0] < P, [anyv])
            ent = m.NewBoolVar("")
            m.Add(ent == sum(belt[c, "I", d, ln] for ln in lanes))
            pairs = []
            wrapping = []
            for j in range(1, UG + 1):
                a = at(c[0] + j * DIRS[d][0], c[1] + j * DIRS[d][1])
                if a is None or a == c:
                    continue
                pj = m.NewBoolVar("")
                m.AddImplication(pj, ent)
                for ln in lanes:  # the partner carries the same lanes
                    m.AddImplication(
                        belt[a, "O", d, ln].Not(), belt[c, "I", d, ln].Not()
                    ).OnlyEnforceIf(pj)
                link(c, a, d, not 0 <= c[0] + j * DIRS[d][0] < P, [pj])
                # the nearest piece on the axis is the partner: nothing underground of
                # either direction in between (the game pairs opposite-facing pieces too)
                for i in range(1, j):
                    q = at(c[0] + i * DIRS[d][0], c[1] + i * DIRS[d][1])
                    between = [
                        belt[q, kk, dd, ln]
                        for kk in "IO"
                        for dd in (d, (d + 2) % 4)
                        for ln in lanes
                    ]
                    m.Add(sum(between) == 0).OnlyEnforceIf(pj)
                pairs.append(pj)
                chosen.setdefault((a, d), []).append(pj)
                if not 0 <= c[0] + j * DIRS[d][0] < P:
                    wrapping.append(pj)
            m.Add(sum(pairs) == 1).OnlyEnforceIf(ent) if pairs else m.Add(ent == 0)
            wraps_of[c, d] = wrapping

    # an exit is the partner some entrance picked: an entrance within reach whose nearest
    # piece is another exit does not make it a line (found by the game, gear 7x7)
    for c in cells:
        for d in range(4):
            m.Add(sum(belt[c, "O", d, ln] for ln in lanes) == sum(chosen.get((c, d), [])))

    if pure_out:
        for c in cells:
            for _k, _d, ln, v in bl[c]:
                if PROD in ln and ln != (PROD, PROD):
                    m.Add(v == 0)

    if center:  # ore lines run away from the centre (west), plate lines towards it
        for c in cells:
            for _k, _d, ln, v in bl[c]:
                if any(x in ln for x in rc["needs"] if x != "C"):
                    m.AddImplication(v, east[c].Not())
                if PROD in ln:
                    m.AddImplication(v, east[c])

    # lanes that run on through the strip, counted where they cross the seam
    for letter, need in rc["min_lanes"].items():
        terms = []
        for y in range(H):
            for c, d in (((P - 1, y), 1), ((0, y), 3)):
                for k in "BOST":
                    for ln in lanes:
                        if ln.count(letter):
                            terms.append(ln.count(letter) * belt[c, k, d, ln])
        for (c, d), ws in wraps_of.items():
            if d in (1, 3) and ws:
                for ln in lanes:
                    if ln.count(letter):
                        z = m.NewBoolVar("")  # this entrance's tunnel crosses the seam
                        b = belt[c, "I", d, ln]
                        m.AddImplication(z, b)
                        m.Add(z <= sum(ws))
                        m.Add(z >= b + sum(ws) - 1)
                        terms.append(ln.count(letter) * z)
        if letter in rc["needs"] and rc.get("exact_inputs"):
            m.Add(sum(terms) == need)  # whole input belts are counted: no spare supply line
        else:
            m.Add(sum(terms) >= need)

    total = sum(fa.values())
    if floor:
        m.Add(total >= floor)
    m.Maximize(total)
    s = cp_model.CpSolver()
    s.parameters.max_time_in_seconds = limit
    s.parameters.num_workers = workers
    st = s.Solve(m)
    name = s.StatusName(st)
    if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return name, 0, None, []
    grid = [["." for _ in range(P)] for _ in range(H)]
    for c in cells:
        if any(s.Value(v) for v in isf[c]):
            grid[c[1]][c[0]] = "#"
        if s.Value(pole[c]):
            grid[c[1]][c[0]] = "o"
        for d in range(NI):
            if s.Value(ins[c, d]):
                grid[c[1]][c[0]] = "8642abce"[d]
        for k, d, _ln, v in bl[c]:
            if s.Value(v):
                grid[c[1]][c[0]] = (
                    {"B": "^>v<", "I": "NRDL", "O": "nrdl"}[k][d]
                    if k in "BIO"
                    else ("%" if k in "ST" else "+")
                )
    legend = [(c, "M", "N", "") for c in fa if s.Value(fa[c])]  # machine anchors
    for c in cells:
        for k, d, ln, v in bl[c]:
            if s.Value(v):
                legend.append((c, k, "NESW"[d], "".join(ln)))
    return (
        name,
        int(s.ObjectiveValue()),
        int(s.BestObjectiveBound()),
        ["".join(r) for r in grid] + [str(legend)] * 0,
        legend,
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--P", required=True)
    ap.add_argument("--H", required=True)
    ap.add_argument("--ug-ends", action="store_true")
    ap.add_argument("--recipe", default="furnace", choices=["furnace", "gear", "cable"])
    ap.add_argument("--pure-feed", action="store_true", help="feed only from belts with one item")
    ap.add_argument("--target", type=float, default=0, help="machines the strip must serve")
    ap.add_argument("--long", action="store_true", help="long-handed inserters too")
    ap.add_argument("--splitters", action="store_true", help="inserters pick from splitters")
    ap.add_argument("--split", action="store_true", help="plates only on plate lanes")
    ap.add_argument("--mirror", action="store_true", help="no drops along the belt axis")
    ap.add_argument("--center", action="store_true", help="ore lines west, plate lines east")
    ap.add_argument("--pure-out", action="store_true", help="product belts carry only product")
    ap.add_argument("--limit", type=float, default=60)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--show", action="store_true")
    a = ap.parse_args()

    def rng(s):
        lo, _, hi = s.partition("-")
        return range(int(lo), int(hi or lo) + 1)

    for H in rng(a.H):
        for P in rng(a.P):
            name, n, bound, grid, *rest = solve(
                P,
                H,
                a.ug_ends,
                False,
                a.limit,
                a.workers,
                0,
                a.long,
                a.splitters,
                a.split,
                a.mirror,
                a.center,
                a.pure_feed,
                recipe_config(a.recipe, a.target),
                a.pure_out,
            )
            dens = f"{P * H / n:.3f}" if n else "-"
            print(
                json.dumps(
                    {
                        "P": P,
                        "H": H,
                        "recipe": a.recipe,
                        "ug_ends": a.ug_ends,
                        "status": name,
                        "furnaces": n,
                        "bound": bound,
                        "tiles_per_furnace": dens,
                    }
                ),
                flush=True,
            )
            if a.show and n:
                print("\n".join("   " + r for r in grid))
                print("   lanes:", " ".join(f"{c}{k}{d}:{ln}" for c, k, d, ln in rest[0]))
            sys.stdout.flush()
