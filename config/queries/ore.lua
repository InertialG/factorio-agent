-- ore: what is left in the ground and who is digging. Per resource name: resource
-- entities (tiles), the sum of their amounts and the bounding box; per mining drill of
-- the force: position, status name, the resource it is on and that tile's amount.
-- ARGS.area: {{x0, y0}, {x1, y1}} (default: everything generated)
-- Returns {tick, resources = {name = {tiles, amount, bounds = {{x0, y0}, {x1, y1}}}},
-- drills = [{name, position, status, target, target_amount}]}
local status_name = {}
for k, v in pairs(defines.entity_status) do status_name[v] = k end
local filt = {type = "resource"}
if ARGS.area then filt.area = ARGS.area end
local res = {}
for _, e in pairs(S.find_entities_filtered(filt)) do
  local r = res[e.name]
  if not r then
    r = {tiles = 0, amount = 0, bounds = {{e.position.x, e.position.y}, {e.position.x, e.position.y}}}
    res[e.name] = r
  end
  r.tiles = r.tiles + 1
  r.amount = r.amount + e.amount
  local b = r.bounds
  if e.position.x < b[1][1] then b[1][1] = e.position.x end
  if e.position.y < b[1][2] then b[1][2] = e.position.y end
  if e.position.x > b[2][1] then b[2][1] = e.position.x end
  if e.position.y > b[2][2] then b[2][2] = e.position.y end
end
local dfilt = {type = "mining-drill", force = F}
if ARGS.area then dfilt.area = ARGS.area end
local drills = {}
for _, d in pairs(S.find_entities_filtered(dfilt)) do
  local t = d.mining_target
  drills[#drills + 1] = {
    name = d.name,
    position = {d.position.x, d.position.y},
    status = status_name[d.status] or tostring(d.status),
    target = t and t.name or nil,
    target_amount = t and t.amount or nil,
  }
end
return {tick = game.tick, resources = res, drills = drills}
