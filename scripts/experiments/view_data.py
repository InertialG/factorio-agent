"""(Superseded by ``flow_model.py`` and ``flow_probe.py``, ``docs/experiments/29-flow-model.md``;
kept as the first trial.)

Numbers for ``fgen draw --numbers`` (:mod:`fgen.layout.view`) from what already exists:
the judge's demand and machine rates, the belt networks as ``fgen.readout`` builds them,
the inserter estimate of ``fgen.gen.throughput``, and the judge's result file.

``cd fgen-kernel && uv run python <this file> TASK_DIR SUBMISSION.json [RESULT.json]
[--rate R] -o DATA.json``, then in ``~/factorio-agent``:
``uv run fgen draw SUBMISSION.json --numbers DATA.json -o page.html``.

The model here is the simplest one the pieces allow (a trial, to find what is missing):

* every recipe runs at the share of the target that the scarcer of supply and machine
  capacity allows; supply scales the inputs, power scales crafting speed (VERIFY: a
  machine at power satisfaction p crafts at p of its speed — assumed, not measured here);
* the machines of one recipe share its work equally; an inserter carries what its
  machine takes of that item (or gives), split equally among the inserters doing the same;
* a belt network carries the sum of what its inserters take or give, the same on every
  tile (no thinning downstream), split equally over the lanes that carry the item.

The "measured" scenario takes the judge's rate and each machine's status counts; belts
and inserters there show the model's numbers scaled to the measured rate (the judge
does not read them).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from fgen.judge import MACHINE_TYPES, Submission, Task, demand

from fgen.data.loader import load_seed
from fgen.data.schema import GameData
from fgen.gen import throughput as tp
from fgen.geom import belt as beltgeom
from fgen.geom import footprint, inserter
from fgen.geom.vec import Tile

BELT_TYPES = ("transport-belt", "underground-belt", "splitter")
SCENARIOS = [(1.0, 1.0), (0.8, 1.0), (0.4, 1.0), (1.0, 0.6)]


def networks(sub: Submission, gd: GameData) -> tuple[dict[Tile, Tile], dict[Tile, Any]]:
    """Belt tile -> network root, and belt tile -> flow direction (as in fgen.readout)."""
    flow: dict[Tile, Any] = {}
    dives: dict[Tile, tuple[str, bool]] = {}
    pieces: list[list[Tile]] = []
    for q in sub.layout.placements:
        kind = gd.entity(q.name).type
        if kind not in BELT_TYPES:
            continue
        tiles = footprint.tiles_of(gd, q.name, q.position, q.direction)
        for t in tiles:
            flow[t] = q.direction
        if kind == "underground-belt":
            (t,) = tiles
            dives[t] = (q.name, q.extra.get("type", "input") == "input")
        elif kind == "splitter":
            pieces.append(sorted(tiles, key=lambda t: (t.x, t.y)))
    root = {t: t for t in flow}

    def find(t: Tile) -> Tile:
        while root[t] != t:
            root[t] = root[root[t]]
            t = root[t]
        return t

    for t, d in flow.items():
        if t in dives and dives[t][1]:
            name, nxt = dives[t][0], t
            for _ in range(beltgeom.underground_partner_range(gd, name)):
                nxt = beltgeom.next_tile(nxt, d)
                if dives.get(nxt) == (name, False) and flow[nxt] == d:
                    root[find(t)] = find(nxt)
                    break
            continue
        nxt = beltgeom.next_tile(t, d)
        if nxt in flow:
            root[find(t)] = find(nxt)
    for tiles in pieces:
        for t in tiles[1:]:
            root[find(t)] = find(tiles[0])
    return {t: find(t) for t in flow}, flow


def build(
    task: Task, sub: Submission, gd: GameData, result: dict[str, Any] | None
) -> dict[str, Any]:
    ps = sub.layout.placements
    crafts, _raw = demand(task, gd)
    owner: dict[Tile, int] = {}
    for i, q in enumerate(ps):
        for t in footprint.tiles_of(gd, q.name, q.position, q.direction):
            owner[t] = i
    net, flow = networks(sub, gd)
    machines = {i: q for i, q in enumerate(ps) if gd.entity(q.name).type in MACHINE_TYPES}
    by_recipe: dict[str, list[int]] = {}
    for i, q in machines.items():
        by_recipe.setdefault(str(q.extra.get("recipe")), []).append(i)
    product = {r: tp.main_product(gd, r) for r in by_recipe}

    # inserter links: (index, pickup end, drop end); an end is ("m", i) or ("b", root)
    links = []
    for i, q in enumerate(ps):
        if gd.entity(q.name).type != "inserter":
            continue
        ends = []
        for t in (
            inserter.pickup_tile(gd, q.name, q.position, q.direction),
            inserter.drop_tile(gd, q.name, q.position, q.direction),
        ):
            if t in net:
                ends.append(("b", net[t]))
            elif owner.get(t) in machines:
                ends.append(("m", owner[t]))
            else:
                ends.append(("?", None))
        links.append((i, ends[0], ends[1]))

    # what each inserter carries: the item the machine end takes / gives
    def carried(src: tuple[str, Any], dst: tuple[str, Any]) -> str | None:
        if src[0] == "m":
            return product[str(ps[src[1]].extra.get("recipe"))][0]
        if dst[0] == "m":
            r = str(ps[dst[1]].extra.get("recipe"))
            ings = [n for n, _ in gd.recipe(r).ingredients]
            items = net_item.get(src[1]) or set()
            hit = [n for n in ings if n in items]
            return hit[0] if hit else (ings[0] if len(ings) == 1 else None)
        return None

    net_item: dict[Tile, set[str]] = {}
    lane_item: dict[tuple[Tile, str], str] = {}
    for p in sub.inputs:
        if p.tile in net:
            net_item.setdefault(net[p.tile], set()).update(p.lanes.values())
            for ln, it in p.lanes.items():
                lane_item[(net[p.tile], ln)] = it
    for _i, src, dst in links:  # belts that machines drop on carry their product
        if src[0] == "m" and dst[0] == "b":
            net_item.setdefault(dst[1], set()).add(carried(src, dst) or "?")

    def scenario(supply: float, power: float, measured: dict[str, Any] | None) -> dict[str, Any]:
        # the product rate the scarcer of supply and capacity allows
        caps = {}
        for r, ms in by_recipe.items():
            cps = tp.crafts_per_second(gd, r, ps[ms[0]].name)
            caps[r] = len(ms) * cps * power
        share = supply
        for r, c in crafts.items():
            if r in caps and c > 0:
                share = min(share, caps[r] / c)
        if measured is not None:
            share = float(measured["rate"]) / task.rate
        rate = task.rate * share
        ents: dict[str, Any] = {}
        per_machine: dict[int, float] = {}  # crafts per second
        detail = {}
        if measured is not None:
            for m in measured.get("machine_detail", []):
                detail[(m["x"], m["y"])] = m["status"]
        for r, ms in by_recipe.items():
            cps = tp.crafts_per_second(gd, r, ps[ms[0]].name)
            each = crafts.get(r, 0.0) * share / len(ms)
            for i in ms:
                per_machine[i] = each
                util = each / (cps * power) if cps * power else 0.0
                state = "working" if util > 0.98 else ("starved" if util < 0.5 else "limited")
                text = [
                    f"recipe {r}",
                    f"model: {each:.3f} crafts/s of {cps * power:.3f} at full speed ({util:.0%})",
                    f"  makes {each * product[r][1]:.3f} {product[r][0]}/s",
                ]
                for ing, n in gd.recipe(r).ingredients:
                    text.append(f"  takes {each * n:.3f} {ing}/s")
                q = ps[i]
                st = detail.get((q.position.x, q.position.y))
                if measured is not None:
                    if st:
                        tot = sum(st.values())
                        util = st.get("working", 0) / tot
                        worst = max((k for k in st if k != "working"), key=lambda k: st[k])
                        state = "blocked" if "output" in worst else "starved"
                        text.append(
                            "measured: " + ", ".join(f"{k} {v / tot:.0%}" for k, v in st.items())
                        )
                    else:
                        util, state = 1.0, "working"
                        text.append("measured: working the whole window")
                ents[str(i)] = {
                    "text": "\n".join(text),
                    "state": state,
                    "util": round(min(util, 1.0), 4),
                    "craft_s": 1 / cps if cps else None,
                }
        # inserters
        carry: dict[int, tuple[str | None, float]] = {}
        groups: dict[tuple[Any, ...], list[int]] = {}
        for i, src, dst in links:
            it = carried(src, dst)
            mend = src if src[0] == "m" else dst
            groups.setdefault((mend, it, src[0] == "m"), []).append(i)
        for (mend, it, out), members in groups.items():
            if mend[0] != "m" or it is None:
                for i in members:
                    carry[i] = (it, 0.0)
                continue
            r = str(ps[mend[1]].extra.get("recipe"))
            c = per_machine.get(mend[1], 0.0)
            per = product[r][1] if out else dict(gd.recipe(r).ingredients).get(it, 0)
            total = c * per
            for i in members:
                carry[i] = (it, total / len(members))
        lane_rate: dict[Tile, dict[str, float]] = {}
        for i, src, dst in links:
            it, v = carry[i]
            name = ps[i].name
            cap = tp.inserter_throughput_estimate(gd, name)
            util = v / cap if cap else 0.0
            state = "blocked" if util > 1.0 else ("working" if util > 0.6 else "limited")
            where = {"m": "machine", "b": "belt", "?": "nothing"}
            ents[str(i)] = {
                "text": f"{it or '?'}: {where[src[0]]} -> {where[dst[0]]}\n"
                f"model: {v:.3f}/s of estimate {cap:.3f}/s ({util:.0%})",
                "state": state,
                "util": None,
            }
            for end in (src, dst):
                if end[0] == "b" and it:
                    d = lane_rate.setdefault(end[1], {})
                    d[it] = d.get(it, 0.0) + v
        # belts: the network's flow per item, split over the lanes that carry it
        lanes = []
        for i, q in enumerate(ps):
            kind = gd.entity(q.name).type
            if kind not in BELT_TYPES:
                continue
            tiles = footprint.tiles_of(gd, q.name, q.position, q.direction)
            root = net[next(iter(tiles))]
            rates = lane_rate.get(root, {})
            cap = tp.belt_lane_capacity(gd, q.name)
            text = [f"network of {root.x},{root.y}"]
            for it, v in sorted(rates.items()):
                text.append(f"model: {it} {v:.3f}/s (lane capacity {cap:.2f}/s)")
            ents[str(i)] = {"text": "\n".join(text), "state": None}
            if kind == "underground-belt":
                continue
            for t in tiles:
                for side, ln in ((-1, "left"), (1, "right")):
                    it = lane_item.get((root, ln))
                    if it is None:
                        items = sorted(rates)
                        it = (
                            items[0]
                            if len(items) == 1
                            else (items[(side + 1) // 2] if items else None)
                        )
                        n_lanes = 2 if len(items) == 1 else 1
                    else:
                        n_lanes = sum(
                            1 for k in ("left", "right") if lane_item.get((root, k)) == it
                        )
                    if not it:
                        continue
                    v = rates.get(it, 0.0) / max(1, n_lanes)
                    lanes.append(
                        {
                            "tile": [t.x, t.y],
                            "dir": int(flow[t]),
                            "side": side,
                            "item": it,
                            "fill": round(min(1.0, v / cap), 4) if cap else 0,
                            "speed": gd.entity(q.name).speed,
                        }
                    )
        name = (
            "measured (supply 100%, power 100%)"
            if measured is not None
            else f"model: supply {supply:.0%}, power {power:.0%}"
        )
        summ = f"{task.item}: {rate:.3f}/s of target {task.rate:g}/s"
        if measured is not None:
            summ = f"measured {measured['rate']:.3f}/s of target {task.rate:g}/s"
        return {"name": name, "summary": summ, "entities": ents, "lanes": lanes}

    out = [scenario(s, p, None) for s, p in SCENARIOS]
    if result is not None:
        out.insert(1, scenario(1.0, 1.0, result))
    return {"title": f"{task.name} @ {task.rate:g}/s", "scenarios": out}


def main(argv: list[str]) -> int:
    rate = None
    if "--rate" in argv:
        k = argv.index("--rate")
        rate = float(argv[k + 1])
        del argv[k : k + 2]
    k = argv.index("-o")
    out = Path(argv[k + 1])
    del argv[k : k + 2]
    task_dir, sub_path = argv[0], argv[1]
    result = json.loads(Path(argv[2]).read_text()) if len(argv) > 2 else None
    gd = load_seed()
    task = Task.load(task_dir, rate)
    sub = Submission.from_json(json.loads(Path(sub_path).read_text()))
    out.write_text(json.dumps(build(task, sub, gd, result)))
    print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
