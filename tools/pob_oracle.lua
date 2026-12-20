-- Persistent PoB "damage oracle": loads a build once, then answers JSON queries line by line.
-- Run with the PoB src directory as cwd (see pob_headless.sh --oracle).
-- Args: <build.xml> [configVar=value ...]   (base config, e.g. from scenario files)
--
-- Protocol (stdin, one JSON object per line):
--   {"id":1,"op":"query","skill":"Shade Dash","statSet":"Ambushing"|2|null,"config":{"conditionAmbushing":true}}
--   {"id":2,"op":"info"}   -> skills (with their supports' constant stats) and every tree/item text line
--   {"id":3,"op":"tree","nodes":[ids]}  -> use this passive tree from now on ({"op":"tree"} = the build's own)
--   {"id":4,"op":"quit"}
-- Responses are single lines on stdout prefixed with "@@ORACLE " (PoB prints other noise to stdout too).
-- "config" overrides apply to that query only, on top of the base config given on the command line.
-- Special config key "impaleSourceSkill" selects PoB's Impale Source by skill name.
-- "CastRate" in the reply is the use rate before any cooldown cap (PoB sets it just before capping Speed).

local args = {}
for i = 1, #arg do args[i] = arg[i] end

local function readSource(path)
  local fh, err = io.open(path, "r")
  if not fh then return nil, err end
  local src = fh:read("*a")
  fh:close()
  if src:sub(1, 1) == "#" then src = "--" .. src end
  return src
end
function loadfile(path)
  local src, err = readSource(path)
  if not src then return nil, err end
  return loadstring(src, "@" .. path)
end
function dofile(path) return assert(loadfile(path))() end

dofile("HeadlessWrapper.lua")
local dkjson = require("dkjson")

local fh = assert(io.open(args[1], "r"))
local xmlText = fh:read("*a")
fh:close()
loadBuildFromXML(xmlText, "build")

local function coerce(v)
  if v == "true" then return true elseif v == "false" then return false end
  return tonumber(v) or v
end

-- Base config from the command line
local base = {}
for i = 2, #args do
  local k, v = args[i]:match("^(.-)=(.*)$")
  if k then base[k] = coerce(v) end
end
local original = {}
for k, v in pairs(build.configTab.input) do original[k] = v end

-- One MAIN calculation pass (what the oracle reads), instead of the GUI rebuild on OnFrame, which also runs the
-- CALCS pass, the stat sidebar and the misc calculator (several full passes); and only initEnv + perform for the
-- main skill, not buildOutput. FULL_REBUILD=1 uses the GUI path, ORACLE_BUILD_OUTPUT=1 PoB's buildOutput.
local fullRebuild = os.getenv("FULL_REBUILD") == "1"
local function recalc()
  build.configTab:BuildModList()
  if fullRebuild then
    build.buildFlag = true
    runCallback("OnFrame")
    return
  end
  wipeGlobalCache()
  build.buildFlag = false
  local ct = build.calcsTab
  for _, node in pairs(build.spec.nodes) do node.finalModList = node.modList end
  if os.getenv("ORACLE_BUILD_OUTPUT") == "1" then
    ct.mainEnv = ct.calcs.buildOutput(build, "MAIN")
  else
    -- only the main skill: buildOutput also runs Full DPS over all flagged skills, every active skill (for cost
    -- warnings) and the effective-health pass; the oracle needs none of them (TotalEHP is not reported)
    ct.mainEnv = ct.calcs.initEnv(build, "MAIN")
    ct.calcs.perform(ct.mainEnv, true)
  end
  ct.mainOutput = ct.mainEnv.player.output
end

-- Locate skills: name -> { group index, displaySkillList index }
local function ensureDisplaySkills()
  -- groups on the other weapon set (e.g. a swap-weapon trap) only get skills when asked for
  for _, group in ipairs(build.skillsTab.socketGroupList) do
    if group.enabled and (not group.displaySkillList or #group.displaySkillList == 0) then
      pcall(function() build.skillsTab:EnsureSocketGroupDisplaySkills(group) end)
    end
  end
end

-- name may be a skill name ("Shrapnel Trap") or "id:<grantedEffect id>" ("id:ShrapnelTrapPlayer")
local function findSkill(name)
  ensureDisplaySkills()
  local wantId = name:match("^id:(.+)$")
  for i, group in ipairs(build.skillsTab.socketGroupList) do
    if group.enabled then
      for j, s in ipairs(group.displaySkillList or {}) do
        local ge = s.activeEffect.grantedEffect
        if (wantId and ge.id == wantId) or (not wantId and ge.name == name) then return i, j, s end
      end
    end
  end
end

local function impaleSourceId(name)
  local env = build.calcsTab.mainEnv
  for _, skill in ipairs(env.player.activeSkillList) do
    if skill.activeEffect.grantedEffect.name == name then return getImpaleSourceId(skill, env) end
  end
end

local function applyConfig(overrides)
  local input = build.configTab.input
  for k in pairs(input) do input[k] = nil end
  for k, v in pairs(original) do input[k] = v end
  local merged = {}
  for k, v in pairs(base) do merged[k] = v end
  for k, v in pairs(overrides or {}) do merged[k] = v end
  local impaleSkill = merged.impaleSourceSkill
  merged.impaleSourceSkill = nil
  for k, v in pairs(merged) do input[k] = v end
  if impaleSkill and impaleSkill ~= "" then
    recalc()
    input.impaleSource = assert(impaleSourceId(impaleSkill), "impale source skill not found: " .. impaleSkill)
  end
end

local function pick(o, keys)
  local t = {}
  for _, k in ipairs(keys) do
    if type(o[k]) == "number" or type(o[k]) == "boolean" or type(o[k]) == "string" then t[k] = o[k] end
  end
  return t
end

local OUT_KEYS = {
  "AverageHit", "AverageDamage", "AverageBurstDamage", "Speed", "CastRate", "Time", "HitTime", "TotalDPS", "CombinedDPS",
  "HitChance", "CritChance", "CritMultiplier", "Cooldown", "Duration", "AreaOfEffectRadiusMetres",
  "PhysicalHitAverage", "ColdHitAverage", "FireHitAverage", "LightningHitAverage", "ChaosHitAverage",
  "ImpaleAddedDamage", "ImpalesPerHit", "ImpaleSourceDamage", "ImpaleSourceWeight",
  "PoisonChance", "PoisonDPS", "PoisonDamage", "PoisonDuration", "TotalPoisonStacks",
  "BleedChance", "BleedDPS", "WithPoisonDPS", "Life", "Spirit", "SpiritUnreserved", "ProjectileCount", "Rage", "MaximumRage", "RageEffect",
  "EnergyShield", "Evasion", "Armour", "Mana", "FireResist", "ColdResist", "LightningResist", "ChaosResist", "Str", "Dex", "Int",
  "MovementSpeedMod",
  -- Life costs, leech and regeneration (the Blood Mage simulator tracks Life)
  "LifeCost", "LifePercentCost", "ManaCost", "LifeLeechAmountPerHit", "LifeLeechDuration", "LifeLeechRateTotal",
  "LifeRegenRecovery", "LowLifePercentage", "LifePerSecondCost",
  -- Pin buildup per hit, % of a normal monster's Pin threshold at the enemy level (the Witch simulator scales it)
  "PinBuildupAvg",
}
local HAND_KEYS = { "AverageHit", "AverageDamage", "Speed", "CastRate", "HitChance", "CritChance", "ImpaleAddedDamage", "PoisonDamage",
  "PoisonChanceOnHit", "PoisonChanceOnCrit", "PoisonSourceHitMin", "PoisonSourceHitMax", "PoisonSourceCritMin",
  "PoisonSourceCritMax", "PoisonPerSourceDPS" }

local function query(q)
  applyConfig(q.config)
  local gi, sj, skill = findSkill(q.skill)
  if not gi then return { error = "skill not found: " .. tostring(q.skill) } end
  local group = build.skillsTab.socketGroupList[gi]
  build.mainSocketGroup = gi
  group.mainActiveSkill = sj
  local ae = skill.activeEffect
  local sets = ae.grantedEffect.statSets or {}
  local setIndex = 1
  if type(q.statSet) == "number" then
    setIndex = q.statSet
  elseif type(q.statSet) == "string" then
    for k, s in ipairs(sets) do if s.label == q.statSet then setIndex = k end end
  end
  ae.srcInstance.statSet = ae.srcInstance.statSet or {}
  ae.srcInstance.statSet[ae.grantedEffect.id] = setIndex
  recalc()
  local o = build.calcsTab.mainOutput
  local env = build.calcsTab.mainEnv
  local res = pick(o, OUT_KEYS)
  res.skill = q.skill
  res.statSet = sets[setIndex] and sets[setIndex].label
  res.mainHand = o.MainHand and pick(o.MainHand, HAND_KEYS) or nil
  res.offHand = o.OffHand and pick(o.OffHand, HAND_KEYS) or nil
  local ms = env.player.mainSkill
  res.skillData = ms and pick(ms.skillData, { "cooldown", "storedUses", "attackTime", "attackSpeedMultiplier", "duration" }) or nil
  -- gem level and base damage multipliers (top-level and per stat set), e.g. for "as though Hitting" effects
  local lvl = ae.level
  res.skillLevel = lvl
  local top = ae.grantedEffect.levels and ae.grantedEffect.levels[lvl]
  res.levelBaseMultiplier = top and top.baseMultiplier or nil
  local multipliers = {}
  for k, s in ipairs(sets) do
    local sl = s.levels and s.levels[lvl]
    multipliers[s.label] = (sl and sl.baseMultiplier) or (top and top.baseMultiplier) or 1
  end
  res.statSetBaseMultipliers = multipliers
  -- the queried stat set's gem stats at this level (constant stats + per-level values), for mechanics the
  -- simulator applies itself (e.g. Corrupted Blood %, Blood Reservoir capacity, Life per remnant)
  local levelStats = {}
  local set = sets[setIndex]
  if set then
    for _, cs in ipairs(set.constantStats or {}) do levelStats[cs[1]] = cs[2] end
    local sl = set.levels and set.levels[lvl]
    for i, name in ipairs(set.stats or {}) do
      if sl and type(sl[i]) == "number" then levelStats[name] = sl[i] end
    end
  end
  res.levelStats = levelStats
  -- enemy level and the base Life of a normal monster of that level (PoB's monster Life table)
  res.enemyLevel = env.enemyLevel
  res.monsterLife = env.enemyLevel and data.monsterLifeTable[env.enemyLevel] or nil
  res.skillTypes = {}
  for t, on in pairs(ms and ms.skillTypes or {}) do
    if on then for name, id in pairs(SkillType) do if id == t then res.skillTypes[#res.skillTypes + 1] = name end end end
  end
  table.sort(res.skillTypes)
  ae.srcInstance.statSet[ae.grantedEffect.id] = 1
  return res
end

local function info()
  ensureDisplaySkills()
  local skills = {}
  for i, group in ipairs(build.skillsTab.socketGroupList) do
    for j, s in ipairs(group.displaySkillList or {}) do
      local ge = s.activeEffect.grantedEffect
      local sets = {}
      for _, set in ipairs(ge.statSets or {}) do sets[#sets + 1] = set.label end
      -- support gems on this skill with their constant stats (e.g. Conceal's Darkness on entering Stealth)
      local supports = {}
      for _, eff in ipairs(s.effectList or {}) do
        local sge = eff.grantedEffect
        if sge and sge.support then
          local stats = {}
          local set1 = sge.statSets and sge.statSets[1]
          for _, cs in ipairs(set1 and set1.constantStats or {}) do stats[cs[1]] = cs[2] end
          supports[#supports + 1] = { name = sge.name, stats = stats }
        end
      end
      skills[#skills + 1] = { name = ge.name, id = ge.id, group = i, enabled = group.enabled, statSets = sets,
                              supports = supports }
    end
  end
  -- every allocated passive line (class variant as PoB applies it) and every equipped item line, parsed or not:
  -- lets the simulator read mechanics PoB doesn't model (e.g. Darkness) from the build instead of hardcoding them
  local lines = {}
  for _, node in pairs(build.spec.allocNodes) do
    for _, line in ipairs(node.sd or {}) do lines[#lines + 1] = { src = "tree", name = node.dn or node.name, line = line } end
  end
  for slotName, slot in pairs(build.itemsTab.slots) do
    local item = slot.selItemId and build.itemsTab.items[slot.selItemId]
    if item then
      for _, listName in ipairs({ "enchantModLines", "runeModLines", "implicitModLines", "explicitModLines" }) do
        for _, ml in ipairs(item[listName] or {}) do
          lines[#lines + 1] = { src = "item", name = slotName .. ": " .. tostring(item.name), line = ml.line }
        end
      end
    end
  end
  return { build = args[1], level = build.characterLevel, base = base, skills = skills, lines = lines }
end

-- Passive tree swaps: {"op":"tree","nodes":[ids]} allocates exactly these nodes (same class/ascendancy, same switchable
-- node variants; new "+5 to any Attribute" nodes get "attribute", default Dexterity); {"op":"tree"} restores the
-- build's own tree. Queries and info then use that tree.
local spec0 = build.spec
local originalNodes = {}
for id in pairs(spec0.allocNodes) do originalNodes[#originalNodes + 1] = id end
local originalOverrides = copyTable(spec0.hashOverrides or {}, true)
local originalMasteries = copyTable(spec0.masterySelections or {}, true)
local function setTree(q)
  local spec = build.spec
  local list = q.nodes or originalNodes
  local t0 = os.clock()
  spec:ImportFromNodeList(nil, spec.curClassId, spec.curAscendClassId, spec.curSecondaryAscendClassId or 0, list, {},
    copyTable(originalOverrides, true), copyTable(originalMasteries, true))
  -- "+5 to any Attribute" nodes the build hasn't chosen for get q.attribute (default Dexterity)
  local attr = q.attribute or "Dexterity"
  for _, id in ipairs(list) do
    local node = spec.nodes[id]
    if node and node.isAttribute and not originalOverrides[id] then
      spec:SwitchAttributeNode(id, spec:GetAttributeIndexForNodeId(id, attr))
      if spec.hashOverrides[id] then spec:ReplaceNode(node, spec.hashOverrides[id]) end
    end
  end
  spec:BuildAllDependsAndPaths()
  local n = 0
  for _ in pairs(spec.allocNodes) do n = n + 1 end
  return { allocated = n, requested = #list, seconds = os.clock() - t0 }
end

io.stdout:setvbuf("line")
local function reply(t) io.stdout:write("@@ORACLE " .. dkjson.encode(t) .. "\n") io.stdout:flush() end
reply({ ready = true })
for line in io.stdin:lines() do
  local q = dkjson.decode(line)
  if type(q) ~= "table" then
    reply({ error = "bad json" })
  elseif q.op == "quit" then
    reply({ id = q.id, bye = true })
    break
  else
    local ok, res = pcall(q.op == "info" and info or (q.op == "tree" and setTree) or query, q)
    if not ok then res = { error = tostring(res) } end
    res.id = q.id
    reply(res)
  end
end
