local function same(a, b) return a.position.x == b.position.x and a.position.y == b.position.y and a.direction == b.direction end
-- build a track from a start rail by moves S/L/R with the game's own extensions;
-- `sig[i] = true` puts a rail signal for the direction of travel after move i
local function walk(start, moves, sig, signal_name)
  local re = start.get_rail_end(defines.rail_direction.front)
  local ends, sigs = {}, {}
  for i = 1, #moves do
    local m = moves:sub(i, i)
    local d = re.location.direction
    local pick
    for _, x in ipairs(re.get_rail_extensions("rail")) do
      if x.goal.rail_layer == 0 then
        local dd = (x.goal.direction - d + 8) % 16 - 8
        if (m == "S" and dd == 0) or (m == "L" and dd == -1) or (m == "R" and dd == 1) then pick = x end
      end
    end
    if not pick then error("no extension for " .. m .. " at step " .. i) end
    local e = S.create_entity{name=pick.name, position=pick.position, direction=pick.direction, force=F}
    if not e then error("create failed at step " .. i) end
    local nxt
    for _, rd in pairs(defines.rail_direction) do
      local c = e.get_rail_end(rd)
      if same(c.location, pick.goal) then nxt = c end
    end
    re = nxt
    ends[i] = re.location
    if sig and sig[i] then
      local l = re.out_signal_location
      local s = S.create_entity{name=signal_name or "rail-signal", position=l.position, direction=l.direction, force=F}
      sigs[#sigs+1] = s or false
    end
  end
  return re, ends, sigs
end
local function train(x, y, dir, cars, stops, wait)
  local step = (dir == defines.direction.north) and 7 or -7
  local first
  for k, name in ipairs(cars) do
    local e = S.create_entity{name=name, position={x, y + (k-1)*step}, direction=dir, force=F}
    if not e then error("car " .. k .. " not placed") end
    if name == "locomotive" then e.get_fuel_inventory().insert{name="coal", count=50} end
    first = first or e
  end
  local t = first.train
  local recs = {}
  for _, s in ipairs(stops) do recs[#recs+1] = {station=s, wait_conditions={{type="time", ticks=wait, compare_type="and"}}} end
  t.schedule = {current=1, records=recs}
  t.manual_mode = false
  return t
end
