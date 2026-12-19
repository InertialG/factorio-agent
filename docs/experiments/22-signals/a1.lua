local a = S.create_entity{name="storage-tank", position={0.5,0.5}, force=F}
local b = S.create_entity{name="storage-tank", position={5.5,2.5}, force=F}
local p = S.create_entity{name="pump", position={3,1.5}, direction=defines.direction.east, force=F}
local pole = S.create_entity{name="medium-electric-pole", position={3.5,-0.5}, force=F}
local eei = S.create_entity{name="electric-energy-interface", position={3,-2}, force=F}
a.insert_fluid{name="light-oil", amount=10000}
local cb = p.get_or_create_control_behavior()
cb.circuit_enable_disable = true
cb.circuit_condition = {first_signal={type="fluid", name="light-oil"}, comparator=">", constant=5000}
local R = defines.wire_connector_id.circuit_red
local ok = a.get_wire_connector(R, true).connect_to(p.get_wire_connector(R, true))
storage.sig = {a=a, b=b, p=p}
rcon.print(helpers.table_to_json({ok=ok, a=a.get_fluid_count("light-oil"), cond=cb.circuit_condition, st=p.status}))
