"""Take one build apart: remove one thing at a time and print what the build loses.

usage: python tools/dissect.py [--lines SLOT] [--only KIND[,KIND]] [--set CHANGE ...] SPEC
       python tools/dissect.py --list FILE.xml

SPEC is one build, in the Builds folder:
  plan:P3          one loadout of the current plan file
  FILE.xml:TITLE   one loadout of a file whose item set, tree, skill set and config set share that title;
                   quote it when the title has spaces: "guide.xml:4 - 96 - Clusters + Echoes, Pre-Mageblood {4}"
  FILE.xml         the sets the file was saved with as active (what its author left open); their titles are printed
--list prints every set title in a file and marks the active ones.

Each row is the build with exactly one removal, everything else untouched:
  item    SLOT       the slot emptied (a jewel in the tree is the slot "Jewel <nodeId>")
  line    SLOT #n    one mod line of that item deleted; only for slots named with --lines (repeatable)
  gem     NAME       one gem of the main skill's socket group switched off
  group   #n         one other socket group switched off (auras, warcries, curses, guard skills ...)
  cfg     NAME       one Configuration input removed, so PoB falls back to its default
  boss    LEVEL      "Is the enemy a Boss?" set to None / Boss / Pinnacle / Uber
  flask   n | all    an active flask switched off
  custom             the custom-modifier box emptied
KIND for --only: item, line, gem, group, cfg, boss, flask, custom.

--set CHANGE (repeatable) first applies every CHANGE to the build, prints the result as absolute numbers next
to the build as given, and takes the changed build as the one the rows remove from. This is how a build is
put under another set of rules (boss setting, conditions that hold on a boss, no manual skills). With --set
and no --only, only the two base lines are printed. CHANGE uses the names the rows print:
  boss:Uber                  the boss setting
  cfg:NAME                   that Configuration input removed
  cfg:NAME=VALUE             that input set to VALUE
  group:N                    socket group #N switched off
  gem:NAME                   that gem switched off, wherever it is socketed (the name must be unique)
  flask:all | "flask:Flask 2"   flasks switched off
  item:SLOT                  the slot emptied
  custom                     the custom-modifier box emptied

Columns are the change against the base (the build as given, or as changed by --set): combined DPS
(hit + bleed + impale), hit DPS, EHP, physical maximum hit. "new:" lists stage rules (tools/measure.py) the
removal breaks, "fixed:" rules the base broke that the removal clears. Config rows show the name PoB saves:
multiplierRage is the Rage box, conditionKilledRecently is "Have you Killed Recently?", and so on; a number
there is what the author typed, which PoB caps at the build's real maximum (measure.py --raw prints the
real Rage and its maximum).

How to read it:
  - The largest loss from one item, one mod line or one group, other than the weapon and the main skill, is the
    candidate core. Check it with --lines on that slot.
  - A cfg row with a large loss is damage that exists only while that box is true in play. Ask how the build
    keeps it true on a boss with no monsters to kill.
  - A gem or item row near 0% is a slot the build is not using for damage: look at its EHP column before
    calling it dead.

Limits:
  - One removal at a time. Two things that multiply each other each show the full loss, so rows do not add up.
  - Only the main skill of the main socket group is measured (PoB's CombinedDPS and TotalDPS). A build whose
    damage is a minion's, or is spread over several skills that PoB adds up as Full DPS, reads low or zero here.
  - Passive tree nodes are not covered: python tools/runlua.py leafcost.lua FILE for leaves, PoB's node power for the rest.
  - PoB keeps the gems of an emptied slot working, so an item row is the item's own mods plus what its sockets
    gave those gems: the +10% quality of a colour-matched socket (two red sockets on a body armour measured 5% of DPS once)
    and any "socketed gems" mod.
  - A value PoB cannot calculate (unparsed mods, recovery such as Untiring) shows as 0% here as well.
  - "new:" and "fixed:" use the stage rules of measure.py (chaos floor, self-damage against the leech
    cap, with no credit for life regeneration); on someone else's build read them as facts about that build,
    not as verdicts.
  - --lines counts text lines: a mod that the file wraps over two lines shows as two rows, and only the row
    holding its number moves. On a cluster jewel, deleting a line can change which passives the jewel adds,
    so those rows are not reliable.
"""
import argparse
import html
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pobxml as L  # noqa: E402
from engine import engine_version, run_lua, workdir  # noqa: E402
from measure import judge, parse  # noqa: E402
from paths import BUILDS, plan_path  # noqa: E402

KINDS = ('item', 'line', 'gem', 'group', 'cfg', 'boss', 'flask', 'custom')
BOSS = ('None', 'Boss', 'Pinnacle', 'Uber')
SKIP_CFG = ('pantheonMajorGod', 'pantheonMinorGod', 'enemyIsBoss')


def load_spec(spec):
    """Return (single-loadout xml, description of what was loaded)."""
    if ':' in spec and not re.match(r'^[A-Za-z]:[\\/]', spec):
        src, title = spec.split(':', 1)
        return L.cut_loadout(L.load(plan_path() if src == 'plan' else src), title), 'loadout "%s"' % title
    xml, titles = L.cut_active(L.load(spec))
    return xml, 'active sets: ' + ', '.join('%s "%s"' % kv for kv in sorted(titles.items()))


def item_set(s):
    return re.search(r'<ItemSet\b[^>]*>.*?</ItemSet>', s, re.S)


def slots(s):
    """[(slot name, item id, active flask?)] for filled slots, then jewels in tree sockets."""
    out = []
    for tag in re.findall(r'<Slot\b[^>]*/>', item_set(s).group(0)):
        iid = L.attr(tag, 'itemId')
        if iid and iid != '0':
            out.append((L.attr(tag, 'name'), iid, L.attr(tag, 'active') == 'true'))
    for tag in re.findall(r'<Socket\b[^>]*/>', s):
        iid = L.attr(tag, 'itemId')
        if iid and iid != '0':
            out.append(('Jewel ' + L.attr(tag, 'nodeId'), iid, False))
    return out


def item_name(s, iid):
    lines = [l.strip() for l in L.item_span(s, iid).group(2).split('\n') if l.strip()]
    i = next((k for k, l in enumerate(lines) if l.startswith('Rarity:')), -1)
    return html.unescape(lines[i + 1]) if 0 <= i < len(lines) - 1 else '?'


def empty_slot(s, slot):
    if slot.startswith('Jewel '):
        pat = r'(<Socket\b[^>]*\bnodeId="%s"[^>]*/>)' % slot.split(' ')[1]
    else:
        pat = r'(<Slot\b[^>]*\bname="%s"[^>]*/>)' % re.escape(slot)
    m = re.search(pat, s)
    assert m, slot
    return s[:m.start()] + L.set_attr(m.group(1), 'itemId', '0') + s[m.end():]


def mod_lines(s, iid):
    """[(index into the item's lines, text)] for the item's implicit and explicit mod lines."""
    lines = L.item_span(s, iid).group(2).split('\n')
    start = next((k for k, l in enumerate(lines) if l.strip().startswith('Implicits:')), None)
    if start is None:
        return []
    return [(k, l.strip()) for k, l in enumerate(lines) if k > start and l.strip() and not l.strip().startswith('<')]


def drop_line(s, iid, k):
    m = L.item_span(s, iid)
    lines = m.group(2).split('\n')
    del lines[k]
    return s[:m.start(2)] + '\n'.join(lines) + s[m.end(2):]


def skill_groups(s):
    """Match objects of every <Skill> group, in file order (the order mainSocketGroup counts in)."""
    return list(re.finditer(r'<Skill\b[^>]*?(?:/>|>.*?</Skill>)', s, re.S))


def gems(group_text):
    return list(re.finditer(r'<Gem\b[^>]*/?>', group_text))


def switch_off(s, start, tag):
    assert 'enabled="true"' in tag, tag[:80]
    new = re.sub(r'\benabled="true"', 'enabled="false"', tag, count=1)
    return s[:start] + new + s[start + len(tag):]


def set_boss(s, level):
    return L.apply(s, [('cfg', 'enemyIsBoss', 'string', level)])


def empty_custom(s):
    m = re.search(r'(<CustomModifierBlock\b[^>]*>)(.*?)(</CustomModifierBlock>)', s, re.S)
    return s[:m.start(2)] + s[m.end(2):] if m else s


def change(s, sel):
    """Apply one --set CHANGE (KIND:WHAT, named as the rows print them) to s."""
    kind, _, what = sel.partition(':')
    if kind == 'boss':
        assert what in BOSS, 'boss levels: %s' % ', '.join(BOSS)
        return set_boss(s, what)
    if kind == 'cfg':
        name, eq, value = what.partition('=')
        if not eq:
            assert re.search(r'<Input\b[^>]*\bname="%s"' % re.escape(name), s), 'no config input "%s" in this build' % name
            return L.apply(s, [('uncfg', name)])
        typ = 'boolean' if value in ('true', 'false') else 'number' if re.match(r'^-?\d+(\.\d+)?$', value) else 'string'
        return L.apply(s, [('cfg', name, typ, value)])
    if kind == 'group':
        groups = skill_groups(s)
        assert what.isdigit() and 1 <= int(what) <= len(groups), 'socket groups are #1 to #%d' % len(groups)
        g = groups[int(what) - 1]
        return switch_off(s, g.start(), re.match(r'<Skill\b[^>]*>', g.group(0)).group(0))
    if kind == 'gem':
        hits = [(g, x) for g in skill_groups(s) for x in gems(g.group(0))
                if html.unescape(L.attr(x.group(0), 'nameSpec') or '') == what and L.attr(x.group(0), 'enabled') == 'true']
        assert len(hits) == 1, 'gem "%s": %d enabled gems of that name' % (what, len(hits))
        g, x = hits[0]
        return switch_off(s, g.start() + x.start(), x.group(0))
    if kind == 'flask':
        if what == 'all':
            return L.apply(s, [('unflask',)])
        m = re.search(r'<Slot\b[^>]*\bname="%s"[^>]*/>' % re.escape(what), s)
        assert m and ' active="true"' in m.group(0), 'no active flask in slot "%s"' % what
        return s[:m.start()] + m.group(0).replace(' active="true"', '') + s[m.end():]
    if kind == 'item':
        return empty_slot(s, what)
    if kind == 'custom':
        return empty_custom(s)
    sys.exit('--set %s: kinds are boss, cfg, group, gem, flask, item, custom' % sel)


def list_sets(name):
    s = L.load(name)
    for outer, inner, active_attr in (('Items', 'ItemSet', 'activeItemSet'), ('Tree', 'Spec', 'activeSpec'),
                                      ('Skills', 'SkillSet', 'activeSkillSet'), ('Config', 'ConfigSet', 'activeConfigSet')):
        want = L.attr(L.head_of(L.block(s, outer), outer), active_attr) or '1'
        print(inner + ':')
        for n, t in enumerate(L.sets(s, outer, inner), 1):
            head = L.head_of(t, inner)
            ident = str(n) if inner == 'Spec' else (L.attr(head, 'id') or str(n))
            print('  %s "%s"' % ('*' if ident == want else ' ', html.unescape(L.attr(head, 'title') or '')))
    print('* = active when the file was saved. A title shared by all four kinds is a loadout: use "FILE.xml:TITLE".')


def rule(msg):
    """A rule message without its numbers, so the same rule broken by a different amount compares equal."""
    return re.sub(r'[\d.]+', '#', msg)


def base_line(tag, d):
    return ('%-6s skill=%s Lv%d comb=%d hit=%d ehp=%d physMax=%d | res F%+d C%+d L%+d chaos %d/%d | mana %d/%s'
            % (tag, d['skill'], d['level'], d['comb'] or 0, d['hit'] or 0, d['ehp'], d['physMax'],
               d['fireOver'], d['coldOver'], d['lightOver'], d['chaosRes'], d['chaosCap'],
               d['manaUnres'], '%d' % d['manaCost'] if d['manaCost'] is not None else '-'))


def variants(s, kinds, line_slots):
    """Yield (kind, label, xml)."""
    filled = slots(s)
    by_slot = dict((name, iid) for name, iid, _ in filled)
    if 'item' in kinds:
        for name, iid, active in filled:
            if name.startswith('Flask') and not active:
                continue
            yield 'item', '%s (%s)' % (name, item_name(s, iid)), empty_slot(s, name)
            if item_name(s, iid) == 'Mageblood':
                # With the belt on, PoB applies four magic utility flasks whatever their checkboxes say, and with
                # it off the ticked flasks still count: only both together show what the belt is carrying.
                yield 'item', '%s (Mageblood) with every flask off' % name, L.apply(empty_slot(s, name), [('unflask',)])
    if 'line' in kinds:
        for slot in line_slots:
            assert slot in by_slot, 'no item in slot "%s"; filled slots: %s' % (slot, ', '.join(sorted(by_slot)))
            for n, (k, text) in enumerate(mod_lines(s, by_slot[slot]), 1):
                yield 'line', '%s #%d %s' % (slot, n, re.sub(r'\{[^}]*\}', '', text)[:70]), drop_line(s, by_slot[slot], k)
    groups = skill_groups(s)
    main = int(L.attr(re.search(r'<Build\b[^>]*>', s).group(0), 'mainSocketGroup') or 1)
    for n, g in enumerate(groups, 1):
        head = re.match(r'<Skill\b[^>]*>', g.group(0)).group(0)
        if L.attr(head, 'enabled') != 'true':
            continue
        on = [x for x in gems(g.group(0)) if L.attr(x.group(0), 'enabled') == 'true']
        if n == main and 'gem' in kinds:
            for x in on:
                yield 'gem', html.unescape(L.attr(x.group(0), 'nameSpec')), switch_off(s, g.start() + x.start(), x.group(0))
        elif n != main and 'group' in kinds and (on or L.attr(head, 'source')):
            label = html.unescape(' + '.join(L.attr(x.group(0), 'nameSpec') for x in on) or L.attr(head, 'source') or '')
            yield 'group', '#%d [%s] %s' % (n, L.attr(head, 'slot') or '-', label), switch_off(s, g.start(), head)
    cfg = L.block(s, 'Config')
    if 'cfg' in kinds:
        for tag in re.findall(r'<Input\b[^>]*/>', cfg):
            name = L.attr(tag, 'name')
            value = L.attr(tag, 'boolean') or L.attr(tag, 'number') or L.attr(tag, 'string') or ''
            if name in SKIP_CFG or value in ('false', ''):
                continue
            yield 'cfg', '%s=%s' % (name, value[:40]), L.apply(s, [('uncfg', name)])
    if 'boss' in kinds:
        for level in BOSS:
            yield 'boss', level, set_boss(s, level)
    if 'flask' in kinds:
        active = [name for name, _, a in filled if a]
        for name in active:
            m = re.search(r'<Slot\b[^>]*\bname="%s"[^>]*/>' % name, s)
            yield 'flask', name, s[:m.start()] + m.group(0).replace(' active="true"', '') + s[m.end():]
        if len(active) > 1:
            yield 'flask', 'all', L.apply(s, [('unflask',)])
    if 'custom' in kinds:
        m = re.search(r'(<CustomModifierBlock\b[^>]*>)(.*?)(</CustomModifierBlock>)', s, re.S)
        if m and m.group(2).strip():
            yield 'custom', ' / '.join(l.strip() for l in m.group(2).strip().split('\n'))[:80], empty_custom(s)


def pct(new, old):
    if not old:
        return '    n/a'
    return '%+6.1f%%' % (100.0 * ((new or 0) - old) / old)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('spec')
    ap.add_argument('--lines', action='append', default=[], metavar='SLOT',
                    help='also delete each mod line of the item in SLOT, e.g. --lines Helmet')
    ap.add_argument('--only', default=None, help='comma-separated kinds to run (default: all; with --set: none)')
    ap.add_argument('--set', action='append', default=[], metavar='CHANGE', dest='changes',
                    help='change the build first, e.g. --set boss:Uber --set cfg:conditionKilledRecently --set group:3')
    ap.add_argument('--list', action='store_true', help='print the set titles of FILE.xml and stop')
    a = ap.parse_args()
    if a.list:
        list_sets(a.spec)
        return
    if a.only:
        kinds = a.only.split(',')
    elif a.changes:
        kinds = ['line'] if a.lines else []
    else:
        kinds = list(KINDS)
    assert all(k in KINDS for k in kinds), 'kinds: %s' % ', '.join(KINDS)
    given, what = load_spec(a.spec)
    xml = given
    for c in a.changes:
        xml = change(xml, c)
    todo = [('base', '', xml)] + list(variants(xml, kinds, a.lines))
    if a.changes:
        todo.append(('given', '', given))
    with workdir() as tmp:
        files = ['%s/_tmp_m_d%03d.xml' % (tmp, i) for i in range(len(todo))]
        for fn, (_, _, text) in zip(files, todo):
            L.save(fn, text)
        out = run_lua('batch_stats.lua', [BUILDS] + files)
    rows, _ = parse(out)
    if 'd000' not in rows:
        print(out[-2000:])
        sys.exit('the build as given produced no result')
    base = rows['d000']
    base_fails = judge(base, 60)[0]
    base_rules = set(rule(f) for f in base_fails)
    print('%s: %s' % (a.spec, what))
    removals = todo[1:]
    if a.changes:
        removals = todo[1:-1]
        g = rows.get('d%03d' % (len(todo) - 1))
        if g is None:
            sys.exit('the build as given produced no result')
        print(base_line('given', g))
        for f in sorted(judge(g, 60)[0]):
            print('       FAIL as given: ' + f)
        print('--set  ' + '  '.join(a.changes))
        print(base_line('base', base))
        print('       against the build as given: comb %s  hit %s  ehp %s  physMax %s'
              % (pct(base['comb'], g['comb']).strip(), pct(base['hit'], g['hit']).strip(),
                 pct(base['ehp'], g['ehp']).strip(), pct(base['physMax'], g['physMax']).strip()))
        for f in sorted(base_fails):
            print('       FAIL after --set: ' + f)
    else:
        print(base_line('base', base))
        for f in sorted(base_fails):
            print('       FAIL as given: ' + f)
    table = []
    for i, (kind, label, _) in enumerate(removals, 1):
        d = rows.get('d%03d' % i)
        if d is None:
            table.append((kind, 0, label, None, ''))
            continue
        fails = judge(d, 60)[0]
        now = set(rule(f) for f in fails)
        notes = []
        new = sorted(f for f in fails if rule(f) not in base_rules)
        fixed = sorted(f for f in base_fails if rule(f) not in now)
        if new:
            notes.append('new: ' + '; '.join(new))
        if fixed:
            notes.append('fixed: ' + '; '.join(fixed))
        table.append((kind, ((d['comb'] or 0) - (base['comb'] or 0)), label, d, '  '.join(notes)))
    for kind in KINDS:
        part = [t for t in table if t[0] == kind]
        if not part:
            if kind in kinds and not (kind == 'line' and not a.lines):
                print('\n%-6s nothing of this kind to remove in this build' % kind)
            continue
        print('\n%-6s %-58s %8s %8s %8s %8s' % (kind, '', 'comb', 'hit', 'ehp', 'physMax'))
        for _, _, label, d, notes in sorted(part, key=lambda t: t[1]):
            shown = label if kind == 'group' else label[:58]
            if d is None:
                print('       %-58s NO RESULT' % shown)
                continue
            tail = ''
            if kind == 'boss':
                tail = '  comb=%d hit=%d ehp=%d' % (d['comb'] or 0, d['hit'] or 0, d['ehp'])
            if notes:
                tail += '  ' + notes
            print('       %-58s %8s %8s %8s %8s%s' % (shown, pct(d['comb'], base['comb']), pct(d['hit'], base['hit']),
                                                      pct(d['ehp'], base['ehp']), pct(d['physMax'], base['physMax']), tail))
    print('\n%d removals measured' % len(removals))
    print('engine: PoB %s' % (engine_version() or 'unknown'))


if __name__ == '__main__':
    main()
