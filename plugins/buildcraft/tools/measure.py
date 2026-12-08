"""Measure PoB build stages on the headless engine and check each one against the stage rules.

usage: python tools/measure.py [--raw] [--table] [--md FILE [--note TEXT]] [--chaos-floor N] SPEC [SPEC ...]

SPEC is one of
  plan:P3            one loadout of the current plan file (title or its first word)
  FILE.xml:TITLE     one loadout of a multi-loadout file in the Builds folder
  FILE.xml           a file in the Builds folder as it is (its active loadout)
  NAME=EXPR          EXPR (build XML text) evaluated in the module named by buildcraft.json "expr_module",
                     else with L = tools/pobxml.py;  e.g.  B3=b3()

Rules (exit code 1 when any stage FAILs):
  FAIL  an elemental resistance below its cap
  FAIL  chaos resistance below the floor (default 60; --chaos-floor or buildcraft.json "chaos_floor"); WARN
        between floor and cap
  FAIL  an attribute below a requirement
  FAIL  mana cost above unreserved mana
  FAIL  the main skill deals no damage (disabled, or the wrong main socket group)
  FAIL  self-damage per second at or above the leech cap, with endurance charges or with them down;
        WARN when the charges-down case has under 10% headroom, or when it cannot be measured because
        a pressed skill keeps giving charges with the config box off
  FAIL  net life per second below zero while leeching at the cap (leech - self-damage + regeneration - degeneration
        such as Rite of Ruin and Blood Rage); WARN when that only happens with endurance charges down
  FAIL  a loadout of one of this project's files whose title names a level ("P4 Lv95 ...") but which is
        calculated at another level: a character import leaves the file's level on Manual

Fields of the default line:
  Lv90 auto           character level; "auto" = PoB derives it from the passive points
  comb / hit          combined DPS (hit + bleed + impale) / hit DPS
  ehp physMax chaosMax  effective HP, physical and chaos max hit; include an active guard skill (Molten Shell) and
                      ticked flasks. PoB does not check the level cap of Cast when Damage Taken
  res F+13 C+15 L+19  fire/cold/lightning resistance over the cap (negative: still missing)
  chaos 64/76         chaos resistance / its cap
  mana 79/37          unreserved mana / main skill cost (0 = paid with life, - = PoB reported no cost)
  str 485/293         attribute / highest requirement of the gear and gems
  spd, end 3/3        main skill uses per second; endurance charges counted / maximum
  cries 400           PoB's warcry uptime sum, at most 100 per warcry
  self 281 x1.59 = 447/s, leech 977/s   self-damage per hit x speed = per second; leech cap per second
  charges down 855/s  self-damage per second with endurance charges gone
  net life +288/s     leech at cap - self-damage + regeneration - degeneration PoB knows; then the charges-down case
Neither self-damage rule counts flasks or recovery PoB cannot see; on someone else's build a FAIL there means "find
out what keeps it alive", not a verdict. --raw also prints the STAT and WARCRY lines (rage, warcry uptimes and
cast times, mana and reservation, ally count, leech share).

Output: one long line per stage by default. --table prints one aligned row per stage instead (ASCII headers, the
percent difference of comb, hit and ehp against the first SPEC) with the WARN and FAIL texts below it.
Every stage also gets a LEVERS line from tools/levers.py: the power levers (skills/buildcraft/07_提升手段.md) the stage
leaves OPEN or cannot tell, and how many need a manual look. It never changes the exit code.
--md FILE also writes a UTF-8 Markdown table (generated-file header, 萬 units) for pasting into the docs;
--note TEXT puts a paragraph above that table (repeatable), for what the reader must know to read the rows.
The last line is "engine: PoB <version>".

Scratch build files go to a private temp directory outside the Builds folder and are removed before the command
returns, so two runs can overlap. Nothing is written into the Builds folder.
"""
import argparse
import datetime
import os
import re
import shlex
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pobxml as L  # noqa: E402
from engine import engine_version, run_lua, tag_of, workdir  # noqa: E402
from paths import BUILDS, CHAOS_FLOOR, EXPR_MODULE, plan_path  # noqa: E402

NUM = re.compile(r'^-?\d+(\.\d+)?$')
# PoB's inf (an EHP no hit gets through, e.g. near-full block) and nan, as LuaJIT prints them: kept as numbers
# (inf as 1e12) so the tables still print, sort and compare
NON_FINITE = {'inf': 1e12, '-inf': -1e12, 'nan': 0.0, '-nan': 0.0}

MD_HEAD = ['階段', '等級', '合計 DPS', '擊中 DPS', 'EHP', '物理最大承傷', '混沌抗性', '未保留魔力／消耗', '每秒自傷／偷取上限', '檢查']


def title_level(title):
    """The level a loadout title names ("P4 Lv95 chaos res nodes" -> 95), or None."""
    m = re.search(r'\bLv(\d+)\b', title or '')
    return int(m.group(1)) if m else None


def level_fail(named, level):
    """The FAIL text when a loadout titled for level `named` was calculated at `level`, else None."""
    if named is None or int(level) == named:
        return None
    return ('calculated at Lv%d but the loadout title says Lv%d: an import leaves the level on Manual; in PoB click '
            '"Manual" left of the level box so it reads "Auto", then save' % (level, named))


def build_specs(specs, tmp, levels=None):
    """Return [(tag, file argument for batch_stats.lua, is_temp)]. Scratch files are written into tmp (absolute
    paths); a file already in the Builds folder is passed by name and only read. `levels`, when given, receives
    {tag: level named in the loadout title} for loadouts cut from this project's own files."""
    out = []
    for spec in specs:
        if '=' in spec and not spec.lower().endswith('.xml'):
            name, expr = spec.split('=', 1)
            if EXPR_MODULE:
                import importlib
                ns = vars(importlib.import_module(EXPR_MODULE))
            else:
                ns = {'L': L}
            xml = eval(expr, ns)
            # a wrong expression once evaluated to a plain string; the engine then kept the previous stage and the row
            # printed its numbers at Lv1 with "OK" (2026-12-07)
            assert isinstance(xml, str) and '<PathOfBuilding' in xml, '%s did not evaluate to a build: %r' % (name, str(xml)[:80])
            fn = '%s/_tmp_m_%s.xml' % (tmp, name)
            L.save(fn, xml)
            out.append((name, fn, True))
        elif ':' in spec and not re.match(r'^[A-Za-z]:[\\/]', spec):
            src, title = spec.split(':', 1)
            path = plan_path() if src == 'plan' else src
            whole = L.load(path)
            xml = L.cut_loadout(whole, title)
            tag = title.split(' ')[0]
            full = [t for t in L.loadout_titles(whole) if t == title or (t or '').startswith(title + ' ')]
            if levels is not None and len(full) == 1 and os.path.basename(path).startswith(L.OWN_PREFIXES):
                levels[tag] = title_level(full[0])
            fn = '%s/_tmp_m_%s.xml' % (tmp, tag)
            L.save(fn, xml)
            out.append((tag, fn, True))
        else:
            out.append((tag_of(spec), spec, False))     # an absolute path is shown by its file name
    tags = [t for t, _, _ in out]
    assert len(set(tags)) == len(tags), 'duplicate stage names: %s' % tags
    return out


def parse(text):
    rows, extra = {}, {}
    for line in text.split('\n'):
        m = re.match(r'(STAT|WARCRY)\s+(\S+)\s+(.*)', line.rstrip())
        if not m:
            continue
        d = {}
        for k, v in re.findall(r'([A-Za-z]+)=(\S+)', m.group(3)):
            d[k] = float(v) if NUM.match(v) else NON_FINITE.get(v.lower(), None if v == 'nil' else v)
        (rows if m.group(1) == 'STAT' else extra)[m.group(2)] = d
    return rows, extra


def judge(d, chaos_floor):
    fails, warns = [], []
    for key, name in (('fireOver', 'fire'), ('coldOver', 'cold'), ('lightOver', 'lightning')):
        if d[key] < 0:
            fails.append('%s resistance short of cap by %d' % (name, -d[key]))
    if d['chaosRes'] < chaos_floor:
        fails.append('chaos resistance %d%% is below the %d%% floor' % (d['chaosRes'], chaos_floor))
    elif d['chaosRes'] < d['chaosCap']:
        warns.append('chaos resistance %d%% (cap %d%%)' % (d['chaosRes'], d['chaosCap']))
    for a in ('str', 'dex', 'int'):
        req = d['req' + a.capitalize()]
        if req is not None and d[a] is not None and d[a] < req:      # nil when nothing asks for the attribute
            fails.append('%s %d below requirement %d' % (a, d[a], req))
    if d['manaCost'] is not None and d['manaCost'] > d['manaUnres']:
        fails.append('mana cost %d above unreserved mana %d' % (d['manaCost'], d['manaUnres']))
    if not d['comb'] or d['comb'] <= 0:
        fails.append('main skill deals no damage (skill=%s)' % d['skill'])
    if d.get('selfHit'):
        per_s = d['selfHit'] * d['spd']
        if per_s >= d['leech']:
            fails.append('self-damage %.0f/s at or above leech cap %d/s' % (per_s, d['leech']))
        if d.get('selfHitOff') is not None and d['endOff'] != 0:
            # a pressed skill (Enduring Cry) keeps giving charges with the config box off
            warns.append('charges-down case not measured: %d endurance charges remain with the config box off' % d['endOff'])
        elif d.get('selfHitOff') is not None:
            off = d['selfHitOff'] * d['spdOff']
            if off >= d['leechOff']:
                fails.append('self-damage %.0f/s with endurance charges down, leech cap %d/s' % (off, d['leechOff']))
            elif off >= 0.9 * d['leechOff']:
                warns.append('self-damage %.0f/s with endurance charges down, only %.0f%% under leech cap %d/s'
                             % (off, 100 * (1 - off / d['leechOff']), d['leechOff']))
        net, net_off = net_life(d)
        if net is not None and net < 0:
            fails.append('net life %+.0f/s while leeching at the cap (self-damage plus degeneration exceed leech and regeneration)' % net)
        elif net_off is not None and net_off < 0:
            warns.append('net life %+.0f/s with endurance charges down while leeching at the cap (%+.0f/s with charges)'
                         % (net_off, net))
    return fails, warns


def net_life(d):
    """(net life per second while leeching at the cap, the same with endurance charges down); None where the engine
    did not report the regeneration. Net = leech cap - self-damage per second + (regeneration - degeneration)."""
    net = off = None
    if d.get('selfHit') and d.get('netRegen') is not None:
        net = d['leech'] - d['selfHit'] * d['spd'] + d['netRegen']
        if d.get('selfHitOff') is not None and d.get('netRegenOff') is not None and not d.get('endOff'):
            off = d['leechOff'] - d['selfHitOff'] * d['spdOff'] + d['netRegenOff']
    return net, off


def over(v):
    return '%+d' % v


def line(tag, d):
    d = dict(d, **{k: d[k] or 0 for k in ('reqStr', 'reqDex', 'reqInt')})     # nil when nothing asks for it
    s = ('%-8s Lv%d%s comb=%d hit=%d ehp=%d physMax=%d chaosMax=%d life=%d arm=%d | res F%s C%s L%s chaos %d/%d'
         ' | mana %d/%s str %d/%d dex %d/%d int %d/%d | spd %.2f end %d/%d cries %s'
         % (tag, d['level'], ' auto' if d['autoLevel'] == 'true' else '', d['comb'] or 0, d['hit'] or 0, d['ehp'], d['physMax'],
            d['chaosMax'], d['life'], d['arm'], over(d['fireOver']), over(d['coldOver']), over(d['lightOver']),
            d['chaosRes'], d['chaosCap'], d['manaUnres'], '%d' % d['manaCost'] if d['manaCost'] is not None else '-',
            d['str'], d['reqStr'], d['dex'], d['reqDex'], d['int'], d['reqInt'], d['spd'], d['end'] or 0, d['endMax'] or 0,
            '%d' % d['cries'] if d['cries'] is not None else '-'))
    if d.get('selfHit'):
        s += ' | self %d x%.2f = %.0f/s, leech %d/s' % (d['selfHit'], d['spd'], d['selfHit'] * d['spd'], d['leech'])
        if d.get('selfHitOff') is not None:
            s += '; charges down %.0f/s, leech %d/s' % (d['selfHitOff'] * d['spdOff'], d['leechOff'])
        net, net_off = net_life(d)
        if net is not None:
            s += '; net life %+.0f/s' % net + (', charges down %+.0f/s' % net_off if net_off is not None else '')
    return s


# ---------- --table and --md ----------
def wan(v, digits):
    """A number in 萬 (ten thousands): wan(1267000, 1) is '126.7 萬'."""
    return '%.*f 萬' % (digits, (v or 0) / 10000.0)


def self_damage(d):
    """(self-damage per second, leech cap per second, charges-down self-damage per second or None) when the build
    hits itself, else None."""
    if not d.get('selfHit'):
        return None
    off = d['selfHitOff'] * d['spdOff'] if d.get('selfHitOff') is not None else None
    return d['selfHit'] * d['spd'], d['leech'], off


def mana_cell(d, sep):
    return '%d%s%s' % (d['manaUnres'], sep, '%d' % d['manaCost'] if d['manaCost'] is not None else '-')


def md_cells(d, fails, warns):
    """The cells after the stage name in one row of the --md table, in the order of MD_HEAD."""
    sd = self_damage(d)
    if sd is None:
        selfc = '-'
    else:
        selfc = '%.0f／%.0f' % (sd[0], sd[1])
        if sd[2] is not None:
            selfc += '（耐力球掉光 %.0f）' % sd[2]
    notes = ['WARN ' + w for w in warns] + ['FAIL ' + f for f in fails]
    return ['Lv%d' % d['level'], wan(d['comb'], 1), wan(d['hit'], 1), wan(d['ehp'], 2), wan(d['physMax'], 2),
            '%d%%／%d%%' % (d['chaosRes'], d['chaosCap']), mana_cell(d, '／'), selfc,
            '；'.join(notes) if notes else 'OK']


def md_text(rows, command, date, version, notes=()):
    """rows: [(stage name, cells from md_cells)]. notes: paragraphs printed above the table (--note)."""
    out = ['<!-- 產生的檔案，請勿手動編輯 -->', '',
           '產生的檔案，請勿手動編輯。', '',
           '指令（在專案根目錄執行）：', '', '```', command, '```', '',
           '日期：%s' % date, '',
           '引擎：PoB %s' % (version or '不明'), '']
    for n in notes:
        out += [n, '']
    out += ['| ' + ' | '.join(MD_HEAD) + ' |', '|' + '---|' * len(MD_HEAD)]
    for tag, cells in rows:
        out.append('| ' + ' | '.join(c.replace('|', '\\|') for c in [tag] + cells) + ' |')
    return '\n'.join(out) + '\n'


def pdiff(v, base):
    if v is None or not base:
        return 'n/a'
    return '%+.1f%%' % (100.0 * (v - base) / base)


def table_text(entries):
    """entries: [(tag, d or None, fails, warns)]. An aligned ASCII table, then the WARN and FAIL texts."""
    head = ['tag', 'lv', 'comb', 'd%', 'hit', 'd%', 'ehp', 'd%', 'physMax', 'chaos', 'mana', 'self/leech', 'check']
    rows, first = [], next((d for _, d, _, _ in entries if d), None)
    for tag, d, fails, warns in entries:
        if d is None:
            rows.append([tag, '-', '-', '', '-', '', '-', '', '-', '-', '-', '-', 'NO RESULT'])
            continue
        sd = self_damage(d)
        selfc = '-' if sd is None else '%.0f/%.0f' % sd[:2] + ('' if sd[2] is None else ' (%.0f)' % sd[2])
        base = d is first
        rows.append([tag, '%d' % d['level'],'%d' % (d['comb'] or 0), '' if base else pdiff(d['comb'], first['comb']),
                     '%d' % (d['hit'] or 0), '' if base else pdiff(d['hit'], first['hit']),
                     '%d' % d['ehp'], '' if base else pdiff(d['ehp'], first['ehp']), '%d' % d['physMax'],
                     '%d/%d' % (d['chaosRes'], d['chaosCap']), mana_cell(d, '/'), selfc,
                     'FAIL' if fails else 'WARN' if warns else 'OK'])
    widths = [max(len(r[i]) for r in [head] + rows) for i in range(len(head))]
    left = (0, 12)

    def fmt(r):
        return '  '.join(c.ljust(w) if i in left else c.rjust(w) for i, (c, w) in enumerate(zip(r, widths))).rstrip()

    out = [fmt(head)] + [fmt(r) for r in rows]
    for tag, d, fails, warns in entries:
        for w in warns:
            out.append('%s WARN  %s' % (tag, w))
        for f in fails:
            out.append('%s FAIL  %s' % (tag, f))
    return '\n'.join(out)


def levers_lines(stages):
    """{tag: the one-line lever summary of tools/levers.py}; an error becomes the line's text, so the levers check
    never stops a measurement."""
    try:
        import levers
    except Exception as e:  # noqa: BLE001 - any import problem is reported, not raised
        return {tag: 'cannot tell (levers.py: %s)' % e for tag, _, _ in stages}
    out = {}
    for tag, fn, _ in stages:
        try:
            path = fn if os.path.isabs(fn) else os.path.join(BUILDS, fn)
            with open(path, encoding='utf-8') as fh:
                out[tag] = levers.open_line(fh.read())
        except Exception as e:  # noqa: BLE001
            out[tag] = 'cannot tell (%s: %s)' % (type(e).__name__, e)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('specs', nargs='+')
    ap.add_argument('--raw', action='store_true', help='also print the raw STAT / WARCRY lines')
    ap.add_argument('--table', action='store_true', help='one aligned row per stage instead of the long lines')
    ap.add_argument('--md', metavar='FILE', help='also write a UTF-8 Markdown table to FILE')
    ap.add_argument('--note', action='append', default=[], metavar='TEXT',
                    help='with --md: a paragraph printed above the table (how to read it); repeatable')
    ap.add_argument('--chaos-floor', type=int, default=CHAOS_FLOOR)
    a = ap.parse_args()
    with workdir() as tmp:
        levels = {}
        stages = build_specs(a.specs, tmp, levels)
        text = run_lua('batch_stats.lua', [BUILDS] + [fn for _, fn, _ in stages])
        lever = levers_lines(stages)
    rows, extra = parse(text)
    for l in text.split('\n'):
        if l.startswith('WARN engine PoB'):
            print(l)
    if a.raw:
        print(text)
    bad = 0
    entries = []
    for tag, fn, _ in stages:
        key = tag_of(fn)
        if key not in rows:
            entries.append((tag, None, [], []))
            if not a.table:
                print('%-8s NO RESULT' % tag)
                print(text[-1500:])
            bad += 1
            continue
        d = rows[key]
        fails, warns = judge(d, a.chaos_floor)
        wrong_level = level_fail(levels.get(tag), d['level'])
        if wrong_level:
            fails.append(wrong_level)
        entries.append((tag, d, fails, warns))
        if not a.table:
            print(line(tag, d))
            for w in warns:
                print('         WARN  ' + w)
            for f in fails:
                print('         FAIL  ' + f)
            print('         LEVERS ' + lever[tag])
        if fails:
            bad += 1
    if a.table:
        print(table_text(entries))
        for tag, _, _ in stages:
            print('%s LEVERS %s' % (tag, lever[tag]))
    version = engine_version()
    if a.md:
        cmd = 'python tools/measure.py ' + ' '.join(shlex.quote(x) for x in sys.argv[1:])
        md = md_text([(t, md_cells(d, f, w) if d else ['-'] * 8 + ['NO RESULT']) for t, d, f, w in entries],
                     cmd, datetime.date.today().isoformat(), version, a.note)
        with open(a.md, 'w', encoding='utf-8', newline='\n') as fh:
            fh.write(md)
    print('%d stage(s), %d failed' % (len(stages), bad))
    print('engine: PoB %s' % (version or 'unknown'))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
