"""Claude Code PreToolUse hook of this repo (registered in .claude/settings.json): reads the tool call as JSON on stdin,
exits 2 with the reason on stderr to block it.

usage: python -X utf8 dev/hooks/claude_guard.py

Blocks
  - what the plugin's guard blocks (plugins/buildcraft/tools/hooks/guard.py), for the PoB Builds folders listed as
    "pob_builds" in .buildcraft/local.json of the main checkout: writing, copying or moving into them other than
    through poe2opt/deliver.py, deleting or renaming the user's files there; and reading any Settings.xml whole
    (PoB keeps the account's session token in it), with or without that file.
  - reading the files of the user's own characters, listed as "character_files" in the same local.json (a PoB
    build the game syncs into, the API response PoB saves next to it): Read, Grep on the file or its folder, or a
    shell command that names it (the full path anywhere in the command, or a word that resolves to it after cd). Work
    on a character belongs in its own project ("character_project"), where its snapshots, measuring copies and the
    checks that keep them right live; a session here would skip them.
  - git commands that would take other sessions' work along:
      git stash, git stash pop, git stash push without -m: the stash stack is shared by every worktree.
      git add -A / --all / -u / --update / . / :/ and git commit -a / --all (-am ...) in the main checkout, which
      other sessions use with changes of their own not committed yet.
Shell commands are matched by text, like the plugin's guard: a script that runs git itself is not caught;
here-document bodies are not commands; cd and git -C targets resolve like the plugin guard's paths (/c/..., ~, $VAR).
A broken .buildcraft/local.json counts as no Builds folder and no character files (the Settings.xml and git rules still hold). Any other
failure of this script lets the call through, as Claude Code does for every exit code but 2: a bug here must not
stop every tool call.
"""
import json
import os
import re
import shlex
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, 'plugins', 'buildcraft', 'tools', 'hooks'))

import guard  # noqa: E402

SPLIT = re.compile(r'&&|\|\||[;|\n]')
DELIVER = 'files for the user go through poe2opt/deliver.py (bc_ names, never replaces a file, ASCII only)'


def git_dir(root):
    """The .git of a checkout: the folder itself, or where a worktree's .git file points."""
    dot = os.path.join(root, '.git')
    if os.path.isdir(dot):
        return dot
    with open(dot, encoding='utf-8') as f:
        gitdir = f.read().split('gitdir:', 1)[1].strip()
    return gitdir if os.path.isabs(gitdir) else os.path.normpath(os.path.join(root, gitdir))


def common_dir(root):
    """The .git that all worktrees of root's repository share."""
    gitdir = git_dir(root)
    path = os.path.join(gitdir, 'commondir')
    if not os.path.isfile(path):
        return gitdir
    with open(path, encoding='utf-8') as f:
        return os.path.normpath(os.path.join(gitdir, f.read().strip()))


def checkout_of(path):
    """The checkout folder holding path (the nearest folder up with a .git), or None."""
    path = os.path.abspath(path)
    while True:
        if os.path.exists(os.path.join(path, '.git')):
            return path
        parent = os.path.dirname(path)
        if parent == path:
            return None
        path = parent


def is_main_checkout(path):
    """True when path is inside this repository's main checkout (not one of its worktrees)."""
    root = checkout_of(path)
    if not root or not os.path.isdir(os.path.join(root, '.git')):
        return False
    return os.path.normcase(common_dir(root)) == os.path.normcase(common_dir(ROOT))


def config_path():
    return os.path.join(os.path.dirname(common_dir(ROOT)), '.buildcraft', 'local.json')


def _config(path=None):
    """The main checkout's .buildcraft/local.json as a dict; {} when it is missing or broken."""
    try:
        with open(path or config_path(), encoding='utf-8') as f:
            cfg = json.load(f)
        return cfg if isinstance(cfg, dict) else {}
    except (OSError, ValueError, IndexError):
        return {}


def _strings(value):
    return [v for v in value if isinstance(v, str) and v] if isinstance(value, list) else []


def builds_dirs(path=None):
    """"pob_builds" of the main checkout's .buildcraft/local.json; [] when it is missing or broken."""
    return _strings(_config(path).get('pob_builds'))


def characters(path=None):
    """(files, project): "character_files" (normalised) and "character_project" of the same local.json."""
    cfg = _config(path)
    project = cfg.get('character_project')
    return [guard.norm(f) for f in _strings(cfg.get('character_files'))], project if isinstance(project, str) else ''


def resolve(target, cwd):
    return guard._resolve(target, cwd) or os.path.join(cwd, target)


def words(segment, posix):
    try:
        return shlex.split(segment, posix=posix)
    except ValueError:
        return segment.split()


def git_verdict(cmd, cwd, posix=True, main_checkout=is_main_checkout):
    """The reason to block a shell command for its git stash / add / commit, or None."""
    for seg in SPLIT.split(guard._drop_heredocs(cmd)):
        w = [x.strip('"\'') for x in words(seg, posix)]
        if not w:
            continue
        if w[0].lower() in ('cd', 'pushd', 'set-location', 'sl', 'chdir') and len(w) > 1:
            cwd = resolve(w[1], cwd)
            continue
        if os.path.basename(w[0]).lower() not in ('git', 'git.exe'):
            continue
        where, i = cwd, 1
        while i < len(w) and w[i].startswith('-'):
            if w[i] == '-C' and i + 1 < len(w):
                where = resolve(w[i + 1], where)
                i += 1
            elif w[i] == '-c':
                i += 1
            i += 1
        if i >= len(w):
            continue
        sub, args = w[i], w[i + 1:]
        if sub == 'stash':
            action = args[0] if args and not args[0].startswith('-') else 'push'
            if action == 'pop' or (action in ('push', 'save') and not (
                    {'-m', '--message'} & set(args) or any(a.startswith('--message=') for a in args))):
                return ('"%s": the stash stack is shared by every worktree and session. Use a WIP commit, or '
                        'git stash push -u -m <tag>, then git stash apply <sha> (not pop)' % seg.strip())
        if sub in ('add', 'commit') and main_checkout(where):
            flags = [a for a in args if a.startswith('-') and not a.startswith('--')]
            if sub == 'add' and ({'-A', '--all', '-u', '--update', '.', ':/', '*'} & set(args)
                                 or any('A' in f or 'u' in f for f in flags)):
                return ('"%s" in the main checkout, where other sessions have changes not committed yet: add your '
                        'own files by path' % seg.strip())
            if sub == 'commit' and ('--all' in args or any('a' in f for f in flags)):
                return ('"%s" in the main checkout, where other sessions have changes not committed yet: add your '
                        'own files by path, then commit' % seg.strip())
    return None


def character_verdict(tool, args, cwd, files, project=''):
    """The reason to block a call that reads one of the user's character files, or None."""
    if not files:
        return None
    hit = None
    if tool in ('Read', 'Grep'):
        path = args.get('file_path') or args.get('path') or ''
        target = guard._resolve(path, cwd) if path else None
        if target in files or (tool == 'Grep' and any(os.path.dirname(f) == target for f in files)):
            hit = next(f for f in files if f == target or os.path.dirname(f) == target)
    elif tool in ('Bash', 'PowerShell'):
        posix = tool == 'Bash'
        text = guard._drop_heredocs(args.get('command') or '') if posix else args.get('command') or ''
        flat = guard.norm(re.sub(r'(?<![\w:])/([a-zA-Z])/', r'\1:/', text.replace('\\', '/')))
        hit = next((f for f in files if f in flat), None)
        here = cwd
        for seg in SPLIT.split(text) if not hit else ():
            w = [x.strip('"\'') for x in words(seg, posix)]
            if w and w[0].lower() in guard.CD and len(w) > 1:
                here = resolve(w[1], here)
                continue
            hit = next((t for t in (guard._resolve(x, here) for x in w) if t in files), None)
            if hit:
                break
    if not hit:
        return None
    return ("%s is one of the user's own characters: work on it from a session opened in %s, where its snapshots, "
            'measuring copies and checks are. To use it as test data here, copy one of its snapshots from there into '
            '.buildcraft/research/fixtures/' % (os.path.basename(hit), project or "the character's own project"))


def verdict(tool, args, cwd, builds_dirs, character_files=(), character_project=''):
    for builds in [guard.norm(b) for b in builds_dirs or []] or [None]:
        why = guard.verdict(tool, args, builds, cwd)
        if why:
            return why.replace(guard.WRITE_BUILD, DELIVER)
    why = character_verdict(tool, args, cwd, list(character_files), character_project)
    if why:
        return why
    if tool in ('Bash', 'PowerShell'):
        return git_verdict(args.get('command') or '', cwd, posix=tool == 'Bash')
    return None


def main():
    try:
        event = json.loads(sys.stdin.buffer.read().decode('utf-8') or '{}')
    except ValueError:
        return 0
    tool, args = event.get('tool_name') or '', event.get('tool_input') or {}
    cwd = event.get('cwd') or os.environ.get('CLAUDE_PROJECT_DIR') or os.getcwd()
    needs_builds = tool in guard.FILE_TOOLS or tool in ('Bash', 'PowerShell')
    builds = builds_dirs() if needs_builds else []
    files, project = characters() if needs_builds or tool in ('Read', 'Grep') else ([], '')
    why = verdict(tool, args, cwd, builds, files, project)
    if why:
        sys.stderr.write('Blocked by dev/hooks/claude_guard.py: %s\n' % why)
        return 2
    return 0


if __name__ == '__main__':
    for _s in (sys.stdout, sys.stderr):
        _s.reconfigure(encoding='utf-8')
    sys.exit(main())
