-- Loads a decoded PoB2 build XML in headless Path of Building and prints key stats.
-- Run with the PoB src directory as cwd (see pob_headless.sh).
-- Args: <build.xml> [configVar=value ...] [--coverage]
local args = {}
for i = 1, #arg do args[i] = arg[i] end -- PoB's launcher replaces the global arg table
local xmlPath = args[1]

-- PoB files may start with a "#@" launcher line; the real launcher strips it, plain Lua doesn't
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
function dofile(path)
  return assert(loadfile(path))()
end
dofile("HeadlessWrapper.lua")

local f = assert(io.open(xmlPath, "r"))
local xmlText = f:read("*a")
f:close()
loadBuildFromXML(xmlText, "build")

local function p(...) print(table.concat({ ... }, "\t")) end

-- Config overrides: extra args like enemyIsBoss=None enemyLevel=24 "questAct 1FreythornKing In The Mists=true"
-- Special arg: impaleSourceSkill=<skill name> picks PoB's Impale Source by skill name.
local flags = {}
local impaleSourceSkill
for i = 2, #args do
  local k, v = args[i]:match("^(.-)=(.*)$")
  if args[i]:sub(1, 2) == "--" then
    local fk, fv = args[i]:sub(3):match("^(.-)=(.*)$")
    if fk then flags[fk] = fv else flags[args[i]:sub(3)] = true end
  elseif k == "impaleSourceSkill" then
    impaleSourceSkill = v
  elseif k then
    if v == "true" then v = true elseif v == "false" then v = false elseif tonumber(v) then v = tonumber(v) end
    build.configTab.input[k] = v
    p("config", k, tostring(v))
  end
end
local function recalc()
  build.configTab:BuildModList()
  build.buildFlag = true
  runCallback("OnFrame")
end
recalc()
if impaleSourceSkill then
  local env = build.calcsTab.mainEnv
  local found
  for _, skill in ipairs(env.player.activeSkillList) do
    if skill.activeEffect.grantedEffect.name == impaleSourceSkill then
      found = getImpaleSourceId(skill, env)
      break
    end
  end
  assert(found, "impale source skill not found: " .. impaleSourceSkill)
  build.configTab.input.impaleSource = found
  p("config", "impaleSource", impaleSourceSkill .. " (" .. found .. ")")
  recalc()
end

-- --quest-stats=<line1|line2|...>: feed PoB's own ImportQuestRewardConfig the given quest_stats lines
-- (as GGG's API would) and print which quest rewards it ticks.
if flags["quest-stats"] then
  local stats = {}
  for line in flags["quest-stats"]:gmatch("[^|]+") do
    -- allow GGG's "[A|B]" markup: the separator inside brackets is written as "~"
    stats[#stats + 1] = line:gsub("~", "|")
  end
  -- start from PoB's defaults so we only see what the import decides
  for _, quest in ipairs(data.questRewards) do
    if quest.useConfig then build.configTab.input["quest" .. quest.Description .. quest.Area .. quest.Info] = nil end
  end
  p("quest_stats fed to ImportQuestRewardConfig:")
  for _, s in ipairs(stats) do p("   " .. s) end
  build.importTab:ImportQuestRewardConfig(stats)
  for _, quest in ipairs(data.questRewards) do
    if quest.useConfig then
      local var = "quest" .. quest.Description .. quest.Area .. quest.Info
      p(string.format("  %-6s %-50s %s", tostring(build.configTab.input[var]), quest.Description .. " / " .. quest.Area .. " / " .. quest.Info, tostring(quest.Stat or "(choice)")))
    end
  end
  return
end

-- --parse-file=<path>: classify many lines at once; prints "PARSE<TAB>ok|partial|none<TAB>mod names<TAB>line"
if flags["parse-file"] then
  for line in io.lines(flags["parse-file"]) do
    if line ~= "" then
      local list, extra = modLib.parseMod(line)
      local names = {}
      for _, mod in ipairs(list or {}) do names[#names + 1] = mod.name end
      local status = (not list or #list == 0) and "none" or (extra and "partial" or "ok")
      print("PARSE\t" .. status .. "\t" .. table.concat(names, ",") .. "\t" .. line)
    end
  end
  return
end

-- --parse=<mod line>: show how PoB's mod parser reads a single line
if flags.parse then
  local list, extra = modLib.parseMod(flags.parse)
  p("parse", flags.parse)
  p("  extra (unparsed remainder):", tostring(extra))
  for _, mod in ipairs(list or {}) do
    local tags = {}
    for _, t in ipairs(mod) do tags[#tags + 1] = (t.type or "?") .. ":" .. tostring(t.var or t.skillType or "") end
    p("  mod", mod.name, mod.type, tostring(mod.value), "flags=" .. tostring(mod.flags), table.concat(tags, " "))
  end
  return
end

-- --main=<skill name> selects the main skill; --mods=A,B lists every modifier with those names
-- (with source and tags) on the main skill and the summed value PoB uses.
if flags.main then
  local picked
  for i, group in ipairs(build.skillsTab.socketGroupList) do
    for j, s in ipairs(group.displaySkillList or {}) do
      if not picked and s.activeEffect.grantedEffect.name == flags.main then
        build.mainSocketGroup = i
        group.mainActiveSkill = j
        picked = true
      end
    end
  end
  assert(picked, "main skill not found: " .. flags.main)
  recalc()
end
-- --outputs=A,B: PoB output fields of the main skill (after --main), e.g. PoisonStackPotential,PoisonDPS
if flags.outputs then
  local o = build.calcsTab.mainOutput
  for name in flags.outputs:gmatch("[^,]+") do p("output", name, tostring(o[name])) end
end
if flags.mods then
  local skill = build.calcsTab.mainEnv.player.mainSkill
  p("main skill", skill.activeEffect.grantedEffect.name)
  for name in flags.mods:gmatch("[^,]+") do
    local total = skill.skillModList:Sum("BASE", skill.skillCfg, name)
    p("== " .. name, "BASE sum with skillCfg = " .. tostring(total))
    for _, mod in ipairs(skill.skillModList:List(nil, name) or {}) do end
    local function dump(list, where)
      for _, mod in ipairs(list or {}) do
        if mod.name == name then
          local tags = {}
          for _, t in ipairs(mod) do
            tags[#tags + 1] = (t.type or "?") .. ":" .. tostring(t.var or t.effectName or t.skillName or t.actor or "")
          end
          p("   " .. where, mod.type, tostring(mod.value), "flags=" .. tostring(mod.flags), "kw=" .. tostring(mod.keywordFlags), tostring(mod.source), table.concat(tags, " "))
        end
      end
    end
    dump(skill.skillModList.mods and skill.skillModList.mods[name], "skillModList")
    local parent = skill.skillModList.parent
    while parent do
      dump(parent.mods and parent.mods[name], "parent")
      parent = parent.parent
    end
  end
  return
end

-- Coverage: every tree / item / gem stat that PoB does not turn into a modifier
if flags.coverage then
  local className = build.spec.curClassName
  print("== Passive tree lines PoB ignores (class " .. tostring(className) .. ")")
  for _, node in pairs(build.spec.allocNodes) do
    for i, line in ipairs(node.sd or {}) do
      local m = node.mods and node.mods[i]
      if m and not m.combined and (not m.list or m.extra) then
        p("  TREE", node.dn or node.name or "?", line, m.extra and ("[unparsed: " .. tostring(m.extra) .. "]") or "[unknown]")
      end
    end
  end
  print("== Item lines PoB ignores")
  for slotName, slot in pairs(build.itemsTab.slots) do
    local item = slot.selItemId and build.itemsTab.items[slot.selItemId]
    if item and not slotName:match("Swap") or (item and slotName:match("Swap")) then
      for _, listName in ipairs({ "enchantModLines", "runeModLines", "implicitModLines", "explicitModLines" }) do
        for _, ml in ipairs(item[listName] or {}) do
          if ml.extra or not ml.modList or #ml.modList == 0 then
            p("  ITEM", slotName, item.name, ml.line, ml.extra and "[partial]" or "[no mods]")
          end
        end
      end
    end
  end
  print("== Gem stats with no handler (ignored in calcs)")
  local seen = {}
  local function checkEffect(ge)
    if not ge or seen[ge.id] then return end
    seen[ge.id] = true
    for si, set in ipairs(ge.statSets or {}) do
      local missing = {}
      local function check(stat)
        if not (set.statMap[stat] or build.data.skillStatMap[stat]) then missing[#missing + 1] = stat end
      end
      for _, stat in ipairs(set.stats or {}) do check(stat) end
      for _, cs in ipairs(set.constantStats or {}) do check(cs[1]) end
      if #missing > 0 then
        p("  GEM", ge.name ~= "" and ge.name or ge.id, "set " .. si .. " (" .. tostring(set.label) .. ")", table.concat(missing, ", "))
      end
    end
  end
  for _, group in ipairs(build.skillsTab.socketGroupList) do
    for _, gem in ipairs(group.gemList or {}) do
      if gem.gemData then
        checkEffect(gem.gemData.grantedEffect)
        for _, ae in ipairs(gem.gemData.additionalGrantedEffects or {}) do checkEffect(ae) end
      end
    end
  end
  return
end

if flags.skills then
  local env = build.calcsTab.mainEnv
  local o = build.calcsTab.mainOutput
  p("Spirit", tostring(o.Spirit), "SpiritReserved", tostring(o.SpiritReserved), "SpiritUnreserved", tostring(o.SpiritUnreserved))
  print("== Active skills PoB built (player.activeSkillList)")
  for _, s in ipairs(env.player.activeSkillList) do
    local ae = s.activeEffect
    local ge = ae.grantedEffect
    local sets = {}
    for i, set in ipairs(ge.statSets or {}) do sets[#sets + 1] = i .. ":" .. tostring(set.label) end
    local supports = {}
    for _, se in ipairs(s.effectList or {}) do
      if se.grantedEffect.support then supports[#supports + 1] = se.grantedEffect.name end
    end
    p(string.format("  %-24s disabled=%-5s reason=%-28s weaponSet=%s statSets=[%s] supports=[%s]",
      ge.name, tostring(s.skillFlags and s.skillFlags.disable or false), tostring(s.disableReason),
      tostring(ae.srcInstance and ae.srcInstance.set or "?"), table.concat(sets, ", "), table.concat(supports, ", ")))
    if s.skillTypes and s.skillTypes[SkillType.HasReservation] then
      p("      reservation: actorIsPlayer=" .. tostring(s.actor == env.player),
        "levelSpiritFlat=" .. tostring(ae.grantedEffectLevel and ae.grantedEffectLevel.spiritReservationFlat),
        "skillData.spiritReservationFlat=" .. tostring(s.skillData and s.skillData.spiritReservationFlat),
        "SpiritReservedBase=" .. tostring(s.skillData and s.skillData.SpiritReservedBase),
        "level=" .. tostring(ae.level))
    end
  end
  return
end

local out = build.calcsTab.mainOutput
p("Life", tostring(out.Life), "ES", tostring(out.EnergyShield), "Spirit", tostring(out.Spirit),
  "SpiritUnreserved", tostring(out.SpiritUnreserved))
p("Resists F/C/L/Ch", tostring(out.FireResist), tostring(out.ColdResist),
  tostring(out.LightningResist), tostring(out.ChaosResist))

-- DPS for every active skill in the build, one at a time
-- Every sub-skill (e.g. triggered Grasp of Darkness) and every stat set (e.g. "Ambushing") of every group
local function report(label)
  local o = build.calcsTab.mainOutput
  p(string.format("%-40s hit %8.1f  speed %5.2f  DPS %8.1f  combined %8.1f  hit%% %5.1f  impaleAdded %6.1f  spirit %s/%s  MH %s  OH %s",
    label, o.AverageHit or o.AverageDamage or 0, o.Speed or 0, o.TotalDPS or 0, o.CombinedDPS or 0, o.HitChance or 0,
    o.ImpaleAddedDamage or 0, tostring(o.SpiritUnreserved), tostring(o.Spirit),
    o.MainHand and string.format("%.1f@%.2f", o.MainHand.AverageHit or 0, o.MainHand.Speed or 0) or "-",
    o.OffHand and string.format("%.1f@%.2f", o.OffHand.AverageHit or 0, o.OffHand.Speed or 0) or "-"))
end
for i, group in ipairs(build.skillsTab.socketGroupList) do
  if group.enabled then
    build.mainSocketGroup = i
    group.mainActiveSkill = 1
    build.buildFlag = true
    runCallback("OnFrame")
    local count = group.displaySkillList and #group.displaySkillList or 0
    for j = 1, count do
      group.mainActiveSkill = j
      build.buildFlag = true
      runCallback("OnFrame")
      local skill = group.displaySkillList[j]
      local ae = skill.activeEffect
      local ge = ae.grantedEffect
      local sets = ge.statSets or {}
      for k = 1, math.max(#sets, 1) do
        if #sets > 1 then
          ae.srcInstance.statSet = ae.srcInstance.statSet or {}
          ae.srcInstance.statSet[ge.id] = k
          build.buildFlag = true
          runCallback("OnFrame")
        end
        local label = ge.name .. (#sets > 1 and (" [" .. tostring(sets[k].label) .. "]") or "")
        report(label)
      end
      if #sets > 1 then ae.srcInstance.statSet[ge.id] = 1 end
    end
    group.mainActiveSkill = 1
  end
end
