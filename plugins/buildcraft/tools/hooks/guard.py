"""The buildcraft plugin's PreToolUse hook (registered in hooks/hooks.json): reads the tool call as JSON on stdin.

usage: python tools/hooks/guard.py pre

Blocks (exit 2, reason on stderr) a tool call that would change a file in the PoB Builds folder without going through
tools/pobxml.write_build, which refuses the user's own files, refuses non-ASCII text (stock PoB shows it as garbage),
refuses a build PoB has open and backs up what it replaces:
  - Write / Edit / MultiEdit / NotebookEdit on a path inside the Builds folder
  - a Bash or PowerShell command that redirects into, edits in place (sed -i, perl -i, Set-Content, New-Item ...),
    copies or moves into the Builds folder (Builds/_backup excepted), or deletes, moves or renames a file there that
    is not one of this project's (OWN_PREFIXES)
  - a pob MCP tool that writes a build file over one that is not this project's: lua_save_build onto an existing file
    (with or without overwrite: the MCP also replaces the file it has loaded), save_tree, set_build_notes,
    restore_snapshot, and export_build with overwrite
  - a pob MCP tool that makes a folder inside the Builds folder (PoB's build list shows it): snapshot_build,
    save_config_preset, and export_build to anywhere but output_directory "."
It also blocks reading the PoB GUI's Settings.xml whole (Read, Grep, or cat/type/Get-Content and the like in a shell):
it holds the account's session token; change it with a targeted replacement only.
Shell commands are matched by text, so a script that opens the file itself is not caught; a > inside quotes or a
here-document body is not a redirect, while the quoted script of bash -c / -lc, sh -c, powershell -Command and cmd /c
is checked as a command of its own. ~, $HOME, $env:NAME, %NAME% and variables assigned earlier in the same command
are expanded; a variable set by an earlier command is not known.

The Builds folder is POB_DIRECTORY of the "pob" server in the project's .mcp.json: the nearest folder from the tool
call's working directory upward (CLAUDE_PROJECT_DIR, then the hook's own working directory, when the event has none).
No such .mcp.json means no opinion. OWN_PREFIXES: bc_ plus "own_prefixes" in buildcraft.json next to it.
"""
import json
import os
import re
import shlex
import sys

OWN_PREFIXES = ('bc_',)          # set by main() from the project's buildcraft.json; same as paths.OWN_PREFIXES
FILE_TOOLS = ('Write', 'Edit', 'MultiEdit', 'NotebookEdit')
WRITE_BUILD = ('write it with tools/pobxml.write_build (it refuses the user\'s own files and non-ASCII text, and '
               'backs up what it replaces); a new name for new content')


def norm(p):
    """Lower-case, forward slashes, /c/... and c:\\... both as c:/..."""
    p = p.replace('\\', '/').strip().strip('"\'').lower()
    m = re.match(r'^/([a-z])/(.*)$', p)
    if m:
        p = '%s:/%s' % (m.group(1), m.group(2))
    return re.sub(r'/+', '/', p).rstrip('/')


def project_dir(start):
    """The nearest folder from start upward whose .mcp.json registers a "pob" server, or None."""
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from project import walk_up
    return walk_up(start)


def _json(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def builds_dir(root):
    try:
        return norm(_json(os.path.join(root, '.mcp.json'))['mcpServers']['pob']['env']['POB_DIRECTORY'])
    except (OSError, KeyError, ValueError, TypeError):
        return None


def own_prefixes(root):
    try:
        extra = _json(os.path.join(root, 'buildcraft.json')).get('own_prefixes', [])
    except (OSError, ValueError, TypeError, AttributeError):
        extra = []
    return ('bc_',) + tuple(p for p in extra if p != 'bc_')


def inside(path, builds):
    if not builds:
        return False
    p = norm(path)
    return p == builds or p.startswith(builds + '/')


HEREDOC = re.compile(r'(?<!<)<<(?!<)-?\s*([\'"]?)([A-Za-z_]\w*)\1')


def _mask(text, posix=True):
    """text with every character inside quotes replaced by '_' (the quotes themselves kept), same length, so that a
    > or ; inside a string (a regex, awk 'NR>=5', a Python one-liner) is not read as shell syntax. posix: backslash
    escapes as in bash; PowerShell has none (its backslashes are path separators)."""
    out, q, i = [], None, 0
    while i < len(text):
        ch = text[i]
        if posix and ch == '\\' and q != "'" and i + 1 < len(text):
            nxt = text[i + 1]
            if q is None or nxt in '"\\$`':
                out.append('__')
                i += 2
                continue
        if q:
            out.append(ch if ch == q else '_')
            if ch == q:
                q = None
        else:
            if ch in '\'"':
                q = ch
            out.append(ch)
        i += 1
    return ''.join(out)


def _drop_heredocs(text):
    """text without the bodies of here-documents (cat <<'EOF' ... EOF): what a script says is not a redirect."""
    out, pending = [], []
    for line in text.split('\n'):
        if pending:
            if line.strip() == pending[0]:
                pending.pop(0)
            continue
        out.append(line)
        masked = _mask(line)
        pending = [m.group(2) for m in HEREDOC.finditer(line) if masked[m.start()] == '<']
    return '\n'.join(out)


def _segments(text, masked):
    """[(segment, masked segment)] split at ; & | && || and newlines that are not inside quotes."""
    out, start = [], 0
    for m in re.finditer(r'\|\||&&|[;&|\n]', masked):
        if m.group(0) == '&' and (masked[m.start() - 1:m.start()] in ('>', '<') or masked[m.end():m.end() + 1] == '>'):
            continue        # 2>&1, >&2, &> are redirects, not separators
        out.append((text[start:m.start()], masked[start:m.start()]))
        start = m.end()
    out.append((text[start:], masked[start:]))
    return [(s, k) for s, k in out if s.strip()]


CD = ('cd', 'pushd', 'set-location', 'sl', 'chdir', 'push-location')
COPY = ('cp', 'mv', 'copy', 'move', 'copy-item', 'move-item', 'cpi', 'mi')
MOVE = ('mv', 'move', 'move-item', 'mi')
RENAME = ('rename-item', 'ren', 'rni', 'rename')
DELETE = ('rm', 'del', 'remove-item', 'ri', 'erase')
INPLACE = ('set-content', 'add-content', 'out-file', 'tee', 'sc', 'ac', 'new-item', 'ni')
FLAG_INPLACE = ('sed', 'perl')          # in place only with -i (sed -i, sed --in-place, perl -pi)
READ = ('cat', 'type', 'get-content', 'gc', 'more', 'less', 'head', 'tail', 'select-string', 'sls', 'grep', 'rg',
        'findstr', 'awk', 'sed', 'strings', 'xxd', 'od', 'base64', 'copy-item', 'cp', 'copy')
REDIRECT = re.compile(r'(?:^|[^0-9&>])(?:&)?>{1,2}\s*([^\s|;&<>]+)')
PS_ASSIGN = re.compile(r'^\s*\$(\w+)\s*=\s*("[^"]*"|\'[^\']*\')?(.*)$', re.S)                 # $b = "..." [rest]
SH_ASSIGN = re.compile(r'^\s*(?:export\s+)?(\w+)=("[^"]*"|\'[^\']*\'|[^\s"\']*)\s*(.*)$', re.S)  # B=... [command]


def _in_place(words):
    return any(w == '-i' or w.startswith('--in-place') or re.match(r'^-[a-z]*i', w) for w in words[1:])


def _expand(path, names):
    """path with ~, $env:NAME, %NAME%, ${NAME} and $NAME expanded: names (assigned earlier in the command) first,
    then the environment. Unknown variables are left as they are."""
    def look(name):
        v = names.get(name.lower())
        return v if v is not None else os.environ.get(name)

    def sub(m):
        v = look(m.group(1) or m.group(2) or m.group(3) or m.group(4))
        return m.group(0) if v is None else v.replace('\\', '/')
    p = re.sub(r'\$env:(\w+)|%(\w+)%|\$\{(\w+)\}|\$(\w+)', sub, path, flags=re.I)
    if p == '~' or p.startswith(('~/', '~\\')):
        p = (os.environ.get('USERPROFILE') or os.path.expanduser('~')).replace('\\', '/') + p[1:]
    return p


def _resolve(path, cwd, names=None):
    """A path as norm() writes it, variables expanded, relative paths taken from cwd; None when cwd is unknown and
    path relative."""
    p = norm(_expand(path.strip().strip('"\''), names or {}))
    if re.match(r'^[a-z]:/', p) or p.startswith('/'):
        return p
    if cwd is None:
        return None
    return norm(cwd + '/' + p)


def shell_verdict(cmd, builds, cwd=None, posix=True):
    """The reason to block a shell command, or None. cwd is the shell's working directory when the command starts
    (the hook event's cwd); a cd inside the command moves it, so `cd Builds; echo x > a.xml` is caught too. A > inside
    quotes or a here-document body is not a redirect. posix=False for PowerShell (no backslash escapes)."""
    text = _drop_heredocs(cmd) if posix else cmd
    masked = _mask(text, posix)
    flat = re.sub(r'(?<![\w:])/([a-zA-Z])/', lambda m: m.group(1) + ':/', text.replace('\\', '/'))   # same length
    here = norm(cwd) if cwd else None
    backup = builds + '/_backup' if builds else None
    own = tuple(p.lower() for p in OWN_PREFIXES)
    assigned = {}
    for seg, mseg in _segments(flat, masked):
        a = (PS_ASSIGN if not posix else SH_ASSIGN).match(seg)
        if a:       # remember the value; what follows it ($b = Get-Item ..., B=x cp ...) is still a command
            value, rest = (a.group(2) or (a.group(3) if not posix else '')), a.group(3)
            assigned[a.group(1).lower()] = _expand(value.strip().strip('"\''), assigned)
            if not rest.strip():
                continue
            cut = len(seg) - len(rest)
            seg, mseg = seg[cut:], mseg[cut:]
        for m in REDIRECT.finditer(mseg):
            t = _resolve(seg[m.start(1):m.end(1)], here, assigned)
            if t and inside(t, builds):
                return 'redirects output into the Builds folder'
        try:
            words = shlex.split(seg, posix=True)
        except ValueError:
            words = seg.split()
        if not words:
            continue
        verb, args = words[0].lower(), [w for w in words[1:] if not w.startswith('-')]
        shell = verb.rsplit('/', 1)[-1]
        low = [w.lower() for w in words]
        for names, flag, inner_posix in ((('bash', 'sh', 'zsh', 'bash.exe'), r'-[a-z]*c', True),
                                         (('powershell', 'powershell.exe', 'pwsh', 'pwsh.exe'), r'-c(?:ommand)?', False),
                                         (('cmd', 'cmd.exe'), r'/[ck]', False)):
            k = next((i for i, w in enumerate(low[1:-1], 1) if re.fullmatch(flag, w)), None) if shell in names else None
            if k:          # the quoted script of bash -lc "..." / powershell -Command "..." / cmd /c is a command too
                why = shell_verdict(' '.join(words[k + 1:]), builds, here, posix=inner_posix)
                if why:
                    return why
        targets = [_resolve(a, here, assigned) for a in args]
        in_place = verb in FLAG_INPLACE and _in_place(words)
        if verb in READ and not in_place:
            if any(t and is_settings(t) for t in targets):
                return 'reads the PoB Settings.xml, which holds the account token'

        def users(paths):
            return [t for t in paths if t and inside(t, builds) and not inside(t, backup)
                    and not os.path.basename(t).startswith(own)]
        if verb in CD:
            here = targets[0] if targets else None
        elif in_place or verb in INPLACE and not (verb in ('new-item', 'ni') and 'directory' in low):
            if any(t and inside(t, builds) for t in targets):
                return 'edits a file in the Builds folder in place'
        elif verb in COPY and targets:
            dest = targets[-1]
            if dest and inside(dest, builds) and not inside(dest, backup):
                return 'copies or moves a file into the Builds folder'
            if verb in MOVE and users(targets[:-1]):
                return ('moves %s, which is not one of this project\'s files (the user\'s own are read-only)'
                        % os.path.basename(users(targets[:-1])[0]))
        elif verb in RENAME and users(targets[:1]):
            return ('renames %s, which is not one of this project\'s files (the user\'s own are read-only)'
                    % os.path.basename(targets[0]))
        elif verb in DELETE and users(targets):
            return ('deletes %s, which is not one of this project\'s files (the user\'s own are read-only)'
                    % os.path.basename(users(targets)[0]))
    return None


def is_settings(path):
    """True for any file named Settings.xml. PoB keeps its own (with the account token) next to the Builds folder
    unless the user moved Builds, and the hook must also hold before a project is set up, so the name alone decides."""
    return os.path.basename(norm(path)) == 'settings.xml'


def verdict(tool, args, builds, cwd=None):
    """The reason to block this tool call, or None. builds is None when there is no project yet: then only the
    Settings.xml rules apply."""
    if tool in ('Read', 'Grep'):
        path = args.get('file_path') or args.get('path') or ''
        if tool == 'Grep' and is_settings(args.get('glob') or ''):
            path = args.get('glob')
        if path and is_settings(_resolve(path, cwd) or path):
            return ('%s on %s: it holds the account token; change it with a targeted replacement only, never read it '
                    'whole' % (tool, path))
        return None
    if not builds and tool not in ('Bash', 'PowerShell'):
        return None
    if tool in FILE_TOOLS:
        path = args.get('file_path') or args.get('notebook_path') or ''
        if path and inside(_resolve(path, cwd) or path, builds):
            return '%s on %s, inside the PoB Builds folder: %s' % (tool, path, WRITE_BUILD)
    elif tool in ('Bash', 'PowerShell'):
        why = shell_verdict(args.get('command') or '', builds, cwd, posix=tool == 'Bash')
        if why:
            return 'the command %s: %s' % (why, 'change it with a targeted replacement only' if 'Settings.xml' in why
                                           else WRITE_BUILD)
    elif tool.startswith('mcp__pob__'):
        return mcp_verdict(tool[len('mcp__pob__'):], args, builds)
    return None


def mcp_verdict(name, args, builds):
    """The pob MCP's tools that write a build file. Names resolve as the MCP does: relative to the Builds folder,
    .xml added when missing."""
    def users(build_name):
        return build_name and not os.path.basename(build_name.replace('\\', '/')).startswith(OWN_PREFIXES)

    def exists(build_name):
        rel = build_name if build_name.lower().endswith('.xml') else build_name + '.xml'
        return os.path.isfile(os.path.join(builds, rel))
    target = args.get('build_name') or ''
    if name == 'lua_save_build' and users(target) and (args.get('overwrite') or exists(target)):
        return ('lua_save_build would replace %s, which is not one of this project\'s files (the MCP also replaces the '
                'file it loaded, without overwrite): save under a new name starting with %s'
                % (target, OWN_PREFIXES[0]))
    if name in ('save_tree', 'set_build_notes', 'restore_snapshot') and users(target):
        return ('%s rewrites %s, which is not one of this project\'s files: copy it to a new name starting with %s '
                'first' % (name, target, OWN_PREFIXES[0]))
    if name == 'export_build' and args.get('overwrite') and users(args.get('output_name') or ''):
        return ('export_build with overwrite on %s, which is not one of this project\'s files: export under a new '
                'name' % args.get('output_name'))
    # these make a folder inside the Builds folder, and PoB's build list shows every folder there, dotted ones too
    # (Modules/BuildListHelpers.lua): snapshots go to .pob-mcp/snapshots, presets to .pob-mcp-presets, exports to
    # .pob-mcp/exports unless output_directory names another
    if name in ('snapshot_build', 'save_config_preset'):
        return ('%s makes a folder inside the PoB Builds folder, which then shows in PoB\'s build list: save a copy '
                'under a new name starting with %s instead' % (name, OWN_PREFIXES[0]))
    if name == 'export_build' and (args.get('output_directory') or '').replace('\\', '/').rstrip('/') != '.':
        return ('export_build without output_directory "." writes into a folder inside the PoB Builds folder, which '
                'then shows in PoB\'s build list: pass output_directory "." and a name starting with %s'
                % OWN_PREFIXES[0])
    return None


def main(mode):
    global OWN_PREFIXES
    try:
        event = json.loads(sys.stdin.buffer.read().decode('utf-8') or '{}')
    except ValueError:
        return 0
    if mode != 'pre':
        return 0
    cwd = event.get('cwd') or os.environ.get('CLAUDE_PROJECT_DIR') or os.getcwd()
    root = project_dir(cwd)
    if root:
        OWN_PREFIXES = own_prefixes(root)
    why = verdict(event.get('tool_name') or '', event.get('tool_input') or {}, builds_dir(root) if root else None, cwd)
    if why:
        sys.stderr.write('Blocked by the buildcraft plugin (tools/hooks/guard.py): %s\n' % why)
        return 2
    return 0


if __name__ == '__main__':
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(encoding='utf-8')
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else ''))
