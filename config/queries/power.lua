-- power: every electric network the force's poles belong to, with the network's energy
-- totals since it formed (joules, by entity name: made by generators, used by consumers;
-- a rate is the difference of two snapshots over their tick gap), and the entities short
-- of power by name.
-- ARGS.area: {{x0, y0}, {x1, y1}} to look only there (default: everything generated)
-- Returns {tick, networks = {id = {poles, made_j = {name = J}, used_j = {name = J}}},
-- short = {name = count}}
local filt = {type = "electric-pole", force = F}
if ARGS.area then filt.area = ARGS.area end
local nets = {}
for _, p in pairs(S.find_entities_filtered(filt)) do
  local id = p.electric_network_id
  if id then
    local key = tostring(id)
    if not nets[key] then
      local st = p.electric_network_statistics
      local made, used = {}, {}
      for n, v in pairs(st.output_counts) do made[n] = v end
      for n, v in pairs(st.input_counts) do used[n] = v end
      nets[key] = {poles = 0, made_j = made, used_j = used}
    end
    nets[key].poles = nets[key].poles + 1
  end
end
local short = {}
local all = {force = F}
if ARGS.area then all.area = ARGS.area end
for _, e in pairs(S.find_entities_filtered(all)) do
  local s = e.status
  if s == defines.entity_status.low_power or s == defines.entity_status.no_power then
    short[e.name] = (short[e.name] or 0) + 1
  end
end
return {tick = game.tick, networks = nets, short = short}
