-- run from PoB src dir: luajit _nodedist.lua <builds_dir> <file> <nodeName> [nodeName...]
-- Prints, for each named notable/keystone, whether it is allocated and the shortest path from the current tree.
local buildsDir, file = arg[1], arg[2]
local wanted = {}
for i = 3, #arg do wanted[#wanted + 1] = arg[i] end
arg = {}
local function runfile(path)
  local fh = assert(io.open(path, "rb")); local src = fh:read("*a"); fh:close()
  if src:sub(1, 1) == "#" then src = "--" .. src end
  return assert(loadstring(src, "@" .. path))()
end
dofile = runfile
runfile("HeadlessWrapper.lua")
function NewFileSearch(path)
  if path:match("%.bin$") then
    local f = io.open(path, "rb")
    if f then
      local size = f:seek("end")
      f:close()
      if size > 0 then
        return { GetFileName = function() return path end, GetFileModifiedTime = function() return 2e9 end }
      end
    end
  end
  return nil
end
local fh = io.open(buildsDir .. "/" .. file, "rb")
local xml = fh:read("*a"); fh:close()
loadBuildFromXML(xml, file)
local spec = build.spec
local n = 0
for _ in pairs(spec.allocNodes) do n = n + 1 end
print("FILE " .. file .. " allocated=" .. n .. " level=" .. tostring(build.characterLevel))
for _, name in ipairs(wanted) do
  local found = false
  for id, node in pairs(spec.nodes) do
    if node.dn == name and not node.ascendancyName and id < 65536 and (node.type == "Notable" or node.type == "Keystone") then
      found = true
      local path = {}
      if node.path then
        for _, p in ipairs(node.path) do path[#path + 1] = (p.dn or "?") .. "#" .. tostring(p.id) .. (p.alloc and "*" or "") end
      end
      print(string.format("NODE %s id=%d alloc=%s pathDist=%s sd=[%s] path=%s", name, id, tostring(node.alloc), tostring(node.pathDist), table.concat(node.sd or {}, " / "), table.concat(path, " <- ")))
    end
  end
  if not found then print("NODE " .. name .. " not found") end
end
