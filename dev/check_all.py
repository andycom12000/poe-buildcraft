"""Every check of this repo that needs no PoB install, for before a commit.

usage: python dev/check_all.py

Runs, in order, and exits 1 when any fails:
  1. the unit tests in dev/tests (the plugin's tools against a throwaway project, poe2opt's pure Python pieces)
  2. poe2opt/tests/test_rules.py (rules poe2opt's code enforces; a process of its own: its `engine` is poe2opt's)
  3. poe2opt's engine tests, only when this branch or the working tree changes poe2opt/lua/ or poe2opt/engine.py
     (about 20 seconds with 8 luajit processes; skipped by the tests themselves where no engine is configured)
  4. dev/check_docs.py (the documents: quoted lines, links, private words, skill size)
  5. the private words in the messages of the commits not on origin/main yet (check_docs.py --commits)
  6. claude plugin validate on the marketplace and the plugin, when the claude command is on PATH

The plugin's engine is checked by tools/doctor.py from a project folder that /buildcraft:setup set up; it is not run
here. dev/hooks/pre-push runs this before every push; CI (.github/workflows/check.yml) on every pull request.
"""
import os
import shutil
import subprocess
import sys

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding='utf-8')
    except (AttributeError, ValueError):
        pass

DEV = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(DEV)


def step(name, cmd):
    print('== %s' % name, flush=True)
    code = subprocess.run(cmd, cwd=ROOT).returncode
    print('== %s: %s\n' % (name, 'ok' if code == 0 else 'FAILED (exit %d)' % code), flush=True)
    return code == 0


ENGINE_PATHS = ('poe2opt/lua/', 'poe2opt/engine.py')


def git_out(args):
    p = subprocess.run(['git'] + args, cwd=ROOT, capture_output=True)
    return p.stdout.decode('utf-8', 'replace').split() if p.returncode == 0 else None


def engine_touched():
    """True when the branch (since it left origin/main) or the working tree changes the engine side of poe2opt."""
    base = git_out(['merge-base', 'origin/main', 'HEAD'])
    changed = set(git_out(['diff', '--name-only', base[0]] if base else ['diff', '--name-only', 'HEAD']) or [])
    changed |= set(git_out(['ls-files', '--others', '--exclude-standard', 'poe2opt']) or [])
    return any(f.startswith(ENGINE_PATHS) for f in changed)


def main():
    py = [sys.executable, '-X', 'utf8']
    ok = step('unit tests', py + ['-m', 'unittest', 'discover', '-s', os.path.join(DEV, 'tests')])
    ok = step('poe2opt rules', py + ['-m', 'unittest', 'discover', '-s', os.path.join(ROOT, 'poe2opt', 'tests'),
                                     '-p', 'test_rules.py']) and ok
    if engine_touched():
        ok = step('poe2opt engine tests (poe2opt/lua or engine.py changed)',
                  py + ['-m', 'unittest', 'discover', '-s', os.path.join(ROOT, 'poe2opt', 'tests'),
                        '-p', 'test_engine.py']) and ok
    else:
        print('== poe2opt engine tests: skipped (poe2opt/lua and engine.py unchanged)\n')
    ok = step('documents', py + [os.path.join(DEV, 'check_docs.py')]) and ok
    if git_out(['rev-parse', '--verify', '--quiet', 'origin/main']):
        ok = step('commit messages', py + [os.path.join(DEV, 'check_docs.py'), '--commits', 'origin/main..HEAD']) and ok
    else:
        print('== commit messages: skipped (no origin/main)\n')
    claude = shutil.which('claude')
    if claude:
        ok = step('marketplace', [claude, 'plugin', 'validate', ROOT]) and ok
        ok = step('plugin', [claude, 'plugin', 'validate', os.path.join(ROOT, 'plugins', 'buildcraft')]) and ok
    else:
        print('== claude plugin validate: skipped (no claude command on PATH)\n')
    print('all checks passed' if ok else 'some checks FAILED')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
