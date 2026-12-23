"""What a tree gives up against another that nothing here scores: recovery, stuns, area, duration, chains, movement.

usage: python poe2opt/givenup.py GUIDE.xml TREE.xml [TREE.xml ...] [--coverage FILE.json] [--out FILE.json]

The objective is damage on one enemy and the limits are a few defences, so a search trades away everything else for
nothing (roadmap E0). These numbers are not turned into damage or into limits: how much area a build needs is for its
player to say. The report puts them side by side, PoB's own numbers under each build's own config:
  the character   life, energy shield and what restores them, stun and ailment thresholds, the largest hits survived,
                  movement speed
  each skill      area, duration, chains, projectiles, curse effect; only rows on which the builds differ
With --coverage (what coverage.py --out wrote for GUIDE) the guide's passives without a score are listed, and which of
the trees still have them. Life flasks are not in the numbers: a build with 1 life (Chaos Inoculation) cannot use one.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import buildxml  # noqa: E402

CHARACTER = (('Life', 'life'), ('EnergyShield', 'energy shield'), ('Mana', 'mana'),
             ('LifeRegenRecovery', 'life regenerated per second'),
             ('EnergyShieldRecharge', 'energy shield recharged per second'),
             ('EnergyShieldRechargeDelay', 'seconds unhit before it recharges'),
             ('StunThreshold', 'stun threshold'), ('AilmentThreshold', 'ailment threshold'),
             ('PhysicalMaximumHitTaken', 'largest physical hit'), ('FireMaximumHitTaken', 'largest fire hit'),
             ('ColdMaximumHitTaken', 'largest cold hit'), ('LightningMaximumHitTaken', 'largest lightning hit'),
             ('ChaosMaximumHitTaken', 'largest chaos hit'), ('EffectiveMovementSpeedMod', 'movement speed'))
SKILL = (('AreaOfEffectMod', 'area'), ('DurationMod', 'duration'), ('ChainMax', 'chains'),
         ('ProjectileCount', 'projectiles'), ('CurseEffectMod', 'curse effect'))
UNLIMITED = 1e6         # what the worker answers for a number without a limit


def rows(answers, fields):
    """[(label, [number or None per build])] of the fields that some build has. answers: {field: number} per build."""
    out = []
    for f, label in fields:
        v = [a.get(f) for a in answers]
        if any(x is not None for x in v):
            out.append((label, v))
    return out


def differs(values, least=0.005):
    """Whether a row's numbers differ from the first build's by at least `least` of it."""
    a = values[0]
    return any((x is None) != (a is None) or (x is not None and abs(x - a) > least * max(abs(a), 1e-9))
               for x in values[1:])


def shown(x):
    return '-' if x is None else 'immune' if x >= UNLIMITED else '%.0f' % x if abs(x) >= 100 else '%.4g' % x


def table(names, groups):
    """The report's lines. groups: [(title, rows)]."""
    out = ['%-44s %s' % ('', ' '.join('%12s' % n[:12] for n in names))]
    for title, rs in groups:
        if rs:
            out.append(title)
            out += ['  %-42s %s' % (label, ' '.join('%12s' % shown(x) for x in v)) for label, v in rs]
    return out


def labels(paths):
    """(column names, legend lines): file names are long and alike, so columns are numbered and the legend names them."""
    names = ['guide'] + ['tree %d' % i for i in range(1, len(paths))]
    return names, ['%-8s %s' % (n, os.path.basename(p)) for n, p in zip(names, paths)]


def measure(path, cfg):
    """({field: number}, {skill name: {field: number}}, allocation) of a build file."""
    import engine as E
    xml = buildxml.load(path)
    alloc = buildxml.read_spec(xml, buildxml.active(xml, 'Tree', 'activeSpec') or 1)['alloc']
    with E.Pool(os.path.abspath(path), 1, cfg) as pool:
        w = pool.workers[0]
        on = [g for g in pool.summary['groups'] if g['enabled'] and g['name']]

        def ask(g, fields):
            return w.call('eval', add=[], remove=[], groups=[g], ehp=True, extra=[f for f, _ in fields])['extra']
        skills = {g['name']: ask(g['index'], SKILL) for g in on}
        return ask(on[0]['index'], CHARACTER), skills, alloc


def main(argv=None):
    import engine as E
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('builds', nargs='+', help='the guide first')
    ap.add_argument('--coverage', default=None)
    ap.add_argument('--out', default=None)
    a = ap.parse_args(argv)
    cfg = E.load_config()
    got = [measure(p, cfg) for p in a.builds]
    names, legend = labels(a.builds)
    groups = [('character', rows([g[0] for g in got], CHARACTER))]
    for s in got[0][1]:
        groups.append((s, [r for r in rows([g[1].get(s, {}) for g in got], SKILL) if differs(r[1])]))
    print('\n'.join(legend + table(names, groups)))
    lost = []
    if a.coverage:
        with open(a.coverage, encoding='utf-8') as f:
            c = json.load(f)
        lost = [(c['names'][i], [int(i) in g[2] for g in got[1:]])
                for i, v in (c.get('after') or c['before']).items() if v['verdict'] != 'scored']
        print('%-44s %s' % ('the guide\'s passives without a score', ' '.join('%12s' % n for n in names[1:])))
        for name, has in sorted(lost):
            print('  %-42s %s' % (name, ' '.join('%12s' % ('yes' if h else 'no') for h in has)))
    if a.out:
        with open(a.out, 'w', encoding='utf-8') as f:
            json.dump({'builds': a.builds, 'groups': groups, 'unscored': lost}, f, indent=1, ensure_ascii=False)
    return 0


if __name__ == '__main__':
    for _s in (sys.stdout, sys.stderr):
        _s.reconfigure(encoding='utf-8')
    sys.exit(main())
