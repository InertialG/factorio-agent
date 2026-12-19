"""Experiment 28: an area model of the iron-gear block in the row-stack family
(``28-gear/task.json``: whole belts in, one belt out, pure output), written before the
search and the game were run on the rates it predicts.

``cd fgen-kernel && uv run --extra solver python <this file> predict [RATE ...]``
``... <this file> account SUBMISSION.json`` (the tiles of a built 13-row stack by job)
``... <this file> machines [RATE ...]`` (post hoc: fewest machines at the predicted width)

**Rows.** One machine layer takes plates from one input belt through the feed row on its
outer side and drops gears through the out row on its inner side on one lane of the output
belt. So a layer makes at most a lane of gears and eats at most a belt of plates. With one
input belt (rate <= a lane) the stack is ``0IMI1``: belt, feed row, machines, out row,
belt, 7 rows. With two input belts (port rule: plates over a belt) the stack is
``0IMI2IMI1``, two layers mirrored about the output belt, 13 rows, each layer making half
the rate (the width is set by the busier layer, and the width each layer needs only grows
with its rate, so the even split is the best). No other row stack of the search's family
has a use for a single recipe: a layer not beside the output belt cannot hand gears out.
More than two input belts or a second output belt: the model abstains.

**Columns.** A layer of width ``W`` has ``m <= W // S`` machines; machine ``i`` has
``k_i`` feed inserters in the columns above it. Every feed inserter needs a pole within
``supply`` tiles; the feed row lies between a belt and the machines, so its poles stand
in the feed row itself or in a column no machine covers -- in both cases a column of the
feed row with no feed inserter. A pole covers ``2 * supply + 1`` columns, so

    W - sum(k_i) >= ceil(W / (2 * supply + 1))                       (poles)

and the layer makes ``sum_i min(full, k_i * rate_feed / plates_per_gear) >= r``
(machines). That pair is the whole story: three feed inserters per machine leave no room
for poles, so some machines get two and run below full speed, and more machines (more
columns) make up for it. The out rows have room to spare (out inserters only need to
satisfy the out rule below, poles there are shared between the two out rows).

**Two rule sets.**

* ``solver``: what ``fgen.solve.rowstack`` assumes -- every inserter carries the seed's
  estimate (``Numbers.cap``), the out inserters of a lane are used to at most
  ``rowstack.OUT_UTIL`` of their rate. Its minimum is what the search should return.
* ``cap``: the solver with every inserter's rate set by hand (``rowstack_cap.py``).
* ``game``: feed inserters counted at the measured far-lane rate, all of them (VERIFY
  §38: 0.938 from the near lane, 0.866 from the far lane). Counting all at the far rate is
  an **empirical rule fitted to two points**: 351 (reads 14.997, passes) and 338 (14.833,
  fails). With the near lane first and the far lane after, both have enough nominal
  capacity; what separates them is whether the inserters still cover the demand when
  every one of them runs at the far rate. Four more failed layouts (325, 312 and two
  unbooked at widths 25 and 26) also fall short under this rule.

**Pole-row variant** (outside the search's family; the search forbids an inserter row
that serves no inserter): an extra row outside each input belt holds the feed row's poles,
so every machine can have three feed inserters; two rows taller. The 360 baseline is
this variant at 15/s.

Fitted points: 351 (solver rule and game rule at 15/s) and 360 (pole-row variant at
15/s). Every number other than the two measured rates comes from the seed through
``Numbers`` and from the solver module (``OUT_UTIL``).
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any

from fgen.solve.circuit_strata import Numbers

from fgen.data.loader import load_seed
from fgen.solve import rowstack as rs

TASK = Path(__file__).resolve().parents[2] / "docs/experiments/28-gear"
EPS = 1e-9

# Measured in 2.1.23 (VERIFY §38, experiment 28 step 7, probes 28-gear/spec38_feed2_left.json
# and _right.json): a burner-free inserter picking iron plates off a yellow belt into an
# assembling machine 1, items/s per inserter.
MEASURED = {"near": 0.938, "far": 0.866}


def numbers(rate: float) -> Numbers:
    return Numbers.of(TASK, load_seed(), rate)


def rules(n: Numbers, kind: str, feed_rate: float | None = None) -> dict[str, Any]:
    """Per-inserter feed rate, out-inserter rate and the share of it the out lane may use.
    ``feed_rate`` overrides the feed rate (a rule change)."""
    c = n.cap[n.inserters[0]]
    if kind == "solver":
        r = {"feed": c, "out": c, "out_util": rs.OUT_UTIL}
    elif kind == "game":
        r = {"feed": MEASURED["far"], "out": c, "out_util": rs.OUT_UTIL}
    elif kind == "cap":  # the solver with every inserter at ``feed_rate`` (rowstack_cap.py)
        if feed_rate is None:
            raise ValueError("cap needs a rate")
        r = {"feed": feed_rate, "out": feed_rate, "out_util": rs.OUT_UTIL}
    else:
        raise ValueError(kind)
    if feed_rate is not None:
        r["feed"] = feed_rate
    return r


def layer(n: Numbers, r: float, W: int, ru: dict[str, Any], poles_free: bool = False):
    """The cheapest machine mix for one layer of width ``W`` making ``r`` gears/s, or None.
    Returns (machines, feed inserters per machine as a sorted tuple, out inserters)."""
    S = n.msize
    full = n.full[n.final]
    ppg = n.ingredients[n.final][n.raw[0]] / n.amount[n.final]
    if r > n.lane + EPS or ppg * r > 2 * n.lane + EPS:
        return None  # a layer drops on one lane and eats one belt
    cover = 2 * n.supply + 1
    poles = 0 if poles_free else math.ceil(W / cover)
    n_out = math.ceil(r / (ru["out"] * ru["out_util"]) - EPS)
    best = None
    for m in range(1, W // S + 1):
        if n_out > S * m or (W - n_out) < (0 if poles_free else poles):
            continue
        for n3 in range(m + 1):
            for n2 in range(m - n3 + 1):
                n1 = m - n3 - n2
                feed = S * n3 + 2 * n2 + n1 if S == 3 else None
                if feed is None:
                    raise ValueError("the model counts feed inserters for 3-wide machines")
                if W - feed < poles:
                    continue
                made = sum(
                    k * min(full, kk * ru["feed"] / ppg) for k, kk in ((n3, 3), (n2, 2), (n1, 1))
                )
                if made + EPS < r:
                    continue
                key = (m, feed)
                if best is None or key < best[0]:
                    best = (key, (m, (n3, n2, n1), feed, n_out))
    return None if best is None else best[1]


def predict(rate: float, kind: str = "solver", feed_rate: float | None = None) -> dict[str, Any]:
    """Least box of the row-stack family (and of the pole-row variant) at ``rate``."""
    n = numbers(rate)
    ru = rules(n, kind, feed_rate)
    S = n.msize
    out: dict[str, Any] = {"rate": rate, "rules": kind, **{f"r_{k}": v for k, v in ru.items()}}
    belts = math.ceil(n.raw_rate[n.raw[0]] / (2 * n.lane) - EPS)
    if n.out_belts != 1 or belts > 2 or len(n.raw) != 1 or len(n.recipes) != 1:
        out["abstain"] = f"{belts} input belts, {n.out_belts} output belts: no row type for it"
        return out
    layers = belts  # one layer per input belt
    if layers == 1 and rate > n.lane + EPS:
        out["abstain"] = "one input belt but more than a lane of gears: needs a bent belt"
        return out
    r = rate / layers
    half = 1 + 1 + S + 1  # input belt, feed row, machines, out row
    for fam, extra, free in (("rowstack", 0, False), ("pole-rows", 1, True)):
        H = layers * (half + extra) + 1
        lo = S * math.ceil(r / n.full[n.final] - EPS)
        for W in range(lo, 40 * S):
            got = layer(n, r, W, ru, poles_free=free)
            if got is not None:
                m, mix, feed, n_out = got
                out[fam] = {
                    "stack": ("I" * extra + "0IMI1")
                    if layers == 1
                    else ("I" * extra + "0IMI2IMI1" + "I" * extra),
                    "width": W,
                    "height": H,
                    "area": W * H,
                    "machines": m * layers,
                    "per_layer": {
                        "machines": m,
                        "feed_3_2_1": mix,
                        "feed": feed,
                        "out_min": n_out,
                        "gap_columns": W - S * m,
                        "feed_row_free": W - feed,
                        "poles_needed": 0 if free else math.ceil(W / (2 * n.supply + 1)),
                    },
                }
                break
        else:
            out[fam] = None
    return out


def account(path: Path) -> dict[str, Any]:
    """Tiles of a submission by row and job (the 13-row two-layer stack, belts on rows
    0, 6, 12). Feed rows are the inserter rows next to an input belt."""
    d = json.loads(path.read_text())
    gd = load_seed()
    grid: dict[tuple[int, int], str] = {}
    for e in d["entities"]:
        x, y = e["position"]
        t = gd.entity(e["name"]).type
        if t == "assembling-machine":
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    grid[int(x - 0.5) + dx, int(y - 0.5) + dy] = "machine"
        elif t == "inserter":
            grid[int(x), int(y)] = "inserter"
        elif t == "electric-pole":
            grid[int(x), int(y)] = "pole"
        else:
            grid[int(x), int(y)] = "belt"
    W = 1 + max(x for x, _ in grid)
    H = 1 + max(y for _, y in grid)
    belt_rows = [y for y in range(H) if all(grid.get((x, y)) == "belt" for x in range(W))]
    rows: dict[str, dict[str, int]] = {}
    for y in range(H):
        if y in belt_rows:
            kind = "belt row"
        elif any(grid.get((x, y)) == "machine" for x in range(W)):
            kind = "machine rows"
        elif (y - 1 in belt_rows and y - 1 in (belt_rows[0],)) or (
            y + 1 in belt_rows and y + 1 == belt_rows[-1]
        ):
            kind = "feed row"
        else:
            kind = "out row"
        c = rows.setdefault(kind, {})
        for x in range(W):
            j = grid.get((x, y), "empty")
            c[j] = c.get(j, 0) + 1
    return {"width": W, "height": H, "area": W * H, "rows": rows}


def least_machines(rate: float, kind: str = "solver") -> dict[str, Any]:
    """**Post hoc** (added after the 10/s search returned 11 machines where ``predict``
    said at least 12): at the predicted width the two layers need not split the rate
    evenly. Per layer the most it can make with ``m`` machines; the fewest machines over
    both layers whose sum covers the rate, each layer within a lane."""
    n = numbers(rate)
    ru = rules(n, kind)
    S = n.msize
    full = n.full[n.final]
    ppg = n.ingredients[n.final][n.raw[0]] / n.amount[n.final]
    p = predict(rate, kind)["rowstack"]
    W, layers = p["width"], len(p["stack"]) - len(p["stack"].replace("M", ""))
    poles = math.ceil(W / (2 * n.supply + 1))

    def most(m: int) -> float:
        best = 0.0
        for n3 in range(m + 1):
            for n2 in range(m - n3 + 1):
                n1 = m - n3 - n2
                if W - (3 * n3 + 2 * n2 + n1) < poles:
                    continue
                made = sum(
                    k * min(full, kk * ru["feed"] / ppg) for k, kk in ((n3, 3), (n2, 2), (n1, 1))
                )
                best = max(best, min(made, n.lane))
        return best

    ms = range(W // S + 1)
    if layers == 1:
        m = next(m for m in ms if most(m) + EPS >= rate)
        return {"rate": rate, "width": W, "machines": m, "split": [m]}
    got = min((m1 + m2, (m1, m2)) for m1 in ms for m2 in ms if most(m1) + most(m2) + EPS >= rate)
    return {"rate": rate, "width": W, "machines": got[0], "split": list(got[1])}


def main() -> None:
    a = sys.argv[1:]
    if a and a[0] == "account":
        print(json.dumps(account(Path(a[1])), indent=1))
        return
    if a and a[0] == "machines":  # post hoc, see least_machines
        for r in [float(x) for x in a[1:]] or [5, 7.5, 10, 12, 15]:
            print(json.dumps(least_machines(r)))
        return
    rates = [float(x) for x in a[1:]] or [5, 7.5, 10, 12, 15]
    for r in rates:
        for kind in ("solver", "game"):
            print(json.dumps(predict(r, kind)))


if __name__ == "__main__":
    main()
