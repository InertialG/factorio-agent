-- stock: what the chests of a force hold, optionally inside an area -- a buffer's stock
-- reading: give the `area` of the buffer's output row in its unit record (meta.ports).
-- Read it at two snapshots: rising = more comes in than is taken, falling = the reverse,
-- staying at 0 = upstream gives too little, staying full = downstream does not take.
-- ARGS.area: {{x0, y0}, {x1, y1}} tiles, inclusive (default: everything generated)
-- ARGS.force: "player" (default)
-- Returns {tick, chests, slots, used_slots, items = {name = count}}
local filt = {force = ARGS.force or "player", type = "container"}
if ARGS.area then
  filt.area = {{ARGS.area[1][1], ARGS.area[1][2]}, {ARGS.area[2][1] + 1, ARGS.area[2][2] + 1}}
end
local items, chests, slots, used = {}, 0, 0, 0
for _, e in pairs(S.find_entities_filtered(filt)) do
  local inv = e.get_inventory(defines.inventory.chest)
  if inv then
    chests = chests + 1
    local bar = inv.supports_bar() and inv.get_bar() - 1 or #inv
    slots = slots + math.min(bar, #inv)
    used = used + (#inv - inv.count_empty_stacks())
    for _, it in pairs(inv.get_contents()) do
      items[it.name] = (items[it.name] or 0) + it.count
    end
  end
end
return {tick = game.tick, chests = chests, slots = slots, used_slots = used, items = items}
