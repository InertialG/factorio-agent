-- map: every entity and resource tile in ARGS.area (default {{-160,-160},{160,160}}) for a
-- picture: entities as {type, name, x0, y0, x1, y1} (their bounding box), resources as
-- {name, x, y}, water tiles as {x, y}. Used by scripts/render_map.py.
local A = ARGS.area or {{-160, -160}, {160, 160}}
-- on this throwaway instance only: generate what the area covers, or ore and water out
-- there are missing from the picture
local cx, cy = (A[1][1] + A[2][1]) / 2, (A[1][2] + A[2][2]) / 2
local r = math.max(A[2][1] - A[1][1], A[2][2] - A[1][2]) / 2
S.request_to_generate_chunks({cx, cy}, math.ceil(r / 32) + 1)
S.force_generate_chunk_requests()
local ents = {}
for _, e in pairs(S.find_entities_filtered{area = A}) do
  if e.type ~= "resource" and e.type ~= "fish" then
    local b = e.bounding_box
    ents[#ents + 1] = {e.type, e.name, b.left_top.x, b.left_top.y, b.right_bottom.x, b.right_bottom.y}
  end
end
local res = {}
for _, e in pairs(S.find_entities_filtered{area = A, type = "resource"}) do
  res[#res + 1] = {e.name, e.position.x, e.position.y}
end
local water = {}
for _, t in pairs(S.find_tiles_filtered{area = A, collision_mask = "water_tile"}) do
  water[#water + 1] = {t.position.x, t.position.y}
end
return {area = A, entities = ents, resources = res, water = water}
