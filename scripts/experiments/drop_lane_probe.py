# ruff: noqa: E501
"""Drop-lane probe: inserters dropping onto a lane that fills up step by step (VERIFY 41).

``cd fgen-kernel && bin/capped.sh uv run python <this file> [--bonus B] [--ticks T] [--warm W]
[--only a,b] [--seed S] -o OUT.jsonl`` builds every rig on one flat throwaway map (one server),
lets it run W ticks, then reads T ticks (with a reading in the middle, so the two halves can be
compared). One JSON line per probe inserter and one per rig.

Every rig is an east-flowing yellow belt (row y = 0) that ends in a loader into a steel chest;
a Lua handler empties the chest every 300 ticks and counts it (the lane's throughput). Dropping
inserters stand north of the belt and drop onto its right lane (the far one). Per probe
inserter the handler counts items placed (every tick, by how much the hand's count goes down:
right also when a hand of 2 places its items one at a time), samples its status every 10 ticks,
and the items on both lanes of its drop tile and the tile before.

**Phase.** Inserters started on the same tick swing in lockstep, and with whole-tile spacing
the items they place fall on one lattice and pack the lane without gaps; in a real layout the
droppers start at unrelated ticks. Every rig except the ``lock`` ones keeps each dropper (or,
for machine-fed droppers, the machine's feeding inserter) inactive until a random tick in the
first 600 (seeded), so each dropper has its own phase; ``r1``..``r3`` are replicas with other
draws.

Rigs (``rigs()``):

* ``row_KIND_sS_rR`` / ``_lock``: N chest-fed droppers of one kind, S tiles apart, on an empty
  belt; dropper k sees what the k before it placed (measured, not set);
* ``mix_KIND_uK_rR``: K plain chest-fed droppers, then droppers of another kind;
* ``thinK_KIND``: the right lane arrives full (a loader's belt side-loads onto it), K plain
  inserters on the south side pick from it (into a void chest), then droppers;
* ``merge_KIND`` / ``merge_after_KIND``: a side belt filled by droppers on both lanes side-loads
  onto the main belt's right lane, with a row of droppers before (after) the junction;
* ``mach_KIND``: droppers fed by assemblers (gears, assembling-machine-1, 1/s; iron from an
  infinity chest through a fast inserter), so their supply is limited as in the layouts.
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

from fgen.sim import lua  # noqa: E402
from fgen.sim.server import HeadlessServer  # noqa: E402

PITCH, NCOL, COLW = 24, 6, 80
REACH = {"inserter": 1, "fast-inserter": 1, "long-handed-inserter": 2}
SHORT = {"inserter": "ins", "fast-inserter": "fast", "long-handed-inserter": "long"}


class Rig(pr.Rig):
    def __init__(self, name: str, note: str, length: int, rng: random.Random | None) -> None:
        super().__init__(name, note)
        self.length = length
        self.rng = rng
        self.probe: list[dict] = []  # dropping inserters we read
        self.delayed: list[tuple[int, int, int]] = []  # (x, y, tick) inserters started late

    def delay(self) -> int:
        return self.rng.randrange(600) if self.rng else 0

    def dropper(self, x: int, name: str) -> None:
        """chest-fed inserter north of belt tile (x, 0), drops on the right lane"""
        r = REACH[name]
        self.ents.append({"name": name, "x": x, "y": -r, "w": 1, "h": 1, "dir": None,
                          "pick": (x, -2 * r), "drop": (x, 0), "extra": {}})  # fmt: skip
        self.put("infinity-chest", x, -2 * r, fill=True)
        self.probe.append({"x": x, "y": -r, "drop": (x, 0), "prev": (x - 1, 0), "kind": name})
        if self.rng:
            self.delayed.append((x, -r, self.delay()))

    def mach_dropper(
        self, x: int, name: str, machine: str, recipe: str, outs: int = 1, yb: int = 0
    ) -> None:
        """an assembler north of belt row yb with ``outs`` output inserters (columns x, x+1) that
        drop on the belt; three fast inserters feed it from infinity chests"""
        r = REACH[name]
        top = yb - r - 3
        self.put(machine, x - 1, top, w=3, h=3, recipe=recipe)
        for c in range(x, x + outs):
            self.ents.append({"name": name, "x": c, "y": yb - r, "w": 1, "h": 1, "dir": None,
                              "pick": (c, yb - 2 * r), "drop": (c, yb), "extra": {}})  # fmt: skip
            self.probe.append({"x": c, "y": yb - r, "drop": (c, yb), "prev": (c - 1, yb), "kind": name,
                               "main": yb == 0})  # fmt: skip
        t = self.delay()
        for c in (x - 1, x, x + 1):
            self.ents.append({"name": "fast-inserter", "x": c, "y": top - 1, "w": 1, "h": 1, "dir": None,
                              "pick": (c, top - 2), "drop": (c, top), "extra": {}})  # fmt: skip
            self.put("infinity-chest", c, top - 2, fill=True)
            if self.rng:
                self.delayed.append((c, top - 1, t))

    def col_dropper(self, x: int, y: int, west: bool, name: str) -> None:
        """a chest-fed dropper beside a north-flowing column belt tile (x, y)"""
        ix, cx = (x - 1, x - 2) if west else (x + 1, x + 2)
        self.ents.append({"name": name, "x": ix, "y": y, "w": 1, "h": 1, "dir": None,
                          "pick": (cx, y), "drop": (x, y), "extra": {}})  # fmt: skip
        self.put("infinity-chest", cx, y, fill=True)
        self.probe.append({"x": ix, "y": y, "drop": (x, y), "prev": (x, y + 1), "kind": name})
        if self.rng:
            self.delayed.append((ix, y, self.delay()))

    def picker(self, x: int) -> None:
        """plain inserter south of belt tile (x, 0) taking into a void chest"""
        self.ents.append({"name": "inserter", "x": x, "y": 1, "w": 1, "h": 1, "dir": None,
                          "pick": (x, 0), "drop": (x, 2), "extra": {}})  # fmt: skip
        self.put("infinity-chest", x, 2, void=True)

    def end(self) -> None:
        self.belts(getattr(self, "length_from", 0), self.length - 1, 0)
        self.put("loader", self.length, 0, "E", 2, 1, type="input")
        self.put("steel-chest", self.length + 2, 0)
        self.count.append((self.length + 2, 0))


# supply per dropper = the machine's crafts per second (from the seed, in the analysis), capped by
# what its output inserter can move
G1, G2 = ("assembling-machine-1", "iron-gear-wheel"), ("assembling-machine-2", "iron-gear-wheel")
M1, M2, M3 = (("assembling-machine-1", "firearm-magazine"), ("assembling-machine-2", "firearm-magazine"),
              ("assembling-machine-3", "firearm-magazine"))  # fmt: skip


def d(mr, out, n, outs=1):
    return [(mr[0], mr[1], out, outs)] * n


IN, F, LH = "inserter", "fast-inserter", "long-handed-inserter"
SWEEP = {  # name: droppers in belt order (machine, recipe, output inserter, outputs per machine)
    "ins090": d(M2, IN, 1) + d(M1, IN, 12),
    "ins093": d(M1, IN, 14),
    "ins097": d(M2, IN, 1) + d(M1, IN, 13),
    "ins100": d(M1, IN, 15),
    "ins103": d(M2, IN, 1) + d(M1, IN, 14),
    "ins107": d(M1, IN, 16),
    "insfull091": d(G1, IN, 8),
    "insfull098": d(M1, IN, 1) + d(G1, IN, 8),
    "insfull103": d(G1, IN, 9),
    "fast093": d(G1, F, 1) + d(G2, F, 4),
    "fast097": d(M3, F, 1) + d(G2, F, 4),
    "fast100": d(G2, F, 5),
    "fast103": d(G1, F, 1) + d(M2, F, 1) + d(G2, F, 4),
    "fast107": d(G1, F, 2) + d(G2, F, 4),
    "long093": d(G1, LH, 7),
    "long097": d(M1, LH, 1) + d(M2, LH, 1) + d(G1, LH, 6),
    "long100": d(M2, LH, 2) + d(G1, LH, 6),
    "long103": d(M2, LH, 1) + d(G1, LH, 7),
    "long107": d(G1, LH, 8),
    "pair093": d(G1, IN, 7, 2),
    "pair100": d(M1, IN, 1, 2) + d(G1, IN, 7, 2),
    "pair107": d(G1, IN, 8, 2),
    "side093": (d(M1, IN, 7), d(M1, IN, 7)),
    "side100": (d(M1, IN, 7), d(M1, IN, 8)),
    "side107": (d(M1, IN, 8), d(M1, IN, 8)),
}


def describe(ds) -> str:
    out, last, n = [], None, 0
    for x in [*ds, None]:
        if x == last:
            n += 1
            continue
        if last:
            out.append(
                f"{n} x {last[0]}/{last[1]}->{last[2]}" + (f" x{last[3]}" if last[3] > 1 else "")
            )
        last, n = x, 1
    return ", ".join(out)


def rigs(seed: int) -> list[Rig]:
    out: list[Rig] = []
    rng = random.Random(seed)
    kinds = (("inserter", 12), ("fast-inserter", 5), ("long-handed-inserter", 9))
    # rows: N of one kind, s apart, on an empty belt; lockstep control and three phase draws
    for name, n in kinds:
        for s in (1, 2, 3):
            for rep in ("lock", "r1", "r2"):
                r = Rig(f"row_{SHORT[name]}_s{s}_{rep}", f"{n} x {name}, {s} apart, empty belt",
                        4 + s * n + 2, None if rep == "lock" else rng)  # fmt: skip
                for j in range(n):
                    r.dropper(3 + s * j, name)
                r.end()
                out.append(r)
    # thin: a full right lane, k pickers, then droppers
    for name, n in (("inserter", 6), ("fast-inserter", 3), ("long-handed-inserter", 5)):
        for k in (1, 2, 3, 4):
            x0 = 4 + k + 2
            r = Rig(
                f"thin{k}_{SHORT[name]}",
                f"full right lane, {k} pickers, then {n} x {name}",
                x0 + n + 2,
                rng,
            )
            r.source(2, 5, "N"), r.col(2, 1, 2, "N")  # side-loads onto (2, 0): right lane full
            for j in range(k):
                r.picker(4 + j)
            for j in range(n):
                r.dropper(x0 + j, name)
            r.end()
            out.append(r)
    # merge: main lane droppers before a junction where a dropper-filled side belt side-loads
    for name, m, sn in (("inserter", 5, 3), ("fast-inserter", 2, 2)):
        xj = 3 + m + 1
        r = Rig(
            f"merge_{SHORT[name]}",
            f"{m} x {name} on the main right lane, then a side belt with {sn}+{sn} droppers side-loads",
            xj + 4,
            rng,
        )
        for j in range(m):
            r.dropper(3 + j, name)
        r.col(xj, 1, 2 * sn + 1, "N")
        for j in range(sn):
            r.col_dropper(xj, 2 + 2 * j, True, name)
            r.col_dropper(xj, 3 + 2 * j, False, name)
        r.end()
        out.append(r)
    for name, m, sn in (("inserter", 8, 2), ("fast-inserter", 3, 1)):
        xj = 3
        r = Rig(
            f"merge_after_{SHORT[name]}",
            f"side belt with {sn}+{sn} x {name} side-loads, then {m} droppers",
            xj + m + 4,
            rng,
        )
        r.col(xj, 1, 2 * sn + 1, "N")
        for j in range(sn):
            r.col_dropper(xj, 2 + 2 * j, True, name)
            r.col_dropper(xj, 3 + 2 * j, False, name)
        for j in range(m):
            r.dropper(xj + 2 + j, name)
        r.end()
        out.append(r)
    # pick: both lanes full from a loader, N pickers on the north side into void chests; the
    # near lane is taken first (VERIFY 38), so the later pickers read the far lane's rate
    for name, n in (("inserter", 18), ("fast-inserter", 7), ("long-handed-inserter", 14)):
        for rep in ("lock", "r1"):
            r = Rig(
                f"pick_{SHORT[name]}_{rep}",
                f"{n} x {name} pick from a full belt into void chests",
                4 + n + 2,
                None if rep == "lock" else rng,
            )
            r.source(0, 0)
            reach = REACH[name]
            for j in range(n):
                x = 4 + j
                r.ents.append({"name": name, "x": x, "y": -reach, "w": 1, "h": 1, "dir": None,
                               "pick": (x, 0), "drop": (x, -2 * reach), "extra": {}})  # fmt: skip
                r.put("infinity-chest", x, -2 * reach, void=True)
                r.probe.append(
                    {
                        "x": x,
                        "y": -reach,
                        "drop": (x, 0),
                        "prev": (x - 1, 0),
                        "kind": name,
                        "pick": True,
                    }
                )
                if r.rng:
                    r.delayed.append((x, -reach, r.delay()))
            r.length_from = 3
            r.end()
            out.append(r)
    # junction capacity: a saturated belt side-loads onto the main belt's left lane at xj = 6,
    # k tiles before the sink's loader; the source column carries both lanes or one; the main
    # right lane is empty or full (its own side-load from the south at x = 2)
    for src in ("two", "one"):
        for k in (0, 1, 3):
            for other in ("empty", "full"):
                xj = 6
                r = Rig(
                    f"jct_{src}_k{k}_{other}",
                    f"{src}-lane source side-loads at {k} tiles before the sink; main right lane {other}",
                    xj + 1 + k,
                    None,
                )
                if src == "two":
                    r.source(xj, -5, "S"), r.col(xj, -2, -1, "S")
                else:
                    r.source(xj - 4, -3, "E"), r.belts(xj - 1, xj - 1, -3), r.col(xj, -4, -1, "S")
                if other == "full":
                    r.source(2, 5, "N"), r.col(2, 1, 2, "N")
                r.end()
                out.append(r)
    # machine-fed droppers (one assembler each, 3 apart), total supply swept around the lane's
    # capacity
    for key, spec in SWEEP.items():
        for rep in ("r1", "r2"):
            main, side = spec if isinstance(spec, tuple) else (spec, [])
            n = len(main)
            xj = 3 + 3 * n + 1
            r = Rig(f"sat_{key}_{rep}", f"machine-fed: {describe(main)}" + (f"; side belt {describe(side)}" if side else ""),
                    xj + (4 if side else 0), rng)  # fmt: skip
            for j, (m, rec, oname, outs) in enumerate(main):
                r.mach_dropper(3 + 3 * j, oname, m, rec, outs)
            if side:  # a belt along y = 8 with its own droppers turns north and side-loads at xj
                x0 = xj - 2 - 3 * (len(side) - 1) - 2
                r.belts(x0, xj - 1, 8)
                r.col(xj, 1, 8, "N")
                for j, (m, rec, oname, outs) in enumerate(side):
                    r.mach_dropper(xj - 2 - 3 * j, oname, m, rec, outs, yb=8)
            r.end()
            out.append(r)
    return out


def origin(k: int) -> tuple[int, int]:
    return COLW * (k % NCOL), PITCH * (k // NCOL) + 8


def build_lua(rs: list[Rig]) -> str:
    data = []
    for k, r in enumerate(rs):
        ox, oy = origin(k)
        for e in r.ents:
            d = dict(e)
            d["cx"], d["cy"] = e["x"] + ox + e["w"] / 2, e["y"] + oy + e["h"] / 2
            if "pick" in e:
                d["pick"] = [e["pick"][0] + ox + 0.5, e["pick"][1] + oy + 0.5]
                d["drop"] = [e["drop"][0] + ox + 0.5, e["drop"][1] + oy + 0.5]
            data.append(d)
        py = -9.0 if r.name.startswith("sat") else -6.0  # clear of the assemblers' feed
        for sx in range(4, r.length + 12, 16):  # substations cover 18 x 18; own source each
            data.append(
                {"name": "substation", "cx": ox + sx + 1.0, "cy": oy + py, "dir": "N", "extra": {}}
            )
            data.append(
                {
                    "name": "electric-energy-interface",
                    "cx": ox + sx - 1.0,
                    "cy": oy + py,
                    "dir": "N",
                    "extra": {"power": True},
                }
            )
        south = [p for p in r.probe if p["y"] > 0]
        if south and r.name.startswith("sat"):  # the side belt's assemblers
            for sx in range(4, r.length + 12, 16):
                data.append(
                    {
                        "name": "substation",
                        "cx": ox + sx + 1.0,
                        "cy": oy + 11.0,
                        "dir": "N",
                        "extra": {},
                    }
                )
                data.append(
                    {
                        "name": "electric-energy-interface",
                        "cx": ox + sx - 1.0,
                        "cy": oy + 11.0,
                        "dir": "N",
                        "extra": {"power": True},
                    }
                )
        elif south:  # the side belt's droppers: a second substation south of the main belt
            sx = south[0]["drop"][0] + 6
            data.append(
                {"name": "substation", "cx": ox + sx + 1.0, "cy": oy + 5.0, "dir": "N", "extra": {}}
            )
            data.append(
                {
                    "name": "electric-energy-interface",
                    "cx": ox + sx + 3.0,
                    "cy": oy + 5.0,
                    "dir": "N",
                    "extra": {"power": True},
                }
            )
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
      ent.infinity_container_filters = {{index=1, name='iron-plate', count=100, mode='exactly'}}
    end
    if x.void then ent.remove_unfiltered_items = true end
    if x.power then ent.power_production = 1e7; ent.electric_buffer_size = 1e8 end
  end
end
"""
        + lua.emit("{bad=bad}")
    )


def handler_lua(rs: list[Rig]) -> str:
    """deactivate the late starters, then the counting handler"""
    spec = []
    for k, r in enumerate(rs):
        ox, oy = origin(k)
        spec.append({
            "ins": [[p["x"] + ox + 0.5, p["y"] + oy + 0.5, p["drop"][0] + ox + 0.5, p["drop"][1] + oy + 0.5,
                     p["prev"][0] + ox + 0.5, p["prev"][1] + oy + 0.5] for p in r.probe],
            "sink": [r.count[0][0] + ox + 0.5, r.count[0][1] + oy + 0.5],
            "late": [[x + ox + 0.5, y + oy + 0.5, t] for x, y, t in r.delayed],
        })  # fmt: skip
    return (
        lua.PRELUDE
        + f"local SP = helpers.json_to_table({lua.lit(json.dumps(spec))})\n"
        + """
local snames = {}
for k, v in pairs(defines.entity_status) do snames[v] = k end
local Q = {rigs={}, nsamp=0, late={}, t0=game.tick}
storage.fgen_drop = Q
local function belt_at(x, y)
  return S.find_entities_filtered{position={x, y}, type={'transport-belt','underground-belt','splitter'}}[1]
end
for k, sp in ipairs(SP) do
  local R = {ins={}, sink=S.find_entities_filtered{position=sp.sink, type='container'}[1], tally=0}
  for j, a in ipairs(sp.ins) do
    local e = S.find_entities_filtered{position={a[1], a[2]}, type='inserter'}[1]
    table.insert(R.ins, {e=e, prev=0, moved=0, moved_fp=0, st={}, drop=belt_at(a[3], a[4]), back=belt_at(a[5], a[6]),
                         occ={0, 0}, occ_back={0, 0}})
  end
  for _, a in ipairs(sp.late or {}) do
    local e = S.find_entities_filtered{position={a[1], a[2]}, type='inserter'}[1]
    e.disabled_by_script = true
    table.insert(Q.late, {e=e, at=Q.t0 + 1 + a[3]})
  end
  Q.rigs[k] = R
end
script.on_event(defines.events.on_tick, function(ev)
  local Q = storage.fgen_drop
  if #Q.late > 0 then
    local keep = {}
    for _, l in ipairs(Q.late) do
      if ev.tick >= l.at then l.e.disabled_by_script = false else table.insert(keep, l) end
    end
    Q.late = keep
  end
  local samp = (ev.tick % 10 == 0)
  if samp then Q.nsamp = Q.nsamp + 1 end
  for _, R in ipairs(Q.rigs) do
    for _, r in ipairs(R.ins) do
      local e = r.e
      local hs = e.held_stack
      local c = hs.valid_for_read and hs.count or 0
      if c < r.prev then r.moved = r.moved + (r.prev - c) end
      if r.prev > 0 and c == 0 then r.moved_fp = r.moved_fp + r.prev end  -- flow_probe's rule
      r.prev = c
      if samp then
        local s = snames[e.status] or tostring(e.status)
        r.st[s] = (r.st[s] or 0) + 1
        for i = 1, 2 do
          if r.drop then r.occ[i] = r.occ[i] + r.drop.get_transport_line(i).get_item_count() end
          if r.back then r.occ_back[i] = r.occ_back[i] + r.back.get_transport_line(i).get_item_count() end
        end
      end
    end
    if ev.tick % 300 == 0 and R.sink then
      local inv = R.sink.get_inventory(defines.inventory.chest)
      R.tally = R.tally + inv.get_item_count()
      inv.clear()
    end
  end
end)
"""
        + lua.emit("{late=#Q.late}")
    )


READ = (
    lua.PRELUDE
    + """
local Q = storage.fgen_drop
local o = {tick=game.tick, nsamp=Q.nsamp, rigs={}}
for k, R in ipairs(Q.rigs) do
  local inv = R.sink and R.sink.get_inventory(defines.inventory.chest)
  local x = {sink=R.tally + (inv and inv.get_item_count() or 0), ins={}}
  for j, r in ipairs(R.ins) do
    x.ins[j] = {moved=r.moved, moved_fp=r.moved_fp, st=r.st, occ=r.occ, occ_back=r.occ_back}
  end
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


def rows(rs: list[Rig], a: dict, b: dict, bonus: int, warm: int, half: str) -> list[dict]:
    span = (b["tick"] - a["tick"]) / 60
    ns = b["nsamp"] - a["nsamp"]
    lines = []
    for r, ra, rb in zip(rs, lst(a["rigs"]), lst(b["rigs"]), strict=True):
        sink = (rb["sink"] - ra["sink"]) / span
        up = 0.0
        mine = []
        for k, (p, xa, xb) in enumerate(zip(r.probe, lst(ra["ins"]), lst(rb["ins"]), strict=True)):
            sa, sb = (x["st"] if isinstance(x["st"], dict) else {} for x in (xa, xb))
            st = {s: sb[s] - sa.get(s, 0) for s in sb if sb[s] - sa.get(s, 0)}
            n = sum(st.values()) or 1
            occ = [(xb["occ"][i] - xa["occ"][i]) / ns / 4 for i in range(2)]
            occb = [(xb["occ_back"][i] - xa["occ_back"][i]) / ns / 4 for i in range(2)]
            rate = (xb["moved"] - xa["moved"]) / span
            rate_fp = (xb["moved_fp"] - xa["moved_fp"]) / span
            mine.append({
                "rig": r.name, "half": half, "bonus": bonus, "k": k, "kind": p["kind"], "x": p["x"], "y": p["y"],
                "per_s": round(rate, 4), "per_s_fp_rule": round(rate_fp, 4), "wait_space": round(st.get("waiting_for_space_in_destination", 0) / n, 4),
                "status": st, "occ_drop": [round(v, 4) for v in occ], "occ_back": [round(v, 4) for v in occb],
                "upstream": round(up, 4) if p["y"] < 0 and not p.get("pick") else None,
                "pick": bool(p.get("pick")),
            })  # fmt: skip
            if p["y"] < 0 and not p.get("pick"):
                up += rate
        drops = sum(x["per_s"] for x in mine)
        main = sum(x["per_s"] for x in mine if x["y"] < 0)
        lines += mine
        lines.append({"rig": r.name, "half": half, "bonus": bonus, "note": r.note, "sink_per_s": round(sink, 4),
                      "drops_per_s": round(drops, 4), "main_drops_per_s": round(main, 4),
                      "seconds": round(span, 1), "warm_ticks": warm})  # fmt: skip
    return lines


def main(argv: list[str]) -> int:
    def opt(flag: str, default: str) -> str:
        if flag in argv:
            k = argv.index(flag)
            v = argv[k + 1]
            del argv[k : k + 2]
            return v
        return default

    bonus = int(opt("--bonus", "0"))
    ticks = int(opt("--ticks", "36000"))
    warm = int(opt("--warm", "3600"))
    seed = int(opt("--seed", "20261202"))
    only = opt("--only", "")
    out = Path(opt("-o", "drop-lane.jsonl"))
    rs = rigs(seed)
    if only:
        rs = [r for r in rs if any(r.name.startswith(p) for p in only.split(","))]
    nrow = (len(rs) + NCOL - 1) // NCOL
    with HeadlessServer() as srv:
        rc = srv.rcon
        h = PITCH * nrow + 20
        rc.lua_json(lua.generate_chunks((COLW * NCOL / 2, h / 2), 1 + max(COLW * NCOL, h) // 64))
        rc.lua_json(lua.clear_area(((-20, -20), (COLW * NCOL + 20, h + 20))))
        info = rc.lua_json(build_lua(rs))
        if info["bad"]:
            print(json.dumps({"not built": info["bad"][:20], "n": len(info["bad"])}))
            return 1
        rc.lua(f"game.forces.player.inserter_stack_size_bonus = {bonus}")
        rc.lua_json(handler_lua(rs))
        srv.set_speed(64)
        t0 = rc.lua_json(lua.PRELUDE + lua.emit("{tick=game.tick}"))["tick"]
        srv.wait_until_tick(t0 + warm, timeout=3600)
        reads = []
        for target in (warm, warm + ticks // 2, warm + ticks):
            srv.wait_until_tick(t0 + target, timeout=7200)
            srv.set_speed(1)
            reads.append(rc.lua_json(READ))
            srv.set_speed(64)
    a, m, b = reads
    lines = (
        rows(rs, a, b, bonus, warm, "all")
        + rows(rs, a, m, bonus, warm, "1")
        + rows(rs, m, b, bonus, warm, "2")
    )
    out.write_text("".join(json.dumps(x) + "\n" for x in lines))
    for x in lines:
        if "sink_per_s" in x and x["half"] == "all":
            print(x["rig"], "sink", x["sink_per_s"], "drops", x["drops_per_s"])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
