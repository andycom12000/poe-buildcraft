-- run from PoB src dir: luajit _leafcost.lua <builds_dir> <file>
-- For every allocated leaf passive (nothing but a mastery depends on it), reload the build without it and print what is lost.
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
local function snap()
  local o = build.calcsTab.mainOutput
  return { comb = o.CombinedDPS, hit = o.TotalDPS, ehp = o.TotalEHP, life = o.Life, phys = o.PhysicalMaximumHitTaken,
    f = (o.FireResistOverCap or 0) - (o.MissingFireResist or 0), c = (o.ColdResistOverCap or 0) - (o.MissingColdResist or 0),
    l = (o.LightningResistOverCap or 0) - (o.MissingLightningResist or 0), ch = (o.ChaosResistOverCap or 0) - (o.MissingChaosResist or 0),
    str = o.Str, dex = o.Dex, int = o.Int, reqDex = o.ReqDex, reqInt = o.ReqInt, mana = o.ManaUnreserved, cost = o.ManaCost,
    self = o.SelfHitDamage or 0, leech = o.LifeLeechGainRate or 0, spd = o.Speed or 0 }
end
loadBuildFromXML(xml, file)
local base = snap()
print(string.format("BASE level=%s comb=%.0f hit=%.0f ehp=%.0f life=%.0f res F%+d C%+d L%+d Ch%+d str=%d dex=%d/%d int=%d/%d",
  tostring(build.characterLevel), base.comb, base.hit, base.ehp, base.life, base.f, base.c, base.l, base.ch, base.str, base.dex, base.reqDex, base.int, base.reqInt))
local cands = {}
for id, node in pairs(build.spec.allocNodes) do
  if not node.ascendancyName and node.type ~= "ClassStart" and node.type ~= "AscendClassStart" and node.type ~= "Mastery" and id < 65536 then
    local deps, mast = 0, {}
    for _, d in ipairs(node.depends or {}) do
      if d ~= node then
        if d.type == "Mastery" then mast[#mast + 1] = d.id else deps = deps + 1 end
      end
    end
    if deps == 0 then
      cands[#cands + 1] = { id = id, dn = node.dn, type = node.type, mast = mast, sd = table.concat(node.sd or {}, " / ") }
    end
  end
end
local nodesAttr = xml:match('<Spec[^>]-nodes="([^"]*)"')
local rows = {}
for _, c in ipairs(cands) do
  local drop = { [tostring(c.id)] = true }
  for _, m in ipairs(c.mast) do drop[tostring(m)] = true end
  local keep = {}
  for idStr in nodesAttr:gmatch("[^,]+") do
    if not drop[idStr] then keep[#keep + 1] = idStr end
  end
  local x = xml:gsub('(<Spec[^>]-nodes=")[^"]*(")', function(a, b) return a .. table.concat(keep, ",") .. b end, 1)
  for _, m in ipairs(c.mast) do x = x:gsub("{" .. m .. ",%d+},?", "", 1) end
  loadBuildFromXML(x, file)
  local s = snap()
  rows[#rows + 1] = { loss = (1 - s.comb / base.comb) * 100 + (1 - s.ehp / base.ehp) * 100,
    text = string.format("%-26s #%-6d %-8s comb %+6.2f%% hit %+6.2f%% ehp %+6.2f%% life %+5.0f res F%+d C%+d L%+d Ch%+d dex %d int %d mana %d/%d self/s %d leech %d%s | %s",
      c.dn, c.id, c.type, (s.comb / base.comb - 1) * 100, (s.hit / base.hit - 1) * 100, (s.ehp / base.ehp - 1) * 100, s.life - base.life,
      s.f - base.f, s.c - base.c, s.l - base.l, s.ch - base.ch, s.dex, s.int, s.mana, s.cost, s.self * s.spd, s.leech,
      #c.mast > 0 and " (+mastery)" or "", c.sd:sub(1, 100)) }
end
table.sort(rows, function(a, b) return a.loss < b.loss end)
for _, r in ipairs(rows) do print("LEAF " .. r.text) end
loadBuildFromXML(xml, file)
local back = snap()
print(string.format("CHECK reloaded comb=%.0f ehp=%.0f (base %.0f %.0f)", back.comb, back.ehp, base.comb, base.ehp))
