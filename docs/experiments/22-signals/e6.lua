local st = {} for k, v in pairs(defines.train_state) do st[v] = k end
local out = {tick=game.tick}
for _, X in ipairs{601, 701} do
  local s = storage["loop"..X]; local o = {}
  for _, k in ipairs{"t1", "t2"} do
    local t = s[k]
    if t.valid then
      local cars = {}
      for _, c in ipairs(t.carriages) do cars[#cars+1] = {c.name, c.position.x, c.position.y, c.health} end
      o[k] = {state=st[t.state], speed=t.speed, cars=cars}
    else o[k] = "gone" end
  end
  o.stock = S.count_entities_filtered{type={"locomotive", "cargo-wagon"}, area={{X-60, -30}, {X+10, 70}}}
  out[tostring(X)] = o
end
rcon.print(helpers.table_to_json(out))
