# ruff: noqa: E501
"""A steady-state flow model of a judged layout: one linear program, a prediction per entity.

``cd fgen-kernel && uv run --extra solver python <this file> TASK_DIR SUBMISSION.json
[--rate R] [--probe PROBE.json] -o MODEL.json`` (``flow_probe.py`` makes PROBE.json).

The model (nothing else is in it; every number comes from the seed or ``flow_rules.json``):

* a **machine** crafts at most ``crafts_per_second`` and eats / makes recipe amounts per
  craft: for each ingredient, what the inserters bring equals ``crafts x amount``;
* an **inserter** moves items between the two ends it touches (belt tile or machine) and
  has a time budget of one: every item it carries costs ``1 / items per second``, the
  measured items per second of that inserter at that hand size, depending on where it picks
  (near lane of a belt, far lane, chest or machine);
* a **belt lane** is a node per tile and lane (left / right of the flow) with a capacity of
  one lane's items per second; flow goes tile to tile (curves keep lanes, a belt joining
  from the side puts both its lanes on the near lane, undergrounds jump to their exit,
  splitters send each lane to either output), items come in at input ports (each lane
  full: the judge's fixture) and from inserters (onto the far lane, or the right lane when
  the inserter stands in line), and leave at output ports and into inserters;
* the **rate** is what leaves at the output ports: maximised, then the load is spread by
  minimising the largest utilisation (so per-entity numbers are the *balanced* ones: where
  many splits give the same rate, the model does not know which one the game picks).

v3 (on top of v1): an inserter that picks from the side of a belt takes the near lane first
(VERIFY 38, 41), found by a small mixed-integer program; far-lane pick rates per inserter and hand
size are measured (VERIFY 41).

v4 (on top of v3, ``flow_rules_v4.json``, tag ``flow-model-v4``):

* **Picking from a thin near lane** (VERIFY 42). For a picker taking item X from the side of a
  belt tile, with near-lane arriving flow of X at rho x lane capacity: if the far lane at that
  tile also carries X, its time budget uses the blended rate r(rho) = r_far + (r_near - r_far) x
  s(rho) (hand 2: r(rho) is the probe's measured total, which dips below both pure rates) and it
  takes *at least* the near share q(rho) of what it takes from the near lane; if the far lane
  does not carry X, it takes at most capture(rho) x the near-lane arriving flow (no cap at rho ~ 1),
  and only where what it misses can leave at an output port (the probe's lane runs into a void;
  on a dead-end lane the miss piles up and is taken from the queue). s, q, capture are the
  probe's ``poi`` / ``none`` rows, interpolated linearly in rho (``flow_rules_v4_tables.py``).
  Pickers in line with the belt keep v1's rule. **Random gaps everywhere**: VERIFY 42 found two
  regimes (random gaps: blended; evenly spaced items from full-speed upstream pickers: pure near
  first), the boundary between them is unmeasured, and the layouts' upstream pickers are machine
  limited and behaved like random gaps (the gear rows rebuilt in the probe). So v4 uses the
  random-gap rule for every belt picker and drops v3's near-first program, except as the start.
* Why "at least q", not "= q" (changed before freezing, on seen data): rho comes from one LP
  solution, whose split of the work among machines is arbitrary where the rate does not care;
  an equality fixed every picker's lane split around that guess and, with both lanes of a belt
  carrying the same plate, made the two lanes' loads rigid where the game rebalances them (C
  batch ``mut-ab14be35``: 14.665 against 14.913 measured; "at least" and no share constraint at all
  gave the same numbers on every seen layout).
* **rho is what the game would see, not the LP's flow**: the LP feeds an input lane only what is
  consumed, the game pushes it full. ``observe`` walks the belt from the inputs at full supply,
  subtracting what each picker takes in the LP solution, and backs a lane up from its dead end
  where something is left over (``observe`` docstring).
* rho depends on the solution, so the rate is a **fixed point**: start from v3's solution, read
  each picker's rho and far-lane presence, fix rates, shares and caps, re-solve the LP, repeat
  (rho damped when the largest change grows; at most ``MAX_ITER`` LPs). The result says whether it
  converged and whether the rate settled although rho kept moving between LP ties
  (``fixed_point``).
* **Uneven output split is a flag** (``split_unsure``): the game splits a machine's output among
  its output inserters about evenly, by whoever is ready, not by need (record 29). A machine whose
  output inserters the LP cannot load evenly at the best rate (the most even split it allows
  differs, max - min, by more than ``SPLIT_X`` = 10 % of the machine's output) is listed with those
  inserters; the rate is not changed. 10 %: a split that far from even puts each of two inserters
  at least 5 % of the output away from the game's share, beyond the pages' +-3 % tolerance on an
  inserter carrying about half of it (the record's case, 379f4826, is 16 %).

Not in the model (the page marks where they matter): a lane that ends nowhere and carries two
or more items that machines put on it clogs (a hazard flag from VERIFY 51, not a flow
constraint); an inserter whose hand is not full, machine input buffers, belt queueing.
"""

from __future__ import annotations

import itertools
import json
import sys
from pathlib import Path
from typing import Any

from fgen.judge import MACHINE_TYPES, Submission, Task
from ortools.linear_solver import pywraplp

from fgen.data.loader import load_seed
from fgen.data.runtime import RuntimeState
from fgen.data.schema import GameData
from fgen.gen import throughput as tp
from fgen.geom import belt as beltgeom
from fgen.geom import footprint, inserter
from fgen.geom.vec import Direction, Tile

RULES = json.loads((Path(__file__).with_name("flow_rules_v4.json")).read_text())
PD = RULES["pick_density"]
SPLIT_X = RULES["split_unsure"]["threshold"]
MAX_ITER = 40  # fixed-point iterations at most
TOL_RHO = 0.005  # converged: no picker's near-lane rho moved more than this, and no mode changed
BELT_TYPES = ("transport-belt", "underground-belt", "splitter")
LANES = ("left", "right")


class Piece:
    def __init__(self, kind: str, direction: Direction, name: str, idx: int):
        self.kind, self.dir, self.name, self.idx = kind, direction, name, idx


def analyse(task: Task, sub: Submission, gd: GameData) -> dict[str, Any]:
    ps = sub.layout.placements
    owner: dict[Tile, int] = {}
    pieces: dict[Tile, Piece] = {}
    for i, q in enumerate(ps):
        et = gd.entity(q.name).type
        for t in footprint.tiles_of(gd, q.name, q.position, q.direction):
            owner[t] = i
            if et == "transport-belt":
                pieces[t] = Piece("belt", q.direction, q.name, i)
            elif et == "underground-belt":
                k = "ug_in" if q.extra.get("type", "input") == "input" else "ug_out"
                pieces[t] = Piece(k, q.direction, q.name, i)
            elif et == "splitter":
                pieces[t] = Piece("split", q.direction, q.name, i)
    return {"ps": ps, "owner": owner, "pieces": pieces}


def build_edges(gd: GameData, pieces: dict[Tile, Piece]) -> list[tuple[Tile, int, Tile, int]]:
    """Lane nodes (tile, lane) with lane 0 = left, 1 = right of the flow."""
    edges: list[tuple[Tile, int, Tile, int]] = []
    split_groups: dict[int, list[Tile]] = {}
    for t, p in pieces.items():
        if p.kind == "split":
            split_groups.setdefault(p.idx, []).append(t)

    def feeders(n: Tile) -> tuple[bool, list[Tile]]:
        """(is there a belt straight behind n, tiles that feed n from the sides)"""
        pn = pieces[n]
        back = pieces.get(n.neighbor(pn.dir.opposite))
        straight = back is not None and back.dir == pn.dir and back.kind != "ug_in"
        if back is not None and back.kind == "ug_in":
            straight = False
        sides = []
        for d in (pn.dir.rotate_ccw(), pn.dir.rotate_cw()):
            s = n.neighbor(d)
            ps_ = pieces.get(s)
            if ps_ is not None and ps_.kind in ("belt", "split") and s.neighbor(ps_.dir) == n:
                sides.append(s)
        return straight, sides

    def forward(t: Tile, p: Piece, n: Tile) -> None:
        pn = pieces.get(n)
        if pn is None or pn.kind == "ug_out":
            return
        if pn.dir == p.dir:
            edges.extend((t, ln, n, ln) for ln in (0, 1))
            return
        if pn.dir == p.dir.opposite or pn.kind == "split":
            return
        straight, sides = feeders(n)
        if pn.kind == "belt" and not straight and len(sides) == 1:  # a curve keeps the lanes
            edges.extend((t, ln, n, ln) for ln in (0, 1))
            return
        near = 0 if t == n.neighbor(pn.dir.rotate_ccw()) else 1  # a side-load: near lane
        edges.extend((t, ln, n, near) for ln in (0, 1))

    for t, p in pieces.items():
        if p.kind == "ug_in":
            nxt, reach = t, beltgeom.underground_partner_range(gd, p.name)
            for _ in range(reach):
                nxt = beltgeom.next_tile(nxt, p.dir)
                q = pieces.get(nxt)
                if q and q.kind == "ug_out" and q.name == p.name and q.dir == p.dir:
                    edges.extend((t, ln, nxt, ln) for ln in (0, 1))
                    break
        elif p.kind == "split":
            for t2 in split_groups[p.idx]:
                if t2 != t:  # the two halves share what comes in
                    edges.extend((t, ln, t2, ln) for ln in (0, 1))
                forward(t, p, beltgeom.next_tile(t2, p.dir))
        else:
            forward(t, p, beltgeom.next_tile(t, p.dir))
    return edges


class Flow:
    """Solve the LP for one scenario (supply and power as fractions of the nominal)."""

    def __init__(self, task: Task, sub: Submission, gd: GameData):
        self.task, self.sub, self.gd = task, sub, gd
        a = analyse(task, sub, gd)
        self.ps, self.owner, self.pieces = a["ps"], a["owner"], a["pieces"]
        self.edges = build_edges(gd, self.pieces)
        self.rs = RuntimeState(inserter_stack_size_bonus=float(task.hand_bonus))
        self.machines = {
            i: q for i, q in enumerate(self.ps) if gd.entity(q.name).type in MACHINE_TYPES
        }
        self.unmodelled: list[str] = []

    # -- helpers -------------------------------------------------------------------------
    def item_rate(self, name: str, kind: str, hand: int) -> float:
        """Items per second the inserter moves when its hand holds ``hand``: from a belt
        (``belt_near_lane`` / ``belt_far_lane``) or from a chest / machine."""
        if kind == "belt_far_lane" and str(hand) in RULES["inserter_items_per_s"][name].get(
            "belt_far", {}
        ):
            return RULES["inserter_items_per_s"][name]["belt_far"][str(hand)]
        t = RULES["inserter_items_per_s"][name]["belt" if kind.startswith("belt") else "chest"]
        v = t.get(str(hand)) or hand * t["1"]
        return v * (RULES["far_lane_factor"] if kind == "belt_far_lane" else 1.0)

    def ends(self, q: Any) -> tuple[tuple[str, Any] | None, tuple[str, Any] | None]:
        gd = self.gd
        out = []
        for t in (
            inserter.pickup_tile(gd, q.name, q.position, q.direction),
            inserter.drop_tile(gd, q.name, q.position, q.direction),
        ):
            if t in self.pieces:
                out.append(("b", t))
            elif t in self.owner and self.owner[t] in self.machines:
                out.append(("m", self.owner[t]))
            else:
                out.append(None)
        return out[0], out[1]

    def side_of(self, ins_tile: Tile, t: Tile) -> int | None:
        """The lane (0 left, 1 right) on whose side of belt tile ``t`` the inserter stands
        (any distance), None when it stands in line with the belt."""
        p = self.pieces[t]
        for ln, lane in ((0, "left"), (1, "right")):
            n = t.neighbor(beltgeom.lane_side(p.dir, lane))
            if (n.x - t.x) * (ins_tile.x - t.x) + (n.y - t.y) * (ins_tile.y - t.y) > 0:
                return ln
        return None

    def drop_lane(self, ins_tile: Tile, t: Tile) -> int:
        near = self.side_of(ins_tile, t)
        return 1 if near is None else 1 - near  # far lane; in line with the belt: right (VERIFY 37)

    def pick_kind(self, ins_tile: Tile, t: Tile) -> dict[int, str]:
        near = self.side_of(ins_tile, t)
        if near is None:
            return {0: "belt_near_lane", 1: "belt_near_lane"}
        return {near: "belt_near_lane", 1 - near: "belt_far_lane"}

    # -- the program ---------------------------------------------------------------------
    def belt_pickers(self) -> dict[tuple[int, str], tuple[Tile, int]]:
        """(inserter, item) -> (belt tile it picks from, its near lane) for every inserter that
        picks an ingredient of a machine from the side of a belt (not in line with it)."""
        if getattr(self, "_bp", None) is None:
            gd, out = self.gd, {}
            for i, q in enumerate(self.ps):
                if gd.entity(q.name).type != "inserter":
                    continue
                a, b = self.ends(q)
                if not (a and b and a[0] == "b" and b[0] == "m"):
                    continue
                nl = self.side_of(q.position.floor(), a[1])
                if nl is None:
                    continue
                rec = gd.recipe(str(self.ps[b[1]].extra.get("recipe")))
                for it, _amt in rec.ingredients:
                    out[(i, it)] = (a[1], nl)
            self._bp = out
        return self._bp

    def rule_at(self, i: int, rho: float, far: bool) -> dict[str, Any]:
        """The v4 rule for picker ``i`` at near-lane density ``rho`` (VERIFY 42, random gaps):
        ``blend`` when the far lane carries the item too (rate r(rho), near share q(rho)),
        ``capture`` when it does not (near take <= c(rho) x arriving), ``none`` at rho ~ 1."""
        q = self.ps[i]
        hand = int(tp.inserter_hand_size(self.gd, q.name, self.rs))
        if q.name not in PD:
            return {"mode": "none", "rho": rho}
        tab = PD[q.name].get(str(hand)) or PD[q.name]["1"]
        if far:
            pts = tab["points"]
            share = interp([(p[0], p[2]) for p in pts], rho)
            if "s" in tab:
                rn = self.item_rate(q.name, "belt_near_lane", hand)
                rf = self.item_rate(q.name, "belt_far_lane", hand)
                r = rf + (rn - rf) * interp([(p[0], p[1]) for p in tab["s"]], rho)
            else:  # hand 2: the measured totals themselves (below both pure rates at low rho)
                r = interp([(p[0], p[1]) for p in pts], rho)
            return {"mode": "blend", "r": r, "q": share, "rho": rho}
        if rho >= 0.999:
            return {"mode": "none", "rho": rho}
        cap = tab["capture"]
        pts = [(0.0, cap[0][1])] + [(p[0], p[1]) for p in cap]
        last = tab["points"][-1]  # rho 1: one picker takes its full rate from a full near lane
        pts.append((1.0, last[1] / self.lane_cap_of(i)))
        return {"mode": "capture", "c": interp(pts, rho), "rho": rho}

    def lane_cap_of(self, i: int) -> float:
        t = self.ends(self.ps[i])[0][1]  # type: ignore[index]
        return tp.belt_lane_capacity(self.gd, self.pieces[t].name)

    def observe(
        self, res: dict[str, Any], supply: float = 1.0
    ) -> dict[tuple[int, str], tuple[float, bool, bool]]:
        """Per belt picker and item: (near-lane rho, far lane carries the item, the picker is where
        a backed-up lane's queue ends) as the game would
        see them given what each picker takes in a solution.

        The LP's lane flows are not what arrives in the game: the LP feeds an input lane only
        what is consumed, the game pushes it full. So the belt is walked from the inputs (each
        lane at ``supply`` x capacity) in flow order, tile by tile; at each picker the item's
        near-lane arriving flow gives rho, the picker takes its LP total, split near / far by
        q(rho) (all near when the far lane lacks the item); what is left goes on (split evenly
        where a lane has several successors, a splitter's halves pooled), leaves at an output
        port that accepts it, or piles up at a lane's end. A pile backs the lane up: walking back
        from the end, each node is a queue (full lane: rho = the item's share of the lane) until
        the pickers along it, taking near instead of far, absorb the surplus; the node where that
        happens is where the queue ends: its pickers keep rho but take *at least* q(rho) near
        (``ge``), as much more as the pile gives them."""
        gd, pieces = self.gd, self.pieces
        cap = {t: tp.belt_lane_capacity(gd, p.name) for t, p in pieces.items()}

        def sib(t: Tile, t2: Tile) -> bool:
            p, p2 = pieces[t], pieces[t2]
            return p.kind == "split" and p2.kind == "split" and p.idx == p2.idx

        succ: dict[Any, list[Any]] = {}
        pred: dict[Any, list[Any]] = {}
        tsucc: dict[Tile, set[Tile]] = {t: set() for t in pieces}
        for t, ln, t2, ln2 in self.edges:
            if sib(t, t2):
                continue
            succ.setdefault((t, ln), []).append((t2, ln2))
            pred.setdefault((t2, ln2), []).append((t, ln))
            if t2 != t:
                tsucc[t].add(t2)
        indeg = {t: 0 for t in pieces}
        for ss in tsucc.values():
            for t2 in ss:
                indeg[t2] += 1
        order, stack = [], [t for t in pieces if indeg[t] == 0]
        while stack:
            t = stack.pop()
            order.append(t)
            for t2 in tsucc[t]:
                indeg[t2] -= 1
                if indeg[t2] == 0:
                    stack.append(t2)
        order += [t for t in pieces if t not in set(order)]  # a cycle: one pass, any order
        push: dict[Any, float] = {}

        def add(k: Any, v: float) -> None:
            push[k] = push.get(k, 0.0) + v

        for p in self.sub.inputs:
            for lane, it in p.lanes.items():
                if p.tile in pieces:
                    add(((p.tile, 0 if lane == "left" else 1), it), supply * cap[p.tile])
        for i, its in res["inserters"].items():
            a, b = self.ends(self.ps[i])
            if a and b and a[0] == "m" and b[0] == "b":
                node = (b[1], self.drop_lane(self.ps[i].position.floor(), b[1]))
                for it, v in its.items():
                    add((node, it), v)
        bp = self.belt_pickers()
        total: dict[Any, float] = {}
        other: dict[Tile, list[tuple[Any, str, float]]] = {}
        for i, it, ln, v in res["picks"]:
            if (i, it) in bp:
                total[(i, it)] = total.get((i, it), 0.0) + v
            else:
                t = self.ends(self.ps[i])[0][1]  # type: ignore[index]
                other.setdefault(t, []).append(((t, ln), it, v))
        at_tile: dict[Tile, list[Any]] = {}
        for k, (t, _nl) in bp.items():
            at_tile.setdefault(t, []).append(k)
        outs = {p.tile for p in self.sub.outputs}
        items = sorted({k[1] for k in push} | {k[1] for k in bp})
        arr: dict[Any, float] = {}
        unq: dict[Any, float] = {}  # (picker, item) -> near share taken while not queued
        surplus: list[tuple[Any, str, float]] = []
        for t in order:
            for ln in (0, 1):
                for it in items:
                    arr[((t, ln), it)] = push.get(((t, ln), it), 0.0)
            for i, it in at_tile.get(t, []):
                nl = bp[(i, it)][1]
                nn, nf = ((t, nl), it), ((t, 1 - nl), it)
                far = push.get(nf, 0.0) > 1e-6
                rule = self.rule_at(i, min(1.0, push.get(nn, 0.0) / cap[t]), far)
                T = total.get((i, it), 0.0)
                q = rule["q"] if rule["mode"] == "blend" else 1.0
                unq[(i, it)] = q
                n_take = min(q * T, push.get(nn, 0.0))
                f_take = min(T - n_take, push.get(nf, 0.0))
                push[nn] = push.get(nn, 0.0) - n_take
                push[nf] = push.get(nf, 0.0) - f_take
            for node, it, v in other.get(t, []):
                push[(node, it)] = push.get((node, it), 0.0) - v
            for ln in (0, 1):
                node = (t, ln)
                for it in items:
                    o = max(0.0, push.get((node, it), 0.0))
                    if o <= 1e-9:
                        continue
                    if t in outs and (not self.task.pure_outputs or it == self.task.item):
                        continue
                    ss = succ.get(node)
                    if not ss:
                        surplus.append((node, it, o))
                        continue
                    for s in ss:
                        add((s, it), o / len(ss))
        full: set[Any] = set()  # in the queue with surplus still left past it: a full lane
        partial: set[Any] = set()  # where the queue ends: its pickers absorb the rest
        by_node: dict[Any, list[Any]] = {}
        for k, (t, nl) in bp.items():
            by_node.setdefault((t, nl), []).append(k)
        for end, it, S in surplus:
            seen, frontier = {end}, [end]
            while frontier and S > 1e-6:
                nxt = []
                for node in frontier:
                    if S <= 1e-6:
                        break
                    for k in by_node.get(node, []):
                        if k[1] == it:
                            S -= (1.0 - unq.get(k, 1.0)) * total.get(k, 0.0)
                    (full if S > 1e-6 else partial).add(node)
                    for pn in pred.get(node, []):
                        if pn not in seen:
                            seen.add(pn)
                            nxt.append(pn)
                frontier = nxt
        partial -= full
        out = {}
        for (i, it), (t, nl) in bp.items():
            nn, nf = (t, nl), (t, 1 - nl)
            if nn in full:
                tot = sum(arr.get((nn, x), 0.0) for x in items)
                rho = arr.get((nn, it), 0.0) / tot if tot > 1e-9 else 0.0
            else:
                rho = arr.get((nn, it), 0.0) / cap[t]
            far = arr.get((nf, it), 0.0) > 1e-6 or (nf in full and arr.get((nf, it), 0.0) > 0)
            out[(i, it)] = (min(1.0, rho), far, nn in partial)
        self._queued = (len(full), len(partial))
        return out

    def solve(
        self,
        supply: float = 1.0,
        power: float = 1.0,
        objective: str = "rate",
        ranges: bool = False,
    ) -> dict[str, Any]:
        """v4: start from v3's solution (near-first MILP, then its LP), then iterate: read each
        belt picker's near-lane rho and far-lane presence, fix its rule (``rule_at``), re-solve the
        LP. rho is damped (step alpha, halved whenever the largest change grows); at most
        ``MAX_ITER`` LPs; converged when no rho moved more than ``TOL_RHO`` and no mode changed."""
        near = self.near_first(supply, power, objective)
        res = self._solve(supply, power, objective, False, near)
        hist = [res.get("rate", 0.0)]
        if "picks" not in res:
            return res | {
                "fixed_point": {"converged": False, "iterations": 0, "why": "v3 start failed"}
            }
        obs = self.observe(res, supply)
        rho = {k: v[0] for k, v in obs.items()}
        far = {k: v[1] for k, v in obs.items()}
        ge = {k: v[2] for k, v in obs.items()}
        alpha, last_d, converged, it_n, d = 1.0, None, False, 0, 0.0
        rules: dict[Any, dict[str, Any]] = {}
        while it_n < MAX_ITER:
            it_n += 1
            rules = {k: self.rule_at(k[0], rho[k], far[k]) for k in rho}
            rules = {
                k: v | {"near_lane": self.belt_pickers()[k][1], "ge": ge[k]}
                for k, v in rules.items()
            }
            res = self._solve(supply, power, objective, False, None, pick=rules)
            hist.append(res.get("rate", 0.0))
            if "picks" not in res:
                break
            obs = self.observe(res, supply)
            d = max((abs(obs[k][0] - rho[k]) for k in rho), default=0.0)
            flips = sum(obs[k][1] != far[k] or obs[k][2] != ge[k] for k in rho)
            if d <= TOL_RHO and not flips:
                converged = True
                break
            if last_d is not None and d > last_d * 0.999:
                alpha = max(alpha / 2, 1 / 16)
            last_d = d
            rho = {k: rho[k] + alpha * (obs[k][0] - rho[k]) for k in rho}
            far = {k: obs[k][1] for k in rho}
            ge = {k: obs[k][2] for k in rho}
        if "picks" in res:  # the reported solution: ranges if asked, and the split flags
            res = self._solve(supply, power, objective, ranges, None, pick=rules, splits=True)
        res["fixed_point"] = {
            "converged": converged,
            # not converged, but the rate no longer moves: rho cycles between ties of the LP
            "rate_settled": converged
            or (len(hist) >= 6 and max(hist[-5:]) - min(hist[-5:]) <= 1e-4 * max(1.0, hist[-1])),
            "iterations": it_n,
            "max_drho": round(d, 5),
            "alpha": alpha,
            "rates": [round(x, 5) for x in hist],
        }
        res["pick_rules"] = rules
        return res

    def near_first(self, supply: float, power: float, objective: str) -> dict[Any, int]:
        r = self._solve(supply, power, objective, False, None, milp=True)
        return r.get("near", {})

    def _solve(
        self,
        supply: float,
        power: float,
        objective: str,
        ranges: bool,
        near: dict[Any, int] | None,
        milp: bool = False,
        pick: dict[Any, dict[str, float]] | None = None,
        splits: bool = False,
    ) -> dict[str, Any]:
        gd, task, ps = self.gd, self.task, self.ps
        self.unmodelled = []
        S = pywraplp.Solver.CreateSolver("SCIP" if milp else "GLOP")
        inf = S.infinity()
        mrecipe = {i: str(q.extra.get("recipe")) for i, q in self.machines.items()}
        recipes = {r: gd.recipe(r) for r in sorted(set(mrecipe.values()))}
        product = {r: tp.main_product(gd, r) for r in recipes}
        cap_m = {i: tp.crafts_per_second(gd, mrecipe[i], ps[i].name) * power for i in self.machines}
        c = {i: S.NumVar(0, cap_m[i], f"c{i}") for i in self.machines}
        lane_cap = {t: tp.belt_lane_capacity(gd, p.name) for t, p in self.pieces.items()}
        items = {n for r in recipes.values() for n, _ in r.ingredients} | {
            product[r][0] for r in recipes
        }
        items |= {it for p in self.sub.inputs for it in p.lanes.values()}
        items = sorted(items)  # a fixed order: the LP's tie-breaks feed the fixed point
        nodes = [(t, ln) for t in self.pieces for ln in (0, 1)]
        e_var = {(e, it): S.NumVar(0, inf, "") for e in self.edges for it in items}
        # per node and item: sources and sinks as lists of terms
        src: dict[tuple[Any, str], list[Any]] = {(n, it): [] for n in nodes for it in items}
        snk: dict[tuple[Any, str], list[Any]] = {(n, it): [] for n in nodes for it in items}
        ein: dict[Any, list[Any]] = {n: [] for n in nodes}  # what arrives / leaves a tile along
        eout: dict[Any, list[Any]] = {n: [] for n in nodes}  # the belt (no inserters)
        belt_out: dict[tuple[Any, str], list[Any]] = {}  # what leaves a node along the belt
        for e in self.edges:
            for it in items:
                v = e_var[(e, it)]
                src[((e[2], e[3]), it)].append(v)
                snk[((e[0], e[1]), it)].append(v)
                belt_out.setdefault(((e[0], e[1]), it), []).append(v)
                ein[(e[2], e[3])].append(v)
                eout[(e[0], e[1])].append(v)
        supply_var = {}
        for p in self.sub.inputs:
            for lane, it in p.lanes.items():
                ln = 0 if lane == "left" else 1
                if p.tile in self.pieces:
                    v = S.NumVar(0, supply * lane_cap[p.tile], f"in{p.tile}{ln}")
                    supply_var[(p.tile, ln, it)] = v
                    src[((p.tile, ln), it)].append(v)
                    ein[(p.tile, ln)].append(v)
        sink_var = {}
        for p in self.sub.outputs:
            for ln in (0, 1):
                for it in items:
                    ub = inf if it == task.item or not task.pure_outputs else 0
                    v = S.NumVar(0, ub, "")
                    sink_var[(p.tile, ln, it)] = v
                    snk[((p.tile, ln), it)].append(v)
                    belt_out.setdefault(((p.tile, ln), it), []).append(v)
                    eout[(p.tile, ln)].append(v)
        # inserters
        flows: dict[int, list[tuple[str, Any, Any, Any]]] = {}  # i -> (item, src lane, var)
        loads: dict[int, Any] = {}
        mach_in: dict[tuple[int, str], list[Any]] = {}
        mach_out: dict[int, list[Any]] = {}
        far_picks: list[tuple[int, str, Any, Any]] = []  # (picker, item, near node, far var)
        lane_vars: dict[Any, dict[int, Any]] = {}  # (picker, item) -> {lane: var} (v4 rules)
        for i, q in enumerate(ps):
            if gd.entity(q.name).type != "inserter":
                continue
            a, b = self.ends(q)
            if a is None or b is None:
                self.unmodelled.append(
                    f"inserter {i} at {q.position}: an end is neither belt nor machine"
                )
                continue
            hand = int(tp.inserter_hand_size(gd, q.name, self.rs))
            qt = q.position.floor()
            terms = []
            cand: list[tuple[str, Any]] = []
            if a[0] == "m":
                cand = [(product[mrecipe[a[1]]][0], None)]
            elif b[0] == "m":
                cand = [(n, ln) for n, _ in recipes[mrecipe[b[1]]].ingredients for ln in (0, 1)]
            else:
                self.unmodelled.append(f"inserter {i}: belt to belt")
                continue
            kinds = self.pick_kind(qt, a[1]) if a[0] == "b" else {}
            fl = []
            for it, ln in cand:
                if b[0] == "m" and it not in dict(recipes[mrecipe[b[1]]].ingredients):
                    continue
                v = S.NumVar(0, inf, f"f{i}{it}{ln}")
                kind = kinds[ln] if a[0] == "b" else "chest"
                rate = self.item_rate(q.name, kind, hand) * power
                rule = (pick or {}).get((i, it))
                if rule is not None:
                    lane_vars.setdefault((i, it), {})[ln] = v
                    if rule["mode"] == "blend":
                        rate = rule["r"] * power
                terms.append(v * (1.0 / rate))
                fl.append((it, ln, v))
                if a[0] == "b":
                    snk[((a[1], ln), it)].append(v)
                    if kind == "belt_far_lane" and pick is None:
                        far_picks.append((i, it, (a[1], 1 - ln), v))
                else:
                    mach_out.setdefault(a[1], []).append(v)
                if b[0] == "b":
                    src[((b[1], self.drop_lane(qt, b[1])), it)].append(v)
                else:
                    mach_in.setdefault((b[1], it), []).append(v)
            flows[i] = fl
            load = S.Sum(terms) if terms else S.Sum([])
            S.Add(load <= 1)
            loads[i] = load
        # machines
        for i in self.machines:
            r = mrecipe[i]
            for n, amt in recipes[r].ingredients:
                S.Add(S.Sum(mach_in.get((i, n), [])) == c[i] * float(amt))
            S.Add(S.Sum(mach_out.get(i, [])) == c[i] * float(product[r][1]))
        # v4 (VERIFY 42): a picker whose far lane also carries the item takes the near share q of
        # what it takes (its time budget already uses the blended rate); one whose far lane does
        # not takes at most capture x what arrives on the near lane
        for (i, it), lv in lane_vars.items():
            rule = pick[(i, it)]  # type: ignore[index]
            nl = rule["near_lane"]
            vn = lv.get(nl)
            if vn is None:
                continue
            if rule["mode"] == "blend":  # at least the random-gap share (see the docstring)
                S.Add(vn >= rule["q"] * S.Sum(list(lv.values())))
            elif rule["mode"] == "capture" and self.escapes(
                it, (self.belt_pickers()[(i, it)][0], nl)
            ):
                # only where what the picker misses can leave at an output (the probe's lane runs
                # into a void); on a dead-end lane the miss piles up and is taken from the queue
                tile = self.ends(ps[i])[0][1]  # type: ignore[index]
                S.Add(vn <= rule["c"] * S.Sum(src[((tile, nl), it)]))
        # near lane first (VERIFY 38, 41): far-lane items only when nothing of that item passes
        zs = {}
        for i, it, nn, vf in far_picks:
            cap = lane_cap[nn[0]]
            pass_ = S.Sum(belt_out.get((nn, it), []))
            if milp:
                z = S.IntVar(0, 1, f"z{i}{it}")
                zs[(i, it)] = z
                S.Add(vf <= cap * z)
                S.Add(pass_ <= cap * (1 - z))
            elif near is not None:
                if near.get((i, it), 0):
                    S.Add(pass_ <= 0)
                else:
                    S.Add(vf <= 0)
        # conservation and lane capacity
        node_load = {}
        for n in nodes:
            for it in items:
                S.Add(S.Sum(src[(n, it)]) == S.Sum(snk[(n, it)]))
            ld = S.Sum([v for it in items for v in snk[(n, it)]])
            S.Add(ld <= lane_cap[n[0]])
            node_load[n] = ld * (1.0 / lane_cap[n[0]])
        rate_expr = S.Sum([v for (t, ln, it), v in sink_var.items() if it == task.item])
        S.Maximize(rate_expr if objective == "rate" else S.Sum(list(c.values())))
        import os

        if os.environ.get("FLOW_LP"):
            Path(os.environ["FLOW_LP"]).write_text(S.ExportModelAsLpFormat(False))
        if milp:
            S.SetTimeLimit(120_000)
        st = S.Solve()
        if st != pywraplp.Solver.OPTIMAL:
            return {"rate": 0.0, "status": int(st)}
        best = rate_expr.solution_value()
        if milp:
            return {"rate": best, "near": {k: round(z.solution_value()) for k, z in zs.items()}}
        S.Add(rate_expr >= best * (1 - 1e-9))
        span_m: dict[int, tuple[float, float]] = {}
        span_i: dict[int, tuple[float, float]] = {}

        def span(expr: Any) -> tuple[float, float]:
            S.Maximize(expr)
            S.Solve()
            hi = expr.solution_value()
            S.Minimize(expr)
            S.Solve()
            return expr.solution_value(), hi

        span_n: dict[Any, tuple[float, float]] = {}
        node_flow = {n: S.Sum([v for it in items for v in snk[(n, it)]]) for n in nodes}
        if ranges:  # how much freedom the model has at the best rate
            for n in node_flow:  # the flow along a tile lies between what comes in and what goes on
                a, b = span(S.Sum(ein[n])), span(S.Sum(eout[n]))
                span_n[n] = (min(a[0], b[0]), max(a[1], b[1]))
            for i in self.machines:
                span_m[i] = span(c[i])
            for i, fl in flows.items():
                if fl:
                    span_i[i] = span(S.Sum([v for _it, _ln, v in fl]))
        split_unsure = self.uneven_splits(S, flows, mach_out, c, product, mrecipe) if splits else []
        # second stage: balance by minimising the largest utilisation
        u = S.NumVar(0, 1, "u")
        for i in self.machines:
            S.Add(c[i] <= u * cap_m[i])
        for ld in loads.values():
            S.Add(ld <= u)
        for ld in node_load.values():
            S.Add(ld <= u)
        S.Minimize(u + 1e-6 * S.Sum(list(e_var.values())))
        S.Solve()
        res: dict[str, Any] = {
            "rate": best,
            "u": u.solution_value(),
            "machines": {i: c[i].solution_value() for i in self.machines},
            "machine_cap": cap_m,
            "machine_range": span_m,
            "inserter_range": span_i,
            "lane_range": span_n,
            "inserters": {
                i: {
                    it: sum(v.solution_value() for it2, _l, v in fl if it2 == it)
                    for it, _ln, v in fl
                    if v.solution_value() > 1e-9
                }
                for i, fl in flows.items()
            },
            "picks": [
                (i, it, ln, v.solution_value())
                for i, fl in flows.items()
                for it, ln, v in fl
                if ln is not None and v.solution_value() > 1e-6
            ],
            "inserter_load": {i: ld.solution_value() for i, ld in loads.items()},
            "lanes": {},
            "unmodelled": self.unmodelled,
        }
        for n in nodes:
            d = {it: sum(v.solution_value() for v in snk[(n, it)]) for it in items}
            d = {k: v for k, v in d.items() if v > 1e-9}
            if d:
                res["lanes"][n] = d
        res["hazards"] = self.hazards(res, snk)
        res["split_unsure"] = split_unsure
        return res

    def uneven_splits(
        self,
        S: Any,
        flows: dict[int, Any],
        mach_out: dict[int, Any],
        c: Any,
        product: Any,
        mrecipe: Any,
    ) -> list[dict[str, Any]]:
        """Machines whose output inserters the LP cannot load evenly at the best rate: the most
        even split it allows (min of max - min over the inserters' flows) differs by more than
        ``SPLIT_X`` x the machine's output. The game splits about evenly, by whoever is ready
        (record 29, '层外的粉框'); a flag, the rate is not changed. (The balanced solution's own
        split is not used: where the split does not matter to the rate it is arbitrary.)"""
        outs: dict[int, list[int]] = {}
        for i, q in enumerate(self.ps):
            if flows.get(i):
                a, _b = self.ends(q)
                if a and a[0] == "m":
                    outs.setdefault(a[1], []).append(i)
        found = []
        for m, ins in outs.items():
            if len(ins) < 2:
                continue
            fl = {i: S.Sum([v for _it, _ln, v in flows[i]]) for i in ins}
            hi, lo = S.NumVar(0, S.infinity(), ""), S.NumVar(0, S.infinity(), "")
            for e in fl.values():
                S.Add(hi >= e)
                S.Add(lo <= e)
            S.Minimize(hi - lo)
            if S.Solve() != pywraplp.Solver.OPTIMAL:
                continue
            made = sum(v.solution_value() for v in mach_out.get(m, []))
            diff = hi.solution_value() - lo.solution_value()
            if made > 1e-6 and diff > SPLIT_X * made:
                found.append(
                    {
                        "machine": m,
                        "inserters": ins,
                        "flows": [round(e.solution_value(), 4) for e in fl.values()],
                        "output": round(made, 4),
                        "min_diff": round(diff, 4),
                    }
                )
        return found

    def succ(self) -> dict[Any, set[Any]]:
        out: dict[Any, set[Any]] = {}
        for t, ln, t2, ln2 in self.edges:
            out.setdefault((t, ln), set()).add((t2, ln2))
        return out

    def live(self) -> set[Any]:
        """Lane nodes from which some output port can be reached."""
        succ = self.succ()
        live = {(p.tile, ln) for p in self.sub.outputs for ln in (0, 1)}
        changed = True
        while changed:
            changed = False
            for n, ss in succ.items():
                if n not in live and ss & live:
                    live.add(n)
                    changed = True
        return live

    def escapes(self, it: str, node: Any) -> bool:
        """Item ``it`` on lane node ``node`` can reach an output port that takes it."""
        if getattr(self, "_live", None) is None:
            self._live = self.live()
        return (not self.task.pure_outputs or it == self.task.item) and node in self._live

    def hazards(self, res: dict[str, Any], snk: Any) -> list[dict[str, Any]]:
        """Dead-end lanes (they reach no output port) where an item can arrive at a pick
        station of another item and nobody at or past that station picks it: its surplus
        piles up from the end of the lane back over that station (VERIFY 51: the lane of
        green 1 / rowstack 210 holds gear, inserter and belt; the last station picks only
        the last two, the gears pile up and the lane stops). A lane whose last station
        picks everything on it (the hand-derived line) does not trip it."""
        succ, live = self.succ(), self.live()
        memo: dict[Any, set[Any]] = {}

        def down(n: Any) -> set[Any]:
            if n not in memo:
                seen, st = {n}, [n]
                while st:
                    for m in succ.get(st.pop(), ()):
                        if m not in seen:
                            seen.add(m)
                            st.append(m)
                memo[n] = seen
            return memo[n]

        picks: dict[str, set[Any]] = {}
        for i, it, ln, _v in res["picks"]:
            a, _b = self.ends(self.ps[i])
            if a and a[0] == "b" and (a[1], ln) not in live:
                picks.setdefault(it, set()).add((a[1], ln))
        sources: dict[str, set[Any]] = {}
        for p in self.sub.inputs:
            for lane, it in p.lanes.items():
                sources.setdefault(it, set()).add((p.tile, 0 if lane == "left" else 1))
        for i, q in enumerate(self.ps):
            if self.gd.entity(q.name).type == "inserter" and i in res["inserters"]:
                a, b = self.ends(q)
                if a and b and a[0] == "m" and b[0] == "b":
                    node = (b[1], self.drop_lane(q.position.floor(), b[1]))
                    for it, v in res["inserters"][i].items():
                        if v > 1e-6:
                            sources.setdefault(it, set()).add(node)
        found = []
        for x, srcs in sources.items():
            for y, ys in picks.items():
                if y == x:
                    continue
                for q in ys:
                    if q in live or not any(q in down(s) for s in srcs if s not in live):
                        continue
                    if not any(pn in down(q) for pn in picks.get(x, ())):
                        found.append({"item": x, "blocks": y, "at": [q[0].x, q[0].y, q[1]]})
        return found


def interp(pts: list[tuple[float, float]], x: float) -> float:
    """Linear interpolation through ``pts`` (sorted by x), clamped at the ends."""
    if x <= pts[0][0]:
        return pts[0][1]
    for (x0, y0), (x1, y1) in itertools.pairwise(pts):
        if x <= x1:
            return y0 if x1 == x0 else y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return pts[-1][1]


def tile_of(x: float, y: float) -> Tile:
    return Tile(int(x // 1), int(y // 1))


def compare(f: Flow, res: dict[str, Any], probe: dict[str, Any]) -> dict[str, Any]:
    """Model against the probe: per machine and per inserter, and the rate."""
    T = probe["window_ticks"] / f.gd.constant("ticks_per_second")
    nsamp = probe["nsamp"]
    at = {(q.position.x, q.position.y): i for i, q in enumerate(f.ps)}
    rows: dict[str, Any] = {"machines": {}, "inserters": {}, "belts": {}}
    live = f.live()
    for m in probe["machines"]:
        i = at.get((m["x"], m["y"]))
        if i is None:
            continue
        meas = m["crafts"] / T
        lo, hi = res["machine_range"].get(i, (None, None))
        mod = res["machines"][i]
        tol = max(0.03 * res["machine_cap"][i], 0.01)
        within = lo is not None and lo - tol <= meas <= hi + tol
        rows["machines"][i] = {
            "model": mod,
            "lo": lo,
            "hi": hi,
            "measured": meas,
            "cap": res["machine_cap"][i],
            "within": within,
            "status": m["st"],
        }
    for r in probe["inserters"]:
        i = at.get((r["x"], r["y"]))
        if i is None:
            continue
        moved = r["moved"] if isinstance(r["moved"], dict) else {}
        meas = sum(moved.values()) / T
        lo, hi = res["inserter_range"].get(i, (0.0, 0.0))
        tol = max(0.03 * (hi or 1), 0.02)
        rows["inserters"][i] = {
            "model": sum(res["inserters"].get(i, {}).values()),
            "lo": lo,
            "hi": hi,
            "measured": meas,
            "by_item": {k: v / T for k, v in moved.items()},
            "within": lo - tol <= meas <= hi + tol,
            "status": r["st"],
            "load": res["inserter_load"].get(i, 0.0),
        }
    for b in probe["belts"]:
        if b["name"] != "transport-belt" and b["name"] != "fast-transport-belt":
            continue
        t = tile_of(b["x"], b["y"])
        lanes = b["lines"] if isinstance(b["lines"], dict) else {}
        for k, ln in (("1", 0), ("2", 1)):
            L = lanes.get(k) or {}
            if not isinstance(L, dict):
                L = {}
            per_slot = f.gd.constant("belt_items_per_tile") / f.gd.constant("belt_lanes")
            fill = sum(L.values()) / nsamp / per_slot
            node = res["lanes"].get((t, ln), {})
            cap = tp.belt_lane_capacity(f.gd, b["name"])
            mf = sum(node.values()) / cap
            lo, hi = res["lane_range"].get((t, ln), (0.0, cap))
            # a full lane is backed up: its occupancy is not its flow, nothing to check;
            # otherwise the lane moves freely and flow = fill x capacity
            queue = fill >= 0.9 or (t, ln) not in live  # occupancy of a queue is not a flow
            ok = True if queue else lo / cap - 0.1 <= fill <= hi / cap + 0.1
            rows["belts"][f"{t.x},{t.y},{ln}"] = {
                "within": ok,
                "backed_up": queue,
                "lo": lo / cap,
                "hi": hi / cap,
                "measured_fill": fill,
                "model_fill": mf,
                "items": {n: v / nsamp for n, v in L.items()},
                "model_items": node,
            }
    return rows


def summarise(
    task: Task, res: dict[str, Any], rows: dict[str, Any], probe: dict[str, Any]
) -> dict[str, Any]:
    ms, ins = rows["machines"], rows["inserters"]
    predicted = 0.0 if res["hazards"] else res["rate"]
    return {
        "task": f"{task.name}/{task.version}",
        "target": task.rate,
        "lp_rate": res["rate"],
        "hazards": res["hazards"],
        "predicted_rate": predicted,
        "measured_rate": probe["result"].get("rate"),
        "machines": len(ms),
        "machines_within": sum(r["within"] for r in ms.values()),
        "inserters": len(ins),
        "inserters_within": sum(r["within"] for r in ins.values()),
        "lanes": len(rows["belts"]),
        "lanes_backed_up": sum(r["backed_up"] for r in rows["belts"].values()),
        "lanes_checkable": sum(not r["backed_up"] for r in rows["belts"].values()),
        "lanes_within": sum(r["within"] and not r["backed_up"] for r in rows["belts"].values()),
        "unmodelled": res["unmodelled"],
    }


def view_data(
    f: Flow,
    task: Task,
    res: dict[str, Any],
    rows: dict[str, Any] | None,
    probe: dict[str, Any] | None,
    extra: list[tuple[str, dict[str, Any]]],
) -> dict[str, Any]:
    """Scenarios for ``fgen draw --numbers``: the model's numbers, the measured ones, and the
    two against each other with the entities that disagree marked ``off``."""
    gd, ps = f.gd, f.ps
    mrecipe = {i: str(q.extra.get("recipe")) for i, q in f.machines.items()}
    cps = {i: tp.crafts_per_second(gd, mrecipe[i], ps[i].name) for i in f.machines}
    flow_of: dict[Tile, Any] = {}
    for t, p in f.pieces.items():
        flow_of[t] = p
    inf_status = lambda st: max(st, key=st.get) if st else "unknown"  # noqa: E731

    def lanes_for(
        source: str, resx: dict[str, Any], r: dict[str, Any] | None
    ) -> list[dict[str, Any]]:
        out = []
        for t, p in f.pieces.items():
            if p.kind == "ug_in" or p.kind == "ug_out":
                continue
            cap = tp.belt_lane_capacity(gd, p.name)
            for ln in (0, 1):
                if source == "model":
                    items = resx["lanes"].get((t, ln), {})
                    fill = sum(items.values()) / cap
                else:
                    m = (r or {}).get("belts", {}).get(f"{t.x},{t.y},{ln}")
                    if m is None:
                        continue
                    items, fill = m["items"], m["measured_fill"]
                if not items or fill <= 0:
                    continue
                it = max(items, key=items.get)
                out.append(
                    {
                        "tile": [t.x, t.y],
                        "dir": int(p.dir),
                        "side": -1 if ln == 0 else 1,
                        "item": it,
                        "fill": round(min(1.0, fill), 4),
                        "speed": gd.entity(p.name).speed,
                    }
                )
        return out

    def mach_text(i: int, resx: dict[str, Any], r: dict[str, Any] | None) -> str:
        rec = mrecipe[i]
        lines = [
            f"recipe {rec}",
            f"model: {resx['machines'][i]:.3f} crafts/s of {resx['machine_cap'][i]:.3f}",
        ]
        if resx.get("machine_range"):
            lo, hi = resx["machine_range"][i]
            lines[-1] += f" (range at the best rate {lo:.3f}-{hi:.3f})"
        if r and i in r["machines"]:
            m = r["machines"][i]
            lines.append(f"measured: {m['measured']:.3f} crafts/s; status samples {m['status']}")
        return "\n".join(lines)

    def ins_text(i: int, resx: dict[str, Any], r: dict[str, Any] | None) -> str:
        lines = [
            ps[i].name
            + ": model "
            + ", ".join(f"{k} {v:.3f}/s" for k, v in resx["inserters"].get(i, {}).items())
            + f" (time budget {resx['inserter_load'].get(i, 0):.0%})"
        ]
        if r and i in r["inserters"]:
            m = r["inserters"][i]
            lines.append(
                "measured: "
                + (", ".join(f"{k} {v:.3f}/s" for k, v in m["by_item"].items()) or "nothing")
                + f"; status {m['status']}"
            )
            lines.append(f"model range {m['lo']:.3f}-{m['hi']:.3f}")
        return "\n".join(lines)

    scen = []
    notes = []
    if probe is not None and rows is not None:
        s = summarise(task, res, rows, probe)
        notes = [
            f"model: LP rate {s['lp_rate']:.3f}/s"
            + (
                f"; clog hazard: {len(res['hazards'])} lane station(s) -> predicted 0"
                if res["hazards"]
                else ""
            ),
            f"machines inside the model's range at the best rate: {s['machines_within']} of {s['machines']}",
            f"inserters inside the range: {s['inserters_within']} of {s['inserters']}",
        ]
    for kind in ("model", "measured", "compare"):
        if kind != "model" and rows is None:
            continue
        ents: dict[str, Any] = {}
        for i in f.machines:
            m = (rows or {}).get("machines", {}).get(i)
            if kind == "model":
                util = res["machines"][i] / res["machine_cap"][i] if res["machine_cap"][i] else 0
                state = "working" if util > 0.98 else ("starved" if util < 0.5 else "limited")
            else:
                if m is None:
                    continue
                util = m["measured"] / m["cap"]
                top = inf_status(m["status"])
                state = (
                    "working"
                    if util > 0.98
                    else "blocked"
                    if "output" in top
                    else "starved"
                    if "shortage" in top
                    else "limited"
                )
                if kind == "compare" and not m["within"]:
                    state = "off"
            ents[str(i)] = {
                "text": mach_text(i, res, rows),
                "state": state,
                "util": round(min(util, 1.0), 4),
                "craft_s": 1 / cps[i],
            }
        for i, q in enumerate(ps):
            if gd.entity(q.name).type != "inserter":
                continue
            m = (rows or {}).get("inserters", {}).get(i)
            if kind == "model":
                ld = res["inserter_load"].get(i, 0.0)
                state = "working" if ld > 0.9 else ("limited" if ld > 0.05 else "idle")
            else:
                if m is None:
                    continue
                st = m["status"]
                busy = st.get("working", 0) / max(1, sum(st.values()))
                state = "working" if busy > 0.6 else "limited" if m["measured"] > 0 else "idle"
                if kind == "compare" and not m["within"]:
                    state = "off"
            ents[str(i)] = {"text": ins_text(i, res, rows), "state": state, "util": None}
        name = {
            "model": "model (prediction)",
            "measured": "measured (the probe)",
            "compare": "model against measured (pink = outside the model's range)",
        }[kind]
        summ = f"model: {res['rate']:.3f}/s" if kind == "model" else ""
        if probe is not None and kind != "model":
            summ = f"measured {probe['result'].get('rate')}/s, model {res['rate']:.3f}/s"
        scen.append(
            {
                "name": name,
                "summary": summ,
                "notes": notes,
                "entities": ents,
                "lanes": lanes_for("model" if kind == "model" else "measured", res, rows),
            }
        )
    for label, r2 in extra:
        scen.append(
            {
                "name": label,
                "summary": f"model: {r2['rate']:.3f}/s",
                "entities": {},
                "lanes": lanes_for("model", r2, None),
            }
        )
    return {
        "title": f"{task.name} @ {task.rate:g}/s: flow model against the game",
        "scenarios": scen,
    }


def main(argv: list[str]) -> int:
    rate = None
    if "--rate" in argv:
        k = argv.index("--rate")
        rate = float(argv[k + 1])
        del argv[k : k + 2]
    probe_path = None
    if "--probe" in argv:
        k = argv.index("--probe")
        probe_path = argv[k + 1]
        del argv[k : k + 2]
    outs = {}
    for flag in ("-o", "--page-data"):
        if flag in argv:
            k = argv.index(flag)
            outs[flag] = argv[k + 1]
            del argv[k : k + 2]
    gd = load_seed()
    task = Task.load(argv[0], rate)
    sub = Submission.from_json(json.loads(Path(argv[1]).read_text()))
    f = Flow(task, sub, gd)
    res = f.solve(ranges=probe_path is not None)
    probe = json.loads(Path(probe_path).read_text()) if probe_path else None
    rows = compare(f, res, probe) if probe else None
    summ = (
        summarise(task, res, rows, probe)
        if probe and rows
        else {"lp_rate": res["rate"], "hazards": res["hazards"]}
    )
    print(json.dumps(summ, default=str))
    if "-o" in outs and rows is not None:

        def key(o: Any) -> Any:
            return str(o)

        Path(outs["-o"]).write_text(json.dumps({"summary": summ, "rows": rows}, default=key))
    if "--page-data" in outs:
        extra = []
        for label, kw in (
            ("model: supply 50%", {"supply": 0.5}),
            ("model: power 60% (assumed: speed scales with power)", {"power": 0.6}),
        ):
            extra.append((label, f.solve(**kw)))
        Path(outs["--page-data"]).write_text(
            json.dumps(view_data(f, task, res, rows, probe, extra))
        )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
