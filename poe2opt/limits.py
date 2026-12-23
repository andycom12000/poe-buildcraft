"""Absolute constraint settings (roadmap L): a file of limits to edit by hand, in place of limits relative to a build.

The searches' limits are relative to the build they start from (objective.Limits: the build's own EHP, resistances,
attribute shortfall, spirit and net mana/life, so the build always passes). With another main skill or other gear
there is no build to be relative to; a limits file says the numbers outright, and any build can be checked on it.

usage:
  python poe2opt/limits.py write BUILD.xml --dps "Spark,Orb of Storms" [--objective orb] [--ehp-factor 1.0]
      [--chaos-hit auto|N] [--model FILE] --out FILE
      the build's relative limits as a file, rounded so that the build still passes (floors down, the allowed
      attribute shortfall up), with a note of what each field means; edit it by hand from there
      --chaos-hit puts a floor under the largest chaos hit survived (auto: chaos_floor's rule)
  python poe2opt/limits.py default --ehp N [--objective orb] [--net-scale 1] [--chaos-hit N] --out FILE
      limits with no build to be relative to (roadmap E0): every elemental resistance 75, no attribute short, no
      spirit overspent, mana and life paying for themselves (net per second >= 0); the EHP floor is the user's.
      --net-scale only steers the search (how much shortfall counts as one unit), not what passes
  python poe2opt/limits.py check FILE BUILD.xml [BUILD.xml ...] --dps "Spark,Orb of Storms" [--objective orb]
      [--model FILE]
      every constraint of each build against the file: value, limit, pass; exit 1 when a build fails one
The searches take a file with --limits FILE (alternate.py, budget.py, gems.py, plan.py). For a search with an uptime
model (uptime.py), write and check with the same --model: net mana is then averaged over the enemy's conditions, and a
floor read under the build's own config is another number (looser or tighter by what the tree regenerates "Recently").
"""
import argparse
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import buildxml  # noqa: E402
import objective as O  # noqa: E402
import uptime  # noqa: E402

NOTE = {
    '_說明': 'poe2opt 的限制條件。數字是絕對值，可以手動改。',
    '_objective': '目標的算法（sum / main / orb）。淨魔力的算法跟著它，所以搜尋要用同一個。',
    '_ehp': 'TotalEHP 的下限。',
    '_attribute_short': '每種屬性可以比需求少多少（0：不能少）。',
    '_spirit': '沒保留的精魂下限。',
    '_resists': '每種抗性的下限（上限是 75）。',
    '_net_per_second': '每秒淨魔力、淨生命（回復減消耗）的下限，可以是負的。',
    '_floors': '其他數字的下限（可以不寫）。ChaosMaximumHitTaken：最多承受得住多大的一下混沌傷害。',
    '_net_scale': '缺少淨魔力、淨生命時，每少多少算缺一個單位（只影響搜尋怎麼走，不影響合不合格）。',
}


def rounded(d):
    """The limits as written: floors rounded down, the allowed shortfall rounded up, so the build stays in."""
    return dict(d, ehp=math.floor(d['ehp']), spirit=math.floor(d['spirit']),
                attribute_short={k: math.ceil(v) for k, v in d['attribute_short'].items()},
                resists={k: math.floor(v) for k, v in d['resists'].items()},
                net_per_second={k: math.floor(v * 10) / 10 for k, v in d['net_per_second'].items()},
                net_scale={k: round(v, 1) or 0.1 for k, v in d['net_scale'].items()},
                **({'floors': {k: math.floor(v) for k, v in d['floors'].items()}} if d.get('floors') else {}))


CHAOS_SHARE = 2.5       # PoB's default enemy hits: chaos is the others' size over 2.5 (ConfigOptions, enemyChaosDamage)
HITS = tuple(t + 'MaximumHitTaken' for t in ('Physical', 'Fire', 'Cold', 'Lightning'))


def chaos_floor(extra):
    """A floor for the largest chaos hit survived, from a build's largest hits (an answer's `extra`): as safe against
    chaos as against its weakest other damage type, given that an enemy's chaos hits are CHAOS_SHARE times smaller.
    Never more than the build's own, so the build passes. A build immune to chaos gets the same floor: that it took
    Chaos Inoculation says it wants to be safe, not that nothing else is safe enough."""
    return min(extra['ChaosMaximumHitTaken'], min(extra[h] for h in HITS) / CHAOS_SHARE)


def defaults(kind, ehp, net_scale=1.0, floors=None):
    """The limits of `limits.py default`: no build to be relative to, the EHP floor given."""
    return {'objective': kind, 'ehp': float(ehp), 'attribute_short': {a: 0 for a, _ in O.ATTRS}, 'spirit': 0,
            'resists': {r: 75 for r in O.RESISTS}, 'net_per_second': {r: 0 for r in O.RESOURCES},
            'net_scale': {r: float(net_scale) for r in O.RESOURCES},
            **({'floors': dict(floors)} if floors else {})}


def text(d):
    """The file's text: the notes first, then the fields, one per line or block."""
    out = dict(NOTE)
    out.update(d)
    return json.dumps(out, ensure_ascii=False, indent=2) + '\n'


def evaluate(path, dps, objective, workers=1, ask=None, model=None):
    """The build file's evaluation; ask: more fields for the command (objective.request); model: an uptime model file,
    for limits read under the conditions a search with that model reads them under."""
    import engine as E
    from fidelity import dps_groups
    cfg = E.load_config()
    with E.Pool(os.path.abspath(path), workers, cfg) as pool:
        groups = dps_groups(pool.summary, [x.strip() for x in dps.split(',')])
        ask = dict(ask or {}, **(uptime.Model.load(model, groups, pool.summary).request() if model else {}))
        res = pool.map([('eval', {'add': [], 'remove': [], 'groups': groups, 'ehp': True, **ask})])[0]
    return res


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sub = ap.add_subparsers(dest='cmd', required=True)
    w = sub.add_parser('write')
    w.add_argument('build')
    w.add_argument('--dps', required=True)
    w.add_argument('--objective', default='orb')
    w.add_argument('--ehp-factor', type=float, default=1.0)
    w.add_argument('--chaos-hit', default=None)
    w.add_argument('--model', default=None, help='the uptime model the search will use (uptime.py)')
    w.add_argument('--out', required=True)
    df = sub.add_parser('default')
    df.add_argument('--ehp', type=float, required=True)
    df.add_argument('--objective', default='orb')
    df.add_argument('--net-scale', type=float, default=1.0)
    df.add_argument('--chaos-hit', type=float, default=None)
    df.add_argument('--out', required=True)
    c = sub.add_parser('check')
    c.add_argument('file')
    c.add_argument('builds', nargs='+')
    c.add_argument('--model', default=None)
    c.add_argument('--dps', required=True)
    c.add_argument('--objective', default='orb')
    a = ap.parse_args(argv)
    if a.cmd == 'write':
        chaos = 'ChaosMaximumHitTaken'
        res = evaluate(a.build, a.dps, a.objective, ask={'extra': [chaos] + list(HITS)} if a.chaos_hit else None,
                       model=a.model)
        d = O.Limits(res, a.ehp_factor, kind=a.objective).as_dict()
        if a.chaos_hit:
            d['floors'] = {chaos: chaos_floor(res['extra']) if a.chaos_hit == 'auto' else float(a.chaos_hit)}
        d = rounded(d)
        lim = O.Limits.from_dict(d, a.objective)
        failed = [r for r in lim.report(res) if not r[3]]
        if failed:
            raise SystemExit('the build fails its own rounded limits: %r' % failed)
        with open(a.out, 'w', encoding='utf-8') as f:
            f.write(text(d))
        print('wrote', a.out)
        if a.model:
            left = uptime.unmodelled(buildxml.ticked(buildxml.load(a.build)), res['model']['config'])
            if left:
                print('on in the build\'s config and taken as always true, not in the model: %s' % ', '.join(left))
        return 0
    if a.cmd == 'default':
        d = defaults(a.objective, a.ehp, a.net_scale,
                     {'ChaosMaximumHitTaken': a.chaos_hit} if a.chaos_hit is not None else None)
        O.Limits.from_dict(d, a.objective)
        with open(a.out, 'w', encoding='utf-8') as f:
            f.write(text(d))
        print('wrote', a.out)
        return 0
    lim = O.Limits.load(a.file, a.objective)
    bad = 0
    for b in a.builds:
        rows = lim.report(evaluate(b, a.dps, a.objective, ask=O.request(lim), model=a.model))
        fails = [r for r in rows if not r[3]]
        bad += bool(fails)
        print('%s: %s' % (os.path.basename(b), 'passes' if not fails else 'FAILS ' + ', '.join(r[0] for r in fails)))
        for name, v, limit, ok in rows:
            print('  %-18s %12.1f  limit %10.1f  %s' % (name, v, limit, 'ok' if ok else 'FAIL'))
    return 1 if bad else 0


if __name__ == '__main__':
    for _s in (sys.stdout, sys.stderr):
        _s.reconfigure(encoding='utf-8')
    sys.exit(main())
