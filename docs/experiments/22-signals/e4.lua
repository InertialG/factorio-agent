local st = {} for k, v in pairs(defines.train_state) do st[v] = k end
local out = {tick=game.tick}
for _, X in ipairs{601, 701} do
  local s = storage["loop"..X]
  if s then
    local o = {}
    for _, k in ipairs{"t1", "t2"} do
      local t = s[k]
      o[k] = t.valid and {state=st[t.state], at=t.station and t.station.backer_name, x=t.front_stock.position.x, y=t.front_stock.position.y, speed=t.speed} or "gone"
    end
    out[tostring(X)] = o
  end
end
rcon.print(helpers.table_to_json(out))
