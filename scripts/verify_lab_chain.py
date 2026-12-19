"""Inserters passing science packs from lab to lab (plan-phase13 §2.2, VERIFY §24).

One throwaway flat instance; every configuration is its own force (research is
per force), so all of them run side by side in one game run:

- ``chain``: N labs in a row (3x3, one tile apart), one inserter in each gap taking
  from the lab before and dropping into the lab after; the first lab is fed from a
  chest by one inserter per pack (red from the west, green from the south).
- ``base``: the same N labs, each fed from its own chest by its own inserter.

Each force researches one technology over and over (it is set back to unresearched
and queued again the tick it finishes); the red runs take the red-only technology
with the shortest research unit, the red+green runs the shortest red+green one, both
read from the game. A per-tick handler counts, inside the window, each lab's ticks by
``status`` and its pack counts, and every pickup / drop of every inserter (hand count,
pack name, the upstream and downstream lab's count of that pack). Research done is
read from ``force.research_progress`` and the number of completions.

Entity names are prototype names; the lab speed, inserter numbers and tick rate come
from the seed, technology numbers from the game.

    uv run python scripts/verify_lab_chain.py [--n 2,4,8,12] [--warmup 3600] [--window 36000]
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from dataclasses import asdict, dataclass

from fgen.data.loader import load_seed
from fgen.data.runtime import NO_RESEARCH
from fgen.data.schema import GameData
from fgen.gen import throughput as tp
from fgen.geom import inserter as insgeom
from fgen.geom.vec import Direction, Tile
from fgen.sim import lua
from fgen.sim.server import HeadlessServer

RED = "automation-science-pack"
GREEN = "logistic-science-pack"
LAB = "lab"
CHEST = "iron-chest"
POLE = "small-electric-pole"
POWER = "electric-energy-interface"
PITCH = 4  # lab (3 tiles) + one inserter tile
BAND = 10  # rows per configuration
X0, Y0 = -60, -90
STOCK = 6000  # packs put in each feeding chest
CARDINALS = (Direction.N, Direction.E, Direction.S, Direction.W)


@dataclass
class Config:
    label: str
    kind: str  # "chain" | "base"
    n: int
    packs: tuple[str, ...] = (RED,)
    inserter: str = "inserter"
    bonus: int = 0  # force.inserter_stack_size_bonus
    idle: bool = False  # no research at all
    log: bool = False  # keep the first events of the first inserters
    tech: str = ""  # "red" | "red+green"; default: the packs fed


def facing(gd: GameData, name: str, pick: Tile, drop: Tile) -> Direction:
    """The direction whose pickup / drop tiles (seed vectors) are ``pick`` / ``drop``
    relative to the inserter's own tile."""
    for d in CARDINALS:
        c = Tile(0, 0).center()
        if (
            insgeom.pickup_tile(gd, name, c, d) == pick
            and insgeom.drop_tile(gd, name, c, d) == drop
        ):
            return d
    raise ValueError(f"no direction of {name} picks {pick} and drops {drop}")


def plan(cfg: Config, k: int, gd: GameData) -> dict:
    """Entity specs of one configuration (band ``k``); lab i covers x 4i..4i+2, y 0..2."""
    ox, oy = X0, Y0 + BAND * k
    east = facing(gd, cfg.inserter, Tile(-1, 0), Tile(1, 0))
    north = facing(gd, cfg.inserter, Tile(0, 1), Tile(0, -1))
    ents: list[dict] = []
    labs = []
    ins = []  # {pos, dir, up (lab index or None), down, chest}

    def at(x: float, y: float) -> list[float]:
        return [ox + x, oy + y]

    for i in range(cfg.n):
        labs.append(at(PITCH * i + 1.5, 1.5))
    if cfg.kind == "chain":
        ins.append({"pos": at(-0.5, 1.5), "dir": int(east), "up": None, "down": 1, "pack": RED})
        ents.append({"name": CHEST, "position": at(-1.5, 1.5), "fill": RED})
        if GREEN in cfg.packs:
            ins.append(
                {"pos": at(1.5, 3.5), "dir": int(north), "up": None, "down": 1, "pack": GREEN}
            )
            ents.append({"name": CHEST, "position": at(1.5, 4.5), "fill": GREEN})
        for i in range(cfg.n - 1):
            ins.append(
                {"pos": at(PITCH * i + 3.5, 1.5), "dir": int(east), "up": i + 1, "down": i + 2}
            )
    else:
        for i in range(cfg.n):
            ins.append(
                {"pos": at(PITCH * i + 1.5, 3.5), "dir": int(north), "up": None, "down": i + 1}
            )
            ents.append({"name": CHEST, "position": at(PITCH * i + 1.5, 4.5), "fill": RED})
    poles = [at(-0.5, 3.5)] + [at(PITCH * i + 3.5, 3.5) for i in range(cfg.n)]
    return {
        "labs": labs,
        "ins": ins,
        "chests": ents,
        "poles": poles,
        "power": at(-2, 5),
    }


BUILD = """
local cfgs = %s
local techs = %s
storage.lc = {exps = {}, w0 = %d, w1 = %d, log_max = %d}
local function prereqs(f, t)
  for name, p in pairs(t.prerequisites) do
    if not f.technologies[name].researched then
      prereqs(f, f.technologies[name])
      f.technologies[name].researched = true
    end
  end
end
for _, c in ipairs(cfgs) do
  local f = game.forces[c.force] or game.create_force(c.force)
  f.inserter_stack_size_bonus = c.bonus
  S.create_entity{name=%s, position=c.plan.power, force=f}
  for _, p in ipairs(c.plan.poles) do S.create_entity{name=%s, position=p, force=f} end
  local x = {force=c.force, label=c.label, tech=c.tech, idle=c.idle, packs=c.packs, log=c.log,
             labs={}, ins={}, done=0, events={}}
  for i, p in ipairs(c.plan.labs) do
    x.labs[i] = {e=S.create_entity{name=%s, position=p, force=f}, work=0, miss=0, other=0,
                 sum={}, max={}, statuses={}}
  end
  for _, ch in ipairs(c.plan.chests) do
    local e = S.create_entity{name=%s, position=ch.position, force=f}
    e.insert{name=ch.fill, count=%d}
  end
  for i, s in ipairs(c.plan.ins) do
    local e = S.create_entity{name=c.inserter, position=s.pos, direction=s.dir, force=f}
    x.ins[i] = {e=e, up=s.up, down=s.down, prev=0, prevname=nil, picks=0, drops=0, moved=0,
                hand={}, names={}, up_at_pick={}, down_at_pick={}, down_at_drop={}}
  end
  local t = f.technologies[c.tech]
  prereqs(f, t)
  if not c.idle then f.add_research(c.tech) end
  storage.lc.exps[#storage.lc.exps + 1] = x
end
rcon.print(helpers.table_to_json({ok=true, n=#storage.lc.exps}))
"""

HANDLER = """
local W = defines.entity_status.working
local M = defines.entity_status.missing_science_packs
local names = {}
for k, v in pairs(defines.entity_status) do names[v] = k end
local function inc(t, k, n) k = tostring(k); t[k] = (t[k] or 0) + (n or 1) end
script.on_event(defines.events.on_tick, function()
  local st = storage.lc
  local t = game.tick
  if t > st.w1 then return end
  local inwin = t >= st.w0 and t < st.w1
  for _, x in ipairs(st.exps) do
    local f = game.forces[x.force]
    if not x.idle and f.current_research == nil then
      f.technologies[x.tech].researched = false
      f.add_research(x.tech)
      x.done = x.done + 1
    end
    if t == st.w0 then x.d0 = x.done; x.p0 = f.research_progress end
    if t == st.w1 then x.d1 = x.done; x.p1 = f.research_progress end
    if inwin then
      for _, l in ipairs(x.labs) do
        local s = l.e.status
        if s == W then l.work = l.work + 1 elseif s == M then l.miss = l.miss + 1
        else l.other = l.other + 1 end
        inc(l.statuses, names[s] or s)
        for _, p in ipairs(x.packs) do
          local c = l.e.get_item_count(p)
          inc(l.sum, p, c)
          if c > (l.max[p] or 0) then l.max[p] = c end
        end
      end
    end
    for i, s in ipairs(x.ins) do
      local h = s.e.held_stack
      local c, nm = 0, nil
      if h.valid_for_read then c = h.count; nm = h.name end
      local down = x.labs[s.down].e
      if s.prev == 0 and c > 0 then
        local up = s.up and x.labs[s.up].e.get_item_count(nm) or -1
        local dn = down.get_item_count(nm)
        if inwin then
          s.picks = s.picks + 1
          inc(s.hand, c); inc(s.names, nm)
          if s.up then inc(s.up_at_pick, up) end
          inc(s.down_at_pick, dn)
        end
        if x.log and #x.events < st.log_max and i <= 3 then
          x.events[#x.events + 1] = {t, i, "pick", nm, c, up, dn}
        end
      elseif s.prev > 0 and c == 0 then
        local dn = down.get_item_count(s.prevname)
        if inwin then
          s.drops = s.drops + 1; s.moved = s.moved + s.prev; inc(s.down_at_drop, dn)
        end
        if x.log and #x.events < st.log_max and i <= 3 then
          x.events[#x.events + 1] = {t, i, "drop", s.prevname, s.prev, -1, dn}
        end
      end
      s.prev = c; s.prevname = nm
    end
  end
end)
rcon.print(helpers.table_to_json({ok=true}))
"""

READ = """
local st = storage.lc
local out = {}
for _, x in ipairs(st.exps) do
  local f = game.forces[x.force]
  local labs, ins = {}, {}
  for i, l in ipairs(x.labs) do
    local now = {}
    for _, p in ipairs(x.packs) do now[p] = l.e.get_item_count(p) end
    labs[i] = {work=l.work, miss=l.miss, other=l.other, sum=l.sum, max=l.max,
               statuses=l.statuses, now=now}
  end
  for i, s in ipairs(x.ins) do
    ins[i] = {up=s.up or 0, down=s.down, picks=s.picks, drops=s.drops, moved=s.moved,
              hand=s.hand, names=s.names, up_at_pick=s.up_at_pick,
              down_at_pick=s.down_at_pick, down_at_drop=s.down_at_drop}
  end
  local t = f.technologies[x.tech]
  out[#out + 1] = {label=x.label, d0=x.d0, d1=x.d1, p0=x.p0, p1=x.p1, labs=labs, ins=ins,
                   events=x.events, count=t.research_unit_count,
                   unit=t.research_unit_energy, bonus=f.inserter_stack_size_bonus,
                   speed_mod=f.laboratory_speed_modifier}
end
rcon.print(helpers.table_to_json(out))
"""

PICK_TECH = """
local want = %s
local best, bt = nil, nil
for name, t in pairs(F.technologies) do
  local ing = {}
  for _, i in pairs(t.research_unit_ingredients) do ing[i.name] = i.amount end
  local n = 0
  for _ in pairs(ing) do n = n + 1 end
  local ok = n == #want and t.enabled and t.prototype.research_trigger == nil
             and t.research_unit_count > 0
  for _, p in ipairs(want) do ok = ok and ing[p] == 1 end
  if ok and (bt == nil or t.research_unit_energy < bt
             or (t.research_unit_energy == bt and name < best)) then
    best, bt = name, t.research_unit_energy
  end
end
rcon.print(helpers.table_to_json({name=best, unit=bt}))
"""


def configs(ns: list[int]) -> list[Config]:
    out = []
    for n in ns:
        out.append(Config(f"chain-{n}", "chain", n, log=(n == 4)))
        out.append(Config(f"base-{n}", "base", n))
    for n in (4, 8):
        out.append(Config(f"rg-chain-{n}", "chain", n, packs=(RED, GREEN)))
    out.append(Config("rg-fast-chain-8", "chain", 8, packs=(RED, GREEN), inserter="fast-inserter"))
    for n in (8, 12):
        out.append(Config(f"fast-chain-{n}", "chain", n, inserter="fast-inserter"))
    for b in (1, 2):
        out.append(Config(f"chain-4-bonus{b}", "chain", 4, bonus=b, log=True))
        out.append(Config(f"chain-8-bonus{b}", "chain", 8, bonus=b))
    out.append(Config("idle-chain-4", "chain", 4, idle=True, log=True))
    out.append(Config("rg-fed-red-tech-4", "chain", 4, packs=(RED, GREEN), tech="red"))
    return out


def fmt_hist(h: dict) -> str:
    if not h:
        return "-"
    return " ".join(
        f"{k}:{v}"
        for k, v in sorted(
            h.items(), key=lambda kv: int(kv[0]) if kv[0].lstrip("-").isdigit() else kv[0]
        )
    )


def report(res: list[dict], cfgs: list[Config], gd: GameData, window: int, techs: dict) -> None:
    tps = gd.constant("ticks_per_second")
    speed = float(gd.entity(LAB).researching_speed)
    by = {c.label: c for c in cfgs}
    print(f"\nwindow {window} ticks; lab researching_speed {speed} (seed); techs {techs}")
    print(
        "\n| config | N | inserter | packs | units/s | full rate | ratio | busy mean "
        "| busy per lab | last lab |"
    )
    print("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for r in res:
        c = by[r["label"]]
        units = 0.0
        if r.get("d1") is not None and r.get("d0") is not None:
            units = ((r["d1"] - r["d0"]) + (r["p1"] - r["p0"])) * r["count"]
        ups = units / (window / tps)
        full = 0.0 if c.idle else c.n * speed / (r["unit"] / tps)  # one pack of each per unit
        busy = [lab["work"] / window for lab in r["labs"]]
        print(
            f"| {c.label} | {c.n} | {c.inserter}+{r['bonus']} | {len(c.packs)} | {ups:.4f} | "
            f"{full:.4f} | {ups / full if full else 0:.3f} | {sum(busy) / len(busy):.3f} | "
            f"{' '.join(f'{b:.2f}' for b in busy)} | {busy[-1]:.3f} |"
        )
    print(
        "\n## per inserter (window): hand sizes, downstream count at pickup, "
        "upstream count at pickup"
    )
    for r in res:
        c = by[r["label"]]
        print(
            f"\n{c.label} (lab means: "
            + ", ".join(
                "/".join(f"{lab['sum'].get(p, 0) / window:.2f}" for p in c.packs)
                for lab in r["labs"]
            )
            + "; max: "
            + ", ".join("/".join(str(lab["max"].get(p, 0)) for p in c.packs) for lab in r["labs"])
            + ")"
        )
        for i, s in enumerate(r["ins"], 1):
            print(
                f"  ins{i} {s['up']}->{s['down']} picks {s['picks']} moved {s['moved']} "
                f"hand[{fmt_hist(s['hand'])}] names[{fmt_hist(s['names'])}] "
                f"down@pick[{fmt_hist(s['down_at_pick'])}] up@pick[{fmt_hist(s['up_at_pick'])}] "
                f"down@drop[{fmt_hist(s['down_at_drop'])}]"
            )
        stat = {}
        for lab in r["labs"]:
            for k, v in lab["statuses"].items():
                stat[k] = stat.get(k, 0) + v
        print(f"  statuses (all labs): {stat}; now: {[lab['now'] for lab in r['labs']]}")
    for r in res:
        if isinstance(r["events"], list) and r["events"]:
            print(f"\n## first events {r['label']} (tick, inserter, what, pack, hand, up, down)")
            for e in r["events"][:40]:
                print("  ", e)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--n", default="2,4,8,12")
    ap.add_argument("--warmup", type=int, default=3600)
    ap.add_argument("--window", type=int, default=36000)
    ap.add_argument("--json", help="also write the raw results here")
    a = ap.parse_args()
    ns = [int(x) for x in a.n.split(",")]
    gd = load_seed()
    busy = subprocess.run(
        ["pgrep", "-af", "factorio.*--start-server"], capture_output=True, text=True
    )
    others = [ln for ln in busy.stdout.splitlines() if "world/" not in ln]
    if others:  # the server lock (``HeadlessServer``) queues us behind it
        print(
            "another measuring instance is running, waiting:\n" + "\n".join(others), file=sys.stderr
        )
    cfgs = configs(ns)
    for c in cfgs:
        cap = tp.inserter_throughput_estimate(gd, c.inserter, NO_RESEARCH)
        print(
            f"{c.label}: {c.inserter} estimate {cap:.3f}/s "
            f"at hand {tp.inserter_hand_size(gd, c.inserter)} (seed)"
        )
    srv = HeadlessServer()
    try:
        srv.start()
        t_wall = time.monotonic()
        srv.rcon.lua_json(lua.generate_chunks((X0 + 30, Y0 + BAND * len(cfgs) / 2), 4))
        techs = {}
        for key, want in (("red", [RED]), ("red+green", [RED, GREEN])):
            techs[key] = srv.rcon.lua_json(lua.PRELUDE + PICK_TECH % lua.lit(want))
        payload = []
        for k, c in enumerate(cfgs):
            key = c.tech or ("red+green" if GREEN in c.packs else "red")
            tech = techs[key]["name"]
            payload.append(
                {**asdict(c), "force": f"lc-{c.label}", "tech": tech, "plan": plan(c, k, gd)}
            )
        t0 = srv.tick() + 2
        w0, w1 = t0 + a.warmup, t0 + a.warmup + a.window
        code = lua.PRELUDE + BUILD % (
            lua.lit(payload),
            lua.lit(techs),
            w0,
            w1,
            80,
            lua.lit(POWER),
            lua.lit(POLE),
            lua.lit(LAB),
            lua.lit(CHEST),
            STOCK,
        )
        srv.rcon.lua_json(code)
        srv.rcon.lua_json(lua.PRELUDE + HANDLER)
        srv.set_speed(1000)
        srv.wait_until_tick(w1 + 2, poll=0.5)
        srv.set_speed(1)
        res = srv.rcon.lua_json(lua.PRELUDE + READ)
    finally:
        srv.stop()
    wall = time.monotonic() - t_wall
    if a.json:
        with open(a.json, "w") as fh:
            json.dump(res, fh)
    report(res, cfgs, gd, a.window, {k: (v["name"], v["unit"]) for k, v in techs.items()})
    print(f"\nwall clock {wall:.1f} s (warmup {a.warmup} + window {a.window} ticks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
