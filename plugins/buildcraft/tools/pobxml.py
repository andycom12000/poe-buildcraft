"""Text-level edits on PoB build XML.

apply(xml, edits) builds a variant. It edits the FIRST ItemSet / Spec / ConfigSet in the text, so give
it a single-loadout build: cut one out of a multi-loadout file with cut_loadout() first.

Edits:
  ('item', slot, text)            replace the whole item text in that slot
  ('add', slot, line)             append an explicit line to the item in that slot
  ('del', slot, substring)        drop the first item line containing substring
  ('sub', slot, substring, line)  replace the first item line containing substring with line
  ('cfg', name, kind, value)      set a config input (kind: number|boolean|string)
  ('uncfg', name)                 remove a config input
  ('node', id) / ('unnode', id)   allocate / deallocate a passive (allocate the whole path yourself)
  ('socket', nodeId, itemText)    put a new jewel into a tree socket
  ('level', n)                    set character level, manual
  ('flask', n) / ('unflask',)     mark flask slot n active / all flasks inactive
  ('gemoff', gem, groupHas)       disable a gem in the first socket group that also holds groupHas
  ('gemon', gem, groupHas)        enable a gem that the file holds switched off, same addressing
  ('addgem', groupHas, gemTag)    append a whole <Gem .../> tag to the first socket group that holds groupHas
  ('swapgem', gem, groupHas, gemTag)  replace that gem's tag, in the first socket group that also holds groupHas
  ('raw', old, new)               replace one exact substring

Gem names are matched against nameSpec as the XML spells it (Battlemage&apos;s Cry).
"""
import io
import os
import re

from paths import BUILDS, OWN_PREFIXES

BD = BUILDS


def _bytes(path):
    with open(path, 'rb') as f:
        return f.read()


def load(name):
    path = name if os.path.isabs(name) else os.path.join(BD, name)
    return io.open(path, encoding='utf-8').read()


def save(name, text):
    """Write a scratch build file. Refuses a target inside the Builds folder: finished files go through write_build."""
    path = name if os.path.isabs(name) else os.path.join(BD, name)
    if _inside(path, BD):
        raise ValueError('save() does not write into the Builds folder (%s): use write_build' % path)
    io.open(path, 'w', encoding='utf-8', newline='\n').write(text)


# ---------- guarded writes into the Builds folder ----------
APP_NAME = 'Path of Building'


def _norm(p):
    return os.path.normcase(os.path.realpath(p))


def _inside(path, folder):
    a, b = _norm(path), _norm(folder)
    try:
        return os.path.commonpath([a, b]) == b
    except ValueError:      # different drives
        return False


def build_name_from_title(title):
    """The build name in a PoB window title, or None when no build is open.
    Main.lua SetWindowTitleSubtext gives "<subtext> - Path of Building"; the subtext is
    "<build name> (<class>)" (PassiveSpec.lua) or "<build name> (<character>, <class>, <league>)" (ImportTab.lua).
    The name is the file name without .xml and without its sub-folder; PoB puts no unsaved-changes marker in the
    title. A leading or trailing "*" is stripped anyway."""
    t = (title or '').strip()
    suffix = ' - ' + APP_NAME
    if not t.endswith(suffix):
        return None
    sub = t[:-len(suffix)]
    i = sub.rfind(' (')
    name = sub[:i] if i > 0 and sub.endswith(')') else sub
    name = name.strip().strip('*').strip()
    return name or None


def open_titles():
    """Main window titles of the running PoB processes (any process whose name contains "Path of Building").
    Raises RuntimeError when PowerShell cannot be asked: the guard then refuses rather than guesses."""
    import subprocess
    cmd = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
           "Get-Process | Where-Object { $_.ProcessName -like '*Path of Building*' } | "
           "ForEach-Object { $_.MainWindowTitle }")
    try:
        p = subprocess.run(['powershell', '-NoProfile', '-NonInteractive', '-Command', cmd], capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        raise RuntimeError('cannot ask Windows whether PoB has the build open: %s' % e)
    if p.returncode != 0:
        raise RuntimeError('cannot ask Windows whether PoB has the build open: %s' % p.stderr.decode('utf-8', 'replace')[:200])
    return [l.strip() for l in p.stdout.decode('utf-8', 'replace').splitlines() if l.strip()]


def is_open_in_gui(path, titles=None):
    """True when a running PoB window shows the build whose file name is path's. Matching is by file name without
    .xml (the title carries no sub-folder), so a same-named file in another folder also counts as open."""
    stem = os.path.splitext(os.path.basename(path))[0]
    for t in (open_titles() if titles is None else titles):
        if build_name_from_title(t) == stem:
            return True
    return False


# OWN_PREFIXES (paths.py: bc_ plus buildcraft.json's own_prefixes): build files this project's scripts made; the rest
# are the user's


def write_build(path, text, titles=None):
    """Write a finished build file. Inside the Builds folder: refuse to overwrite a file that is not this
    project's (OWN_PREFIXES; the user's own files are read-only, new content goes to a new name), refuse when the
    PoB GUI has the build open, refuse non-ASCII text (stock PoB renders it as garbage; the user's rule of
    2026-11-24), and copy an existing file with different content to Builds/_backup/<stem>_<YYYY-MM-DD_HHMMSS>.xml
    first. Returns the backup path or None."""
    data = text.encode('utf-8')
    backup = None
    if _inside(path, BD):
        name = os.path.basename(path)
        bad = sorted({c for c in text if ord(c) > 127})
        if bad:
            raise RuntimeError('%s: non-ASCII text %r. Text written into a PoB file is English only (stock PoB shows '
                               'other characters as garbage)' % (name, ''.join(bad[:10])))
        if os.path.exists(path) and not name.startswith(OWN_PREFIXES):
            raise RuntimeError('%s exists and is not one of this project\'s files (%s): the user\'s own build files '
                               'are read-only, write to a new name' % (name, ', '.join(p + '*' for p in OWN_PREFIXES)))
        if is_open_in_gui(path, titles):
            raise RuntimeError('PoB has %s open: close the build in PoB (or open another) and run again' % os.path.basename(path))
        if os.path.exists(path) and _bytes(path) != data:
            import datetime
            import shutil
            stem = os.path.splitext(os.path.basename(path))[0]
            os.makedirs(os.path.join(BD, '_backup'), exist_ok=True)
            backup = os.path.join(BD, '_backup', '%s_%s.xml' % (stem, datetime.datetime.now().strftime('%Y-%m-%d_%H%M%S')))
            shutil.copyfile(path, backup)
    with open(path, 'wb') as f:
        f.write(data)
    return backup


# ---------- small XML helpers ----------
def attr(tagtext, name):
    m = re.search(r'\b%s="([^"]*)"' % name, tagtext)
    return m.group(1) if m else None


def set_attr(open_tag, name, value):
    assert re.search(r'\b%s="[^"]*"' % name, open_tag), (name, open_tag[:80])
    return re.sub(r'\b%s="[^"]*"' % name, lambda m: '%s="%s"' % (name, value), open_tag, count=1)


def block(text, tag):
    m = re.search(r'<%s\b[^>]*>.*?</%s>' % (tag, tag), text, re.S)
    assert m, tag
    return m.group(0)


def head_of(text, tag):
    return re.match(r'<%s\b[^>]*>' % tag, text).group(0)


def sets(text, outer, inner):
    return re.findall(r'<%s\b[^>]*>.*?</%s>' % (inner, inner), block(text, outer), re.S)


def used_ids(itemset, spec, skillset):
    u = set(int(x) for x in re.findall(r'itemId="(\d+)"', itemset) if x != '0')
    u |= set(int(x) for x in re.findall(r'<Socket\b[^>]*\bitemId="(\d+)"', spec) if x != '0')
    u |= set(int(x) for x in re.findall(r'source="Item:(\d+):', skillset))
    return u


def loadout_titles(s):
    return [attr(head_of(t, 'ItemSet'), 'title') for t in sets(s, 'Items', 'ItemSet')]


def cut_loadout(s, want, new_title=None):
    """Return a build XML that holds only the loadout titled `want` (exact title, or its first word, e.g. "P3").
    Items not used by that loadout are dropped. Notes and <Import> are left as they are."""
    def match(title):
        return title == want or (title or '').startswith(want + ' ')

    def pick(outer, inner):
        found = [t for t in sets(s, outer, inner) if match(attr(head_of(t, inner), 'title'))]
        assert len(found) == 1, (inner, want, len(found))
        return found[0]

    return _assemble(s, pick('Items', 'ItemSet'), pick('Tree', 'Spec'), pick('Skills', 'SkillSet'),
                     pick('Config', 'ConfigSet'), new_title)


def cut_active(s):
    """Return (xml, titles): only the item set, tree, skill set and config set the file was saved with as
    active, which is the view its author left open. For files whose sets do not share a loadout title
    (most guide and ladder files). titles maps ItemSet / Spec / SkillSet / ConfigSet to the title kept."""
    def pick(outer, inner, active_attr):
        found = sets(s, outer, inner)
        assert found, 'no <%s> in <%s>: open the file in PoB and save it once, then retry' % (inner, outer)
        want = attr(head_of(block(s, outer), outer), active_attr) or '1'
        if inner == 'Spec':  # a Spec has no id: activeSpec is its 1-based position
            return found[min(int(want), len(found)) - 1]
        hit = [t for t in found if attr(head_of(t, inner), 'id') == want]
        return hit[0] if hit else found[0]

    picked = {'ItemSet': pick('Items', 'ItemSet', 'activeItemSet'), 'Spec': pick('Tree', 'Spec', 'activeSpec'),
              'SkillSet': pick('Skills', 'SkillSet', 'activeSkillSet'),
              'ConfigSet': pick('Config', 'ConfigSet', 'activeConfigSet')}
    titles = dict((k, attr(head_of(v, k), 'title') or '') for k, v in picked.items())
    return _assemble(s, picked['ItemSet'], picked['Spec'], picked['SkillSet'], picked['ConfigSet']), titles


def _assemble(s, itemset, spec, skillset, cfgset, new_title=None):
    """Rebuild s so that it holds only the four given sets. Items none of them uses are dropped."""
    def retitle(text, tag, set_id):
        h = head_of(text, tag)
        nh = (set_attr(h, 'title', new_title) if new_title else h)
        if set_id:
            nh = set_attr(nh, 'id', '1')
        return nh + text[len(h):]

    items_blk, skills_blk = block(s, 'Items'), block(s, 'Skills')
    used = used_ids(itemset, spec, skillset)
    kept = [m.group(0) for m in re.finditer(r'<Item\b([^>]*)>(.*?)</Item>', items_blk, re.S)
            if int(attr(m.group(1), 'id')) in used]
    assert len(kept) == len(used), (len(kept), len(used))
    new_items = (set_attr(head_of(items_blk, 'Items'), 'activeItemSet', '1') + '\n'
                 + '\n'.join('\t\t' + t for t in kept) + '\n\t\t' + retitle(itemset, 'ItemSet', True) + '\n\t</Items>')
    new_skills = (set_attr(head_of(skills_blk, 'Skills'), 'activeSkillSet', '1') + '\n\t\t'
                  + retitle(skillset, 'SkillSet', True) + '\n\t</Skills>')
    new_tree = '<Tree activeSpec="1">\n\t\t' + retitle(spec, 'Spec', False) + '\n\t</Tree>'
    new_cfg = '<Config activeConfigSet="1">\n\t\t' + retitle(cfgset, 'ConfigSet', True) + '\n\t</Config>'
    out = s
    for tag, new in (('Items', new_items), ('Skills', new_skills), ('Tree', new_tree), ('Config', new_cfg)):
        out = out.replace(block(out, tag), new, 1)
    return out


# ---------- variant edits ----------
def main_group(s, gem):
    """Point the build's main socket group at the first group that holds `gem` (its nameSpec as written in the
    file). A multi-loadout file stores one main group for all loadouts, so after a save from one loadout the others
    can point at a travel skill and read 0 DPS; for a single-loadout cut this puts the main skill back."""
    groups = re.findall(r'<Skill\b[^>]*?/>|<Skill\b[^>]*>.*?</Skill>', s, re.S)
    hit = [i for i, g in enumerate(groups, 1) if 'nameSpec="%s"' % gem in g]
    assert hit, gem
    assert 'mainSocketGroup="' in s
    return re.sub(r'mainSocketGroup="\d+"', 'mainSocketGroup="%d"' % hit[0], s, count=1)


def slot_id(s, slot):
    iset = re.search(r'<ItemSet\b[^>]*>.*?</ItemSet>', s, re.S).group(0)
    m = re.search(r'<Slot\b[^>]*?itemId="(\d+)"[^>]*?name="%s"' % re.escape(slot), iset)
    assert m and m.group(1) != '0', slot
    return m.group(1)


def item_span(s, iid):
    m = re.search(r'(<Item\b[^>]*\bid="%s"[^>]*>)(.*?)(</Item>)' % iid, s, re.S)
    assert m, iid
    return m


def apply(s, edits):
    for e in edits:
        if e[0] in ('add', 'del', 'item'):
            m = item_span(s, slot_id(s, e[1]))
            body = m.group(2)
            if e[0] == 'add':
                cut = body.find('<ModRange')
                if cut < 0:
                    body = body.rstrip() + '\n' + e[2] + '\n'
                else:
                    body = body[:cut] + e[2] + '\n' + body[cut:]
            elif e[0] == 'del':
                lines = body.split('\n')
                idx = [i for i, l in enumerate(lines) if e[2] in l]
                assert idx, e
                del lines[idx[0]]
                body = '\n'.join(lines)
            else:
                body = '\n' + e[2].strip('\n') + '\n'
            s = s[:m.start(2)] + body + s[m.end(2):]
        elif e[0] == 'sub':
            m = item_span(s, slot_id(s, e[1]))
            lines = m.group(2).split('\n')
            idx = [i for i, l in enumerate(lines) if e[2] in l]
            assert idx, e
            lines[idx[0]] = e[3]
            s = s[:m.start(2)] + '\n'.join(lines) + s[m.end(2):]
        elif e[0] == 'cfg':
            _, name, kind, value = e
            pat = r'<Input\b[^>]*\bname="%s"[^>]*/>' % re.escape(name)
            new = '<Input name="%s" %s="%s"/>' % (name, kind, value)
            if re.search(pat, s):
                s = re.sub(pat, lambda m: new, s, count=1)
            else:
                s = re.sub(r'(<ConfigSet\b[^>]*>)', lambda m: m.group(1) + '\n' + new, s, count=1)
        elif e[0] == 'raw':
            assert e[1] in s, e
            s = s.replace(e[1], e[2], 1)
        elif e[0] in ('node', 'unnode'):
            m = re.search(r'<Spec\b[^>]*\bnodes="([^"]*)"', s)
            ids = m.group(1).split(',')
            if e[0] == 'node':
                assert str(e[1]) not in ids, e
                ids.append(str(e[1]))
            else:
                ids.remove(str(e[1]))
            s = s[:m.start(1)] + ','.join(ids) + s[m.end(1):]
        elif e[0] == 'socket':
            nid = max(int(x) for x in re.findall(r'<Item id="(\d+)"', s)) + 1
            assert '<ItemSet' in s and '</Sockets>' in s
            s = s.replace('<ItemSet', '<Item id="%d">\n%s\n</Item>\n<ItemSet' % (nid, e[2].strip('\n')), 1)
            s = s.replace('</Sockets>', '<Socket itemId="%d" nodeId="%d"/>\n</Sockets>' % (nid, e[1]), 1)
        elif e[0] == 'uncfg':
            s = re.sub(r'\s*<Input\b[^>]*\bname="%s"[^>]*/>' % re.escape(e[1]), '', s, count=1)
        elif e[0] == 'unflask':
            s = re.sub(r'(<Slot\b[^>]*name="Flask \d"[^>]*/>)', lambda m: m.group(1).replace(' active="true"', ''), s)
        elif e[0] in ('gemoff', 'gemon'):
            done = []
            was, now = ('true', 'false') if e[0] == 'gemoff' else ('false', 'true')

            def g(m):
                if done or ('nameSpec="%s"' % e[2]) not in m.group(0) or ('nameSpec="%s"' % e[1]) not in m.group(0):
                    return m.group(0)

                def h(x):
                    t = x.group(0)
                    if ('nameSpec="%s"' % e[1]) in t and ('enabled="%s"' % was) in t and not done:
                        done.append(1)
                        return re.sub(r'\benabled="%s"' % was, 'enabled="%s"' % now, t)
                    return t
                return re.sub(r'<Gem\b[^>]*/?>', h, m.group(0))
            s = re.sub(r'<Skill\b[^>]*>.*?</Skill>', g, s, flags=re.S)
            assert done, e
        elif e[0] == 'addgem':
            done = []

            def g(m):
                if done or ('nameSpec="%s"' % e[1]) not in m.group(0):
                    return m.group(0)
                done.append(1)
                return m.group(0).replace('</Skill>', e[2] + '\n</Skill>')
            s = re.sub(r'<Skill\b[^>]*>.*?</Skill>', g, s, flags=re.S)
            assert done, e
        elif e[0] == 'swapgem':
            done = []

            def g(m):
                if done or ('nameSpec="%s"' % e[2]) not in m.group(0) or ('nameSpec="%s"' % e[1]) not in m.group(0):
                    return m.group(0)

                def h(x):
                    if ('nameSpec="%s"' % e[1]) in x.group(0) and not done:
                        done.append(1)
                        return e[3]
                    return x.group(0)
                return re.sub(r'<Gem\b[^>]*/?>', h, m.group(0))
            s = re.sub(r'<Skill\b[^>]*>.*?</Skill>', g, s, flags=re.S)
            assert done, e
        elif e[0] == 'level':
            b = re.search(r'<Build\b[^>]*>', s).group(0)
            nb = re.sub(r'level="\d+"', 'level="%d"' % e[1], b)
            nb = re.sub(r'characterLevelAutoMode="\w+"', 'characterLevelAutoMode="false"', nb)
            s = s.replace(b, nb, 1)
        elif e[0] == 'flask':
            pat = r'<Slot\b([^>]*?)name="Flask %d"([^>]*)/>' % e[1]
            m = re.search(pat, s)
            assert m, e
            tag = m.group(0)
            if 'active="true"' not in tag:
                s = s.replace(tag, tag.replace('<Slot ', '<Slot active="true" ', 1), 1)
        else:
            raise ValueError(e)
    return s
