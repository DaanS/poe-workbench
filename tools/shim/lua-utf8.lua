-- ASCII stand-in for the lua-utf8 C module that Path of Building ships as a DLL.
-- Headless PoB only uses it for number formatting and text-box caret movement.
local M = {}
for k, v in pairs(string) do M[k] = v end
function M.next(s, i, step)
  local j = (i or 0) + (step or 1)
  if j < 1 or j > #s then return nil end
  return j
end
return M
