-- One rig: an N x N block of labs at pitch 4 (one gap tile between labs), inserters in
-- the gaps, infinity chests (a fixture: stands for the perimeter belts) on the edges.
-- variant "two-way": each gap carries one inserter each way, packs enter on all four
-- edges; "one-way": K inserters per gap, all flowing east / south, packs enter on the
-- west and north edges. Each pack type enters on ONE edge only (round-robin): the
-- worst case, it has to cross the whole block. Own force per rig: own research.
local A = ARG
local f = game.forces[A.force] or game.create_force(A.force)
local function pre(t)
  for _, p in pairs(t.prerequisites) do if not p.researched then pre(p); p.researched = true end end
end
pre(f.technologies[A.tech]); f.add_research(A.tech)
f.laboratory_speed_modifier = A.mod
local N, ox, oy, INS = A.N, A.ox, A.oy, A.inserter
local function mk(name, x, y, dir)
  local e = S.create_entity{name=name, position={x, y}, direction=dir, force=f}
  if not e then error(name .. " not placed at " .. x .. "," .. y) end
  return e
end
local D = defines.direction
for i = 0, N - 1 do for j = 0, N - 1 do mk("lab", ox + 4*i + 1.5, oy + 4*j + 1.5) end end
for i = 0, N do for j = 0, N do mk("medium-electric-pole", ox + 4*i - 0.5, oy + 4*j - 0.5) end end
mk("medium-electric-pole", ox - 3.5, oy - 3.5)
local eei = mk("electric-energy-interface", ox - 5, oy - 5)
eei.power_production = 1e9; eei.electric_buffer_size = 1e10
local two = A.variant == "two-way"
local n_ins = 0
-- interior gaps
for j = 0, N - 1 do for i = 0, N - 2 do
  if two then
    mk(INS, ox + 4*i + 3.5, oy + 4*j + 0.5, D.west); mk(INS, ox + 4*i + 3.5, oy + 4*j + 1.5, D.east)
    mk(INS, ox + 4*j + 0.5, oy + 4*i + 3.5, D.north); mk(INS, ox + 4*j + 1.5, oy + 4*i + 3.5, D.south)
    n_ins = n_ins + 4
  else
    for s = 0, A.k - 1 do
      mk(INS, ox + 4*i + 3.5, oy + 4*j + s + 0.5, D.west); mk(INS, ox + 4*j + s + 0.5, oy + 4*i + 3.5, D.north)
      n_ins = n_ins + 2
    end
  end
end end
-- edges: the pack types split round-robin over the edges in use
local edges = two and {"W", "N", "E", "S"} or {"W", "N"}
local types = {}
for _, e in ipairs(edges) do types[e] = {} end
for q, p in ipairs(A.packs) do local e = edges[(q - 1) % #edges + 1]; types[e][#types[e] + 1] = p end
local function chest(x, y, ps)
  local c = mk("infinity-chest", x, y)
  local fl = {}
  for q, p in ipairs(ps) do fl[q] = {index=q, name=p, count=50, mode="at-least"} end
  c.infinity_container_filters = fl
end
local far = 4*N - 1
for j = 0, N - 1 do for s = 0, A.ke - 1 do
  local c = 4*j + s + 0.5
  if #types.W > 0 then mk(INS, ox - 0.5, oy + c, D.west); chest(ox - 1.5, oy + c, types.W); n_ins = n_ins + 1 end
  if #types.N > 0 then mk(INS, ox + c, oy - 0.5, D.north); chest(ox + c, oy - 1.5, types.N); n_ins = n_ins + 1 end
  if two and #types.E > 0 then mk(INS, ox + far + 0.5, oy + c, D.east); chest(ox + far + 1.5, oy + c, types.E); n_ins = n_ins + 1 end
  if two and #types.S > 0 then mk(INS, ox + c, oy + far + 0.5, D.south); chest(ox + c, oy + far + 1.5, types.S); n_ins = n_ins + 1 end
end end
storage.rigs = storage.rigs or {}
storage.rigs[A.force] = {area={{ox - 1, oy - 1}, {ox + 4*N, oy + 4*N}}, pack=A.packs[1], tech=A.tech}
rcon.print(helpers.table_to_json({force=A.force, inserters=n_ins, types=types}))
