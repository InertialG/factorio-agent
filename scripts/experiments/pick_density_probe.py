# ruff: noqa: E501
"""Pick-density probe: how fast a picker takes from a belt whose near lane is thin and whose
far lane is full and moving, full and stationary (a queue), or empty.

``cd fgen-kernel && bin/capped.sh uv run python <this file> [--bonus B] [--ticks T] [--warm W]
[--only a,b] [--seed S] -o OUT.jsonl`` builds every rig on one flat throwaway map (one server),
runs W ticks, then reads T ticks with a reading in the middle (halves ``1`` and ``2``).
``<this file> --table A.jsonl [B.jsonl ...]`` prints the table from written files (no server).

Every probe rig is an east-flowing yellow belt on row y = 0, tiles 0..END. The probe picker
stands north of tile XP (the near lane is the belt's left lane, the far lane its right lane) and
drops into a void infinity chest, so it is always hungry. Near-lane items are iron plates, far-lane
items copper plates: the per-item counts say which lane each pick came from.

* near lane: ``poi`` rigs get iron by a Lua handler that inserts at the back of tile 0's left
  lane, Bernoulli arrivals with probability rho * cap / 60 per tick into a small backlog (so the
  rate is exact below capacity, gaps random); rho = 1 tries every tick (a compressed lane).
  ``thin`` rigs get a compressed lane that k plain inserters (north side, x = 1..k, void chests,
  random start ticks) thin before the far lane joins: gaps as in the layouts, where upstream
  machines' pickers thin the lane. The near flow is measured either way (probe near picks plus
  what passes the end).
* far lane: a loader column from the south side-loads copper onto the right lane at x = XJ.
  ``mov``: a Lua handler clears both lanes of the last tile every tick (the belt keeps moving);
  ``stop``: it clears only the left lane (near stays moving, the far lane is a queue that creeps
  forward only by what the probe takes); ``none``: no far source.
* ``gear_<layout>``: the bottom input row of a gear layout from ``exam1/layouts`` (machines at
  y = 9.5, pickers at y = 11.5, the dead-end belt at y = 12.5, poles left out), both lanes iron
  from a loader, gear outputs taken by a fast inserter into a void chest. Every picker, machine
  and belt tile is read.

The probe and thinning inserters start at random ticks in the first 600 (seeded; ``lock`` rigs
all on tick 0). ``rep`` r1/r2 are replicas with other draws.
"""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
_argv = sys.argv
sys.argv = [sys.argv[0]]  # pick_rates reads TICKS from argv at import
import pick_rates as pr  # noqa: E402

sys.argv = _argv

REPO = Path(__file__).resolve().parents[2]
LAYOUTS = REPO / "docs/experiments/29-flow-model/exam1/layouts"
REACH = {"inserter": 1, "fast-inserter": 1, "long-handed-inserter": 2}
SHORT = {"inserter": "ins", "fast-inserter": "fast", "long-handed-inserter": "long"}
NEAR_ITEM, FAR_ITEM = "iron-plate", "copper-plate"
RHOS = (0.0, 0.1, 0.2, 0.35, 0.5, 0.7, 0.85, 1.0)
FARS = ("mov", "stop", "none")
XJ, XP, END = 8, 11, 15
PITCH, ROWW = 20, 480


class Rig(pr.Rig):
    def __init__(self, name: str, note: str, rng: random.Random | None, width: int = 22) -> None:
        super().__init__(name, note)
        self.rng = rng
        self.width = width
        self.probe: list[dict] = []  # inserters read per item
        self.delayed: list[tuple[int, int, int]] = []
        self.watch: list[tuple[int, int]] = []  # belt tiles whose lanes are sampled
        self.machines: list[tuple[float, float]] = []  # centres, crafts read
        self.feed: dict | None = None  # {x, y, p, item}: Lua insertion on the left lane
        self.clear: tuple[int, int, list[int]] | None = None  # (x, y, lanes) cleared every tick
        self.power: list[tuple[float, float]] = []  # substation centres
        self.meta: dict = {}

    def delay(self) -> int:
        return self.rng.randrange(600) if self.rng else 0

    def ins(self, name, at, pick, drop, probe=True, late=True, void=True):
        self.ents.append({"name": name, "x": at[0], "y": at[1], "w": 1, "h": 1, "dir": None,
                          "pick": pick, "drop": drop, "extra": {}})  # fmt: skip
        if void:
            self.put("infinity-chest", drop[0], drop[1], void=True)
        if probe:
            self.probe.append({"x": at[0], "y": at[1], "kind": name})
        if late and self.rng:
            self.delayed.append((at[0], at[1], self.delay()))


def probe_rig(name, note, rng, kind, far, feed_p, k_thin=0) -> Rig:
    r = Rig(name, note, rng)
    r.belts(0, END, 0)
    r.feed = {"x": 0, "y": 0, "p": feed_p, "item": NEAR_ITEM}
    for j in range(k_thin):
        r.ins("inserter", (1 + j, -1), (1 + j, 0), (1 + j, -2), probe=False)
    if far != "none":
        r.ents.append({"name": "infinity-chest", "x": XJ, "y": 5, "w": 1, "h": 1, "dir": "E",
                       "extra": {"fill": FAR_ITEM}})  # fmt: skip
        r.put("loader", XJ, 3, "N", 1, 2, type="output")
        r.col(XJ, 1, 2, "N")
    rch = REACH[kind]
    r.ins(kind, (XP, -rch), (XP, 0), (XP, -2 * rch))
    r.watch = [(XP, 0), (XP - 1, 0)]
    r.clear = (END, 0, [1, 2] if far == "mov" else [1])
    r.power = [(8.0, -6.0)]
    r.meta = {"kind": kind, "far": far, "k_thin": k_thin}
    return r


def gear_rig(sha: str, rng) -> Rig:
    lay = json.loads((LAYOUTS / f"mut-{sha}.json").read_text())
    r = Rig(
        f"gear_{sha}_{'r1' if rng else 'lock'}",
        f"bottom row of mut-{sha}: dead-end belt, both lanes iron",
        rng,
        width=34,
    )
    xs = sorted(
        e["position"][0]
        for e in lay["entities"]
        if e["position"][1] == 12.5 and e["name"] == "transport-belt"
    )
    x0, x1 = int(min(xs)), int(max(xs))
    r.ents.append(
        {
            "name": "infinity-chest",
            "x": x0 - 3,
            "y": 0,
            "w": 1,
            "h": 1,
            "dir": "E",
            "extra": {"fill": NEAR_ITEM},
        }
    )
    r.put("loader", x0 - 2, 0, "E", 2, 1, type="output")
    r.belts(x0, x1, 0)
    for e in lay["entities"]:
        (cx, cy), n = e["position"], e["name"]
        if n == "assembling-machine-1" and cy == 9.5:
            tx = int(cx - 1.5)
            r.put(n, tx, -4, w=3, h=3, recipe=e["extra"]["recipe"])
            r.machines.append((cx, cy - 12))
            r.ins(
                "fast-inserter", (tx + 1, -5), (tx + 1, -4), (tx + 1, -6), probe=False, late=False
            )
        elif n == "inserter" and cy == 11.5:
            tx = int(cx - 0.5)
            r.ins(n, (tx, -1), (tx, 0), (tx, -2), void=False)
    r.watch = [(x, 0) for x in range(x0, x1 + 1)]
    r.power = [(4.0, -9.0), (20.0, -9.0)]
    r.meta = {"kind": "inserter", "far": "gear", "layout": sha}
    return r


def rigs(seed: int, cap: float) -> list[Rig]:
    rng = random.Random(seed)
    out: list[Rig] = []
    for kind in REACH:
        for far in FARS:
            for rho in RHOS:
                for rep in ("r1", "r2"):
                    p = 1.0 if rho >= 1 else rho * cap / 60
                    r = probe_rig(f"poi_{SHORT[kind]}_{far}_rho{round(rho * 100):03d}_{rep}",
                                  f"near lane random at rho {rho}, far {far}, probe {kind}", rng, kind, far, p)  # fmt: skip
                    r.meta["rho_set"] = rho
                    out.append(r)
            for k in (1, 2, 3, 4, 5, 6) if kind == "inserter" else (2, 4, 6):
                for rep in ("r1", "r2"):
                    r = probe_rig(f"thin_{SHORT[kind]}_{far}_k{k}_{rep}",
                                  f"compressed near lane thinned by {k} inserters, far {far}, probe {kind}", rng, kind, far, 1.0, k)  # fmt: skip
                    out.append(r)
    for sha in ("28ae42ff", "9ae7f442"):
        out.append(gear_rig(sha, None))
        out.append(gear_rig(sha, rng))
    return out


def place(rs: list[Rig]) -> list[tuple[int, int]]:
    """shelf packing: rigs left to right in rows of width ROWW"""
    out, x, y = [], 0, 12
    for r in rs:
        if x + r.width > ROWW:
            x, y = 0, y + PITCH
        out.append((x + 4, y))
        x += r.width
    return out


def build_lua(rs: list[Rig], org: list[tuple[int, int]], lua) -> str:
    data = []
    for r, (ox, oy) in zip(rs, org, strict=True):
        for e in r.ents:
            d = dict(e)
            d["cx"], d["cy"] = e["x"] + ox + e["w"] / 2, e["y"] + oy + e["h"] / 2
            if "pick" in e:
                d["pick"] = [e["pick"][0] + ox + 0.5, e["pick"][1] + oy + 0.5]
                d["drop"] = [e["drop"][0] + ox + 0.5, e["drop"][1] + oy + 0.5]
            data.append(d)
        for sx, sy in r.power:
            data.append(
                {"name": "substation", "cx": ox + sx + 1.0, "cy": oy + sy, "dir": "N", "extra": {}}
            )
            data.append({"name": "electric-energy-interface", "cx": ox + sx - 2.0, "cy": oy + sy, "dir": "N",
                         "extra": {"power": True}})  # fmt: skip
    return (
        lua.PRELUDE
        + f"local D = {pr.LUA_DIR}\nlocal L = helpers.json_to_table({lua.lit(json.dumps(data))})\n"
        + """
local bad = {}
local function near(a, b) return math.abs(a.x - b[1]) < 0.3 and math.abs(a.y - b[2]) < 0.3 end
for _, e in ipairs(L) do
  local x = e.extra or {}
  local spec = {name=e.name, position={e.cx, e.cy}, force=F, direction=D[e.dir or 'N'],
                type=x.type, recipe=x.recipe, create_build_effect_smoke=false}
  local ent
  if e.pick then
    for _, d in pairs({'N', 'E', 'S', 'W'}) do
      spec.direction = D[d]
      ent = S.create_entity(spec)
      local ok = ent and near(ent.pickup_position, e.pick) and near(ent.drop_position, e.drop)
      if ok then break end
      if ent then ent.destroy() end
      ent = nil
    end
  else
    ent = S.create_entity(spec)
  end
  if not ent then table.insert(bad, e.name .. ' at ' .. e.cx .. ',' .. e.cy)
  else
    if x.fill then
      local item = (x.fill == true) and 'iron-plate' or x.fill
      ent.infinity_container_filters = {{index=1, name=item, count=100, mode='exactly'}}
    end
    if x.void then ent.remove_unfiltered_items = true end
    if x.power then ent.power_production = 1e7; ent.electric_buffer_size = 1e8 end
  end
end
"""
        + lua.emit("{bad=bad}")
    )


def handler_lua(rs, org, seed: int, lua) -> str:
    spec = []
    for r, (ox, oy) in zip(rs, org, strict=True):
        s = {
            "ins": [[p["x"] + ox + 0.5, p["y"] + oy + 0.5] for p in r.probe],
            "late": [[x + ox + 0.5, y + oy + 0.5, t] for x, y, t in r.delayed],
            "watch": [[x + ox + 0.5, y + oy + 0.5] for x, y in r.watch],
            "mach": [[x + ox, y + oy] for x, y in r.machines],
        }
        if r.feed:
            s["feed"] = [
                r.feed["x"] + ox + 0.5,
                r.feed["y"] + oy + 0.5,
                r.feed["p"],
                r.feed["item"],
            ]
        if r.clear:
            s["clear"] = [r.clear[0] + ox + 0.5, r.clear[1] + oy + 0.5, r.clear[2]]
        spec.append(s)
    return (
        lua.PRELUDE
        + f"local SP = helpers.json_to_table({lua.lit(json.dumps(spec))})\n"
        + f"local SEED = {int(seed) % 2147483647}\n"
        + """
local snames = {}
for k, v in pairs(defines.entity_status) do snames[v] = k end
local Q = {rigs={}, nsamp=0, late={}, t0=game.tick, rng=game.create_random_generator(SEED)}
storage.fgen_pick = Q
local function belt_at(p)
  return S.find_entities_filtered{position=p, type={'transport-belt','underground-belt','splitter'}}[1]
end
local missing = 0
for k, sp in ipairs(SP) do
  local R = {ins={}, watch={}, mach={}}
  for _, a in ipairs(sp.ins) do
    local e = S.find_entities_filtered{position=a, type='inserter'}[1]
    if not e then missing = missing + 1 end
    table.insert(R.ins, {e=e, prev=0, pname=nil, moved={}, st={}})
  end
  for _, a in ipairs(sp.watch) do
    local b = belt_at(a)
    if not b then missing = missing + 1 end
    table.insert(R.watch, {e=b, occ={0, 0}, near={}, far={}})
  end
  for _, a in ipairs(sp.mach) do
    local m = S.find_entities_filtered{position=a, type='assembling-machine'}[1]
    if not m then missing = missing + 1 end
    table.insert(R.mach, {e=m, st={}})
  end
  if sp.feed then
    local b = belt_at({sp.feed[1], sp.feed[2]})
    R.feed = {line=b.get_transport_line(defines.transport_line.left_line), p=sp.feed[3], item=sp.feed[4],
              pend=0, fed=0}
  end
  if sp.clear then
    local b = belt_at({sp.clear[1], sp.clear[2]})
    R.clear = {}
    for _, i in ipairs(sp.clear[3]) do table.insert(R.clear, {line=b.get_transport_line(i), lane=i}) end
    R.passed = {0, 0}
  end
  for _, a in ipairs(sp.late or {}) do
    local e = S.find_entities_filtered{position={a[1], a[2]}, type='inserter'}[1]
    e.disabled_by_script = true
    table.insert(Q.late, {e=e, at=Q.t0 + 1 + a[3]})
  end
  Q.rigs[k] = R
end
script.on_event(defines.events.on_tick, function(ev)
  local Q = storage.fgen_pick
  if #Q.late > 0 then
    local keep = {}
    for _, l in ipairs(Q.late) do
      if ev.tick >= l.at then l.e.disabled_by_script = false else table.insert(keep, l) end
    end
    Q.late = keep
  end
  local samp = (ev.tick % 10 == 0)
  if samp then Q.nsamp = Q.nsamp + 1 end
  local rng = Q.rng
  for _, R in ipairs(Q.rigs) do
    local f = R.feed
    if f then
      if f.p >= 1 then f.pend = 1
      elseif f.p > 0 and rng() < f.p and f.pend < 20 then f.pend = f.pend + 1 end
      if f.pend > 0 and f.line.insert_at_back({name=f.item, count=1}) then
        f.pend = f.pend - 1; f.fed = f.fed + 1
      end
    end
    if R.clear then
      for _, c in ipairs(R.clear) do
        local n = c.line.get_item_count()
        if n > 0 then c.line.clear(); R.passed[c.lane] = R.passed[c.lane] + n end
      end
    end
    for _, r in ipairs(R.ins) do
      local hs = r.e.held_stack
      local c, nm = 0, nil
      if hs.valid_for_read then c = hs.count; nm = hs.name end
      if c < r.prev and r.pname then r.moved[r.pname] = (r.moved[r.pname] or 0) + (r.prev - c) end
      r.prev = c
      if nm then r.pname = nm end
      if samp then
        local s = snames[r.e.status] or tostring(r.e.status)
        r.st[s] = (r.st[s] or 0) + 1
      end
    end
    if samp then
      for _, w in ipairs(R.watch) do
        for i = 1, 2 do w.occ[i] = w.occ[i] + w.e.get_transport_line(i).get_item_count() end
      end
      for _, m in ipairs(R.mach) do
        local s = snames[m.e.status] or tostring(m.e.status)
        m.st[s] = (m.st[s] or 0) + 1
      end
    end
  end
end)
"""
        + lua.emit("{late=#Q.late, missing=missing}")
    )


def read_lua(lua) -> str:
    return (
        lua.PRELUDE
        + """
local Q = storage.fgen_pick
local o = {tick=game.tick, nsamp=Q.nsamp, rigs={}}
for k, R in ipairs(Q.rigs) do
  local x = {ins={}, watch={}, mach={}, fed=R.feed and R.feed.fed or 0, passed=R.passed or {0, 0}}
  for j, r in ipairs(R.ins) do x.ins[j] = {moved=r.moved, st=r.st} end
  for j, w in ipairs(R.watch) do x.watch[j] = w.occ end
  for j, m in ipairs(R.mach) do x.mach[j] = {crafts=m.e.products_finished, st=m.st} end
  o.rigs[k] = x
end
"""
        + lua.emit("o")
    )


def lst(v):
    if isinstance(v, list):
        return v
    if isinstance(v, dict):
        return [v[k] for k in sorted(v, key=int)]
    return []


def dct(v):
    return v if isinstance(v, dict) else {}


def rows(rs, a, b, meta, half) -> list[dict]:
    span = (b["tick"] - a["tick"]) / 60
    ns = b["nsamp"] - a["nsamp"]
    out = []
    for r, ra, rb in zip(rs, lst(a["rigs"]), lst(b["rigs"]), strict=True):
        base = {"rig": r.name, "half": half, **meta, **r.meta}
        ins = []
        for p, xa, xb in zip(r.probe, lst(ra["ins"]), lst(rb["ins"]), strict=True):
            ma, mb = dct(xa["moved"]), dct(xb["moved"])
            sa, sb = dct(xa["st"]), dct(xb["st"])
            st = {s: round((sb[s] - sa.get(s, 0)) / ns, 4) for s in sb if sb[s] - sa.get(s, 0)}
            per = {i: round((mb[i] - ma.get(i, 0)) / span, 4) for i in mb if mb[i] - ma.get(i, 0)}
            ins.append(
                {
                    "x": p["x"],
                    "kind": p["kind"],
                    "per_s": per,
                    "total": round(sum(per.values()), 4),
                    "status": st,
                }
            )
        occ = [
            [round((wb[i] - wa[i]) / ns, 3) for i in range(2)]
            for wa, wb in zip(lst(ra["watch"]), lst(rb["watch"]), strict=True)
        ]
        line = {**base, "seconds": round(span, 1), "ins": ins, "occ": occ}
        if r.feed:
            pa, pb = lst(ra["passed"]), lst(rb["passed"])
            fed = (rb["fed"] - ra["fed"]) / span
            line["near_fed"] = round(fed, 4)
            line["passed"] = [round((pb[i] - pa[i]) / span, 4) for i in range(2)]
            line["near_flow"] = round(ins[0]["per_s"].get(NEAR_ITEM, 0) + line["passed"][0], 4)
        if r.machines:
            line["mach"] = [{"x": m[0], "crafts_per_s": round((mb["crafts"] - ma["crafts"]) / span, 4),
                             "status": {s: round((dct(mb["st"])[s] - dct(ma["st"]).get(s, 0)) / ns, 3) for s in dct(mb["st"])}}
                            for m, ma, mb in zip(r.machines, lst(ra["mach"]), lst(rb["mach"]), strict=True)]  # fmt: skip
        out.append(line)
    return out


def table(paths: list[str]) -> None:
    from fgen.data.loader import load_seed
    from fgen.gen import throughput as tp

    cap = tp.belt_lane_capacity(load_seed(), "transport-belt")
    groups: dict[tuple, list[dict]] = {}
    gears = []
    for path in paths:
        for x in map(json.loads, Path(path).read_text().splitlines()):
            if x["half"] != "all":
                continue
            if x["far"] == "gear":
                gears.append(x)
                continue
            key = (
                x["bonus"],
                x["kind"],
                x["far"],
                x["rig"].split("_")[0],
                x["rig"].rsplit("_", 2)[-2],
            )
            groups.setdefault(key, []).append(x)
    print(
        f"lane capacity {cap:.3f}/s; near = {NEAR_ITEM} (left lane), far = {FAR_ITEM}; mean of replicas (spread = max-min of totals)"
    )
    print(
        f"{'hand':>4} {'kind':5} {'far':4} {'src':4} {'cfg':6} {'rho_n':>6} {'occ_n':>5} {'occ_f':>5} {'near/s':>7} {'far/s':>7} {'total':>7} {'spread':>6}  status"
    )
    for key in sorted(groups, key=lambda k: (k[0], k[1], k[2], k[3], groups[k][0]["near_flow"])):
        xs = groups[key]
        n = len(xs)
        near = sum(x["ins"][0]["per_s"].get(NEAR_ITEM, 0) for x in xs) / n
        far = sum(x["ins"][0]["per_s"].get(FAR_ITEM, 0) for x in xs) / n
        tots = [x["ins"][0]["total"] for x in xs]
        flow = sum(x["near_flow"] for x in xs) / n
        occ_n = sum(x["occ"][0][0] for x in xs) / n
        occ_f = sum(x["occ"][0][1] for x in xs) / n
        st: dict[str, float] = {}
        for x in xs:
            for s, v in x["ins"][0]["status"].items():
                st[s] = st.get(s, 0) + v / n
        sts = " ".join(
            f"{s.replace('waiting_for_source_items', 'wait_src').replace('working', 'work')}={v:.2f}"
            for s, v in sorted(st.items(), key=lambda kv: -kv[1])
        )
        print(
            f"{key[0] + 1:>4} {SHORT[key[1]]:5} {key[2]:4} {key[3]:4} {key[4]:6} {flow / cap:6.3f} {occ_n:5.2f} {occ_f:5.2f} {near:7.4f} {far:7.4f} {sum(tots) / n:7.4f} {max(tots) - min(tots):6.4f}  {sts}"
        )
    for g in gears:
        print(
            f"\n{g['rig']} (hand {g['bonus'] + 1}): picker x, iron/s, status; then near/far occupancy per tile"
        )
        print(
            "  "
            + "  ".join(
                f"{i['x']}:{i['total']:.3f}({i['status'].get('working', 0):.2f})" for i in g["ins"]
            )
        )
        print("  near " + " ".join(f"{o[0]:.2f}" for o in g["occ"]))
        print("  far  " + " ".join(f"{o[1]:.2f}" for o in g["occ"]))
        print("  mach " + " ".join(f"{m['x']}:{m['crafts_per_s']:.3f}" for m in g["mach"]))


def main(argv: list[str]) -> int:
    if argv and argv[0] == "--table":
        table(argv[1:])
        return 0
    from fgen.data.loader import load_seed
    from fgen.gen import throughput as tp
    from fgen.sim import lua
    from fgen.sim.server import HeadlessServer

    def opt(flag: str, default: str) -> str:
        if flag in argv:
            k = argv.index(flag)
            v = argv[k + 1]
            del argv[k : k + 2]
            return v
        return default

    bonus = int(opt("--bonus", "0"))
    ticks = int(opt("--ticks", "54000"))
    warm = int(opt("--warm", "36000"))
    seed = int(opt("--seed", "20261202"))
    only = opt("--only", "")
    out = Path(opt("-o", "pick-density.jsonl"))
    cap = tp.belt_lane_capacity(load_seed(), "transport-belt")
    rs = rigs(seed, cap)
    if only:
        rs = [r for r in rs if any(r.name.startswith(p) for p in only.split(","))]
    org = place(rs)
    h = max(y for _, y in org) + PITCH
    with HeadlessServer() as srv:
        rc = srv.rcon
        rc.lua_json(lua.generate_chunks((ROWW / 2, h / 2), 1 + max(ROWW, h) // 64))
        rc.lua_json(lua.clear_area(((-20, -20), (ROWW + 40, h + 20))))
        info = rc.lua_json(build_lua(rs, org, lua))
        if info["bad"]:
            print(json.dumps({"not built": info["bad"][:20], "n": len(info["bad"])}))
            return 1
        rc.lua(f"game.forces.player.inserter_stack_size_bonus = {bonus}")
        hi = rc.lua_json(handler_lua(rs, org, seed, lua))
        if hi.get("missing"):
            print(json.dumps({"handler missing entities": hi["missing"]}))
            return 1
        srv.set_speed(64)
        t0 = rc.lua_json(lua.PRELUDE + lua.emit("{tick=game.tick}"))["tick"]
        reads = []
        for target in (warm, warm + ticks // 2, warm + ticks):
            srv.wait_until_tick(t0 + target, timeout=7200)
            srv.set_speed(1)
            reads.append(rc.lua_json(read_lua(lua)))
            srv.set_speed(64)
    a, m, b = reads
    meta = {"bonus": bonus, "warm_ticks": warm, "seed": seed}
    lines = rows(rs, a, b, meta, "all") + rows(rs, a, m, meta, "1") + rows(rs, m, b, meta, "2")
    out.write_text("".join(json.dumps(x) + "\n" for x in lines))
    print(f"wrote {len(lines)} lines to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
