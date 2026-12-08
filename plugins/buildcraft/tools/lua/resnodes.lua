-- run from PoB src dir: luajit _resnodes.lua <builds_dir> <file> [maxDist]
-- Unallocated passives with resistance stats within maxDist points of the current tree.
local buildsDir, file, maxDist = arg[1], arg[2], tonumber(arg[3] or "4")
arg = {}
local function runfile(path)
  local fh = assert(io.open(path, "rb")); local src = fh:read("*a"); fh:close()
  if src:sub(1, 1) == "#" then src = "--" .. src end
  return assert(loadstring(src, "@" .. path))()
end
dofile = runfile
runfile("HeadlessWrapper.lua")
require("bc_headless")
local fh = io.open(buildsDir .. "/" .. file, "rb")
local xml = fh:read("*a"); fh:close()
loadBuildFromXML(xml, file)
local spec = build.spec
local rows = {}
for id, node in pairs(spec.nodes) do
  if not node.alloc and not node.ascendancyName and id < 65536 and node.pathDist and node.pathDist <= maxDist and node.sd then
    local sd = table.concat(node.sd, " / ")
    if sd:find("Resistance") then
      local path = {}
      for _, p in ipairs(node.path or {}) do path[#path + 1] = (p.dn or "?") .. "#" .. tostring(p.id) end
      rows[#rows + 1] = string.format("%d | %s (%s) | %s | path: %s", node.pathDist, node.dn, node.type, sd, table.concat(path, " <- "))
    end
  end
end
table.sort(rows)
for _, r in ipairs(rows) do print("RN " .. r) end
