-- research: the force's technology table, what is being researched, the queue, the labs
-- by status name and the science packs made / used so far.
-- ARGS.names: true to list every researched technology's name
-- Returns {tick, researched, technologies, researched_names?, current, progress, queue,
-- labs = {status_name = count}, packs = {name = {produced, consumed}}}
local status_name = {}
for k, v in pairs(defines.entity_status) do status_name[v] = k end
local done, n, total = {}, 0, 0
for name, t in pairs(F.technologies) do
  total = total + 1
  if t.researched then n = n + 1; done[#done + 1] = name end
end
table.sort(done)
local cur = F.current_research
local queue = {}
for _, t in ipairs(F.research_queue) do queue[#queue + 1] = t.name end
local labs = {}
for _, e in pairs(S.find_entities_filtered{type = "lab", force = F}) do
  local s = status_name[e.status] or tostring(e.status)
  labs[s] = (labs[s] or 0) + 1
end
-- science packs are whatever any lab prototype accepts (at runtime `prototypes.item[x].type`
-- reads "item" for them, VERIFY §22)
local st = F.get_item_production_statistics(S)
local packs = {}
for _, lab in pairs(prototypes.get_entity_filtered{{filter = "type", type = "lab"}}) do
  for _, name in ipairs(lab.lab_inputs or {}) do
    packs[name] = {produced = st.get_input_count(name), consumed = st.get_output_count(name)}
  end
end
return {
  tick = game.tick,
  researched = n,
  technologies = total,
  researched_names = ARGS.names and done or nil,
  current = cur and cur.name or nil,
  progress = cur and F.research_progress or nil,
  queue = queue,
  labs = labs,
  packs = packs,
}
