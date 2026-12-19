local s = storage.sig
local sig = s.p.get_signal({type="fluid", name="light-oil"}, defines.wire_connector_id.circuit_red)
local names = {} for k, v in pairs(defines.entity_status) do if v == s.p.status then names[#names+1]=k end end
rcon.print(helpers.table_to_json({tick=game.tick, a=s.a.get_fluid_count("light-oil"), b=s.b.get_fluid_count("light-oil"), sig=sig, status=names}))
