"""Mechanics profile: what the build's gems and gear are about, and which notables and keystones speak to it.

usage: python poe2opt/mechanics.py BUILD.xml --dps "Spark,Orb of Storms" [--objective orb] [--far 25] [--top 25]
                                   [--base build|start] [--workers 4] [--out NAME]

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

--base start (roadmap E0) measures from the class start and the build's ascendancy instead of the build's tree (give a
larger --far: the distance counts from there), adds every node within reach that PoB parses only in part and that
speaks to the build's mechanics, and nominates the nodes for a keep file (keep.py), for the user to choose from:
  gap       PoB parses it only in part and it speaks to the build: the search never adds such a node itself
  keystone  a keystone that speaks to the build: the search takes only the keystones a keep file lists
  zero      a notable that speaks to the build and PoB measures nothing for
It also lists which of the build's own pins (search.Search._pins) the nomination misses, and why.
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


def parse_gap(node):
    """PoB parses the node only in part (or not at all): the search never adds it itself (tree.Tree.addable)."""
    return bool(node.get('unknown') or node.get('extra'))


def gap_reach(tr, alloc, dist, far):
    """{node: new nodes to it} for the main-tree nodes PoB parses only in part, within far of alloc. paths_from leaves
    them out (the search cannot add them): each is one step past its nearest neighbour in alloc or in dist (dist:
    paths_from's lengths), a keystone not counted (no path goes through one)."""
    out = {}
    for i, n in tr.nodes.items():
        if (i in alloc or i in dist or not parse_gap(n) or tr.is_start(i) or tr.is_asc(i)
                or n.get('type') not in ('Normal', 'Notable', 'Keystone')):
            continue
        near = [0 if v in alloc else dist[v] for v in tr.adj[i]
                if (v in alloc or v in dist) and tr.nodes[v].get('type') != 'Keystone']
        if near and min(near) + 1 <= far:
            out[i] = min(near) + 1
    return out


WHY = ('gap', 'keystone', 'zero')


def nominate(rows, gained):
    """The keep-file nomination of --base start: [(row, why)] for the rows that speak to the build's mechanics, why
    gap (a parse gap), keystone, or zero (a notable PoB measures nothing for), in that order; within each, the rows
    naming more specific mechanics of the main skills first, then the nearer."""
    out = []
    for r in rows:
        if not (r['main'] or r['other']):
            continue
        if r['unknown'] or r['extra']:
            out.append((r, 'gap'))
        elif r['type'] == 'Keystone':
            out.append((r, 'keystone'))
        elif r['type'] == 'Notable' and not gained(r):
            out.append((r, 'zero'))
    specific = lambda r: [t for t in r['main'] if t not in BROAD]  # noqa: E731
    return sorted(out, key=lambda x: (WHY.index(x[1]), -len(specific(x[0])), -len(x[0]['main']), x[0]['dist']))


def pins_missed(tr, pins, rows, nominated, dist):
    """[(id, name, type, reason)] of the build's pins (start and ascendancy nodes left out) the nomination misses."""
    out = []
    for i in sorted(pins):
        if tr.is_start(i) or tr.is_asc(i) or i in nominated:
            continue
        n, r = tr.nodes[i], rows.get(i)
        if i not in dist:
            reason = 'beyond --far'
        elif r is None:
            reason = 'not measured: a small node PoB parses in full, or one naming none of the build\'s mechanics'
        elif not (r['main'] or r['other']):
            reason = 'names none of the build\'s mechanics'
        else:
            reason = 'PoB measures a gain from the start: the search can take it itself'
        out.append((i, n.get('dn'), n.get('type'), reason))
    return out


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
    ap.add_argument('--base', default='build', choices=('build', 'start'),
                    help='measure from the build\'s tree, or from its class start and ascendancy (E0 nomination)')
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
        prof = profile(mech, set(names))
        used = set(prof['main']) | set(prof['other'])
        tr = T.Tree(pool.workers[0].call('tree')['nodes'], s['startNode'], s['ascendStartNode'])
        lim = L.limits_of(tr, st['alloc'])
        pl = {p: lim[p] for p in ('shared', 'ws1', 'ws2', 'ws3')}
        srch = search2.Search2(pool, tr, st['alloc'], st['attrs'], dps_groups(s, names), a.objective, 1.0, 10, 7,
                               pl, log=lambda *_: None, restarts=0)
        base_alloc, base_attrs = st['alloc'], st['attrs']
        if a.base == 'start':
            base_alloc, base_attrs, _ = T.bare_start(tr, st['alloc'], st['attrs'], {}, srch.travel_attr)
        blocked, tr.blocked = tr.blocked, set()
        dist = {i: len(p) for i, p in tr.paths_from(base_alloc, 0, a.far).items()}
        tr.blocked = blocked
        if a.base == 'start':
            dist.update(gap_reach(tr, base_alloc, dist, a.far))
        cand = [i for i in dist if tr.nodes[i].get('type') in ('Notable', 'Keystone')
                or (a.base == 'start' and parse_gap(tr.nodes[i])
                    and set(tags('; '.join(tr.nodes[i].get('sd') or []))) & used)]
        states = [(base_alloc, base_attrs)] if a.base == 'start' else []
        for i in cand:
            al = dict(base_alloc)
            al[i] = 0
            states.append((al, base_attrs))
        res = srch.evaluate(states)
        base_res = srch.base
        if a.base == 'start':
            base_res, res = res[0], res[1:]
        bv, be = srch.value(base_res), base_res['groups'][0]['TotalEHP']
        pins = set(srch.pinned)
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
                     'unknown': bool(n.get('unknown')), 'extra': bool(n.get('extra')), 'pinned': i in pins})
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
    doc = {'build': os.path.basename(a.build), 'profile': prof, 'mech': mech, 'rows': rows}
    if a.base == 'start':
        nom = nominate(rows, gain)
        missed = pins_missed(tr, pins, {r['id']: r for r in rows}, {r['id'] for r, _ in nom}, dist)
        counts = {w: sum(1 for _, x in nom if x == w) for w in WHY}
        print('\nnominated for a keep file (%d: %s), from the class start and ascendancy within %d new nodes' % (
            len(nom), ', '.join('%s %d' % kv for kv in counts.items()), a.far))
        for r, why in nom:
            print('  %-8s %6d %-9s %-30s %+6.2f%% EHP %+5.1f%% d%-3d main:%s other:%s%s' % (
                why, r['id'], r['type'], r['name'], r['value'], r['ehp'], r['dist'], ','.join(r['main']) or '-',
                ','.join(r['other']) or '-', '  (a pin of the build)' if r['pinned'] else ''))
        own = [i for i in pins if not (tr.is_start(i) or tr.is_asc(i))]
        print('\nthe build\'s pins: %d (start and ascendancy nodes left out), nominated %d; not nominated: %d' % (
            len(own), sum(1 for i in own if i in {r['id'] for r, _ in nom}), len(missed)))
        for i, name, typ, reason in missed:
            print('  %6d %-9s %-30s %s' % (i, typ, name, reason))
        doc.update(base='start', far=a.far, nominated=[{'id': r['id'], 'name': r['name'], 'type': r['type'],
                                                        'why': why, 'pinned': r['pinned']} for r, why in nom],
                   pins_missed=[{'id': i, 'name': name, 'type': typ, 'reason': reason}
                                for i, name, typ, reason in missed])
    with open(os.path.join(cfg['work'], '%s.json' % a.out), 'w', encoding='utf-8') as fh:
        json.dump(doc, fh, indent=1, ensure_ascii=False)


if __name__ == '__main__':
    main()
