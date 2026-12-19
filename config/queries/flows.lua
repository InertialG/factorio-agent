-- flows: the force's item and fluid flow statistics, the counters behind the production
-- GUI (and behind `site_measure.run`, which differences the same totals).
-- ARGS.window: five_seconds | one_minute | ten_minutes (default) | one_hour | ten_hours
-- ARGS.names: list of item / fluid names (default: every name with any count so far)
-- Returns {tick, window, seconds, items = {name = {produced, consumed, total_produced,
-- total_consumed}}, fluids = {...}}; `produced` / `consumed` are counts inside the window
-- (a rate is count / seconds), the totals are since the map began.
local win = ARGS.window or "ten_minutes"
local seconds = {five_seconds = 5, one_minute = 60, ten_minutes = 600, one_hour = 3600, ten_hours = 36000}
if not seconds[win] then error("unknown window " .. tostring(win)) end
local pi = defines.flow_precision_index[win]

local function stats(st, known)
  local names = {}
  if ARGS.names then
    for _, n in ipairs(ARGS.names) do if known[n] then names[#names + 1] = n end end
  else
    local seen = {}
    for n in pairs(st.input_counts) do seen[n] = true end
    for n in pairs(st.output_counts) do seen[n] = true end
    for n in pairs(seen) do names[#names + 1] = n end
    table.sort(names)
  end
  local out = {}
  for _, n in ipairs(names) do
    out[n] = {
      produced = st.get_flow_count{name = n, category = "input", precision_index = pi, count = true},
      consumed = st.get_flow_count{name = n, category = "output", precision_index = pi, count = true},
      total_produced = st.get_input_count(n),
      total_consumed = st.get_output_count(n),
    }
  end
  return out
end

return {
  tick = game.tick,
  window = win,
  seconds = seconds[win],
  items = stats(F.get_item_production_statistics(S), prototypes.item),
  fluids = stats(F.get_fluid_production_statistics(S), prototypes.fluid),
}
