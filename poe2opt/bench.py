"""How good and how fast the tree searches are: value reached against wall-clock time, on fixed tasks.

usage: python poe2opt/bench.py BUILD.xml --dps "Spark,Orb of Storms" [--objective orb] [--ws-extra 2:2] [--restarts 6]
                               [--algos v1,v2] [--tasks improve,recover5,recover10,regrow8] [--seeds 1,2,3]
                               [--edits 10] [--workers 8] [--best VALUE] [--out NAME]
       python poe2opt/bench.py --report RESULT.json [--best VALUE]

Tasks (each start is the same for every algorithm; constraints and pins always come from the build itself):
  improve     start at the build; edit budget --edits.
  recoverK    start K random one-for-one swaps away from the build (no pinned node moved, every constraint still
              met); budget K + --edits, so the build itself is in reach.
  regrowN     start with N removable nodes taken out, their points spare; budget --edits.
Algorithms: v1 (search.py), v2 (search2.py with its own defaults), v2vns (v2 with vns), v2sz (v2 with skip_zero, as
optimize.py runs it: it should reach the same values as v2).
Each search gets its own cache, so evaluations and seconds are what that search alone would spend (the worker pool is
started once and not counted). Writes <work>/<out>.json: every run with its trajectory [seconds, evaluations, value],
and a summary per task and algorithm: gain over the build (median, mean, worst), how many runs reached the best
value known for their start (within 0.1%), seconds and evaluations.
"""
import argparse
import functools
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

ALGOS = {'v1': Search, 'v2': search2.Search2, 'v2vns': functools.partial(search2.Search2, vns=True),
         'v2sz': functools.partial(search2.Search2, skip_zero=True)}
POOLS = {0: 'shared', 1: 'ws1', 2: 'ws2', 3: 'ws3'}


def recover_start(ref, k, rng, tries=1000):
    r = ref.random_swaps(ref.base_alloc, ref.base_attrs, k, rng, ok=lambda a, at: ref.edits(a, at) == k, tries=tries)
    if not r:
        raise RuntimeError('no feasible start %d swaps away' % k)
    return r


def regrow_start(ref, n, rng, tries=1000):
    modes = [m for m, p in POOLS.items() if ref.pool_limits.get(p)]
    for _ in range(tries):
        alloc, attrs = dict(ref.base_alloc), dict(ref.base_attrs)
        for _ in range(n):
            rem = [i for m in modes for i in ref.movable(alloc, m)]
            if not rem:
                break
            r = rng.choice(rem)
            del alloc[r]
            attrs.pop(r, None)
        else:
            if ref.feasible(alloc, attrs):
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

    kw = {'seed': seed, 'restarts': args.restarts} if algo.startswith('v2') else {}
    kw['keystones'] = args.keystones
    s = ALGOS[algo](pool, tr, st['alloc'], st['attrs'], groups, args.objective, 1.0, budget,
                    args.path_len or (4 if algo == 'v1' else 7), pool_limits, log=log, start=start, budget_from=start,
                    **kw)
    holder['s'] = s
    start_value = s.value(s.evaluate([start])[0])
    alloc, attrs, steps = s.run()
    final = s.value(s.evaluate([(alloc, attrs)])[0])
    sec = time.time() - t0
    traj = [[0.0, 0, start_value]] + [m + [st_['value']] for m, st_ in zip(marks, steps)] + [
        [round(sec, 2), s.evals, final]]
    return {'algo': algo, 'start_value': start_value, 'final': final, 'evals': s.evals, 'seconds': round(sec, 1),
            'steps': len(steps), 'edits': s.edits(alloc, attrs), 'trajectory': traj,
            'rounds': getattr(s, 'rounds', None), 'timing': {k: round(v, 2) for k, v in s.timing.items()},
            'first_local': getattr(s, 'first_local', None)}


def summarize(runs, tasks, algos, best_floor=None):
    """Summary per task and algorithm (printed, and returned)."""
    # the best improve result is at most --edits from the build, so every task's budget reaches it too
    floor = max([best_floor or 0] + [r['final'] for r in runs if r['task'] == 'improve'])
    best = {}
    for r in runs:
        key = (r['task'], r['seed'])
        best[key] = max(best.get(key, 0), r['final'], floor)
    summary = {}
    for task in tasks:
        for algo in algos:
            rs = [r for r in runs if r['task'] == task and r['algo'] == algo]
            if not rs:
                continue
            gains = [(r['final'] / r['build_value'] - 1) * 100 for r in rs]
            gaps = [(1 - r['final'] / best[(r['task'], r['seed'])]) * 100 for r in rs]
            summary['%s/%s' % (task, algo)] = {
                'runs': len(rs),
                'gain_median_pct': round(statistics.median(gains), 3),
                'gain_mean_pct': round(statistics.mean(gains), 3),
                'gain_min_pct': round(min(gains), 3),
                'reached_best': sum(1 for g in gaps if g <= 0.1) / len(rs),
                'gap_median_pct': round(statistics.median(gaps), 3),
                'seconds_mean': round(statistics.mean(r['seconds'] for r in rs), 1),
                'pob_seconds_mean': round(statistics.mean(r['timing'].get('pob', 0) for r in rs), 1),
                'evals_mean': round(statistics.mean(r['evals'] for r in rs)),
            }
            fl = [r for r in rs if r.get('first_local')]
            if fl:
                lg = [(r['first_local']['value'] / r['build_value'] - 1) * 100 for r in fl]
                lgap = [(1 - r['first_local']['value'] / best[(r['task'], r['seed'])]) * 100 for r in fl]
                summary['%s/%s' % (task, algo)]['first_local'] = {
                    'gain_median_pct': round(statistics.median(lg), 3), 'gain_mean_pct': round(statistics.mean(lg), 3),
                    'gain_min_pct': round(min(lg), 3), 'reached_best': sum(1 for g in lgap if g <= 0.1) / len(fl),
                    'gap_median_pct': round(statistics.median(lgap), 3),
                    'seconds_mean': round(statistics.mean(r['first_local']['seconds'] for r in fl), 1),
                    'evals_mean': round(statistics.mean(r['first_local']['evals'] for r in fl))}
    print('\nbest per start: the best final of any run on it, at least %.0f (--best, or the best improve run)' % floor)
    print('%-16s %4s %9s %9s %9s %7s %9s %7s %6s %6s' % ('task/algo', 'runs', 'median', 'mean', 'worst', 'reached',
                                                       'gap med', 'seconds', 'pob', 'evals'))
    for k, v in summary.items():
        print('%-16s %4d %+8.2f%% %+8.2f%% %+8.2f%% %6.0f%% %8.2f%% %7.1f %6.1f %6d' % (
            k, v['runs'], v['gain_median_pct'], v['gain_mean_pct'], v['gain_min_pct'], v['reached_best'] * 100,
            v['gap_median_pct'], v['seconds_mean'], v['pob_seconds_mean'], v['evals_mean']))
        f = v.get('first_local')
        if f:
            print('%-16s %4s %+8.2f%% %+8.2f%% %+8.2f%% %6.0f%% %8.2f%% %7.1f %6s %6d' % (
                '  (no restarts)', '', f['gain_median_pct'], f['gain_mean_pct'], f['gain_min_pct'],
                f['reached_best'] * 100, f['gap_median_pct'], f['seconds_mean'], '', f['evals_mean']))
    return summary


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('build', nargs='?')
    ap.add_argument('--dps', help='DPS groups, e.g. "Spark,Orb of Storms" (required unless --report)')
    ap.add_argument('--objective', default='orb', choices=('sum', 'orb'))
    ap.add_argument('--ws-extra', default='')
    ap.add_argument('--algos', default='v1,v2')
    ap.add_argument('--tasks', default='improve,recover5,recover10,regrow8')
    ap.add_argument('--seeds', default='1,2,3')
    ap.add_argument('--edits', type=int, default=10)
    ap.add_argument('--path-len', type=int, default=None)
    ap.add_argument('--restarts', type=int, default=6, help='v2 restarts (iterated local search)')
    ap.add_argument('--keystones', action='store_true', help='the searches may add and remove keystones')
    ap.add_argument('--workers', type=int, default=8)
    ap.add_argument('--best', type=float, default=None,
                    help='a value known to be reachable within every task\'s budget (a tree at most --edits edits '
                         'from the build), used as a floor for the best value of each task')
    ap.add_argument('--out', default='bc_bench')
    ap.add_argument('--report', default=None, help='only summarize an earlier result JSON')
    a = ap.parse_args()
    if a.report:
        with open(a.report, encoding='utf-8') as f:
            d = json.load(f)
        runs = d['runs']
        summarize(runs, list(dict.fromkeys(r['task'] for r in runs)), list(dict.fromkeys(r['algo'] for r in runs)),
                  a.best if a.best is not None else d.get('best_known'))
        return
    if not a.build or not a.dps:
        ap.error('BUILD and --dps are required unless --report is given')
    cfg = E.load_config()
    names = [x.strip() for x in a.dps.split(',')]
    xml = buildxml.load(a.build)
    st = buildxml.read_spec(xml, buildxml.active(xml, 'Tree', 'activeSpec') or 1)
    algos = a.algos.split(',')
    seeds = [int(x) for x in a.seeds.split(',')]
    runs = []

    def save(runs, summary):
        # after every run, so an interrupted bench keeps what it measured
        with open(os.path.join(cfg['work'], '%s.json' % a.out), 'w', encoding='utf-8') as f:
            json.dump({'build': os.path.basename(a.build), 'objective': a.objective, 'ws_extra': a.ws_extra,
                       'restarts': a.restarts, 'keystones': a.keystones, 'edits': a.edits, 'best_known': a.best, 'summary': summary,
                       'runs': runs}, f, indent=1)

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
                     log=lambda *_: None, keystones=a.keystones)
        print('build %s %.0f; pinned %d' % (a.objective, ref.base_value, len(ref.pinned)))
        for task in a.tasks.split(','):
            for seed in seeds:
                alloc, attrs, k = start_for(ref, task, seed)
                for algo in algos:
                    r = run_one(pool, tr, st, groups, a, pool_limits, algo, (alloc, attrs), k + a.edits, seed)
                    r.update(task=task, seed=seed, build_value=ref.base_value)
                    runs.append(r)
                    save(runs, None)
                    print('%-10s seed %d %s: %.0f -> %.0f (%+.2f%% of build) %d evals %.1fs steps %d  %s %s' % (
                        task, seed, algo, r['start_value'], r['final'], (r['final'] / ref.base_value - 1) * 100,
                        r['evals'], r['seconds'], r['steps'], r['timing'], r['rounds'] or ''))
    save(runs, summarize(runs, a.tasks.split(','), algos, a.best))


if __name__ == '__main__':
    main()
