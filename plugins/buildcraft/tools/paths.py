"""Paths and project settings used by the tools.

The project folder is the nearest folder, from the working directory upward, whose .mcp.json registers a "pob"
server (the environment variable BUILDCRAFT_PROJECT overrides the search). That server's env gives the three install
paths, so the pob MCP and these tools always agree:
  POB_DIRECTORY  the PoB GUI's Builds folder        POB_PATH  the engine checkout's src
  POB_CMD        luajit.exe
An optional buildcraft.json next to .mcp.json holds the project's own settings, all optional:
  plan          file name in the Builds folder that `plan:TITLE` specs read
  own_prefixes  file name prefixes of build files this project's scripts write (bc_ is always one)
  pythonpath    project folders (relative to the project) added after the plugin's tools, e.g. ["tools"]
  expr_module   module that NAME=EXPR specs are evaluated in (found on pythonpath)
  chaos_floor   chaos resistance floor of the stage rules (default 60)
  pob_gui       the PoB GUI's install folder, where its manifest.xml is (default: the parent of the Builds folder,
                right for the portable PoB; the installed one keeps Builds in Documents/Path of Building and itself in
                %APPDATA%/Path of Building Community)
"""
import json
import os
import sys

# Every tool prints Chinese and imports this module: UTF-8 output even under python -I, which ignores
# PYTHONIOENCODING (a cp950 console otherwise garbles it).
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass

TOOLS = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(TOOLS)
SKILL_DIR = os.path.join(PLUGIN, "skills", "buildcraft")
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)
from project import find_project  # noqa: E402  (re-exported for the tools)

ROOT = find_project()
if ROOT is None:
    raise SystemExit('No .mcp.json with a "pob" server in %s or any folder above it. Run the tools from the project '
                     'folder (the one /buildcraft:setup set up), or set BUILDCRAFT_PROJECT to it.' % os.getcwd())
_env = json.load(open(os.path.join(ROOT, ".mcp.json"), encoding="utf-8"))["mcpServers"]["pob"]["env"]

BUILDS = _env["POB_DIRECTORY"].replace("\\", "/")
ENGINE_SRC = _env["POB_PATH"].replace("\\", "/")
LUAJIT = _env["POB_CMD"].replace("\\", "/")

_cfg_path = os.path.join(ROOT, "buildcraft.json")
CONFIG = json.load(open(_cfg_path, encoding="utf-8")) if os.path.isfile(_cfg_path) else {}
PLAN = BUILDS + "/" + CONFIG["plan"] if CONFIG.get("plan") else None
OWN_PREFIXES = ("bc_",) + tuple(p for p in CONFIG.get("own_prefixes", ()) if p != "bc_")
EXTRA_PATHS = [os.path.normpath(os.path.join(ROOT, p)) for p in CONFIG.get("pythonpath", ())]
EXPR_MODULE = CONFIG.get("expr_module")
CHAOS_FLOOR = int(CONFIG.get("chaos_floor", 60))
GUI_DIR = (CONFIG.get("pob_gui") or os.path.dirname(BUILDS.rstrip("/"))).replace("\\", "/")
for _p in EXTRA_PATHS:              # after the plugin's own tools, so a project module never shadows one of them
    if _p not in sys.path:
        sys.path.append(_p)


def plan_path():
    """PLAN, or a clear error when the project names no plan file."""
    if not PLAN:
        raise SystemExit('plan:TITLE needs "plan" (a file name in the Builds folder) in %s' % _cfg_path)
    return PLAN


# Timeless jewel tables. PoB ships them compressed and unpacks one into a .bin next to it the first time a build needs
# it; the headless engine can only do that through zlib (tools/lua/bc_headless.lua), using the zlib1.dll PoB ships
# next to its exe. A fresh clone has only the compressed Glorious Vanity parts: tools/rebuild_gv.py unpacks them, and
# engine.run_lua checks that table before and after every run (a run without zlib, or the pob MCP without zlib,
# empties it).
TIMELESS_DIR = ENGINE_SRC + "/Data/TimelessJewelData"
GV_BIN = TIMELESS_DIR + "/GloriousVanity.bin"
GV_MIN = 10 * 1024 * 1024       # the real table is about 50 MB; an emptied or missing one is far below this
ZLIB = GUI_DIR + "/zlib1.dll"
