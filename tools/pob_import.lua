-- Import a character straight from GGG's API using Path of Building's own import code, headless.
-- Run with the PoB src directory as cwd (see pob_headless.sh --import).
-- Args: <CharacterName> <projectRoot> [--league-check]
--
-- PoB's GUI runtime provides background "subscripts" (OAuth callback server, HTTP via lcurl). Headless PoB
-- stubs those out, so this file supplies:
--   * LaunchSubScript: runs the subscript synchronously, then reports back through launch:OnSubFinished
--   * an lcurl stand-in that shells out to curl (secrets go through temp files, never the command line)
--   * OpenURL via wslview (opens GGG's login page in the Windows browser)
-- Tokens are kept in <projectRoot>/.secrets/poe_oauth.json (mode 600), not in PoB's settings.

local args = {}
for i = 1, #arg do args[i] = arg[i] end
local charName, root = args[1], args[2]
local flags = {}
for i = 3, #args do flags[args[i]:gsub("^%-%-", "")] = true end
assert(charName and root, "usage: pob_import.lua <CharacterName> <projectRoot> [--league-check]")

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

local function shq(s) return "'" .. tostring(s):gsub("'", "'\\''") .. "'" end
local function slurp(path)
  local fh = io.open(path, "rb"); if not fh then return "" end
  local s = fh:read("*a"); fh:close(); return s
end
local function spit(path, s, mode)
  local fh = assert(io.open(path, "wb")); fh:write(s); fh:close()
  if mode then os.execute("chmod " .. mode .. " " .. shq(path)) end
end

---------------------------------------------------------------------------------------------------
-- lcurl stand-in (only what PoB's DownloadPage subscript uses)
local curl = {
  OPT_HTTPHEADER = "HTTPHEADER", OPT_USERAGENT = "USERAGENT", OPT_ACCEPT_ENCODING = "ACCEPT_ENCODING",
  OPT_FOLLOWLOCATION = "FOLLOWLOCATION", OPT_POST = "POST", OPT_POSTFIELDS = "POSTFIELDS",
  OPT_IPRESOLVE = "IPRESOLVE", OPT_PROXY = "PROXY", OPT_SSL_VERIFYPEER = "SSL_VERIFYPEER",
  OPT_SSL_VERIFYHOST = "SSL_VERIFYHOST", INFO_RESPONSE_CODE = "RESPONSE_CODE",
}
function curl.easy()
  local e = { opts = {}, code = 0 }
  function e:setopt(k, v) self.opts[k] = v end
  function e:setopt_url(u) self.url = u end
  function e:setopt_headerfunction(f) self.hf = f end
  function e:setopt_writefunction(f) self.wf = f end
  function e:getinfo(k) return self.code end
  function e:close() end
  function e:perform()
    local hdrIn, bodyIn, hdrOut, bodyOut = os.tmpname(), os.tmpname(), os.tmpname(), os.tmpname()
    spit(hdrIn, table.concat(self.opts.HTTPHEADER or {}, "\n") .. "\n", "600")
    local cmd = { "curl", "-sS", "--compressed", "-D", shq(hdrOut), "-o", shq(bodyOut), "-w", "'%{http_code}'",
      "-H", "@" .. shq(hdrIn) }
    if self.opts.USERAGENT then cmd[#cmd + 1] = "-A " .. shq(self.opts.USERAGENT) end
    if self.opts.FOLLOWLOCATION then cmd[#cmd + 1] = "-L" end
    if self.opts.POST or self.opts.POSTFIELDS then
      spit(bodyIn, self.opts.POSTFIELDS or "", "600")
      cmd[#cmd + 1] = "--data-binary @" .. shq(bodyIn)
    end
    cmd[#cmd + 1] = shq(self.url)
    local p = io.popen(table.concat(cmd, " ") .. " 2>&1")
    local out = p:read("*a")
    local ok = p:close()
    local code = tonumber(out:match("(%d%d%d)$") or "")
    local header, body = slurp(hdrOut), slurp(bodyOut)
    for _, f in ipairs({ hdrIn, bodyIn, hdrOut, bodyOut }) do os.remove(f) end
    if not code then
      return nil, { msg = function() return "curl failed: " .. out end }
    end
    self.code = code
    if self.hf then self.hf(header) end
    if self.wf and #body > 0 then self.wf(body) end
    return true
  end
  return e
end

---------------------------------------------------------------------------------------------------
-- Synchronous subscripts
local queue, nextId = {}, 1
function LaunchSubScript(scriptText, funcList, subList, ...)
  local id = nextId; nextId = nextId + 1
  queue[#queue + 1] = { id = id, text = scriptText, args = { ... }, n = select("#", ...) }
  return id
end
function OpenURL(url)
  print("Opening GGG login in your Windows browser (you have 60 seconds to authorize).")
  print("If no browser tab opens, open this URL yourself:\n" .. url)
  -- Not wslview/cmd.exe: cmd splits the URL at every '&'. PowerShell's Start-Process gets it as one string.
  local psUrl = url:gsub("'", "''")
  os.execute("powershell.exe -NoProfile -NonInteractive -Command " .. shq("Start-Process '" .. psUrl .. "'") .. " >/dev/null 2>&1")
end
function Copy() end
function SetForeground() end

local function pump()
  while #queue > 0 do
    local job = table.remove(queue, 1)
    local env = setmetatable({}, { __index = _G })
    env.require = function(name)
      if name == "lcurl.safe" then return curl end
      return require(name)
    end
    local fn = assert(loadstring(job.text, "=subscript"))
    setfenv(fn, env)
    local res = { pcall(fn, unpack(job.args, 1, job.n)) }
    if not launch.subScripts[job.id] then
      -- registered after LaunchSubScript returned; nothing listening
    elseif res[1] then
      launch:OnSubFinished(job.id, unpack(res, 2, table.maxn(res)))
    else
      launch:OnSubError(job.id, res[2])
    end
  end
end

---------------------------------------------------------------------------------------------------
-- Token storage
local secretsDir = root .. "/.secrets"
local tokenFile = secretsDir .. "/poe_oauth.json"
os.execute("mkdir -p " .. shq(secretsDir) .. " && chmod 700 " .. shq(secretsDir))
local saved = dkjson.decode(slurp(tokenFile)) or {}
main.api = new("PoEAPI"):PoEAPI(saved.access_token, saved.refresh_token, saved.expiry)
local function saveTokens()
  if main.api.authToken then
    spit(tokenFile, dkjson.encode({ access_token = main.api.authToken, refresh_token = main.api.refreshToken,
      expiry = main.api.tokenExpiry }), "600")
  end
end

-- Smoke test of the HTTP path without any credentials or personal data
if flags["league-check"] then
  launch:DownloadPage("https://api.pathofexile.com/league?realm=poe2", function(response, errMsg)
    print("league endpoint:", errMsg or "OK", response and response.body and #response.body .. " bytes")
  end)
  pump()
  local ok, socket = pcall(require, "socket")
  if not ok then print("LuaSocket: FAILED to load: " .. tostring(socket)); return end
  local server = socket.tcp4()
  local bound, berr = server:bind("localhost", 49082)
  print("LuaSocket:", "loaded", bound and "callback port 49082 bindable" or ("bind failed: " .. tostring(berr)))
  server:close()
  return
end

local function login()
  local authErr
  main.api:FetchAuthToken(function(_, err) authErr = err end)
  pump()
  assert(main.api.authToken, "login failed: " .. tostring(authErr))
  saveTokens()
  print("Logged in; token saved to .secrets/poe_oauth.json")
end
if not main.api.authToken then login() end

local body, err
main.api:DownloadCharacter("poe2", charName, function(b, e) body, err = b, e end)
pump()
if err == main.api.ERROR_NO_AUTH then
  -- refresh token expired or revoked: log in again once
  login()
  body, err = nil, nil
  main.api:DownloadCharacter("poe2", charName, function(b, e) body, err = b, e end)
  pump()
end
saveTokens() -- a refresh may have rotated the tokens
os.remove("poe_api_response.json") -- PoB's debug copy in vendor/pob/src; we keep our own below
assert(not err, "character download failed: " .. tostring(err))
assert(type(body) == "string", "no character data received")

local stamp = os.date("%Y%m%d-%H%M%S")
os.execute("mkdir -p " .. shq(root .. "/builds/raw"))
spit(root .. "/builds/raw/" .. charName .. "-" .. stamp .. ".json", body)

local decoded = assert(dkjson.decode(body), "could not decode character JSON")
local char = assert(decoded.character, "response has no 'character'")

-- Import exactly like PoB's "Passive Tree and Jewels" + "Items and Skills" buttons
newBuild()
build.importTab:ImportPassiveTreeAndJewels(char)
runCallback("OnFrame")
build.importTab:ImportItemsAndSkills(char)
runCallback("OnFrame")
build.importTab.lastCharacterHash = common.sha1(charName)
build.buildFlag = true
runCallback("OnFrame")

local xmlText = assert(build:SaveDB(charName), "could not compose build XML")
spit(root .. "/builds/" .. charName .. ".xml", xmlText)

print(string.format("Imported %s: level %s %s", charName, tostring(char.level), tostring(char.class)))
print("Saved builds/" .. charName .. ".xml and builds/raw/" .. charName .. "-" .. stamp .. ".json")
print("quest_stats from GGG (" .. tostring(char.passives and char.passives.quest_stats and #char.passives.quest_stats) .. " lines):")
for _, s in ipairs((char.passives and char.passives.quest_stats) or {}) do print("   " .. tostring(s)) end
print("Quest rewards as PoB's import set them:")
for _, quest in ipairs(data.questRewards) do
  if quest.useConfig and quest.Stat then
    local var = "quest" .. quest.Description .. quest.Area .. quest.Info
    print(string.format("   %-5s %s / %s / %s", tostring(build.configTab.input[var]), quest.Description, quest.Area, quest.Info))
  end
end
