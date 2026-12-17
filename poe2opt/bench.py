"""How good and how fast the tree searches are: value reached against wall-clock time, on fixed tasks.

usage: python poe2opt/bench.py BUILD.xml --dps "Spark,Orb of Storms" [--objective orb] [--ws-extra 2:2]
                               [--algos v1,v2] [--tasks improve,recover5,recover10,regrow8] [--seeds 1,2,3]
                               [--edits 10] [--workers 8] [--best VALUE] [--out NAME]

Tasks (each start is the same for every algorithm; constraints and pins always come from the build itself):
  improve     start at the build; edit budget --edits.
  recoverK    start K random one-for-one swaps away from the build (no pinned node moved, every constraint still
              met); budget K + --edits, so the build itself is in reach.
  regrowN     start with N removable nodes taken out, their points spare; budget --edits.
Each search gets its own cache, so evaluations and seconds are what that search alone would spend (the worker pool is
started once and not counted). Writes <work>/<out>.json: every run with its trajectory [seconds, evaluations, value],
and a summary per task and algorithm.
"""
import argparse
import json
import os
import random
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import buildxml  # noqa: E402
import engine as E  # noqa: E402
import lint as L  # noqa: E402
import search2  # noqa: E402
import tree as T  # noqa: E402
from fidelity import dps_groups  # noqa: E402
from search import Search  # noqa: E402

ALGOS = {'v1': Search, 'v2': search2.Search2}
POOLS = {0: 'shared', 1: 'ws1', 2: 'ws2', 3: 'ws3'}


def feasible(ref, alloc, attrs):
    if ref.tr.unreachable(alloc) or [f for f in L.structural(ref.tr, alloc, attrs) if f[0] == L.ERROR]:
        return False
    return not ref.limits.broken(ref.evaluate([(alloc, attrs)])[0])


def movable(ref, alloc, mode):
    return [i for i in ref.tr.removable(alloc) if alloc[i] == mode and i not in ref.pinned and not ref.tr.is_global(i)]


def recover_start(ref, k, rng, tries=200):
    modes = [m for m, p in POOLS.items() if ref.pool_limits.get(p)]
    for _ in range(tries):
        alloc, attrs = dict(ref.base_alloc), dict(ref.base_attrs)
        for _ in range(k):
            m = rng.choice(modes)
            rem = movable(ref, alloc, m)
            if not rem:
                break
            r = rng.choice(rem)
            del alloc[r]
            attrs.pop(r, None)
            front = [i for i in ref.tr.frontier(alloc, m) if i != r and not (m and ref.tr.is_global(i))]
            if not front:
                break
            n = rng.choice(front)
            alloc[n] = m
            if ref.tr.nodes[n].get('attr'):
                attrs[n] = rng.choice(ref.tr.nodes[n].get('options') or ['Strength', 'Dexterity', 'Intelligence'])
        else:
            if ref.edits(alloc, attrs) == k and feasible(ref, alloc, attrs):
                return alloc, attrs
    raise RuntimeError('no feasible start %d swaps away' % k)


def regrow_start(ref, n, rng, tries=200):
    modes = [m for m, p in POOLS.items() if ref.pool_limits.get(p)]
    for _ in range(tries):
        alloc, attrs = dict(ref.base_alloc), dict(ref.base_attrs)
        for _ in range(n):
            rem = [i for m in modes for i in movable(ref, alloc, m)]
            if not rem:
                break
            r = rng.choice(rem)
            del alloc[r]
            attrs.pop(r, None)
        else:
            if feasible(ref, alloc, attrs):
                return alloc, attrs
    raise RuntimeError('no feasible start with %d nodes out' % n)


def start_for(ref, task, seed):
    rng = random.Random('%s/%d' % (task, seed))
    if task == 'improve':
        return dict(ref.base_alloc), dict(ref.base_attrs), 0
    if task.startswith('recover'):
        k = int(task[len('recover'):])
        a, at = recover_start(ref, k, rng)
        return a, at, k
    if task.startswith('regrow'):
        a, at = regrow_start(ref, int(task[len('regrow'):]), rng)
        return a, at, 0
    raise ValueError(task)


def run_one(pool, tr, st, groups, args, pool_limits, algo, start, budget, seed):
    marks = []
    holder = {}
    t0 = time.time()

    def log(_msg):
        marks.append([round(time.time() - t0, 2), holder['s'].evals])

    kw = {'seed': seed} if algo == 'v2' else {}
    s = ALGOS[algo](pool, tr, st['alloc'], st['attrs'], groups, args.objective, 1.0, budget,
                    args.path_len or (4 if algo == 'v1' else 7), pool_limits, log=log, start=start, **kw)
    holder['s'] = s
    start_value = s.value(s.evaluate([start])[0])
    alloc, attrs, steps = s.run()
    final = s.value(s.evaluate([(alloc, attrs)])[0])
    sec = time.time() - t0
    traj = [[0.0, 0, start_value]] + [m + [st_['value']] for m, st_ in zip(marks, steps)] + [
        [round(sec, 2), s.evals, final]]
    return {'algo': algo, 'start_value': start_value, 'final': final, 'evals': s.evals, 'seconds': round(sec, 1),
            'steps': len(steps), 'edits': s.edits(alloc, attrs), 'trajectory': traj,
            'rounds': getattr(s, 'rounds', None), 'timing': {k: round(v, 2) for k, v in s.timing.items()}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('build')
    ap.add_argument('--dps', required=True)
    ap.add_argument('--objective', default='orb', choices=('sum', 'orb'))
    ap.add_argument('--ws-extra', default='')
    ap.add_argument('--algos', default='v1,v2')
    ap.add_argument('--tasks', default='improve,recover5,recover10,regrow8')
    ap.add_argument('--seeds', default='1,2,3')
    ap.add_argument('--edits', type=int, default=10)
    ap.add_argument('--path-len', type=int, default=None)
    ap.add_argument('--workers', type=int, default=8)
    ap.add_argument('--best', type=float, default=None,
                    help='a value known to be reachable within every task\'s budget (a tree at most --edits edits '
                         'from the build), used as a floor for the best value of each task')
    ap.add_argument('--out', default='bc_bench')
    a = ap.parse_args()
    cfg = E.load_config()
    names = [x.strip() for x in a.dps.split(',')]
    xml = buildxml.load(a.build)
    st = buildxml.read_spec(xml, buildxml.active(xml, 'Tree', 'activeSpec') or 1)
    algos = a.algos.split(',')
    seeds = [int(x) for x in a.seeds.split(',')]
    runs = []
    with E.Pool(a.build, a.workers, cfg) as pool:
        s = pool.summary
        groups = dps_groups(s, names)
        tr = T.Tree(pool.workers[0].call('tree')['nodes'], s['startNode'], s['ascendStartNode'])
        lim = L.limits_of(tr, st['alloc'])
        pool_limits = {p: lim[p] for p in ('shared', 'ws1', 'ws2', 'ws3')}
        for part in filter(None, a.ws_extra.split(',')):
            k, n = part.split(':')
            pool_limits['shared' if k == '0' else 'ws%s' % k] += int(n)
        ref = Search(pool, tr, st['alloc'], st['attrs'], groups, a.objective, 1.0, a.edits, 4, pool_limits,
                     log=lambda *_: None)
        print('build %s %.0f; pinned %d' % (a.objective, ref.base_value, len(ref.pinned)))
        for task in a.tasks.split(','):
            for seed in ([1] if task == 'improve' else seeds):
                alloc, attrs, k = start_for(ref, task, seed)
                for algo in algos:
                    r = run_one(pool, tr, st, groups, a, pool_limits, algo, (alloc, attrs), k + a.edits, seed)
                    r.update(task=task, seed=seed, build_value=ref.base_value)
                    runs.append(r)
                    print('%-10s seed %d %s: %.0f -> %.0f (%+.2f%% of build) %d evals %.1fs steps %d  %s %s' % (
                        task, seed, algo, r['start_value'], r['final'], (r['final'] / ref.base_value - 1) * 100,
                        r['evals'], r['seconds'], r['steps'], r['timing'], r['rounds'] or ''))
    best = {}
    for r in runs:
        key = (r['task'], r['seed'])
        best[key] = max(best.get(key, 0), r['final'], a.best or 0)
    summary = {}
    for task in a.tasks.split(','):
        for algo in algos:
            rs = [r for r in runs if r['task'] == task and r['algo'] == algo]
            if not rs:
                continue
            summary['%s/%s' % (task, algo)] = {
                'runs': len(rs),
                'gain_vs_build_pct': round(statistics.mean((r['final'] / r['build_value'] - 1) * 100 for r in rs), 3),
                'gap_to_best_pct': round(statistics.mean((1 - r['final'] / best[(r['task'], r['seed'])]) * 100
                                                         for r in rs), 3),
                'seconds': round(statistics.mean(r['seconds'] for r in rs), 1),
                'evals': round(statistics.mean(r['evals'] for r in rs)),
            }
    print('\n%-18s %5s %10s %10s %8s %7s' % ('task/algo', 'runs', 'vs build', 'gap best', 'seconds', 'evals'))
    for k, v in summary.items():
        print('%-18s %5d %+9.2f%% %9.2f%% %8.1f %7d' % (k, v['runs'], v['gain_vs_build_pct'], v['gap_to_best_pct'],
                                                        v['seconds'], v['evals']))
    with open(os.path.join(cfg['work'], '%s.json' % a.out), 'w', encoding='utf-8') as f:
        json.dump({'build': os.path.basename(a.build), 'objective': a.objective, 'ws_extra': a.ws_extra,
                   'edits': a.edits, 'best_known': a.best, 'summary': summary, 'runs': runs}, f, indent=1)


if __name__ == '__main__':
    main()
