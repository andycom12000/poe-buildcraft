"""How far single-node values added up predict PoB on bigger changes: the linear approximation test (roadmap S0).

usage: python poe2opt/linearity.py BUILD.xml --dps "Spark,Orb of Storms" [--objective orb] [--ws-extra 2:2]
                                   [--deltas 2,4,6,8,10,15,20,25,30] [--sets 200] [--seed 1] [--workers 8]
                                   [--out NAME]

Random change sets of the build: Δ one-for-one swaps (a movable node of the build out, a frontier node in, a random
pool each time; pinned nodes stay, no node that went out comes back), kept when exactly Δ of the build's points moved
and the tree is structurally sound.
Constraints are not required: the estimate is tested on every set, and on the sets that keep the constraints.
Each set is estimated from single-node values at the build, the way search2 keys them (one PoB evaluation per
(modKey, mode)): adding a node alone, removing a node alone.
  abs   value = build + sum of the single changes
  log   value = build x product of (value with the single change / build)
The constraint numbers are added up the same way (abs) for TotalEHP and net mana.
PoB then evaluates every set. Per Δ: Spearman rank correlation of estimate and PoB; the median error; the sets the
estimate ranks in its top 10%: where PoB ranks them (mean percentile, 1 = best), how many are also PoB's top 10%,
and how much the estimate overrates them (a planner that maximizes the estimate picks exactly these).
The pass rule of the roadmap: Spearman >= 0.9 and the estimate's top 10% at PoB's mean percentile >= 0.9. The Δ it
holds up to is what matters: a planner is only worth it for changes bigger than the local search's moves.
Writes <work>/<out>.json: every set and the summary.
"""
import argparse
import json
import math
import os
import random
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

PASS_RHO, PASS_TOP = 0.9, 0.9


def ranks(xs):
    """Ranks from 1, ties averaged."""
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    r = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        for k in range(i, j + 1):
            r[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return r


def pearson(a, b):
    if len(a) < 3:
        return None
    ma, mb = statistics.fmean(a), statistics.fmean(b)
    sa = math.sqrt(sum((x - ma) ** 2 for x in a))
    sb = math.sqrt(sum((y - mb) ** 2 for y in b))
    if not sa or not sb:
        return None
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / (sa * sb)


def spearman(a, b):
    return pearson(ranks(a), ranks(b))


def top_stats(est, act, base, frac=0.1):
    """The sets the estimate ranks in its top `frac`: PoB's mean percentile of them (1 = PoB's best, 0 = its worst),
    the share of them in PoB's own top `frac`, and the mean overrating (estimate - PoB) / base."""
    n = len(est)
    if n < 2:
        return None
    k = max(1, int(round(n * frac)))
    by_est = sorted(range(n), key=lambda i: -est[i])[:k]
    r = ranks(act)
    pct = [(r[i] - 1) / (n - 1) for i in by_est]
    by_act = set(sorted(range(n), key=lambda i: -act[i])[:k])
    return {'k': k, 'percentile': statistics.fmean(pct), 'hit': len(by_act.intersection(by_est)) / k,
            'overrate': statistics.fmean((est[i] - act[i]) / base for i in by_est)}


def summarize(rows, base, deltas):
    """Per Δ and per estimate (abs, log): rho, median error, top-10% stats, on all sets and on the feasible ones."""
    out = []
    for d in deltas:
        rs = [r for r in rows if r['delta'] == d]
        if not rs:
            continue
        line = {'delta': d, 'sets': len(rs), 'feasible': sum(1 for r in rs if r['feasible'])}
        act = [r['pob'] for r in rs]
        for e in ('abs', 'log'):
            est = [r[e] for r in rs]
            line[e] = {'rho': spearman(est, act),
                       'err': statistics.median(abs(x - y) / base for x, y in zip(est, act)),
                       'top': top_stats(est, act, base)}
            fs = [r for r in rs if r['feasible']]
            line[e]['rho_feasible'] = spearman([r[e] for r in fs], [r['pob'] for r in fs]) if len(fs) >= 20 else None
            t = line[e]['top']
            line[e]['pass'] = bool(line[e]['rho'] is not None and line[e]['rho'] >= PASS_RHO and t
                                   and t['percentile'] >= PASS_TOP)
        for c in ('ehp', 'mana'):
            line[c + '_rho'] = spearman([r[c + '_est'] for r in rs], [r[c + '_pob'] for r in rs])
        out.append(line)
    return out


def verdict(summary):
    """(the largest Δ where an estimate passes, which estimate), or (None, None)."""
    best = (None, None)
    for line in summary:
        for e in ('abs', 'log'):
            if line[e]['pass'] and (best[0] is None or line['delta'] > best[0]):
                best = (line['delta'], e)
    return best


def fmt(x, spec='%.3f'):
    return '—' if x is None else spec % x


def table(summary):
    out = ['Δ    sets feas  rho_abs rho_log rho_abs_f  err_abs err_log  top_pct top_hit overrate  ehp_rho mana_rho  pass',
           '-' * 113]
    for s in summary:
        a, g = s['abs'], s['log']
        ta = a['top'] or {}
        out.append('%-4d %4d %4d  %7s %7s %9s  %6s%% %6s%%  %7s %7s %7s%%  %7s %8s  %s' % (
            s['delta'], s['sets'], s['feasible'], fmt(a['rho']), fmt(g['rho']), fmt(a['rho_feasible']),
            fmt(a['err'] * 100, '%.2f'), fmt(g['err'] * 100, '%.2f'), fmt(ta.get('percentile')),
            fmt(ta.get('hit'), '%.2f'), fmt(ta.get('overrate', 0) * 100, '%+.2f'), fmt(s['ehp_rho']),
            fmt(s['mana_rho']), ','.join(e for e in ('abs', 'log') if s[e]['pass']) or '-'))
    return '\n'.join(out)


def random_set(s, k, rng, tries=200):
    """k one-for-one swaps from the build (search.Search.random_swaps without the feasibility check). Only the
    build's own nodes go out and no node that went out comes back, so every swap moves one more of the build's
    points (k swaps that undo each other would almost never reach k = 30)."""
    import lint as L
    import tree as T
    from search import POOL_KEYS
    modes = [m for m, p in POOL_KEYS.items() if s.pool_limits.get(p)]
    for _ in range(tries):
        a, at = dict(s.base_alloc), dict(s.base_attrs)
        out = set()
        for _ in range(k):
            m = rng.choice(modes)
            rem = [i for i in s.movable(a, m) if i in s.base_alloc]
            if not rem:
                break
            r = rng.choice(rem)
            out.add(r)
            del a[r]
            at.pop(r, None)
            front = [i for i in s.tr.frontier(a, m) if i not in out and not (m and s.tr.is_global(i))]
            if not front:
                break
            n = rng.choice(front)
            a[n] = m
            if s.tr.nodes[n].get('attr'):
                at[n] = rng.choice(s.tr.nodes[n].get('options') or ['Strength', 'Dexterity', 'Intelligence'])
        else:
            if (T.edits(s.base_alloc, s.base_attrs, a, at) == k
                    and not [f for f in L.structural(s.tr, a, at) if f[0] == L.ERROR]):
                return a, at
    return None


def main():
    import buildxml
    import engine as E
    import lint as L
    import objective as O
    import search2
    import tree as T
    from fidelity import dps_groups

    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('build')
    ap.add_argument('--dps', required=True)
    ap.add_argument('--objective', default='orb')
    ap.add_argument('--ws-extra', default='')
    ap.add_argument('--deltas', default='2,4,6,8,10,15,20,25,30')
    ap.add_argument('--sets', type=int, default=200)
    ap.add_argument('--seed', type=int, default=1)
    ap.add_argument('--workers', type=int, default=8)
    ap.add_argument('--out', default=None)
    a = ap.parse_args()
    deltas = [int(x) for x in a.deltas.split(',')]

    cfg = E.load_config()
    names = [x.strip() for x in a.dps.split(',')]
    xml = buildxml.load(a.build)
    st = buildxml.read_spec(xml, buildxml.active(xml, 'Tree', 'activeSpec') or 1)
    t0 = time.time()
    with E.Pool(a.build, a.workers, cfg) as pool:
        summ = pool.summary
        groups = dps_groups(summ, names)
        tr = T.Tree(pool.workers[0].call('tree')['nodes'], summ['startNode'], summ['ascendStartNode'])
        lim = L.limits_of(tr, st['alloc'])
        pool_limits = {p: lim[p] for p in ('shared', 'ws1', 'ws2', 'ws3')}
        for part in filter(None, a.ws_extra.split(',')):
            k, n = part.split(':')
            pool_limits['shared' if k == '0' else 'ws%s' % k] += int(n)
        s = search2.Search2(pool, tr, st['alloc'], st['attrs'], groups, a.objective, 1.0, 10 ** 6, 7, pool_limits,
                            log=lambda *x: None)
        base, bv = s.base, s.base_value
        bvec = O.con_vector(base, a.objective)
        rng = random.Random(a.seed)

        sets = []
        for d in deltas:
            seen = set()
            for _ in range(a.sets * 3):
                if len(seen) >= a.sets:
                    break
                r = random_set(s, d, rng, tries=20)
                if r is None:
                    continue
                key = s.key(*r)
                if key in seen:
                    continue
                seen.add(key)
                sets.append((d,) + r)
            print('Δ %d: %d sets (%.0f s)' % (d, len(seen), time.time() - t0), flush=True)

        # single changes, keyed as search2 keys them
        singles = {}
        for d, alloc, attrs in sets:
            add, remove = T.diff(s.base_alloc, s.base_attrs, alloc, attrs)
            for i in remove:
                k = ('rem', s.rem_key(i, s.base_alloc, s.base_attrs))
                if k not in singles:
                    al = dict(s.base_alloc)
                    del al[i]
                    singles[k] = (al, {j: x for j, x in s.base_attrs.items() if j in al})
            for i, m, at in add:
                k = ('add', s.add_key(i, m, at))
                if k not in singles:
                    al, ats = dict(s.base_alloc), dict(s.base_attrs)
                    al[i] = m
                    if at:
                        ats[i] = at
                    singles[k] = (al, ats)
        keys = list(singles)
        eff = {}
        for k, r in zip(keys, s.evaluate([singles[k] for k in keys])):
            eff[k] = (s.value(r), O.con_vector(r, a.objective))
        t_single = time.time()
        results = s.evaluate([(x[1], x[2]) for x in sets])

        rows = []
        for (d, alloc, attrs), r in zip(sets, results):
            add, remove = T.diff(s.base_alloc, s.base_attrs, alloc, attrs)
            ks = [('rem', s.rem_key(i, s.base_alloc, s.base_attrs)) for i in remove]
            ks += [('add', s.add_key(i, m, at)) for i, m, at in add]
            dv = sum(eff[k][0] - bv for k in ks)
            lg = sum(math.log(max(eff[k][0], 1e-9) / bv) for k in ks)
            vec = {c: bvec[c] + sum(eff[k][1][c] - bvec[c] for k in ks) for c in ('TotalEHP', 'netMana')}
            pv = O.con_vector(r, a.objective)
            rows.append({'delta': d, 'abs': bv + dv, 'log': bv * math.exp(lg), 'pob': s.value(r),
                         'feasible': not s.limits.broken(r),
                         'ehp_est': vec['TotalEHP'], 'ehp_pob': pv['TotalEHP'],
                         'mana_est': vec['netMana'], 'mana_pob': pv['netMana'],
                         'add': [[i, m, at] for i, m, at in add], 'remove': list(remove)})
        evals = s.evals
    summary = summarize(rows, bv, deltas)
    best = verdict(summary)
    print('%s: build %.0f, %d sets, %d single changes, %d evaluations, %.0f s (singles at %.0f s)' % (
        os.path.basename(a.build), bv, len(rows), len(keys), evals, time.time() - t0, t_single - t0))
    print(table(summary))
    print('passes up to Δ = %s (%s)' % best if best[0] else 'passes at no Δ')
    out = a.out or 'linearity_%s' % os.path.splitext(os.path.basename(a.build))[0]
    path = os.path.join(cfg['work'], out + '.json')
    with open(path, 'w', encoding='utf-8') as f:
        json.dump({'build': os.path.basename(a.build), 'objective': a.objective, 'ws_extra': a.ws_extra,
                   'seed': a.seed, 'base': bv, 'evals': evals, 'singles': len(keys), 'summary': summary,
                   'pass_delta': best[0], 'pass_estimate': best[1], 'rows': rows}, f, ensure_ascii=False)
    print('wrote', path)


if __name__ == '__main__':
    main()
