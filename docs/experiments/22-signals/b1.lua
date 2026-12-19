local rp = S.create_entity{name="roboport", position={20,0}, force=F}
local ch = S.create_entity{name="steel-chest", position={16.5,0.5}, force=F}
local ins = S.create_entity{name="inserter", position={17.5,0.5}, direction=defines.direction.west, force=F}
local pole = S.create_entity{name="medium-electric-pole", position={17.5,-0.5}, force=F}
local eei = S.create_entity{name="electric-energy-interface", position={17,-3}, force=F}
ch.insert{name="construction-robot", count=30}
local rcb = rp.get_or_create_control_behavior()
rcb.read_robot_stats = true
local icb = ins.get_or_create_control_behavior()
icb.circuit_enable_disable = true
icb.circuit_condition = {first_signal=rcb.total_construction_output_signal, comparator="<", constant=10}
local R = defines.wire_connector_id.circuit_red
local ok = rp.get_wire_connector(R, true).connect_to(ins.get_wire_connector(R, true))
storage.b = {rp=rp, ch=ch, ins=ins}
rcon.print(helpers.table_to_json({ok=ok, drop=ins.drop_target and ins.drop_target.name, pick=ins.pickup_target and ins.pickup_target.name,
  sigs={rcb.available_logistic_output_signal, rcb.total_logistic_output_signal, rcb.available_construction_output_signal, rcb.total_construction_output_signal},
  read_logistics=rcb.read_items_mode}))
