local s = storage.b
local net = s.rp.logistic_network
local sg = s.rp.get_signals(defines.wire_connector_id.circuit_red)
rcon.print(helpers.table_to_json({tick=game.tick, chest=s.ch.get_item_count("construction-robot"), net_total=net and net.all_construction_robots, net_avail=net and net.available_construction_robots, signals=sg, ins=s.ins.status}))
local a = {{-3,-4},{8,5}}
local inv = game.create_inventory(1); local st = inv[1]; st.set_stack{name='blueprint'}
st.create_blueprint{surface=S, force=F, area=a}
rcon.print(helpers.json_to_table and st.export_stack()); 
st.create_blueprint{surface=S, force=F, area={{14,-5},{24,4}}}
rcon.print(st.export_stack()); inv.destroy()
