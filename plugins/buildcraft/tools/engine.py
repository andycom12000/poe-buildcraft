"""Run a Lua script from tools/lua inside the PoB engine checkout (headless)."""
import contextlib
import glob
import os
import re
import shutil
import subprocess
import tempfile

from paths import BUILDS, ENGINE_SRC, EXTRA_PATHS, GUI_DIR, GV_BIN, GV_MIN, LUAJIT, TIMELESS_DIR, TOOLS, ZLIB

ENGINE_CHECKOUT = os.path.dirname(ENGINE_SRC)
VERSION_RE = re.compile(r'<Version\b[^>]*?\bnumber="([^"]+)"')


def parse_version(text):
    """The PoB version in a manifest.xml. Both shapes match:
    <Version number="2.69.0" />  and  <Version branch="master" number="2.69.0" platform="win32"/>."""
    m = VERSION_RE.search(text or '')
    return m.group(1) if m else None


def _manifest_version(path):
    try:
        with open(path, encoding='utf-8') as f:
            return parse_version(f.read())
    except OSError:
        return None


def engine_version(src=ENGINE_SRC):
    """Version of the engine checkout (<engine src>/../manifest.xml), None when unreadable."""
    return _manifest_version(os.path.join(os.path.dirname(src), 'manifest.xml'))


def gui_version(gui=GUI_DIR):
    """Version of the user's PoB GUI (manifest.xml in its install folder, paths.GUI_DIR), None when unreadable."""
    return _manifest_version(os.path.join(gui, 'manifest.xml'))


def version_check(engine_v, gui_v, ok=None):
    """Return a WARN line when the versions differ and POB_VERSION_MISMATCH_OK=1, '' when they agree or one is
    unknown. Raise RuntimeError when they differ otherwise."""
    if not engine_v or not gui_v or engine_v == gui_v:
        return ''
    if ok is None:
        ok = os.environ.get('POB_VERSION_MISMATCH_OK') == '1'
    if ok:
        return 'WARN engine PoB %s, GUI PoB %s\n' % (engine_v, gui_v)
    co = ENGINE_CHECKOUT
    raise RuntimeError(
        'engine PoB %s differs from GUI PoB %s: numbers measured here are not the ones the GUI shows.\n'
        '  git -C %s fetch --tags origin\n'
        '  git -C %s checkout v%s\n'
        'then measure again. (POB_VERSION_MISMATCH_OK=1 runs anyway and prints a WARN line.)'
        % (engine_v, gui_v, co, co, gui_v))


def tag_of(name):
    """The tag batch_stats.lua prints for a file argument: a name relative to the builds directory keeps its
    path without .xml, an absolute path gives its basename without .xml; a leading _tmp_m_ is dropped."""
    s = name.replace('\\', '/')
    if re.match(r'^([A-Za-z]:)?/', s):
        s = s.rsplit('/', 1)[-1]
    return re.sub(r'\.xml$', '', re.sub(r'^_tmp_m_', '', s))


@contextlib.contextmanager
def workdir():
    """A private temp directory outside the Builds folder, removed afterwards."""
    d = tempfile.mkdtemp(prefix='poe_tools_')
    try:
        yield d.replace('\\', '/')
    finally:
        shutil.rmtree(d, ignore_errors=True)


def gv_size():
    """Size of the engine's GloriousVanity.bin, 0 when it is missing."""
    try:
        return os.path.getsize(GV_BIN)
    except OSError:
        return 0


def lua_script(script):
    """Path of a Lua script: tools/lua of the plugin first, then lua/ in each project pythonpath folder."""
    for d in [os.path.join(TOOLS, "lua")] + [os.path.join(p, "lua") for p in EXTRA_PATHS]:
        p = os.path.join(d, script)
        if os.path.isfile(p):
            return p
    raise FileNotFoundError("no Lua script %s in tools/lua or a project pythonpath folder's lua/" % script)


def fresh_tables(folder=TIMELESS_DIR):
    """Names of the timeless jewel tables whose unpacked .bin PoB can read as it is: not empty, and newer than the
    compressed source it came from (NAME.zip or NAME.zip.part0, part1 ...). A stale or empty one is unpacked again."""
    names = []
    for b in sorted(glob.glob(os.path.join(folder, '*.bin'))):
        name = os.path.basename(b)[:-len('.bin')]
        sources = glob.glob(os.path.join(folder, name + '.zip')) + glob.glob(os.path.join(folder, name + '.zip.part*'))
        if sources and os.path.getsize(b) > 0 and os.path.getmtime(b) > max(os.path.getmtime(s) for s in sources):
            names.append(name)
    return names


def run_lua(script, args, timeout=900):
    """Run tools/lua/<script> with the engine's src as working directory (the scripts load HeadlessWrapper.lua
    relative to it, then bc_headless.lua). Returns stdout + stderr as text, with a WARN line first when the engine
    and GUI versions differ and POB_VERSION_MISMATCH_OK=1. Raises if the versions differ otherwise, if a timeless
    jewel table could not be unpacked (no zlib1.dll), or if the Glorious Vanity table was damaged by the run."""
    warn = version_check(engine_version(), gui_version())
    before = gv_size()
    if before < GV_MIN:
        raise RuntimeError("GloriousVanity.bin is missing or %d bytes: run python tools/rebuild_gv.py" % before)
    env = dict(os.environ)
    env["LUA_PATH"] = "../runtime/lua/?.lua;../runtime/lua/?/init.lua;%s/?.lua;;" % os.path.join(
        TOOLS, "lua").replace("\\", "/")
    env["LUA_CPATH"] = "../runtime/?.dll;;"
    env["BC_ZLIB"] = ZLIB if os.path.isfile(ZLIB) else ""
    env["BC_FRESH_BIN"] = ",".join(fresh_tables())
    p = subprocess.run([LUAJIT, lua_script(script)] + [str(a) for a in args], cwd=ENGINE_SRC, env=env,
                       capture_output=True, timeout=timeout)
    out = p.stdout.decode("utf-8", "replace") + p.stderr.decode("utf-8", "replace")
    fail = [line for line in out.splitlines() if line.startswith("BC_FAIL")]
    if fail:
        raise RuntimeError("%s. The numbers would leave out the timeless jewel. PoB keeps zlib1.dll next to its exe: "
                           "check that %s exists (pob_gui in buildcraft.json is PoB's install folder)" % (fail[0], ZLIB))
    size = gv_size()
    if size < GV_MIN:
        raise RuntimeError("GloriousVanity.bin went from %d to %d bytes during the run: run python tools/rebuild_gv.py"
                           % (before, size))
    return warn + out
