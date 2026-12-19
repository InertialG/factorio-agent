-- entities: how many of each entity name a force has, optionally inside an area.
-- ARGS.force: "player" (default) | "neutral" (trees, rocks, cliffs, fish) | "enemy"
-- ARGS.area: {{x0, y0}, {x1, y1}} (default: everything generated)
-- Returns {tick, force, count, names = {name = count}}
local filt = {force = ARGS.force or "player"}
if ARGS.area then filt.area = ARGS.area end
local names, count = {}, 0
for _, e in pairs(S.find_entities_filtered(filt)) do
  names[e.name] = (names[e.name] or 0) + 1
  count = count + 1
end
return {tick = game.tick, force = filt.force, count = count, names = names}
