# ruff: noqa: E501
"""Per-entity readings from a judged run: what the judge does not report.

``cd fgen-kernel && bin/capped.sh uv run python <this file> TASK_DIR SUBMISSION.json
[--rate R] [--warmup TICKS] -o PROBE.json`` judges the submission exactly as ``fgen.judge`` does (it calls
``judge.run``; the verdict code is not touched) and, in the same game run, adds a second
read-only handler that watches the measuring window:

* **inserters**: every tick, whether the hand holds something; a hand that was full and is
  empty now has dropped, so items moved per inserter are exact counts, by item. Every 30
  ticks the status (``working``, ``waiting_for_source_items``, ...).
* **machines**: ``products_finished`` at the first and last tick of the window (crafts per
  second per machine, exact) and the status counts every 30 ticks.
* **belts**: every 30 ticks, per transport line of every belt piece, the number of items
  (by item name). Mean items over a lane's 4 slots per tile is the fill; ``fill x speed``
  is the lane's flow when it moves freely, and a lane that is full and not moving shows
  fill 1 with little passing.

The run is booked on the task's ledger as a ``flow-probe`` (it uses one game run).
Output JSON: ``{"result": judge result, "window_ticks": n, "inserters": [...],
"machines": [...], "belts": [...]}`` with positions in the layout's own coordinates.
"""

from __future__ import annotations

import dataclasses
import json
import sys
from pathlib import Path
from typing import Any

from fgen.judge import ORIGIN, Submission, Task

from fgen import judge
from fgen.data.loader import load_seed
from fgen.sim.server import HeadlessServer

LUA = r"""
local P = {ins={}, mach={}, belts={}, first=nil, last=nil, nsamp=0}
storage.fgen_probe = P
local A = AREA
for _, e in pairs(S.find_entities_filtered{area=A, type='inserter'}) do
  table.insert(P.ins, {e=e, x=e.position.x, y=e.position.y, moved={}, st={}})
end
for _, e in pairs(S.find_entities_filtered{area=A, type={'furnace','assembling-machine'}}) do
  table.insert(P.mach, {e=e, x=e.position.x, y=e.position.y, st={}})
end
for _, e in pairs(S.find_entities_filtered{area=A, type={'transport-belt','underground-belt','splitter'}}) do
  table.insert(P.belts, {e=e, x=e.position.x, y=e.position.y, lines={}})
end
local snames = {}
for k, v in pairs(defines.entity_status) do snames[v] = k end
script.on_event(defines.events.on_tick, function(ev)
  local H = storage.fgen_judge
  local P = storage.fgen_probe
  if ev.tick < H.measure_from then return end
  if not P.first then
    P.first = ev.tick
    for _, m in ipairs(P.mach) do m.pf0 = m.e.products_finished end
  end
  P.last = ev.tick
  local sample = (ev.tick % 30 == 0)
  for _, r in ipairs(P.ins) do
    local e = r.e
    if e.valid then
      local hs = e.held_stack
      local v = hs.valid_for_read
      -- placed items = how far the hand's count goes down (a hand of 2 places one item at a
      -- time onto a belt; counting only "full -> empty" missed half of them, VERIFY 41)
      if r.was and (not v or hs.name ~= r.item) then
        r.moved[r.item] = (r.moved[r.item] or 0) + r.cnt
      elseif r.was and hs.count < r.cnt then
        r.moved[r.item] = (r.moved[r.item] or 0) + (r.cnt - hs.count)
      end
      if v then r.item = hs.name; r.cnt = hs.count end
      r.was = v
      if sample then
        local s = snames[e.status] or tostring(e.status)
        r.st[s] = (r.st[s] or 0) + 1
      end
    end
  end
  if sample then
    P.nsamp = P.nsamp + 1
    local cur = {}
    local function add(n, k) cur[n] = (cur[n] or 0) + k end
    for _, m in ipairs(P.mach) do
      if m.e.valid then
        local s = snames[m.e.status] or tostring(m.e.status)
        m.st[s] = (m.st[s] or 0) + 1
        for _, inv in ipairs({m.e.get_inventory(defines.inventory.crafter_input),
                              m.e.get_inventory(defines.inventory.crafter_output)}) do
          if inv then for _, c in pairs(inv.get_contents()) do add(c.name, c.count) end end
        end
      end
    end
    for _, b in ipairs(P.belts) do
      if b.e.valid then
        for i = 1, b.e.get_max_transport_line_index() do
          local L = b.lines[i]
          if not L then L = {}; b.lines[i] = L end
          for _, c in pairs(b.e.get_transport_line(i).get_contents()) do
            L[c.name] = (L[c.name] or 0) + c.count
            add(c.name, c.count)
          end
        end
      end
    end
    for _, r in ipairs(P.ins) do
      if r.e.valid and r.was and r.item then add(r.item, r.cnt) end
    end
    if not P.tot_first then P.tot_first = cur; P.tick_first = ev.tick end
    P.tot_last = cur; P.tick_last = ev.tick
  end
end)
"""

READ = r"""
local P = storage.fgen_probe
local o = {first=P.first, last=P.last, tot_first=P.tot_first, tot_last=P.tot_last, tick_first=P.tick_first, tick_last=P.tick_last, nsamp=P.nsamp, ins={}, mach={}, belts={}}
for k, r in ipairs(P.ins) do
  o.ins[k] = {x=r.x, y=r.y, moved=r.moved, st=r.st}
end
for k, m in ipairs(P.mach) do
  o.mach[k] = {x=m.x, y=m.y, crafts=m.e.valid and (m.e.products_finished - (m.pf0 or 0)) or 0,
               st=m.st}
end
for k, b in ipairs(P.belts) do
  local ls = {}
  for i, L in pairs(b.lines) do ls[tostring(i)] = L end
  o.belts[k] = {x=b.x, y=b.y, name=b.e.name, lines=ls}
end
rcon.print(helpers.table_to_json(o))
"""


def main(argv: list[str]) -> int:
    rate = None
    if "--rate" in argv:
        k = argv.index("--rate")
        rate = float(argv[k + 1])
        del argv[k : k + 2]
    warmup = None
    if "--warmup" in argv:
        k = argv.index("--warmup")
        warmup = int(argv[k + 1])
        del argv[k : k + 2]
    k = argv.index("-o")
    out = Path(argv[k + 1])
    del argv[k : k + 2]
    task_dir, sub_path = Path(argv[0]), argv[1]
    gd = load_seed()
    task = Task.load(task_dir, rate)
    if warmup is not None:
        task = dataclasses.replace(task, warmup_ticks=warmup)
    sub = Submission.from_json(json.loads(Path(sub_path).read_text()))
    real_setup = judge._setup_lua

    def setup(task_: Task, fx: Any, area: Any) -> str:
        extra = LUA.replace("AREA", judge.lua.area_lit(area))
        base = real_setup(task_, fx, area)
        # the judge's script ends with its rcon.print; ours goes before it
        head, _, tail = base.rpartition("rcon.print(")
        return head + extra + "\nrcon.print(" + tail

    judge._setup_lua = setup
    used = len(judge.ledger_lines(task_dir))
    try:
        import os

        wd = os.environ.get("FLOW_WORKDIR")
        with HeadlessServer(workdir=Path(wd) if wd else None) as srv:
            result = judge.run(task, sub, srv, gd)
            data = srv.rcon.lua_json(READ)
    finally:
        judge._setup_lua = real_setup
    judge._record(
        task_dir,
        {
            "n": used + 1,
            "kind": "flow-probe",
            "file": sub_path,
            "target": task.rate,
            "rate": result.get("rate"),
            "ok": result.get("ok"),
            "layout_sha": result.get("layout_sha"),
        },
    )
    # positions back to layout coordinates
    for sect in ("ins", "mach", "belts"):
        for r in judge._lst(data[sect]):
            r["x"] = round(r["x"] - ORIGIN.x, 2)
            r["y"] = round(r["y"] - ORIGIN.y, 2)
    window = int(data["last"]) - int(data["first"]) + 1
    out.write_text(
        json.dumps(
            {
                "result": result,
                "window_ticks": window,
                "nsamp": data["nsamp"],
                "warmup_ticks": task.warmup_ticks,
                "stock_first": data.get("tot_first"),
                "stock_last": data.get("tot_last"),
                "stock_ticks": [data.get("tick_first"), data.get("tick_last")],
                "inserters": judge._lst(data["ins"]),
                "machines": judge._lst(data["mach"]),
                "belts": judge._lst(data["belts"]),
            }
        )
    )
    print(out, "rate", result.get("rate"), "window", window)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
