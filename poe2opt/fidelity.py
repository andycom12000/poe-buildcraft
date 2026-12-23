"""How far the numbers the optimizer uses are from the numbers PoB shows.

usage: python poe2opt/fidelity.py BUILD.xml --dps "Spark,Orb of Storms" [--n 40] [--seed 1] [--out result.json]

1. reload: random valid trees a few swaps away from the build. Each is evaluated with the fast calculator the
   optimizer uses, then written to a build file, loaded by PoB and calculated the way the GUI does. Reports the
   largest differences.
2. accel: PoB's accelerate flags against the plain fast calculation, per kind of change (shared / weapon set I /
   weapon set II, add / remove) and per call order (first call of a new calculator, or after other calls).
3. scenes (only with --model FILE, an uptime model): the config changes the worker makes for a calculation, against
   build files that have those Config inputs set, loaded by PoB and calculated the way the GUI does.
"""
import argparse
import json
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import buildxml  # noqa: E402
import engine as E  # noqa: E402
import lint as L  # noqa: E402
import tree as T  # noqa: E402

FIELDS = ('CombinedDPS', 'TotalEHP', 'Life', 'EnergyShield', 'Mana', 'Str', 'Dex', 'Int', 'ManaRegenRecovery',
          'ManaPerSecondCost', 'SpiritUnreserved', 'FireResist', 'ColdResist', 'LightningResist', 'ChaosResist')
ACCEL = {
    'items': {'requirementsItems': True},
    'gems': {'requirementsGems': True},
    'items+gems': {'requirementsItems': True, 'requirementsGems': True},
    'skills': {'skills': True},
    'items+gems+skills': {'requirementsItems': True, 'requirementsGems': True, 'skills': True},
}


def dps_groups(summary, names):
    out = []
    for n in names:
        g = [x['index'] for x in summary['groups'] if x['name'] == n and x['enabled']]
        if not g:
            raise SystemExit('no enabled socket group whose first gem is %s' % n)
        out.append(g[0])
    return out


def random_swap(tr, alloc, attrs, pool, rng):
    """One point moved inside a pool: a removable node of that mode out, a frontier node of that mode in.
    Returns (alloc, attrs, removed, added) or None."""
    rem = [i for i in tr.removable(alloc) if alloc[i] == pool and not tr.is_global(i)]
    if not rem:
        return None
    r = rng.choice(rem)
    a2 = dict(alloc)
    del a2[r]
    front = [i for i in tr.frontier(a2, pool) if i != r and not (pool and tr.is_global(i))]
    if not front:
        return None
    n = rng.choice(front)
    a2[n] = pool
    at2 = {i: v for i, v in attrs.items() if i != r}
    if tr.nodes[n].get('attr'):
        at2[n] = rng.choice(tr.nodes[n].get('options') or ['Strength', 'Dexterity', 'Intelligence'])
    return a2, at2, r, n


def random_candidate(tr, base_alloc, base_attrs, k, rng, pools=(0, 1, 2)):
    for _ in range(100):
        alloc, attrs = dict(base_alloc), dict(base_attrs)
        ok = True
        for _ in range(k):
            r = random_swap(tr, alloc, attrs, rng.choice(pools), rng)
            if not r:
                ok = False
                break
            alloc, attrs = r[0], r[1]
        if ok and not [f for f in L.structural(tr, alloc, attrs) if f[0] == L.ERROR]:
            return alloc, attrs
    raise RuntimeError('no valid random candidate')


def rel(a, b):
    if a == b:
        return 0.0
    return abs(a - b) / max(abs(b), 1e-9)


def reload_check(path, names, n, seed, workers=6, calcs=('plain',)):
    """Fast evaluation against PoB's full recalculation of the saved tree, for each worker calc level (eval's calc).
    Each level evaluates the same candidates in the same order on one worker, from a reset."""
    cfg = E.load_config()
    xml = buildxml.load(path)
    spec = buildxml.active(xml, 'Tree', 'activeSpec') or 1
    st = buildxml.read_spec(xml, spec)
    rng = random.Random(seed)
    with E.Worker(cfg, log_name='fidelity_fast.log') as w:
        s = w.load(path)
        groups = dps_groups(s, names)
        tr = T.Tree(w.call('tree')['nodes'], s['startNode'], s['ascendStartNode'])
        cands = [({i: m for i, m in s['alloc']}, dict(st['attrs']), 0)]
        for j in range(n):
            k = 1 + j % 5
            a, at = random_candidate(tr, st['alloc'], st['attrs'], k, rng)
            cands.append((a, at, k))
        fast_by = {}
        for lv in calcs:
            w.call('eval', groups=groups, ehp=True, calc=lv, reset=True)
            out = []
            for a, at, _ in cands:
                add, remove = T.diff(st['alloc'], st['attrs'], a, at)
                out.append(w.call('eval', add=add, remove=remove, groups=groups, ehp=True, calc=lv))
            fast_by[lv] = out
        fast = fast_by[calcs[0]]
    paths = []
    for j, (a, at, _) in enumerate(cands):
        p = os.path.join(cfg['work'], 'fid_%03d.xml' % j)
        buildxml.save(p, buildxml.write_spec(xml, spec, a, at))
        paths.append(p)
    with E.Pool(path, workers, cfg) as pool:
        full = pool.map([('reload', {'path': p.replace('\\', '/'), 'groups': groups}) for p in paths])
    rows = []
    for j, ((a, at, k), f, r) in enumerate(zip(cands, fast, full)):
        pob_alloc = {i: m for i, m in r['summary']['alloc']}
        same_tree = pob_alloc == a
        row = {'case': j, 'swaps': k, 'same_tree': same_tree, 'err': {},
               'dps': sum(g['CombinedDPS'] for g in f['groups']), 'ehp': f['groups'][0].get('TotalEHP')}
        for gi, g in enumerate(groups):
            for fld in FIELDS:
                fv, rv = f['groups'][gi].get(fld), r['groups'][gi].get(fld)
                if fv is None and rv is None:
                    continue
                if gi > 0 and fld != 'CombinedDPS':
                    continue
                row['err']['%s@%d' % (fld, g)] = rel(fv or 0, rv or 0)
        row['err_by'] = {}
        for lv in calcs:
            lf = fast_by[lv][j]
            row['err_by'][lv] = max(rel(lf['groups'][gi].get(fld) or 0, r['groups'][gi].get(fld) or 0)
                                    for gi in range(len(groups)) for fld in FIELDS
                                    if (gi == 0 or fld == 'CombinedDPS')
                                    and (lf['groups'][gi].get(fld) is not None or r['groups'][gi].get(fld) is not None))
        rows.append(row)
    ms = {lv: sum(x['ms'] for x in fast_by[lv]) / len(fast_by[lv]) for lv in calcs}
    return {'groups': groups, 'rows': rows, 'ms': ms}


def accel_check(path, names, per_kind, seed):
    cfg = E.load_config()
    xml = buildxml.load(path)
    st = buildxml.read_spec(xml, buildxml.active(xml, 'Tree', 'activeSpec') or 1)
    rng = random.Random(seed)
    out = []
    with E.Worker(cfg, log_name='fidelity_accel.log') as w:
        s = w.load(path)
        groups = dps_groups(s, names)
        tr = T.Tree(w.call('tree')['nodes'], s['startNode'], s['ascendStartNode'])
        base_alloc = {i: m for i, m in s['alloc']}

        def total(r):
            return sum(g['CombinedDPS'] for g in r['groups'])

        kinds = []
        for pool in (0, 1, 2):
            rem = [i for i in tr.removable(base_alloc) if base_alloc[i] == pool and not tr.is_global(i)]
            front = [i for i in tr.frontier(base_alloc, pool) if not (pool and tr.is_global(i))
                     and not tr.nodes[i].get('attr')]
            for _ in range(per_kind):
                if rem:
                    kinds.append(('remove ws%d' % pool if pool else 'remove shared', [], [rng.choice(rem)]))
                if front:
                    kinds.append(('add ws%d' % pool if pool else 'add shared', [[rng.choice(front), pool, None]], []))
        warm = [random_swap(tr, base_alloc, st['attrs'], p, rng) for p in (0, 1, 2, 0, 2)]
        for kind, add, remove in kinds:
            plain = w.call('eval', add=add, remove=remove, groups=groups, ehp=True, reset=True)
            for flag, acc in ACCEL.items():
                for order in ('fresh', 'warm'):
                    if order == 'fresh':
                        w.call('eval', groups=groups, ehp=True, accel=acc, reset=True)      # builds the reusable env
                    else:
                        w.call('eval', groups=groups, ehp=True, accel=acc, reset=True)
                        for wa in warm:
                            if wa:
                                ad, rm = T.diff(base_alloc, st['attrs'], wa[0], wa[1])
                                w.call('eval', add=ad, remove=rm, groups=groups, ehp=True, accel=acc)
                    r = w.call('eval', add=add, remove=remove, groups=groups, ehp=True, accel=acc)
                    out.append({'kind': kind, 'flag': flag, 'order': order,
                                'dps_err': rel(total(r), total(plain)),
                                'ehp_err': rel(r['groups'][0]['TotalEHP'], plain['groups'][0]['TotalEHP']),
                                'ms': r['ms'], 'plain_ms': plain['ms']})
    return out


def scene_check(build, names, model):
    """[(config, largest relative difference, its field)] of an uptime model's calculations on a build."""
    import gems
    import uptime
    cfg = E.load_config()
    xml = buildxml.load(build)
    tmp = os.path.join(cfg['work'], 'fid_scene_%d.xml' % os.getpid())
    out = []
    with E.Pool(build, 2, cfg) as pool:
        groups = dps_groups(pool.summary, names)
        ask = uptime.Model.load(model, groups, pool.summary).request()
        kept = ask.get('model', {}).get('upkeep', [])
        ask['upkeep'] = [dict(u, always=True) for u in ask.get('upkeep', [])]
        cmd = dict(add=[], remove=[], groups=groups, ehp=True)
        plain = pool.workers[0].call('eval', **cmd)
        got = pool.workers[0].call('eval', **cmd, **ask)
        again = pool.workers[0].call('eval', **cmd)     # the build's own config is back afterwards
        out.append(('the build before and after', ) + gems.max_rel_diff(plain, again))
        for name, extra, res in [('reference', {}, got)] + [(repr(s), s, r) for s, r in
                                                            zip(ask['scenes'], got['scenes'])]:
            buildxml.save(tmp, buildxml.set_config(xml, {**ask['config'], **extra}))
            full = pool.workers[1].call('reload', path=tmp.replace('\\', '/'), groups=groups)
            out.append((name,) + gems.max_rel_diff(res, full))
        for u in kept:
            if u.get('curse'):
                off = buildxml.disable_group(xml, buildxml.active(xml, 'Skills', 'activeSkillSet') or 1, u['name'])
                buildxml.save(tmp, buildxml.set_config(off, ask['config']))
                full = pool.workers[1].call('reload', path=tmp.replace('\\', '/'), groups=groups)
                out.append(('without ' + u['name'],) + gems.max_rel_diff(got['without'], full))
        buildxml.save(tmp, buildxml.set_config(xml, ask['config']))
        full = pool.workers[1].call('reload', path=tmp.replace('\\', '/'), groups=groups, ailments=ask['ailments'],
                                    upkeep=ask['upkeep'])
        for k in ('ailments', 'upkeep'):
            if got.get(k):
                same_fields = all(set(x) == set(y) for x, y in zip(got[k], full[k])) and len(got[k]) == len(full[k])
                out.append(('%s (%s)' % (k, ', '.join(sorted(set().union(*got[k])))),)
                           + (gems.max_rel_diff({'groups': got[k]}, {'groups': full[k]}) if same_fields
                              else (float('inf'), 'fields')))
    os.remove(tmp)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('build')
    ap.add_argument('--dps', required=True)
    ap.add_argument('--n', type=int, default=40)
    ap.add_argument('--per-kind', type=int, default=4)
    ap.add_argument('--seed', type=int, default=1)
    ap.add_argument('--out')
    ap.add_argument('--skip', default='', help='reload,accel')
    ap.add_argument('--calc', default='plain', help='worker calc levels for the reload check, e.g. plain,cached,req')
    ap.add_argument('--model', default=None, help='an uptime model file: check its scenes too')
    a = ap.parse_args()
    names = [x.strip() for x in a.dps.split(',')]
    res = {}
    if a.model:
        res['scenes'] = scene_check(a.build, names, a.model)
        for name, diff, field in res['scenes']:
            print('scene %-90s max %.6f%% %s' % (name, 100 * diff, field or ''))
    if 'reload' not in a.skip:
        res['reload'] = reload_check(a.build, names, a.n, a.seed, calcs=tuple(a.calc.split(',')))
        rows = res['reload']['rows']
        keys = sorted({k for r in rows for k in r['err']})
        print('reload check: %d trees (case 0 = the build itself); trees PoB loaded differently: %d' % (
            len(rows), sum(1 for r in rows if not r['same_tree'])))
        d = [r['dps'] for r in rows]
        e = [r['ehp'] for r in rows]
        print('  spread: DPS %.0f..%.0f (build %.0f), EHP %.0f..%.0f (build %.0f), distinct DPS values %d' % (
            min(d), max(d), d[0], min(e), max(e), e[0], len(set(round(x, 3) for x in d))))
        for k in keys:
            errs = [r['err'].get(k, 0) for r in rows]
            print('  %-24s max %.4f%%  mean %.4f%%' % (k, max(errs) * 100, sum(errs) / len(errs) * 100))
        for lv, ms in res['reload']['ms'].items():
            errs = [r['err_by'][lv] for r in rows]
            print('  calc %-8s max error over all fields %.6f%%, trees with any error %d, %.2f ms per eval' % (
                lv, max(errs) * 100, sum(1 for x in errs if x > 1e-12), ms))
    if 'accel' not in a.skip:
        res['accel'] = accel_check(a.build, names, a.per_kind, a.seed)
        agg = {}
        for r in res['accel']:
            agg.setdefault((r['flag'], r['order'], r['kind'].split()[1]), []).append(r)
        print('accel check: largest DPS / EHP error against the plain calculation')
        for (flag, order, pool), rs in sorted(agg.items()):
            print('  %-18s %-5s %-6s dps %6.2f%%  ehp %6.2f%%  %.1f ms (plain %.1f)' % (
                flag, order, pool, max(r['dps_err'] for r in rs) * 100, max(r['ehp_err'] for r in rs) * 100,
                sum(r['ms'] for r in rs) / len(rs), sum(r['plain_ms'] for r in rs) / len(rs)))
    if a.out:
        with open(a.out, 'w', encoding='utf-8') as f:
            json.dump(res, f, indent=1)


if __name__ == '__main__':
    main()
