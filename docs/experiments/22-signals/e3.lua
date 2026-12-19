local X = ARG_X
local r = S.create_entity{name="straight-rail", position={X,41}, direction=defines.direction.north, force=F}
local moves = string.rep("S", 19) .. "LLLL" .. string.rep("S", 6) .. "LLLL" .. string.rep("S", 20) .. "LLLL" .. string.rep("S", 6) .. "LLLL"
local sig = {}
if ARG_SIG then for _, i in ipairs{3, 12, 19, 26, 37, 46, 53, 60} do sig[i] = true end end
local re, ends, sigs = walk(r, moves, sig)
-- west side x: where the southbound straight runs
local wx = ends[40].position.x
local a = S.create_entity{name="train-stop", position={X+2, 13}, direction=defines.direction.north, force=F}
local b = S.create_entity{name="train-stop", position={wx-2, 29}, direction=defines.direction.south, force=F}
a.backer_name = "A" .. X; b.backer_name = "B" .. X
if ARG_LIMIT then a.trains_limit = 1; b.trains_limit = 1 end
local t1 = train(X, 31, defines.direction.north, {"locomotive", "cargo-wagon"}, {"A"..X, "B"..X}, 300)
local t2 = train(wx, 11, defines.direction.south, {"locomotive", "cargo-wagon"}, {"A"..X, "B"..X}, 300)
storage["loop"..X] = {t1=t1, t2=t2, a=a, b=b}
local ss = {}
for _, s in ipairs(sigs) do ss[#ss+1] = s and {s.position.x, s.position.y, s.direction} or false end
rcon.print(helpers.table_to_json({closed=same(re.location, r.get_rail_end(defines.rail_direction.back).location) or re.location, back=r.get_rail_end(defines.rail_direction.back).location, wx=wx, sigs=ss, a=a.connected_rail ~= nil, b=b.connected_rail ~= nil}))
