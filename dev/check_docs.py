"""Check the plugin's documents: what a rewrite tends to break by accident, and the rules a published plugin keeps.

usage: python dev/check_docs.py [--base REF]
       python dev/check_docs.py --message FILE      (a commit message or PR description; - reads stdin)
       python dev/check_docs.py --commits RANGE     (the messages of the commits in a git range, merges left out)

--base is the git ref to compare with (default HEAD). Files: README.md and every .md under plugins/buildcraft/.
--message and --commits check only the private words (PRIVATE below), in text that the working tree scan never sees;
lines starting with # (git's comments) are skipped. The git hooks in dev/hooks run them.

Reports
  MARKED LINE   a line carrying 〔老手 or 〔使用者 that changed or disappeared (a deleted file's too), old and new side by
                side. Those lines are quoted from people and stay word for word.
  HEADING       a heading (## to ####) that disappeared or was renamed: other files point at them.
  BROKEN LINK   a Markdown link or backticked path that does not resolve in the working tree and did in the baseline
                (or is new). Links are relative to their file; a backticked tools/..., skills/..., hooks/... or
                ${CLAUDE_PLUGIN_ROOT}/... path is relative to plugins/buildcraft, dev/... and plugins/... to the repo.
  TERM          "命中 DPS" anywhere: the columns are 擊中 DPS (hits only) and 合計 DPS (hits, bleeding and impale).
  CATALOG       an id of 07_提升手段.md's catalog that appears twice.
  PRIVATE       a personal path or secret anywhere in the working tree (PRIVATE_WORDS), or a word that belongs to the
                author's own character in plugins/buildcraft/ (CHARACTER_WORDS). The repo is public. On the author's
                machine also the words that cannot be published even as a check: "private_words" in .buildcraft/
                local.json of the main checkout (git-ignored; found from any worktree). Write them path-shaped or
                whole (a user name alone also matches the public GitHub handle).
  SKILL         a SKILL.md over 500 lines, or whose description plus when_to_use is over 1536 characters (Claude Code
                cuts the rest off).
Exit code 1 when anything was reported, 0 otherwise.
"""
import argparse
import difflib
import glob
import json
import os
import re
import subprocess
import sys

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding='utf-8')
    except (AttributeError, ValueError):
        pass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = 'plugins/buildcraft'
CATALOG = PLUGIN + '/skills/buildcraft/07_提升手段.md'
OLD_TERMS = ('命中 DPS', '命中DPS')
# written in pieces so that this file does not match its own search
PRIVATE_WORDS = ('C:' + '\\Users', 'C:' + '/Users', '/c/' + 'Users/', 'App' + 'Data', 'Down' + 'loads',
                 'POE' + 'SESSID', 'gh' + 'o_', '@' + 'gmail.com')
CHARACTER_WORDS = ('碎地' + '暴徒', 'Me' + '.xml', 'Earthshatter_' + 'guideline_plan', '_ref_' + 'ninja')
TEXT_EXT = ('.md', '.py', '.mjs', '.js', '.lua', '.json', '.xml', '.txt', '.toml', '.yml', '.yaml')
SKILL_MAX_LINES, SKILL_MAX_DESC = 500, 1536
LINK = re.compile(r'\]\(([^)\s]+)\)')
TICK = re.compile(r'`([^`\s]+/[^`\s/]+\.(?:md|py|mjs|json|html|lua))`')
PLUGIN_TOP = ('tools', 'skills', 'hooks', '${CLAUDE_PLUGIN_ROOT}')
REPO_TOP = ('dev', 'plugins')


def doc_files(root):
    out = ['README.md'] if os.path.isfile(os.path.join(root, 'README.md')) else []
    out += sorted(os.path.relpath(p, root).replace(os.sep, '/')
                  for p in glob.glob(os.path.join(root, PLUGIN, '**', '*.md'), recursive=True))
    return out


def git(args, cwd):
    return subprocess.run(['git', '-c', 'core.quotepath=off'] + args, cwd=cwd, capture_output=True)


def base_files(ref, cwd):
    p = git(['ls-tree', '-r', '--name-only', ref], cwd)
    if p.returncode != 0:
        return []           # no commit yet: everything is new
    return [n for n in p.stdout.decode('utf-8').splitlines()
            if n == 'README.md' or (n.startswith(PLUGIN + '/') and n.endswith('.md'))]


def read_base(ref, rel, cwd):
    p = git(['show', '%s:%s' % (ref, rel)], cwd)
    return p.stdout.decode('utf-8') if p.returncode == 0 else None


MARK_TAG = re.compile(r'〔(?:老手|使用者)[^〕]*〕')
# a line that talks about the tags ("〔老手〕和〔使用者〕的行要...") rather than carrying one
MARK_TALK = re.compile(r'〔(?:老手|使用者)〕\s*(?:和|、)?\s*(?:〔(?:老手|使用者)〕)?\s*的行')


def marker_lines(text):
    """Lines that carry a 〔老手 ...〕 or 〔使用者 ...〕 tag, leaving out inline code and lines that only talk about
    the tags."""
    out = []
    for l in text.split('\n'):
        bare = MARK_TALK.sub('', re.sub(r'`[^`]*`', '', l))
        if MARK_TAG.search(bare):
            out.append(l.strip())
    return out


def changed_marker_lines(old, new):
    """[(old line, closest new line or None)] for every marked old line that is not in new as it was."""
    new_all = [l.strip() for l in new.split('\n') if l.strip()]
    have = set(new_all)
    out = []
    for l in marker_lines(old):
        if l in have:
            continue
        near = difflib.get_close_matches(l, new_all, n=1, cutoff=0.5)
        out.append((l, near[0] if near else None))
    return out


def headings(text):
    """['## title', ...] in order, skipping fenced code blocks."""
    out, fence = [], False
    for l in text.split('\n'):
        if l.lstrip().startswith('```'):
            fence = not fence
        elif not fence and re.match(r'^#{2,4} +\S', l):
            out.append(re.sub(r'\s+', ' ', l.strip()))
    return out


def lost_headings(old, new):
    """[(old heading, closest new heading or None)] for each old heading missing from new."""
    have = headings(new)
    out = []
    for h in headings(old):
        if h in have:
            continue
        near = difflib.get_close_matches(h, have, n=1, cutoff=0.6)
        out.append((h, near[0] if near else None))
    return out


def refs(text, rel):
    """{repo-relative target: how it was written} for the links and backticked paths in text, skipping URLs, pure
    anchors and fenced code. A link's :line suffix and #anchor are dropped."""
    out, fence, here = {}, False, os.path.dirname(rel)
    for l in text.split('\n'):
        if l.lstrip().startswith('```'):
            fence = not fence
            continue
        if fence:
            continue
        for m in LINK.finditer(l):
            raw = m.group(1)
            if re.match(r'^[a-z][a-z0-9+.-]*:', raw, re.I) or raw.startswith('#'):
                continue
            target = re.sub(r':\d+(-\d+)?$', '', raw.split('#')[0])
            if target:
                out[os.path.normpath(os.path.join(here, target)).replace(os.sep, '/')] = raw
        for m in TICK.finditer(l):
            raw = m.group(1)
            stem = raw.rsplit('/', 1)[-1].split('.')[0]
            if '<' in raw or (len(stem) == 1 and stem.isupper()):
                continue        # a placeholder such as `tools/X.py` or `tools/<name>.py`
            top, _, rest = raw.partition('/')
            if top == '${CLAUDE_PLUGIN_ROOT}':
                target = PLUGIN + '/' + rest
            elif top in PLUGIN_TOP:
                target = PLUGIN + '/' + raw
            elif top in REPO_TOP:
                target = raw
            else:
                continue        # engine paths such as `Data/Misc.lua`, the user's files: not ours
            out[os.path.normpath(target).replace(os.sep, '/')] = raw
    return out


def exists_in(ref, target, cwd):
    """Whether a repo-relative path is in the working tree (ref None) or in a git ref."""
    if target.startswith('..'):
        return True         # outside the repo: not ours to check
    if ref is None:
        return os.path.exists(os.path.join(cwd, target))
    return git(['cat-file', '-e', '%s:%s' % (ref, target)], cwd).returncode == 0


def new_broken_refs(rel, old, new, ref, cwd):
    """[(as written, target)] that resolve in the baseline (or are new) but not in the working tree."""
    before = refs(old, rel) if old is not None else {}
    out = []
    for target, raw in sorted(refs(new, rel).items()):
        if exists_in(None, target, cwd):
            continue
        if target in before and not exists_in(ref, target, cwd):
            continue        # already broken in the baseline
        out.append((raw, target))
    return out


def _levers_function(name, root):
    """A function of tools/levers.py, taken out of its source: importing levers needs a configured project."""
    import ast
    src = open(os.path.join(root, PLUGIN, 'tools', 'levers.py'), encoding='utf-8').read()
    node = next(n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name == name)
    space = {'re': re}
    exec(compile(ast.Module([node], []), 'levers.py', 'exec'), space)
    return space[name]


def catalog_dups(root):
    path = os.path.join(root, CATALOG)
    if not os.path.isfile(path):
        return []
    catalog_rows = _levers_function('catalog_rows', root)     # the one parser of the catalog ids
    ids = [r[0] for r in catalog_rows(open(path, encoding='utf-8').read())]
    return sorted({i for i in ids if ids.count(i) > 1})


def tracked_and_new(root):
    """Repo-relative paths of the working tree that git would carry (tracked, or untracked and not ignored)."""
    p = git(['ls-files', '--cached', '--others', '--exclude-standard'], root)
    return sorted(set(p.stdout.decode('utf-8').splitlines()))


def local_words(root):
    """"private_words" of .buildcraft/local.json in the main checkout (the parent of git's common directory, so every
    worktree finds the same file); () when there is none."""
    p = git(['rev-parse', '--git-common-dir'], root)
    if p.returncode:
        return ()
    common = os.path.join(root, p.stdout.decode('utf-8').strip())
    path = os.path.join(os.path.dirname(os.path.abspath(common)), '.buildcraft', 'local.json')
    if not os.path.isfile(path):
        return ()
    with open(path, encoding='utf-8') as f:
        return tuple(w for w in json.load(f).get('private_words', ()) if w)


def text_hits(text, words):
    """[(line number, word)] in a message; git's comment lines (#) skipped."""
    return [(n, w) for n, l in enumerate(text.split('\n'), 1) if not l.startswith('#') for w in words if w in l]


def message_words(root):
    return PRIVATE_WORDS + CHARACTER_WORDS + local_words(root)


def commit_hits(rng, root):
    """[(commit, line number, word)] in the messages of the commits in rng, merges left out."""
    p = git(['log', '--no-merges', '--format=%H%x00%B%x01', rng], root)
    if p.returncode:
        raise SystemExit('git log %s: %s' % (rng, p.stderr.decode('utf-8', 'replace').strip()))
    words, out = message_words(root), []
    for entry in p.stdout.decode('utf-8', 'replace').split('\x01'):
        if '\x00' in entry:
            sha, body = entry.strip('\n').split('\x00', 1)
            out += [(sha[:9], n, w) for n, w in text_hits(body, words)]
    return out


def private_hits(root):
    """[(path, line number, word)] for PRIVATE_WORDS and the local words anywhere, CHARACTER_WORDS under
    plugins/buildcraft/."""
    out = []
    extra = local_words(root)
    for rel in tracked_and_new(root):
        path = os.path.join(root, rel)
        if not rel.endswith(TEXT_EXT) or not os.path.isfile(path):
            continue
        words = PRIVATE_WORDS + extra + (CHARACTER_WORDS if rel.startswith(PLUGIN + '/') else ())
        for n, l in enumerate(open(path, encoding='utf-8', errors='replace').read().split('\n'), 1):
            for w in words:
                if w in l:
                    out.append((rel, n, w))
    return out


def frontmatter(text):
    m = re.match(r'---\n(.*?)\n---\n', text, re.S)
    if not m:
        return {}
    out, key = {}, None
    for l in m.group(1).split('\n'):
        k = re.match(r'^([a-z_-]+):\s*(.*)$', l)
        if k:
            key = k.group(1)
            out[key] = k.group(2)
        elif key and l.startswith(' '):
            out[key] += ' ' + l.strip()
    return out


def skill_problems(root):
    out = []
    for path in sorted(glob.glob(os.path.join(root, PLUGIN, 'skills', '*', 'SKILL.md'))):
        rel = os.path.relpath(path, root).replace(os.sep, '/')
        text = open(path, encoding='utf-8').read()
        lines = text.count('\n') + (0 if text.endswith('\n') else 1)
        if lines > SKILL_MAX_LINES:
            out.append('%s: %d lines, more than %d: move reference material to a file it points at'
                       % (rel, lines, SKILL_MAX_LINES))
        fm = frontmatter(text)
        size = len(fm.get('description', '')) + len(fm.get('when_to_use', ''))
        if not fm.get('description'):
            out.append('%s: no description in the frontmatter' % rel)
        elif size > SKILL_MAX_DESC:
            out.append('%s: description plus when_to_use is %d characters, more than %d' % (rel, size, SKILL_MAX_DESC))
    return out


def main(argv=None, root=ROOT):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--base', default='HEAD', help='the git ref to compare with (default HEAD)')
    ap.add_argument('--message', help='check a commit message or PR description file (- for stdin) and nothing else')
    ap.add_argument('--commits', help='check the messages of the commits in this git range and nothing else')
    a = ap.parse_args(argv)
    if a.message or a.commits:
        if a.message:
            text = sys.stdin.read() if a.message == '-' else open(a.message, encoding='utf-8').read()
            hits = [('message', n, w) for n, w in text_hits(text, message_words(root))]
        else:
            hits = commit_hits(a.commits, root)
        for where, n, w in hits:
            print('PRIVATE %s:%d: %s' % (where, n, w))
        print('check_docs: %d finding(s)' % len(hits))
        return 1 if hits else 0
    new_names, old_names = set(doc_files(root)), set(base_files(a.base, root))
    found = 0
    for f in sorted(old_names - new_names):
        for line in marker_lines(read_base(a.base, f, root) or ''):
            found += 1
            print('MARKED LINE %s\n  old: %s\n  new: (file deleted)' % (f, line))
    for f in sorted(new_names):
        new = open(os.path.join(root, f), encoding='utf-8').read()
        old = read_base(a.base, f, root) if f in old_names else None
        if old is not None:
            for o, n in changed_marker_lines(old, new):
                found += 1
                print('MARKED LINE %s\n  old: %s\n  new: %s' % (f, o, n if n is not None else '(gone)'))
            for o, n in lost_headings(old, new):
                found += 1
                print('HEADING %s\n  old: %s\n  new: %s' % (f, o, ('renamed to ' + n) if n else '(gone)'))
        for raw, target in new_broken_refs(f, old, new, a.base, root):
            found += 1
            print('BROKEN LINK %s: %s (%s is not in the working tree)' % (f, raw, target))
        for term in OLD_TERMS:
            if term in new:
                found += 1
                print('TERM %s: "%s" %d time(s): write 擊中 DPS or 合計 DPS' % (f, term, new.count(term)))
    for i in catalog_dups(root):
        found += 1
        print('CATALOG %s: id %s appears more than once' % (CATALOG, i))
    for rel, n, w in private_hits(root):
        found += 1
        print('PRIVATE %s:%d: %s' % (rel, n, w))
    for problem in skill_problems(root):
        found += 1
        print('SKILL %s' % problem)
    print('check_docs: %d finding(s)' % found)
    return 1 if found else 0


if __name__ == '__main__':
    sys.exit(main())
