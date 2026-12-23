-- poe2opt worker: holds one PoB2 build in memory and answers commands, one JSON object per line.
-- Run with the engine's src folder as the working directory:  luajit opt_worker.lua
-- Every answer is one stdout line starting with "@@J " (PoB prints its own lines to stdout while loading).
--
-- Environment
--   POE2OPT_OVERLAY  optional folder searched before the engine for required modules, so a Modules/CalcPerform.lua
--                    there replaces the engine's (A/B runs against another version of one module)
--
-- Commands (field "cmd")
--   load   {path}                         load a single-loadout build file; answers the build summary
--   tree   {}                             every passive node: id, type, name, stats, links, flags
--   eval   {add, remove, gems, groups, ehp, accel, extra, config, scenes, ailments, upkeep}
--          add     [[id, mode, attr], ...]  mode 0 shared, 1/2/3 weapon set; attr "Strength"/"Dexterity"/
--                                         "Intelligence" for an attribute node, or null
--          remove  [id, ...]               allocated nodes to drop (a node whose mode or attribute changes is in
--                                         both lists)
--          gems    [[group, slot, key], ...] the support at gemList[slot] of a socket group becomes data.gems[key]
--                                         (null: disabled), for this call only (gems.py)
--          groups  [socket group index, ...] one fast calculation per group (the DPS skills)
--          ehp     compute EHP in the first group's calculation
--          accel   null, or a table of PoB accelerate flags
--          reset   start a new calculator first (accelerated calls otherwise reuse the previous call's environment)
--          extra   [field, ...] more fields of the first group's output, answered as `extra` (a floor of a limits
--                  file, objective.Limits); an unlimited one (Chaos Inoculation's chaos hit) is answered as 1e6
--          config  {var: value} config inputs for every calculation of this call in place of the build's (false: off)
--          scenes  [{var: value}, ...] the groups once more per entry, with these on top of `config` and without EHP,
--                  answered as `scenes` [{groups}, ...] (uptime.py: the enemy not shocked, frozen, ...)
--          ailments [socket group index, ...] what each skill inflicts and how often it hits, under `config`,
--                  answered as `ailments` in the same order (uptime.py)
--          upkeep  [{group, curse, always}, ...] how long each of these skills lasts and what casting it takes, under
--                  `config`, answered as `upkeep` in the same order; when a curse ends before its cooldown does (or
--                  with always), the groups once more with that socket group off, answered as `without` {groups}
--          model   answered as it came: what the objective needs to weigh the scenes (uptime.py)
--   gems   {groups}                       the socket groups and their gems; for the groups asked, every support
--                                         PoB lets support one of their active skills, with its stats no stat map knows
--                                         and the build's config inputs that only it reads
--   full   {groups, ailments, upkeep}     the GUI's own full calculation of the loaded build, once per group; ailments
--                                         and upkeep as in eval, from the same calculation
--   reload {path, groups, ...}            load, then full: one round trip for a fidelity check
--   check  {}                             PoB's own view of the loaded tree: point counts, nodes it cannot reach
--   keys   {group, pattern}               output fields whose name matches a Lua pattern (exploration)
--   quit   {}
local OVERLAY = os.getenv("POE2OPT_OVERLAY")
-- A git checkout keeps the runtime in ../runtime; a portable install keeps it next to the scripts.
package.path = ((OVERLAY and OVERLAY ~= "") and (OVERLAY .. "/?.lua;") or "")
	.. "../runtime/lua/?.lua;../runtime/lua/?/init.lua;lua/?.lua;lua/?/init.lua;" .. package.path
package.cpath = "../runtime/?.dll;?.dll;" .. package.cpath

local function runfile(path)
	local h = assert(io.open(path, "rb"))
	local s = h:read("*a")
	h:close()
	if s:sub(1, 1) == "#" then s = "--" .. s end
	return assert(loadstring(s, "@" .. path))()
end
dofile = runfile
runfile("HeadlessWrapper.lua")
-- A git checkout runs in dev mode, which saves the build it leaves when another one is loaded.
__mainObject__.main.disableDevAutoSave = true

local json = require("dkjson")
local stdout = io.stdout

local function answer(t)
	stdout:write("@@J ", json.encode(t), "\n")
	stdout:flush()
end

local function readFile(path)
	local h = assert(io.open(path, "rb"))
	local s = h:read("*a")
	h:close()
	return s
end

local calcFunc
local variants = { }      -- [id][attr] = a stand-alone copy of an attribute node with that attribute chosen

local OUT_FIELDS = {
	"CombinedDPS", "TotalDPS", "TotalDot", "IgniteDPS", "TotalEHP", "Life", "LifeUnreserved", "EnergyShield", "Mana",
	"ManaUnreserved", "ManaRegenRecovery", "ManaPerSecondCost", "ManaCost", "LifeRegenRecovery", "LifePerSecondCost",
	"Spirit", "SpiritUnreserved",
	"Str", "Dex", "Int", "ReqStr", "ReqDex", "ReqInt", "FireResist", "ColdResist", "LightningResist", "ChaosResist",
	"Armour", "Evasion", "Speed", "HitChance", "CritChance", "Duration",
	-- read by no objective or constraint: reports show what a search gave up for free
	"StunThreshold", "AilmentThreshold", "EffectiveMovementSpeedMod", "BlockChance", "SpellBlockChance", "EvadeChance",
	"DeflectChance",
}

-- Calculation levels for eval (cmd.calc), each keeping the environment so the main skill can be read too:
--   plain   the steps the calculator from calcs.getMiscCalculator takes without fastCalcOptions and Full DPS
--   cached  plain, but starting from the player, enemy and minion DBs of the loaded build (base stats, config),
--           as calcFullDPS and the accelerated calculator do
--   reuse   cached, rebuilding the previous call's environment in place
--   req     reuse, with the accelerate flags requirementsItems and requirementsGems from the second call on
-- Only levels that poe2opt/fidelity.py measures exact may be used for search.
local baseDBs                 -- { player, enemy, minion } DBs of the loaded build, made on first use
local reuseEnv                -- the environment the reuse levels rebuild

local configs = { }           -- config inputs changed for a calculation -> their mod lists (configFor)

local function resetCalc()
	baseDBs, reuseEnv, configs = nil, nil, { }
end

local function calcEnv(override, skipEHP, level)
	local calcs = build.calcsTab.calcs
	local spec
	if level and level ~= "plain" then
		if not baseDBs then
			local _, p, e, m = calcs.initEnv(build, "CALCULATOR")
			baseDBs = { p, e, m }
		end
		spec = { cachedPlayerDB = baseDBs[1], cachedEnemyDB = baseDBs[2], cachedMinionDB = baseDBs[3] }
		if level == "reuse" or level == "req" then
			spec.env = reuseEnv
			if reuseEnv and level == "req" then
				spec.accelerate = { requirementsItems = true, requirementsGems = true }
			end
		elseif level ~= "cached" then
			error("unknown calc level " .. tostring(level), 0)
		end
	end
	local env = calcs.initEnv(build, "CALCULATOR", override, spec)
	if level == "reuse" or level == "req" then
		reuseEnv = env
		env.override = override
	end
	env.triggerSourceCache = { }
	calcs.perform(env, skipEHP)
	return env.player.output, env
end

-- What PoB knows about the main skill but does not put in the output table
local function skillInfo(env, r)
	local skill = env and env.player.mainSkill
	if not skill or not skill.skillModList then return end
	-- "+N to Limit" from supports, the tree and items (PoB's name for it is AdditionalCooldownUses)
	r.LimitExtra = skill.skillModList:Sum("BASE", skill.skillCfg, "AdditionalCooldownUses")
	r.SkillName = skill.activeEffect and skill.activeEffect.grantedEffect and skill.activeEffect.grantedEffect.name
end

local function pick(out)
	local r = { }
	for _, k in ipairs(OUT_FIELDS) do
		local v = out[k]
		if type(v) == "number" then r[k] = v end
	end
	return r
end

local function summary()
	local spec = build.spec
	local used, asc, _, _, ws1, ws2, ws3 = spec:CountAllocNodes()
	local alloc, overrides = { }, { }
	for id, node in pairs(spec.allocNodes) do
		alloc[#alloc + 1] = { id, node.allocMode or 0 }
	end
	for id, node in pairs(spec.hashOverrides or { }) do
		if node.isAttribute then overrides[tostring(id)] = node.dn end
	end
	local groups = { }
	for i, g in ipairs(build.skillsTab.socketGroupList) do
		local gem = g.gemList[1]
		groups[#groups + 1] = {
			index = i, name = gem and gem.nameSpec or g.label or "?", enabled = g.enabled ~= false,
			set1 = g.set1 ~= false, set2 = g.set2 ~= false, set3 = g.set3 ~= false,
			fullDPS = g.includeInFullDPS or false, source = g.source,
		}
	end
	return {
		className = spec.curClassName, ascendClassName = spec.curAscendClassName, level = build.characterLevel,
		startNode = spec.curClass and spec.curClass.startNodeId, ascendStartNode = spec.curAscendClass and spec.curAscendClass.startNodeId,
		counts = { used = used, asc = asc, ws1 = ws1, ws2 = ws2, ws3 = ws3 },
		alloc = alloc, overrides = overrides, groups = groups, mainSocketGroup = build.mainSocketGroup,
	}
end

local function variant(id, attr)
	variants[id] = variants[id] or { }
	if variants[id][attr] then return variants[id][attr] end
	local spec = build.spec
	local treeNode = spec.tree.nodes[id]
	assert(treeNode and treeNode.isAttribute, "node " .. id .. " is not an attribute node")
	local option
	for _, o in ipairs(treeNode.options) do
		if o.dn == attr then option = o end
	end
	assert(option, "node " .. id .. " has no option " .. tostring(attr))
	-- Same as PassiveSpec:SwitchAttributeNode, without storing the copy in the spec.
	local v = copyTableSafe(treeNode, true, true)
	spec:ReplaceNode(v, option)
	spec.tree:ProcessStats(v)
	variants[id][attr] = v
	return v
end

-- Support gem changes for eval: [[group, slot, key or null], ...]. The gem at gemList[slot] of socket group `group`
-- (an index of the summary) becomes the support data.gems[key], or is disabled (null). undo collects what to put
-- back: the original gem instances themselves, since PoB matches skills to gems by table identity.
local function supportInstance(key)
	local gd = build.data.gems[key]
	assert(gd and gd.grantedEffect and gd.grantedEffect.support, "gems: not a support gem: " .. tostring(key))
	return {
		nameSpec = gd.name, gemId = key, gemData = gd, level = build.skillsTab:ProcessGemLevel(gd), quality = 0,
		enabled = true, enableGlobal1 = true, enableGlobal2 = true, count = 1, corrupted = false, corruptLevel = 0,
		-- PoB counts each group's supports (5 attribute requirement each, Red/Green/BlueSupportGems) from
		-- supportEffect, which only a MAIN calculation sets: give the new gem what that count reads
		supportEffect = { grantedEffect = gd.grantedEffect },
	}
end

local function applyGems(changes, undo)
	for _, c in ipairs(changes or { }) do
		local g = build.skillsTab.socketGroupList[c[1]]
		assert(g, "gems: no socket group " .. tostring(c[1]))
		local old = g.gemList[c[2]]
		local oge = old and old.gemData and old.gemData.grantedEffect
		assert(oge and oge.support, "gems: slot " .. tostring(c[2]) .. " of group " .. c[1] .. " is not a support")
		undo[#undo + 1] = { g.gemList, c[2], old }
		if c[3] == nil or c[3] == json.null then
			g.gemList[c[2]] = { nameSpec = old.nameSpec, gemId = old.gemId, gemData = old.gemData, level = old.level,
				quality = old.quality or 0, enabled = false, enableGlobal1 = true, enableGlobal2 = true, count = 1,
				corrupted = false, corruptLevel = 0 }
		else
			g.gemList[c[2]] = supportInstance(c[3])
		end
	end
end

local function undoGems(undo)
	for i = #undo, 1, -1 do
		local u = undo[i]
		u[1][u[2]] = u[3]
	end
end

-- Stats of a granted effect that no stat map knows: PoB skips them without a word (CalcActiveSkill mergeStatSet)
local function unmappedStats(ge)
	local miss, seen = { }, { }
	for _, set in ipairs(ge.statSets or { }) do
		local map = set.statMap or { }
		local function see(stat)
			if stat and not seen[stat] then
				seen[stat] = true
				if not map[stat] then miss[#miss + 1] = stat end
			end
		end
		for _, st in ipairs(set.stats or { }) do see(st) end
		for _, cs in ipairs(set.constantStats or { }) do see(cs[1]) end
		for _, qs in ipairs(set.qualityStats or ge.qualityStats or { }) do see(qs[1]) end
	end
	return miss
end

-- The build's config inputs that only the gem `name` reads (ConfigOptions entries with ifSkill = name): PoB hides
-- them until the gem is in the build, but applies them all the same, so a gem put in turns them on unseen.
local function gemConfig(name)
	local out = { }
	for _, v in ipairs(require("Modules.ConfigOptions")) do
		local hit = v.ifSkill == name
		if type(v.ifSkill) == "table" then
			for _, s in ipairs(v.ifSkill) do hit = hit or s == name end
		end
		local val = hit and v.var and build.configTab.input[v.var]
		if val and val ~= 0 and val ~= "" then
			out[#out + 1] = { var = v.var, label = v.label, value = val }
		end
	end
	return out
end

-- The socket groups and their gems; for the groups asked (cmd.groups), every support PoB would let support one of
-- the group's active skills (as the GUI's gem list filters them), with what the optimizer needs to judge it.
local function gemInfo(cmd)
	local groups = { }
	for i, g in ipairs(build.skillsTab.socketGroupList) do
		local gems = { }
		for s, gem in ipairs(g.gemList) do
			local gd = gem.gemData
			local ge = gd and gd.grantedEffect
			gems[#gems + 1] = {
				slot = s, key = gem.gemId, name = gem.nameSpec, enabled = gem.enabled ~= false,
				support = (ge and ge.support) and true or false, color = ge and ge.color, family = gd and gd.gemFamily,
				lineage = (ge and ge.isLineage) and true or false, level = gem.level, quality = gem.quality,
			}
		end
		groups[#groups + 1] = { index = i, label = g.label, source = g.source, slot = g.slot,
			enabled = g.enabled ~= false, gems = gems }
	end
	local candidates = { }
	for _, gi in ipairs(cmd.groups or { }) do
		local g = build.skillsTab.socketGroupList[gi]
		assert(g, "gems: no socket group " .. tostring(gi))
		local skills = g.displaySkillList or { }
		local list = { }
		for key, gd in pairs(build.data.gems) do
			local ge = gd.grantedEffect
			if ge and ge.support and not ge.legacy and not ge.fromItem and not ge.fromTree then
				local ok = false
				for _, skill in ipairs(skills) do
					if calcLib.canGrantedEffectSupportActiveSkill(ge, skill) then ok = true break end
				end
				if ok then
					list[#list + 1] = {
						key = key, name = gd.name, gameId = gd.gameId, variantId = gd.variantId,
						skillId = gd.grantedEffectId, color = ge.color, family = gd.gemFamily,
						lineage = ge.isLineage and true or false, description = ge.description,
						level = build.skillsTab:ProcessGemLevel(gd), unmapped = unmappedStats(ge),
						config = gemConfig(gd.name),
					}
				end
			end
		end
		table.sort(list, function(a, b) return a.key < b.key end)
		candidates[tostring(gi)] = list
	end
	return { groups = groups, candidates = candidates }
end

-- Config inputs changed for a calculation (cmd.config, cmd.scenes). The mod lists PoB builds from the config are made
-- once per set of changes; what the calculation levels cache of a loaded build is kept per set too.

local function configFor(over)
	local keys = { }
	for k, v in pairs(over) do keys[#keys + 1] = k .. "=" .. tostring(v) end
	table.sort(keys)
	local key = table.concat(keys, ";")
	if configs[key] then return configs[key] end
	local ct = build.configTab
	local input = ct.configSets[ct.activeConfigSetId].input
	assert(input == ct.input, "config: the active config set is not the one the calculation reads")
	local known = { }
	for _, v in ipairs(require("Modules.ConfigOptions")) do if v.var then known[v.var] = true end end
	local c = { input = { }, old = { } }
	for k, v in pairs(over) do
		assert(known[k], "config: PoB has no option " .. k)
		c.input[k] = v or nil
		c.old[k] = input[k]
	end
	local mods, enemyMods = ct.modList, ct.enemyModList
	for k in pairs(over) do input[k] = c.input[k] end
	local ok, err = pcall(ct.BuildModList, ct)
	c.modList, c.enemyModList = ct.modList, ct.enemyModList
	for k in pairs(over) do input[k] = c.old[k] end
	ct.modList, ct.enemyModList = mods, enemyMods
	if not ok then error(err, 0) end
	c.keys = over
	configs[key] = c
	return c
end

-- fn() with the config of `over` in place of the build's
local function withConfig(over, fn)
	if not over or not next(over) then return fn() end
	local c = configFor(over)
	local ct = build.configTab
	local mods, enemyMods, input = ct.modList, ct.enemyModList, ct.input
	local dbs, env = baseDBs, reuseEnv
	for k in pairs(c.keys) do input[k] = c.input[k] end
	ct.modList, ct.enemyModList = c.modList, c.enemyModList
	baseDBs, reuseEnv = c.baseDBs, c.reuseEnv
	local ok, err = pcall(fn)
	c.baseDBs, c.reuseEnv = baseDBs, reuseEnv
	baseDBs, reuseEnv = dbs, env
	ct.modList, ct.enemyModList = mods, enemyMods
	for k in pairs(c.keys) do input[k] = c.old[k] end
	if not ok then error(err, 0) end
end

local UNLIMITED = 1e6

local function limited(v)
	if type(v) ~= "number" or v ~= v then return nil end
	return math.max(-UNLIMITED, math.min(UNLIMITED, v))
end

-- What a skill inflicts, from the output of its own calculation. HitRate is the hits per second PoB's own trigger
-- code counts for the skill (CalcTriggers calcAilmentEnergy), before the ones that miss.
local AILMENT_FIELDS = { "HitChance", "ShockChance", "ShockDuration", "IgniteChancePerHit", "IgniteDuration",
	"FreezeBuildupAvg", "FreezeDurationMod", "ChillChanceOnHit", "ChillDuration", "CurrentShock", "CurrentChill",
	"CritChance" }

local function ailmentInfo(out)
	local r = { HitRate = (out.HitSpeed or out.Speed or 0) * (out.DpsMultiplier or 1) }
	for _, k in ipairs(AILMENT_FIELDS) do r[k] = limited(out[k]) end
	return r
end

-- What keeping a skill up takes, from the output of its own calculation: CastRate is before the cooldown's limit.
local UPKEEP_FIELDS = { "Duration", "Cooldown", "CastRate", "ManaCost", "LifeCost" }

local function upkeepInfo(out)
	local r = { }
	for _, k in ipairs(UPKEEP_FIELDS) do r[k] = limited(out[k]) end
	return r
end

local function merged(a, b)
	local r = { }
	for k, v in pairs(a or { }) do r[k] = v end
	for k, v in pairs(b or { }) do r[k] = v end
	return r
end

local function evaluate(cmd)
	local spec = build.spec
	for _, k in ipairs({ "extra", "config", "scenes", "ailments", "upkeep", "model" }) do
		if cmd[k] == json.null then cmd[k] = nil end
	end
	local accel = cmd.accel ~= json.null and cmd.accel or nil
	assert(not accel or not (cmd.extra or cmd.config or cmd.scenes or cmd.ailments or cmd.upkeep),
		"eval: extra, config, scenes, ailments and upkeep need a calculation without accel")
	if cmd.reset then
		-- A new calculator: forgets the environment that accelerated calls reuse
		calcFunc = build.calcsTab.calcs.getMiscCalculator(build)
		resetCalc()
	end
	local addNodes, removeNodes, restore = { }, { }, { }
	for _, id in ipairs(cmd.remove or { }) do
		local node = spec.allocNodes[id]
		assert(node, "remove: node " .. id .. " is not allocated")
		removeNodes[node] = true
	end
	for _, a in ipairs(cmd.add or { }) do
		local id, mode, attr = a[1], a[2] or 0, a[3]
		local node
		if attr and attr ~= json.null then
			local base = spec.allocNodes[id]
			if base and base.dn == attr then node = base else node = variant(id, attr) end
		else
			node = spec.allocNodes[id] or spec.nodes[id]
		end
		assert(node, "add: no node " .. id)
		restore[#restore + 1] = { node, node.allocMode }
		node.allocMode = mode
		addNodes[node] = true
	end
	local groups = cmd.groups or { build.mainSocketGroup }
	local res = { groups = { } }
	local gemUndo = { }
	local level = cmd.calc ~= json.null and cmd.calc or nil
	local seen, kept = { }, { }     -- socket group -> what `ailments` and `upkeep` answer for it under cmd.config
	local function see(g, out)
		if cmd.ailments then seen[g] = ailmentInfo(out) end
		if cmd.upkeep then kept[g] = upkeepInfo(out) end
	end
	local off       -- the socket group switched off for `without`
	local ok, err = pcall(function()
		applyGems(cmd.gems ~= json.null and cmd.gems or nil, gemUndo)
		withConfig(cmd.config, function()
		for i, g in ipairs(groups) do
			local override = { addNodes = addNodes, removeNodes = removeNodes, mainSocketGroup = g }
			local skipEHP = not (i == 1 and cmd.ehp)
			local opts = accel
			if accel then
				opts = { }
				for k, v in pairs(accel) do opts[k] = v end
				opts.skipEHP = skipEHP
			end
			if opts then
				res.groups[i] = pick(calcFunc(override, false, opts, skipEHP))
			else
				local out, env = calcEnv(override, skipEHP, level)
				res.groups[i] = pick(out)
				skillInfo(env, res.groups[i])
				see(g, out)
				if i == 1 and cmd.extra then
					res.extra = { }
					for _, k in ipairs(cmd.extra) do res.extra[k] = limited(out[k]) end
				end
			end
		end
		for i, g in ipairs(cmd.ailments or { }) do
			res.ailments = res.ailments or { }
			if not seen[g] then
				see(g, (calcEnv({ addNodes = addNodes, removeNodes = removeNodes, mainSocketGroup = g }, true, level)))
			end
			res.ailments[i] = seen[g]
		end
		for i, u in ipairs(cmd.upkeep or { }) do
			res.upkeep = res.upkeep or { }
			if not kept[u.group] then
				see(u.group, (calcEnv({ addNodes = addNodes, removeNodes = removeNodes, mainSocketGroup = u.group },
					true, level)))
			end
			local k = kept[u.group]
			res.upkeep[i] = k
			if u.curse and (u.always == true or (k.Duration or 0) < (k.Cooldown or 0)) then
				assert(not off, "upkeep: only one curse")
				off = build.skillsTab.socketGroupList[u.group]
				off.enabled = false
				res.without = { groups = { } }
				for j, g in ipairs(groups) do
					local out, env = calcEnv({ addNodes = addNodes, removeNodes = removeNodes, mainSocketGroup = g },
						true, level)
					res.without.groups[j] = pick(out)
					skillInfo(env, res.without.groups[j])
				end
				off.enabled = true
			end
		end
		end)
		for k, scene in ipairs(cmd.scenes or { }) do
			withConfig(merged(cmd.config, scene), function()
				local gs = { }
				for i, g in ipairs(groups) do
					local out, env = calcEnv({ addNodes = addNodes, removeNodes = removeNodes, mainSocketGroup = g },
						true, level)
					gs[i] = pick(out)
					skillInfo(env, gs[i])
				end
				res.scenes = res.scenes or { }
				res.scenes[k] = { groups = gs }
			end)
		end
		res.model = cmd.model
	end)
	if off then off.enabled = true end
	undoGems(gemUndo)
	for i = #restore, 1, -1 do
		restore[i][1].allocMode = restore[i][2]
	end
	if not ok then error(err, 0) end
	return res
end

local function fullCalc(cmd)
	local res = { groups = { } }
	local keep = build.mainSocketGroup
	local function calc(g)
		build.mainSocketGroup = g
		build.buildFlag = true
		runCallback("OnFrame")
		return build.calcsTab.mainOutput
	end
	for i, g in ipairs(cmd.groups or { build.mainSocketGroup }) do
		res.groups[i] = pick(calc(g))
		skillInfo(build.calcsTab.mainEnv, res.groups[i])
	end
	for i, g in ipairs(cmd.ailments or { }) do
		res.ailments = res.ailments or { }
		res.ailments[i] = ailmentInfo(calc(g))
	end
	for i, u in ipairs(cmd.upkeep or { }) do
		res.upkeep = res.upkeep or { }
		res.upkeep[i] = upkeepInfo(calc(u.group))
	end
	build.mainSocketGroup = keep
	return res
end

local function treeDump()
	local spec = build.spec
	local nodes = { }
	for id, node in pairs(spec.nodes) do
		if spec.tree.nodes[id] then
			local linked = { }
			for _, o in ipairs(node.linked or { }) do linked[#linked + 1] = o.id end
			local options
			if node.isAttribute and node.options then
				options = { }
				for _, o in ipairs(node.options) do options[#options + 1] = o.dn end
			end
			nodes[#nodes + 1] = {
				id = id, type = node.type, dn = node.dn, sd = node.sd or { }, linked = linked,
				asc = node.ascendancyName, attr = node.isAttribute or nil, options = options,
				unknown = node.unknown or nil, extra = node.extra or nil, free = node.isFreeAllocate or nil,
				socket = (node.type == "Socket" or node.containJewelSocket) or nil,
				unlock = node.unlockConstraint and true or nil,
				mk = (node.modKey and node.modKey ~= "") and node.modKey or nil,
			}
		end
	end
	return { nodes = nodes }
end

local function check()
	local spec = build.spec
	local used, asc, _, _, ws1, ws2, ws3 = spec:CountAllocNodes()
	local unreachable = { }
	for id, node in pairs(spec.allocNodes) do
		if node.type ~= "ClassStart" and node.type ~= "AscendClassStart" then
			local visited = { }
			local ok = spec:FindStartFromNode(node, visited, node.ascendancyName == nil, node.allocMode or 0)
			for _, v in ipairs(visited) do v.visited = false end
			if not ok then unreachable[#unreachable + 1] = id end
		end
	end
	return { counts = { used = used, asc = asc, ws1 = ws1, ws2 = ws2, ws3 = ws3 }, unreachable = unreachable }
end

local handlers = {
	load = function(cmd)
		variants = { }
		loadBuildFromXML(readFile(cmd.path), cmd.name or "poe2opt")
		calcFunc = build.calcsTab.calcs.getMiscCalculator(build)
		resetCalc()
		return summary()
	end,
	reload = function(cmd)
		variants = { }
		loadBuildFromXML(readFile(cmd.path), cmd.name or "poe2opt")
		calcFunc = build.calcsTab.calcs.getMiscCalculator(build)
		resetCalc()
		local res = fullCalc(cmd)
		res.summary = summary()
		return res
	end,
	tree = treeDump,
	eval = evaluate,
	gems = gemInfo,
	-- what the build is made of, for mechanics.py: gems (tags, skill types) of the enabled groups, equipped items
	-- (name, rarity, mod lines) and the active config's inputs
	mech = function(cmd)
		local typeName = { }
		for k, v in pairs(SkillType) do typeName[v] = k end
		local groups = { }
		for i, g in ipairs(build.skillsTab.socketGroupList) do
			local gems = { }
			for _, gem in ipairs(g.gemList) do
				local gd = gem.gemData
				if gd then
					local tags, types = { }, { }
					for t, on in pairs(gd.tags or { }) do if on then tags[#tags + 1] = t end end
					local ge = gd.grantedEffect
					for t, on in pairs(ge and ge.skillTypes or { }) do
						if on and typeName[t] then types[#types + 1] = typeName[t] end
					end
					gems[#gems + 1] = { name = gem.nameSpec, enabled = gem.enabled ~= false,
						support = (gd.tags and gd.tags.support) and true or false, tags = tags, types = types }
				end
			end
			groups[#groups + 1] = { index = i, enabled = g.enabled ~= false, gems = gems }
		end
		local items = { }
		for _, slot in ipairs(build.itemsTab.orderedSlots) do
			local item = slot.selItemId and slot.selItemId ~= 0 and build.itemsTab.items[slot.selItemId]
			if item then
				local mods = { }
				for _, list in ipairs({ item.enchantModLines or { }, item.runeModLines or { }, item.implicitModLines or { },
						item.explicitModLines or { } }) do
					for _, ml in ipairs(list) do mods[#mods + 1] = ml.line end
				end
				items[#items + 1] = { slot = slot.slotName, title = item.title, base = item.baseName,
					rarity = item.rarity, mods = mods }
			end
		end
		local config = { }
		local ct = build.configTab
		local cs = ct.configSets and ct.configSets[ct.activeConfigSetId]
		for k, v in pairs((cs and cs.input) or ct.input or { }) do
			if type(v) ~= "table" then config[k] = v end
		end
		return { groups = groups, items = items, config = config }
	end,
	full = fullCalc,
	check = check,
	keys = function(cmd)
		local out = calcFunc({ mainSocketGroup = cmd.group }, false, nil, false)
		local r = { }
		for k, v in pairs(out) do
			if type(v) == "number" and k:match(cmd.pattern or ".") then r[k] = v end
		end
		return r
	end,
}

answer({ ready = true })
for line in io.stdin:lines() do
	local cmd = json.decode(line, 1, json.null)
	if not cmd or cmd.cmd == "quit" then break end
	local h = handlers[cmd.cmd]
	if not h then
		answer({ error = "unknown command " .. tostring(cmd.cmd) })
	else
		local t0 = os.clock()
		local ok, res = pcall(h, cmd)
		if ok then
			res.ms = (os.clock() - t0) * 1000
			answer(res)
		else
			answer({ error = tostring(res) })
		end
	end
end
