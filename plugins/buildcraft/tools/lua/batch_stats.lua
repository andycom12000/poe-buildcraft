-- run with the PoB src dir as working directory: luajit batch_stats.lua <builds_dir> <file1> <file2> ...
-- A file is an absolute path or a name relative to <builds_dir>.
-- Prints one "STAT <tag> key=value ..." line and one "WARCRY <tag> ..." line per build file.
-- Differences from a bare loadBuildFromXML loop:
--   * timeless jewels work (NewFileSearch override below),
--   * a file saved with level on Auto is recalculated at the level its passive points imply,
--   * a build that hits itself (Echoes of Creation) is measured a second time with endurance
--     charges switched off: selfHitOff / spdOff / leechOff / endOff are that worst case.
local buildsDir = arg[1]
local files = {}
for i = 2, #arg do files[#files+1] = arg[i] end
arg = {}
local function runfile(path)
  local fh = assert(io.open(path, "rb")); local src = fh:read("*a"); fh:close()
  if src:sub(1, 1) == "#" then src = "--" .. src end
  return assert(loadstring(src, "@" .. path))()
end
dofile = runfile
runfile("HeadlessWrapper.lua")
-- The headless engine has no zlib Inflate, so timeless jewel tables must come from a prepared .bin
-- (made with Python: zlib.decompress of the .zip / joined .zip.partN). Report such a .bin as up to date.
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
local function n(x) return x and string.format("%.0f", x) or "nil" end
local function f2(x) return x and string.format("%.2f", x) or "nil" end
local function over(o, e)
  local miss = o["Missing" .. e .. "Resist"] or 0
  if miss > 0 then return n(-miss) end
  return n(o[e .. "ResistOverCap"] or 0)
end
local function recalc()
  build.buildFlag = true
  runCallback("OnFrame")
end
for _, f in ipairs(files) do
  local isAbs = f:match("^%a:[/\\]") or f:match("^[/\\]")
  local fh = assert(io.open(isAbs and f or (buildsDir .. "/" .. f), "rb"))
  local xml = fh:read("*a"); fh:close()
  loadBuildFromXML(xml, f)
  local auto = build.characterLevelAutoMode
  if auto then
    -- The first frame calculates at the stored level and only then sets the level from the
    -- allocated points; a second frame is needed for the numbers to use it.
    recalc()
  end
  local o = build.calcsTab.mainOutput
  local env = build.calcsTab.mainEnv
  local skillName = env and env.player and env.player.mainSkill and env.player.mainSkill.activeEffect and env.player.mainSkill.activeEffect.grantedEffect.name or "?"
  local shown = isAbs and f:match("([^/\\]+)$") or f
  local tag = shown:gsub("^_tmp_m_", ""):gsub("%.xml$", "")
  local stat = string.format("STAT %s skill=%s level=%s autoLevel=%s comb=%s hit=%s ehp=%s physMax=%s fireMax=%s coldMax=%s chaosMax=%s life=%s lifeUnres=%s arm=%s fireOver=%s coldOver=%s lightOver=%s chaosRes=%s chaosCap=%s manaUnres=%s manaCost=%s str=%s reqStr=%s dex=%s reqDex=%s int=%s reqInt=%s spd=%s end=%s endMax=%s rage=%s maxRage=%s cries=%s selfHit=%s leech=%s",
    tag, (skillName:gsub("%s", "_")), tostring(build.characterLevel), tostring(auto),
    n(o.CombinedDPS), n(o.TotalDPS), n(o.TotalEHP), n(o.PhysicalMaximumHitTaken), n(o.FireMaximumHitTaken), n(o.ColdMaximumHitTaken), n(o.ChaosMaximumHitTaken),
    n(o.Life), n(o.LifeUnreserved), n(o.Armour), over(o, "Fire"), over(o, "Cold"), over(o, "Lightning"), n(o.ChaosResist), n((o.ChaosResist or 0) + (o.MissingChaosResist or 0)),
    n(o.ManaUnreserved), n(o.ManaCost), n(o.Str), n(o.ReqStr), n(o.Dex), n(o.ReqDex), n(o.Int), n(o.ReqInt), f2(o.Speed or 0),
    n(o.EnduranceCharges), n(o.EnduranceChargesMax), n(o.Rage), n(o.MaximumRage), n(o.GlobalWarcryUptimeRatio), n(o.SelfHitDamage), n(o.LifeLeechGainRate))
  -- life regeneration minus every degeneration PoB knows of (Rite of Ruin, Blood Rage): what leech has to cover besides the self-damage
  stat = stat .. string.format(" netRegen=%s", n(o.NetLifeRegen or o.LifeRegenRecovery))
  local warcry = string.format("WARCRY %s exertHitEffect=%s seis=%s intim=%s infer=%s rally=%s battlemage=%s intimCD=%s infernalCD=%s battlemageCD=%s seismicCD=%s rallyCD=%s exertsIntim=%s exertsInfernal=%s exertsBattlemage=%s exertsSeismic=%s exertsRally=%s impaleDPS=%s bleedDPS=%s physDR=%s lifeRegen=%s",
    tag, f2(o.ExertedAttackHitEffect), n(o.SeismicUpTimeRatio), n(o.IntimidatingUpTimeRatio), n(o.InfernalUpTimeRatio), n(o.RallyingUpTimeRatio), n(o.BattlemageUpTimeRatio),
    f2(o.IntimidatingCryCooldown), f2(o.InfernalCryCooldown), f2(o.BattleMageCryCooldown), f2(o.SeismicCryCooldown), f2(o.RallyingCryCooldown),
    n(o.IntimidatingExertsCount), n(o.InfernalExertsCount), n(o.BattleMageExertsCount), n(o.SeismicExertsCount), n(o.RallyingExertsCount),
    n(o.ImpaleDPS), n(o.BleedDPS), n(o.PhysicalDamageReduction), n(o.LifeRegenRecovery))
  -- pressed warcries: cast time each, and what the build has left to reserve
  warcry = warcry .. string.format(" rallyCast=%s seismicCast=%s infernalCast=%s intimCast=%s battlemageCast=%s mana=%s manaResPct=%s lifeResPct=%s allies=%s leechCapPct=%s leechUncapped=%s",
    f2(o.RallyingCryCastTime), f2(o.SeismicCryCastTime), f2(o.InfernalCryCastTime), f2(o.IntimidatingCryCastTime), f2(o.BattleMageCryCastTime),
    n(o.Mana), n(o.ManaReservedPercent), n(o.LifeReservedPercent), n(build.configTab.input.multiplierNearbyAlly), n(o.MaxLifeLeechRatePercent),
    n((o.LifeLeechInstances or 0) * (o.LifeLeechInstanceRate or 0)))
  local worst = ""
  if (o.SelfHitDamage or 0) > 0 and (o.EnduranceCharges or 0) > 0 then
    build.configTab.input.useEnduranceCharges = false
    build.configTab:BuildModList()
    recalc()
    local w = build.calcsTab.mainOutput
    worst = string.format(" selfHitOff=%s spdOff=%s leechOff=%s endOff=%s netRegenOff=%s", n(w.SelfHitDamage), f2(w.Speed or 0), n(w.LifeLeechGainRate), n(w.EnduranceCharges), n(w.NetLifeRegen or w.LifeRegenRecovery))
  end
  io.stdout:write(stat .. worst .. "\n")
  io.stdout:write(warcry .. "\n")
end
