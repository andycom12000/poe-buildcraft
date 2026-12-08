-- bc_headless: every tools/lua script requires it right after runfile("HeadlessWrapper.lua").
-- engine.run_lua puts this folder on LUA_PATH and sets the two environment variables read here.
--
-- Timeless jewel tables. The headless wrapper's Inflate returns "", so a table PoB has to unpack loads empty and
-- the jewel changes nothing, with no error (Glorious Vanity was safe only because tools/rebuild_gv.py prepares its
-- .bin). Inflate here uses zlib: BC_ZLIB (the zlib1.dll PoB ships next to its exe), else a zlib1 found by name.
-- With neither it prints a BC_FAIL line, which engine.run_lua raises as an error.
-- NewFileSearch reports a table's .bin as up to date only when BC_FRESH_BIN lists it (engine.run_lua checks that it
-- is non-empty and newer than its compressed source), so PoB reads it instead of unpacking again; for any other
-- table PoB unpacks the compressed source and rewrites the .bin (Modules/DataJewelFileLoader.lua).
--
-- Dev-mode autosave. A PoB git checkout runs in dev mode, which can save the build it leaves to
-- buildPath/~~temp~~.xml when another one is loaded (Modules/Build.lua, buildMode:Shutdown). A two-build run of
-- these scripts made no such save on 2026-12-08; switched off anyway, as the pob MCP's bridge does.
local ffi = require("ffi")
ffi.cdef[[ int uncompress(uint8_t *dest, unsigned long *destLen, const uint8_t *source, unsigned long sourceLen); ]]

local zlib
for _, name in ipairs({ os.getenv("BC_ZLIB") or "", "zlib1" }) do
  if name ~= "" then
    local ok, lib = pcall(ffi.load, name)
    if ok then zlib = lib break end
  end
end

function Inflate(data)
  if not data or #data == 0 then return "" end
  if not zlib then
    io.stderr:write("BC_FAIL no zlib1.dll, so a timeless jewel table could not be unpacked (BC_ZLIB="
      .. tostring(os.getenv("BC_ZLIB")) .. ", and no zlib1 found by name)\n")
    return ""
  end
  local size = math.max(#data * 4, 65536)
  while size <= 1024 * 1024 * 1024 do
    local buf = ffi.new("uint8_t[?]", size)
    local len = ffi.new("unsigned long[1]", size)
    local rc = zlib.uncompress(buf, len, data, #data)
    if rc == 0 then return ffi.string(buf, len[0]) end
    if rc ~= -5 then break end      -- -5 is Z_BUF_ERROR: the buffer was too small
    size = size * 2
  end
  io.stderr:write("BC_FAIL zlib could not unpack " .. #data .. " bytes of a timeless jewel table\n")
  return ""
end

local fresh = {}
for name in (os.getenv("BC_FRESH_BIN") or ""):gmatch("[^,]+") do fresh[name] = true end
local engineSearch = NewFileSearch
function NewFileSearch(path, ...)
  local name = path:match("TimelessJewelData/([^/\\]+)%.bin$")
  if name then
    if fresh[name] then
      return { GetFileName = function() return path end, GetFileModifiedTime = function() return 2e9 end }
    end
    return nil
  end
  return engineSearch(path, ...)
end

if launch and launch.main then launch.main.disableDevAutoSave = true end
if main then main.disableDevAutoSave = true end
