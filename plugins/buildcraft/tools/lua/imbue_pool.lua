-- run with the PoB src dir as working directory: luajit imbue_pool.lua <build.xml (absolute path)>
-- Lists the support effects a Soul Core could imbue onto the build's main skill, by the rule PoB's own imbued
-- dropdown uses (GemSelectControl: non-exceptional supports that grant no active skill and can support the gem's
-- own skill types). One line per support: "POOL <attribute> <imbuedOnly 0/1> <name>".
local file = arg[1]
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
local fh = assert(io.open(file, "rb"))
local xml = fh:read("*a"); fh:close()
loadBuildFromXML(xml, file)
build.buildFlag = true
runCallback("OnFrame")
local skill = build.calcsTab.mainEnv.player.mainSkill
print("MAIN " .. skill.activeEffect.grantedEffect.name)
local out = {}
for gemId, g in pairs(build.data.gems) do
  local ge = g.grantedEffect
  local legacyAwakened = ge.legacy and ge.plusVersionOf
  if ge.support and not ge.hideFromGemList and not g.tagString:match("Exceptional") and not legacyAwakened
     and (not g.secondaryGrantedEffect or g.secondaryGrantedEffect.support)
     and calcLib.canGrantedEffectSupportActiveSkill(ge, skill, true) then
    local attr = g.tags.strength and "str" or g.tags.dexterity and "dex" or g.tags.intelligence and "int" or "none"
    out[#out + 1] = string.format("POOL %s %d %s", attr, ge.imbuedOnly and 1 or 0, g.name)
  end
end
table.sort(out)
for _, l in ipairs(out) do print(l) end
