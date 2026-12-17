"""Turn on this repo's git hooks, and the PoB2 engine fork's commit-msg hook. Run once per clone; again is harmless.

usage: python dev/install_hooks.py

  - git config core.hooksPath dev/hooks. The setting is shared by every worktree of the clone; a checkout whose
    branch has no dev/hooks yet runs no hook. dev/hooks/commit-msg: no private word in the commit message.
    dev/hooks/pre-push: dev/check_all.py.
  - dev/hooks/fork-commit-msg becomes the commit-msg hook of the engine fork (the git checkout around "engine" in
    poe2opt/local.json, or POE2OPT_ENGINE): fork commits name no upstream issue or pull request. A different
    commit-msg hook already there is left alone and reported.
"""
import filecmp
import json
import os
import shutil
import subprocess
import sys

DEV = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(DEV)


def git(args, cwd):
    p = subprocess.run(['git'] + args, cwd=cwd, capture_output=True, text=True)
    if p.returncode:
        raise SystemExit('git %s (in %s): %s' % (' '.join(args), cwd, p.stderr.strip()))
    return p.stdout.strip()


def engine_dir():
    path = os.path.join(ROOT, 'poe2opt', 'local.json')
    cfg = json.load(open(path, encoding='utf-8')) if os.path.isfile(path) else {}
    return os.environ.get('POE2OPT_ENGINE') or cfg.get('engine')


def main():
    git(['config', 'core.hooksPath', 'dev/hooks'], ROOT)
    print('core.hooksPath = dev/hooks')
    engine = engine_dir()
    if not engine:
        print('no engine configured: the fork hook is not installed')
        return 0
    hooks = git(['rev-parse', '--git-path', 'hooks'], engine)
    hooks = hooks if os.path.isabs(hooks) else os.path.join(engine, hooks)
    os.makedirs(hooks, exist_ok=True)
    src, dst = os.path.join(DEV, 'hooks', 'fork-commit-msg'), os.path.join(hooks, 'commit-msg')
    if os.path.exists(dst) and not filecmp.cmp(src, dst, shallow=False):
        print('the fork already has another commit-msg hook (%s): left alone' % dst)
        return 1
    shutil.copyfile(src, dst)
    print('fork commit-msg hook: %s' % os.path.normpath(dst))
    return 0


if __name__ == '__main__':
    sys.exit(main())
