-- per rig: labs working now, packs consumed so far (the force's own statistics); keeps
-- the research from finishing
local W = defines.entity_status.working
local out = {tick=game.tick, rigs={}}
for name, r in pairs(storage.rigs) do
  local f = game.forces[name]
  if not f.current_research then
    f.technologies[r.tech].researched = false; f.add_research(r.tech)
    out.requeued = (out.requeued or 0) + 1
  elseif f.research_progress > 0.2 then f.research_progress = 0.01 end
  local n = 0
  for _, l in pairs(S.find_entities_filtered{type="lab", force=f, area=r.area}) do if l.status == W then n = n + 1 end end
  out.rigs[name] = {working=n, used=f.get_item_production_statistics(S).get_output_count(r.pack)}
end
rcon.print(helpers.table_to_json(out))
