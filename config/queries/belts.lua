-- belts: the belt itself is the buffer. Every belt, underground belt and splitter of the
-- force in ARGS.area, with the item count of each transport line; a line holding
-- ARGS.lane_full items is backed up, an empty one is starved.
-- ARGS.area: {{x0, y0}, {x1, y1}} (required: a whole station is thousands of lines)
-- ARGS.lane_full: items a full one-tile line holds (the CLI fills it from the seed data:
-- belt_items_per_tile / belt_lanes); an underground belt has four lines and the two
-- through the ground hold more than a tile's worth (read 20 on a full one, VERIFY §22)
-- Returns {tick, lane_full, full, empty, lines, belts = [{name, x, y, direction,
-- lines = [{n, items = {name = count}}]}]}
if not ARGS.area then error("belts needs ARGS.area = {{x0, y0}, {x1, y1}}") end
local full, empty, lines, belts = 0, 0, 0, {}
local types = {"transport-belt", "underground-belt", "splitter"}
for _, b in pairs(S.find_entities_filtered{type = types, force = F, area = ARGS.area}) do
  local ls = {}
  for i = 1, b.get_max_transport_line_index() do
    local tl = b.get_transport_line(i)
    local items = {}
    for _, c in ipairs(tl.get_contents()) do items[c.name] = (items[c.name] or 0) + c.count end
    local n = #tl
    lines = lines + 1
    if ARGS.lane_full and n >= ARGS.lane_full then full = full + 1 end
    if n == 0 then empty = empty + 1 end
    ls[i] = {n = n, items = items}
  end
  belts[#belts + 1] = {name = b.name, x = b.position.x, y = b.position.y, direction = b.direction, lines = ls}
end
return {tick = game.tick, lane_full = ARGS.lane_full, full = full, empty = empty, lines = lines, belts = belts}
