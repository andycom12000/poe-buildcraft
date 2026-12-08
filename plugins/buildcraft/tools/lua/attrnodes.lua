-- run from PoB src dir: luajit _attrnodes.lua <builds_dir> <file>
-- Lists allocated +10 attribute small nodes (candidates for tattoos), attributes vs requirements, and resist totals.
local buildsDir, file = arg[1], arg[2]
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
local by = { Strength = {}, Dexterity = {}, Intelligence = {} }
for id, node in pairs(spec.allocNodes) do
  if by[node.dn] and node.type == "Normal" and id < 65536 then table.insert(by[node.dn], id) end
end
for k, v in pairs(by) do
  table.sort(v)
  print("ATTR " .. k .. " count=" .. #v .. " ids=" .. table.concat(v, " "))
end
local o = build.calcsTab.mainOutput
print(string.format("STATS str=%d/%d dex=%d/%d int=%d/%d life=%d", o.Str, o.ReqStr, o.Dex, o.ReqDex, o.Int, o.ReqInt, o.Life))
for _, e in ipairs({ "Fire", "Cold", "Lightning", "Chaos" }) do
  print(string.format("RES %s total=%d max=%d over=%d missing=%d", e, o[e .. "ResistTotal"] or -999, o[e .. "ResistMax"] or o[e .. "Resist"] or -1, o[e .. "ResistOverCap"] or 0, o["Missing" .. e .. "Resist"] or 0))
end
