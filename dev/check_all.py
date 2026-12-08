"""Every check of this repo that needs no PoB install, for before a commit.

usage: python dev/check_all.py

Runs, in order, and exits 1 when any fails:
  1. the unit tests in dev/tests (the plugin's tools against a throwaway project)
  2. dev/check_docs.py (the documents: quoted lines, links, private words, skill size)
  3. claude plugin validate on the marketplace and the plugin, when the claude command is on PATH

The engine is checked by tools/doctor.py from a project folder that /buildcraft:setup set up; it is not run here.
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


def main():
    py = [sys.executable, '-X', 'utf8']
    ok = step('unit tests', py + ['-m', 'unittest', 'discover', '-s', os.path.join(DEV, 'tests')])
    ok = step('documents', py + [os.path.join(DEV, 'check_docs.py')]) and ok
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
