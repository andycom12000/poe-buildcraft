"""Mechanics profile: what the build's gems and gear are about, and which notables and keystones speak to it.

usage: python poe2opt/mechanics.py BUILD.xml --dps "Spark,Orb of Storms" [--objective orb] [--far 25] [--top 25]
                                   [--workers 4] [--out NAME]

The value map (topdown.py) only credits what PoB measures with the build as it is: a notable for a mechanic the
build could use but does not switch on (a condition the config leaves off, an ailment it does not inflict yet) is worth
nothing there. This reads the build itself:
  - the gems of the enabled groups: skill types (PoB's SkillType) and tags; the DPS groups apart from the rest;
  - the equipped items' mod lines, and the config's inputs that are on;
then matches each notable's and keystone's text against a vocabulary of mechanics (MECHANICS) and puts the match next
to what PoB measures for it (the build plus that node alone, no path, like the tree tooltip):
  backed     speaks to the build's mechanics and PoB measures a gain
  potential  speaks to the build's mechanics, PoB measures nothing: a condition off, a mechanic not used yet, or one
             PoB does not model (the node's conditions are listed, with the config inputs that look related)
  generic    PoB measures a gain, no mechanic named (more damage, cast speed...)
Text matching is a guide for reading, not a measure: what PoB measures is what the search uses.
Output: a report on the console, NAME.json in the work folder.
"""
import argparse
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

# (mechanic, pattern in a node's text, skill types that make the build use it, words in gem/item text that do)
MECHANICS = [
    ('Spell', r'\bSpells?\b|Cast Speed', {'Spell'}, ()),
    ('Projectile', r'Projectile', {'Projectile'}, ()),
    ('Chain', r'\bChain', {'Chains'}, ('Chain',)),
    ('Area', r'Area of Effect', {'Area', 'AreaSpell'}, ()),
    ('Duration', r'(?<!Curse )(?<!Ailments )Duration', {'Duration'}, ()),
    ('Lightning', r'Lightning', {'Lightning'}, ('Lightning',)),
    ('Cold', r'\bCold\b', {'Cold'}, ('Cold',)),
    ('Fire', r'\bFire\b', {'Fire'}, ('Fire',)),
    ('Chaos', r'\bChaos\b', {'Chaos'}, ('Chaos',)),
    ('Physical', r'Physical', {'Physical'}, ()),
    ('Infusion', r'Infusion', {'ConsumesInfusion', 'GeneratesInfusion'}, ('Infusion',)),
    ('Remnant', r'Remnant', {'GeneratesRemnants'}, ('Remnant',)),
    ('Storm', r'\bStorms?\b', {'Storm'}, ()),
    ('Orb', r'\bOrbs?\b', {'Orb'}, ()),
    ('Curse', r'Curse|Hex', {'AppliesCurse'}, ('Curse',)),
    ('Exposure', r'Exposure', set(), ('Exposure',)),
    ('Shock', r'Shock', set(), ('Shock',)),
    ('Electrocute', r'Electrocut', set(), ('Electrocut',)),
    ('Chill', r'Chill', set(), ('Chill',)),
    ('Freeze', r'Freez|Frozen', set(), ('Freez', 'Frozen')),
    ('Ignite', r'Ignite|Flammab', {'CausesBurning'}, ('Ignite', 'Flammab')),
    ('Damage over Time', r'Damage over Time|Burning', {'DamageOverTime', 'CausesBurning'}, ()),
    ('Cooldown', r'Cooldown', {'Cooldown'}, ()),
    ('Totem', r'Totem', {'SummonsTotem'}, ('Totem',)),
    ('Minion', r'Minion|Companion', {'Minion', 'CreatesMinion'}, ('Minion',)),
    ('Attack', r'\bAttack', {'Attack'}, ()),
    ('Energy Shield', r'Energy Shield', set(), ('Energy Shield',)),
    ('Mana', r'\bMana\b', set(), ('Mana',)),
    ('Staff', r'\bStaff\b|\bStaves\b', set(), ('Staff',)),
    ('Wand', r'\bWands?\b', set(), ('Wand',)),
    ('Sceptre', r'Sceptre', set(), ('Sceptre',)),
    ('Focus', r'\bFoci\b|\bFocus\b', set(), ('Focus',)),
    ('Shield', r'\bShields?\b(?! from)', set(), (' Shield',)),
]
BROAD = {'Spell', 'Attack', 'Area', 'Duration'}
CONFIG_SHOWN = r'(condition|enemy|buff|use|multiplier|is)'
# words that make a node's effect conditional, and config input names that look related
CONDITIONS = [
    (r'Rare (?:and|or) Unique|Unique Enem', ('enemyIsBoss', 'Boss', 'Rare', 'Unique')),
    (r'Shocked', ('Shock',)), (r'Chilled', ('Chill',)), (r'Frozen', ('Frozen', 'Freeze')),
    (r'Ignited', ('Ignit',)), (r'Electrocuted', ('Electrocut',)), (r'Cursed', ('Cursed', 'Curse')),
    (r'Low Life', ('LowLife',)), (r'Full Life', ('FullLife',)), (r'Low Mana', ('LowMana',)),
    (r'Recently', ('Recently',)), (r'while moving|while Sprinting', ('Moving', 'Sprint')),
    (r'Arcane Surge', ('ArcaneSurge',)), (r'consumed', ('Consumed', 'Infusion')),
    (r'affected by (?:Elemental )?Ailments', ('Ailment', 'Shock', 'Chill', 'Ignit')),
    (r'Power Charge', ('PowerCharge',)), (r'Frenzy Charge', ('FrenzyCharge',)), (r'Endurance Charge', ('EnduranceCharge',)),
]


def profile(mech, dps_names):
    """{'main': {mechanic: [why]}, 'other': {...}, 'uniques': [...], 'config_on': {...}}: mechanics the DPS groups'
    gems use (main), and the rest of the build's enabled gems and its equipped items (other)."""
    main, other = {}, {}
    for g in mech['groups']:
        if not g.get('enabled'):
            continue
        gems = [x for x in g['gems'] if x.get('enabled')]
        if not gems:
            continue
        actives = [x for x in gems if not x.get('support')]
        is_main = any(x['name'] in dps_names for x in actives)
        dest = main if is_main else other
        text = ' '.join(x['name'] for x in gems)
        types = set()
        for x in actives:
            types |= set(x.get('types') or ())
        for name, _, stypes, words in MECHANICS:
            why = [t for t in stypes if t in types] + [w for w in words if w.lower() in text.lower()]
            if why:
                dest.setdefault(name, []).append('%s: %s' % (actives[0]['name'] if actives else '?', ','.join(why)))
    uniques = []
    for it in mech['items']:
        text = ' '.join(it.get('mods') or ())
        label = it.get('title') or it.get('base') or it['slot']
        if it.get('rarity') == 'UNIQUE':
            uniques.append(label)
        for name, _, _, words in MECHANICS:
            if any(w.lower() in (text + ' ' + (it.get('base') or '')).lower() for w in words):
                other.setdefault(name, []).append('%s (%s)' % (label, it['slot']))
    on = {k: v for k, v in mech['config'].items() if v not in (False, 0, '', None)}
    return {'main': main, 'other': other, 'uniques': uniques, 'config_on': on}


def tags(text):
    return [name for name, pat, _, _ in MECHANICS if re.search(pat, text, re.I)]


def conditions(text, config_on):
    """[(condition text, related config inputs that are on)] of a node's text."""
    out = []
    for pat, hints in CONDITIONS:
        m = re.search(pat, text, re.I)
        if m:
            on = sorted(k for k in config_on if any(h.lower() in k.lower() for h in hints))
            out.append((m.group(0), on[:3] + (['...'] if len(on) > 3 else [])))
    return out


def main():
    import buildxml
    import engine as E
    import lint as L
    import search2
    import tree as T
    from fidelity import dps_groups
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('build')
    ap.add_argument('--dps', required=True, help='DPS groups by skill name, main skill first')
    ap.add_argument('--objective', default='sum', choices=('sum', 'main', 'orb'))
    ap.add_argument('--far', type=int, default=25, help='nodes at most this many new nodes away')
    ap.add_argument('--top', type=int, default=25, help='rows per list')
    ap.add_argument('--workers', type=int, default=4)
    ap.add_argument('--out', default='mechanics')
    a = ap.parse_args()
    cfg = E.load_config()
    names = [x.strip() for x in a.dps.split(',')]
    xml = buildxml.load(a.build)
    st = buildxml.read_spec(xml, buildxml.active(xml, 'Tree', 'activeSpec') or 1)
    t0 = time.time()
    with E.Pool(a.build, a.workers, cfg) as pool:
        s = pool.summary
        mech = pool.workers[0].call('mech')
        tr = T.Tree(pool.workers[0].call('tree')['nodes'], s['startNode'], s['ascendStartNode'])
        lim = L.limits_of(tr, st['alloc'])
        pl = {p: lim[p] for p in ('shared', 'ws1', 'ws2', 'ws3')}
        srch = search2.Search2(pool, tr, st['alloc'], st['attrs'], dps_groups(s, names), a.objective, 1.0, 10, 7,
                               pl, log=lambda *_: None, restarts=0)
        blocked, tr.blocked = tr.blocked, set()
        dist = {i: len(p) for i, p in tr.paths_from(st['alloc'], 0, a.far).items()}
        tr.blocked = blocked
        cand = [i for i in dist if tr.nodes[i].get('type') in ('Notable', 'Keystone')]
        states = []
        for i in cand:
            al = dict(st['alloc'])
            al[i] = 0
            states.append((al, st['attrs']))
        res = srch.evaluate(states)
        bv, be = srch.base_value, srch.base['groups'][0]['TotalEHP']
    prof = profile(mech, set(names))
    used = set(prof['main']) | set(prof['other'])
    rows = []
    for i, r in zip(cand, res):
        n = tr.nodes[i]
        text = '; '.join(n.get('sd') or [])
        tg = tags(text)
        rows.append({'id': i, 'name': n['dn'], 'type': n['type'], 'dist': dist[i], 'text': text,
                     'value': (srch.value(r) / bv - 1) * 100, 'ehp': (r['groups'][0]['TotalEHP'] / be - 1) * 100,
                     'main': [t for t in tg if t in prof['main']], 'other': [t for t in tg if t in prof['other']
                                                                               and t not in prof['main']],
                     'unused': [t for t in tg if t not in used], 'conditions': conditions(text, prof['config_on']),
                     'unknown': bool(n.get('unknown'))})
    gain = lambda r: r['value'] > 0.05 or r['ehp'] > 0.05  # noqa: E731
    backed = sorted((r for r in rows if gain(r) and (r['main'] or r['other'])), key=lambda r: -r['value'])
    # broad mechanics (every spell node says Spell) rank after the specific ones
    specific = lambda r: [t for t in r['main'] if t not in BROAD]  # noqa: E731
    potential = sorted((r for r in rows if not gain(r) and (r['main'] or r['other'])),
                       key=lambda r: (-len(specific(r)), -len(r['main']), r['dist']))
    generic = sorted((r for r in rows if gain(r) and not (r['main'] or r['other'])), key=lambda r: -r['value'])

    print('build: %s %s; uniques: %s' % (s.get('className'), s.get('ascendClassName'), ', '.join(prof['uniques'])))
    print('main skills (%s) use: %s' % (', '.join(names), ', '.join(sorted(prof['main']))))
    print('the rest of the build uses: %s' % ', '.join(sorted(set(prof['other']) - set(prof['main']))))
    print('config conditions on: %s' % ', '.join('%s=%s' % kv for kv in sorted(prof['config_on'].items())
                                                    if re.match(CONFIG_SHOWN, kv[0])))
    print('%d notables and keystones within %d new nodes, measured in %.0fs' % (len(rows), a.far, time.time() - t0))

    def show(title, rs):
        print('\n%s (%d)' % (title, len(rs)))
        for r in rs[:a.top]:
            cond = '; '.join('%s%s' % (c, ' [config: %s]' % ','.join(k) if k else ' [config: none on]')
                             for c, k in r['conditions'])
            print('  %+6.2f%% EHP %+5.1f%% d%-3d %-9s %-28s main:%s other:%s%s%s' % (
                r['value'], r['ehp'], r['dist'], r['type'], r['name'], ','.join(r['main']) or '-',
                ','.join(r['other']) or '-', '  PARSE GAP' if r['unknown'] else '', '  | ' + cond if cond else ''))
    show('backed: the build\'s mechanics, PoB measures a gain', backed)
    show('potential: the build\'s mechanics, PoB measures nothing', potential)
    show('generic: a gain, no mechanic named', generic)
    with open(os.path.join(cfg['work'], '%s.json' % a.out), 'w', encoding='utf-8') as fh:
        json.dump({'build': os.path.basename(a.build), 'profile': prof, 'mech': mech, 'rows': rows}, fh, indent=1,
                  ensure_ascii=False)


if __name__ == '__main__':
    main()
