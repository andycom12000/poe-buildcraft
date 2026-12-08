"""Check that everything the buildcraft tools need is installed and wired together. Windows only.

usage: python tools/doctor.py            run from the project folder (the one whose .mcp.json registers "pob")

Prints one line per check, PASS / WARN / FAIL with what to do, and exits 1 when any check FAILs:
  python      Python 3.9 or later
  git         git on PATH
  node        Node 20 or later on PATH (the pob MCP needs it)
  project     a .mcp.json with a "pob" server, from the working directory upward
  pob-mcp     the server's build/index.js exists (pob-mcp cloned, npm install, npm run build)
  builds      POB_DIRECTORY exists, and the PoB GUI's manifest.xml is found (buildcraft.json "pob_gui", else the
              parent of the Builds folder)
  engine      POB_PATH is a PoB checkout's src (HeadlessWrapper.lua is there)
  luajit      POB_CMD runs (luajit -v) and can parse every Lua file of the engine
  version     engine and GUI are the same PoB version (else the two git commands that fix it)
  gv          the engine's GloriousVanity.bin is rebuilt (else: python tools/rebuild_gv.py)
  zlib        LuaJIT loads the zlib1.dll next to PoB's exe, which unpacks the other timeless jewel tables (else a
              build with one of those jewels stops with an error)
  example     the plugin's example build measures the numbers in tools/example/expected.json
"""
import glob
import json
import os
import re
import shutil
import subprocess
import sys

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding='utf-8')
    except (AttributeError, ValueError):
        pass

TOOLS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TOOLS)
RESULTS = []


def report(state, name, text):
    RESULTS.append(state)
    print('%-4s  %-8s %s' % (state, name, text))


def run(cmd, **kw):
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=kw.pop('timeout', 120), **kw)
        return p.returncode, (p.stdout + p.stderr).decode('utf-8', 'replace').strip()
    except (OSError, subprocess.SubprocessError) as e:
        return None, str(e)


def version_tuple(text):
    m = re.search(r'(\d+)\.(\d+)', text or '')
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


def check_programs():
    v = sys.version_info
    report('PASS' if v >= (3, 9) else 'FAIL', 'python', '%d.%d.%d' % v[:3] + ('' if v >= (3, 9) else
           ': install Python 3.9 or later (winget install Python.Python.3.12)'))
    code, out = run(['git', '--version'])
    report('PASS' if code == 0 else 'FAIL', 'git', out if code == 0 else 'not found: winget install Git.Git')
    code, out = run(['node', '--version'])
    if code == 0 and version_tuple(out) >= (20, 0):
        report('PASS', 'node', out)
    else:
        report('FAIL', 'node', (out if code == 0 else 'not found') + ': install Node 20 or later (winget install OpenJS.NodeJS.LTS)')


def check_project():
    """The pob server's settings, or None (then the rest cannot be checked)."""
    from project import find_project
    root = find_project()
    if not root:
        report('FAIL', 'project', 'no .mcp.json with a "pob" server in %s or above: run /buildcraft:setup' % os.getcwd())
        return None, None
    server = json.load(open(os.path.join(root, '.mcp.json'), encoding='utf-8'))['mcpServers']['pob']
    env = server.get('env', {})
    missing = [k for k in ('POB_DIRECTORY', 'POB_PATH', 'POB_CMD') if not env.get(k)]
    if missing:
        report('FAIL', 'project', '%s: the pob server has no %s' % (os.path.join(root, '.mcp.json'), ', '.join(missing)))
        return None, None
    report('PASS', 'project', root)
    index = (server.get('args') or [''])[0]
    if index and os.path.isfile(index):
        report('PASS', 'pob-mcp', index)
    else:
        report('FAIL', 'pob-mcp', 'no %s: in the pob-mcp folder run npm install, then npm run build' % (index or 'args[0]'))
    return root, env


def check_paths(env):
    ok = True
    builds, src, luajit = env['POB_DIRECTORY'], env['POB_PATH'], env['POB_CMD']
    from paths import GUI_DIR as gui
    if not os.path.isdir(builds):
        report('FAIL', 'builds', '%s does not exist: POB_DIRECTORY is the Builds folder of the PoB you use' % builds)
        ok = False
    elif not os.path.isfile(os.path.join(gui, 'manifest.xml')):
        report('WARN', 'builds', 'no manifest.xml in %s: the GUI version cannot be read, so it is not compared; set '
               '"pob_gui" in buildcraft.json to the PoB install folder' % gui)
    else:
        report('PASS', 'builds', builds)
    if os.path.isfile(os.path.join(src, 'HeadlessWrapper.lua')):
        report('PASS', 'engine', src)
    else:
        report('FAIL', 'engine', 'no HeadlessWrapper.lua in %s: POB_PATH is the src folder of a PathOfBuilding git clone' % src)
        ok = False
    code, out = run([luajit, '-v'])
    if code != 0:
        report('FAIL', 'luajit', '%s -v failed (%s). If it says a DLL is missing, install the Microsoft Visual C++ '
               'Redistributable (x64)' % (luajit, out[:200]))
        return False
    if not ok:
        report('WARN', 'luajit', out + '; the engine source is not checked (no engine)')
        return False
    files = sorted(glob.glob(os.path.join(src, '**', '*.lua'), recursive=True))
    # The list goes in on stdin as paths relative to src, and LuaJIT runs in src, as the engine does. LuaJIT opens
    # files through the ANSI code page, so absolute paths with non-ASCII folder names would fail to open here
    # while the engine itself works.
    listing = '\n'.join(os.path.relpath(f, src).replace('\\', '/') for f in files) + '\n'
    # parse only, as the engine loads them: a first line starting with # is a comment (batch_stats.lua does the same)
    script = ('for f in io.lines() do local h = io.open(f, "rb") if not h then print("OPEN " .. f) else '
              'local s = h:read("*a") h:close() if s:sub(1, 1) == "#" then s = "--" .. s end '
              'local ok, err = loadstring(s, "@" .. f) if not ok then print("BAD " .. tostring(err)) end end end')
    code, msg = run([luajit, '-e', script], timeout=300, cwd=src, input=listing.encode('utf-8'))
    unopened = [l[5:] for l in msg.splitlines() if l.startswith('OPEN ')]
    if unopened:
        report('FAIL', 'luajit', '%s cannot open %d engine file(s) in %s, e.g. %s'
               % (out.split(' -- ')[0], len(unopened), src, unopened[0][:200]))
        return False
    bad = [l[4:] for l in msg.splitlines() if l.startswith('BAD ')]
    if code != 0:
        bad.append(msg[:300])
    if bad:
        report('FAIL', 'luajit', '%s cannot parse %d engine file(s), e.g. %s: this PoB needs a newer LuaJIT 2.1'
               % (out, len(bad), bad[0][:200]))
        return False
    report('PASS', 'luajit', '%s; parsed %d engine files' % (out.split(' -- ')[0], len(files)))
    return True


def check_version_and_gv():
    import engine
    ev, gv = engine.engine_version(), engine.gui_version()
    try:
        engine.version_check(ev, gv, ok=False)
        report('PASS' if ev and gv else 'WARN', 'version', 'engine %s, GUI %s' % (ev, gv) +
               ('' if ev and gv else ' (one is unknown, not compared)'))
        same = True
    except RuntimeError as e:
        report('FAIL', 'version', str(e).replace('\n', ' | '))
        same = False
    check_zlib()
    size = engine.gv_size()
    from paths import GV_MIN
    if size >= GV_MIN:
        report('PASS', 'gv', 'GloriousVanity.bin %d bytes' % size)
        return same, ev
    report('FAIL', 'gv', 'GloriousVanity.bin is missing or %d bytes: run python tools/rebuild_gv.py' % size)
    return False, ev


def check_zlib():
    from paths import LUAJIT, ZLIB
    target = ZLIB if os.path.isfile(ZLIB) else 'zlib1'
    try:
        p = subprocess.run([LUAJIT, '-e', "io.write(pcall(require('ffi').load, [[%s]]) and 'ok' or 'no')" % target],
                           capture_output=True, timeout=60)
        ok = p.stdout.decode('utf-8', 'replace').strip() == 'ok'
    except (OSError, subprocess.SubprocessError):
        ok = False
    if ok:
        report('PASS', 'zlib', '%s loads: every timeless jewel can be measured' % target)
    else:
        report('WARN', 'zlib', 'no zlib1.dll loads (looked for %s, then zlib1 by name): a build with a timeless jewel '
               'other than Glorious Vanity will stop with an error. PoB keeps zlib1.dll next to its exe; set '
               '"pob_gui" in buildcraft.json to that folder' % ZLIB)


def check_example(engine_v):
    exp = json.load(open(os.path.join(TOOLS, 'example', 'expected.json'), encoding='utf-8'))
    path = os.path.join(TOOLS, 'example', exp['file']).replace('\\', '/')
    import engine
    import measure
    with engine.workdir():
        text = engine.run_lua('batch_stats.lua', [engine.BUILDS, path])
    rows, _ = measure.parse(text)
    d = rows.get(engine.tag_of(path))
    if not d:
        report('FAIL', 'example', 'the engine printed no result for %s:\n%s' % (path, text[-600:]))
        return
    got = {k: int(round(d[k] or 0)) for k in ('comb', 'hit', 'ehp')}
    want = {k: exp[k] for k in ('comb', 'hit', 'ehp')}
    words = '合計 DPS %d, 擊中 DPS %d, EHP %d' % (got['comb'], got['hit'], got['ehp'])
    if got == want:
        report('PASS', 'example', words + ' (as expected on PoB %s)' % exp['pob'])
    elif engine_v != exp['pob']:
        report('WARN', 'example', '%s; expected %s on PoB %s, this engine is PoB %s: a PoB release can change the '
               'numbers, so this is not a fault by itself' % (words, want, exp['pob'], engine_v))
    else:
        report('FAIL', 'example', '%s; expected %s on the same PoB %s: something in the tool chain differs'
               % (words, want, exp['pob']))


def main():
    check_programs()
    root, env = check_project()
    if env:
        os.environ.setdefault('BUILDCRAFT_PROJECT', root)
    if env and check_paths(env):
        same, ev = check_version_and_gv()
        if same:
            check_example(ev)
        else:
            report('FAIL', 'example', 'not measured: fix the lines above first')
    print('doctor: %d PASS, %d WARN, %d FAIL' % tuple(RESULTS.count(s) for s in ('PASS', 'WARN', 'FAIL')))
    return 1 if 'FAIL' in RESULTS else 0


if __name__ == '__main__':
    sys.exit(main())
