-- G: an inserter gated by the logistic network's content, no wire: iron plates into a
-- passive provider while the network holds < 40
local rp = S.create_entity{name="roboport", position={20,20}, force=F}
local src = S.create_entity{name="steel-chest", position={15.5,20.5}, force=F}
local ins = S.create_entity{name="inserter", position={16.5,20.5}, direction=defines.direction.west, force=F}
local pp = S.create_entity{name="passive-provider-chest", position={17.5,20.5}, force=F}
S.create_entity{name="medium-electric-pole", position={16.5,19.5}, force=F}
S.create_entity{name="electric-energy-interface", position={16,17}, force=F}
src.insert{name="iron-plate", count=200}
local cb = ins.get_or_create_control_behavior()
cb.connect_to_logistic_network = true
cb.logistic_condition = {first_signal={type="item", name="iron-plate"}, comparator="<", constant=40}
-- H: a stop whose train limit is set by a chest's content over a wire
local stop = S.create_entity{name="train-stop", position={30.5,20.5}, direction=defines.direction.north, force=F}
local ch = S.create_entity{name="steel-chest", position={32.5,20.5}, force=F}
ch.insert{name="iron-ore", count=3}
local scb = stop.get_or_create_control_behavior()
scb.set_trains_limit = true
scb.trains_limit_signal = {type="item", name="iron-ore"}
scb.read_trains_count = true
local R = defines.wire_connector_id.circuit_red
local ok = stop.get_wire_connector(R, true).connect_to(ch.get_wire_connector(R, true))
storage.g = {pp=pp, src=src, stop=stop, ins=ins}
rcon.print(helpers.table_to_json({ok=ok}))
