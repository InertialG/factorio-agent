local s = storage.g
local inv = game.create_inventory(1); local st = inv[1]; st.set_stack{name='blueprint'}
st.create_blueprint{surface=S, force=F, area={{14,16},{34,23}}}
rcon.print(helpers.table_to_json({tick=game.tick, provider=s.pp.get_item_count("iron-plate"), src=s.src.get_item_count("iron-plate"), limit=s.stop.trains_limit, ins=s.ins.status, disabled=defines.entity_status.disabled_by_control_behavior}))
rcon.print(st.export_stack()); inv.destroy()
