"""The fixed measurement suite (roadmap M): every case x start x seed in one command, one table.

usage: python poe2opt/suite.py [--suite FILE] [--cases p7,p8] [--starts build,scratch,zero,bare] [--seeds 1,2,3]
                               [--methods search2,c2] [--edits all] [--restarts 6] [--search2-restarts N]
                               [--plan-step 10] [--plan-radius 10] [--plan-solutions 4] [--forks 3] [--workers 8]
                               [--out NAME]
       python poe2opt/suite.py --report RESULT.json

The cases are in a JSON file, by default suite.json in the fixtures folder (local, like the fixtures themselves):
  {"cases": [{"name": "p7", "build": "<file in the fixtures folder>", "dps": "Spark,Orb of Storms",
              "objective": "orb", "ws_extra": "2:2"}, ...]}
  and, for roadmap E0, "keep": a keep file (keep.py) and "limits": a limits file (limits.py), both in the fixtures
  folder.
Starts: build (the build's tree), scratch (its skeleton: start nodes, ascendancy and pinned nodes, as budget.py
--scratch grows it, with the build's paths to the pins), zero (start nodes, ascendancy and the pins joined by
shortest paths: tree.from_start, roadmap G) and bare (start nodes, ascendancy and the case's keep file joined the same
way: tree.bare_start, roadmap E0; its attribute nodes split among the attributes as pick_split scores best). The edit
budget counts from the build. Constraints come from the build, or from the
case's limits file for every start; pins and the keystones allowed come from the build, or for bare from the keep
file: exactly its nodes pinned, only its keystones allowed (an empty one pins nothing and allows none), which every
bare run is checked against (bare_problems). c2 and seq do not take bare (their gem steps read the build's keystones).
Every run has its own evaluation cache, so its evaluations and seconds are what it alone spends, and the seed is the
only difference between the runs of a cell.
Methods (METHODS; with two or more, each cell gets compare.py's verdict: same compute, enough seeds, gap beyond the
seeds; with two or more cells, compare.py's means over all of them too):
  search2   the tree search alone (--search2-restarts, default --restarts; shakes as budget.py sets them for the
            budget)
  ilp       search2 with plan.py's planning step whenever the local search is stuck (--restarts, --plan-step,
            --plan-radius, --plan-solutions); its runs record the solver's seconds, which equal evaluations hide
  c2        tree and support gems in turn (alternate.py, the same restarts); its runs record the gems changed, and its
            best file has them too: then every output field must match on reload, and the constraints must hold there
  seq       c2's control: the tree search once with more restarts (--seq-restarts, default 3 x --restarts, to match
            c2's evaluations), then the gems once
  ilprp     ilp whose local search may also pay for a shared path by repooling (search2's repool: shared nodes only
            one weapon set needs move into that set), for starts that put such a chain in shared (zero)
  ilpbr     ilprp whose local search may also change the tree's route (search2's bridge: a shared path joining two
            allocated nodes, the nodes between them on the tree given back; every odd restart tries every change
            of route instead of shaking, tree.kicks, and keeps the best)
  ilpst     ilpbr whose odd restarts take turns: every change of route, then the best tree stripped back to its
            skeleton and grown again with shakes of its own (search2's strip)
  ilpsf     ilpst whose first local search and restart 1's changes of route (no seed changes them) run once, the
            rest once per seed of a branch (--forks of them: seed s gives seeds (s-1)*forks+1 ..), the best branch
            kept (search2's forks); its runs record the shared part (prefix) and each branch (branches), and
            their evaluations count all of them
  ilpsame   ilpst with only the speed-ups that change no tree: skip_zero, memo and kick_threads (ilpfast without
            lazy). Every cell should end on ilpst's tree and value; only the evaluations and seconds differ
  ilpfast   ilpst, faster: plans solved one at a time until PoB allows one (Plan lazy), add keys once measured to
            change nothing measured together (search2 skip_zero, check_zero), a tree planned at before not
            planned again (Plan memo), a restart's kicks in --kick-threads threads (search2 kick_threads). lazy
            changes which plan is taken, so a cell may end elsewhere: judge by the means over cases and starts
  ilpfast4  ilpfast whose planning step looks only 4 new nodes out (radius 4, --plan-radius ignored): a smaller model
            and fewer node values to measure. Replaying the planning models of p6, p7 and p8 from zero, no best plan
            took a new node further out than 4 (one of p8's 5), and the models without those were solved about 3
            times as fast; ties may go another way, so a cell may end elsewhere: judge by the means
  ilpnow    ilpfast4 that corrects a constraint PoB finds missed before it solves another plan (Plan at_once, up to 5
            corrections a step): fewer solves
  ilpwide   ilpnow that shakes --shakes trees wherever ilpnow shakes one, in --kick-threads threads, and keeps the
            best (search2 shakes). Meant for --restarts 6: whole-set mean no worse than ilpst's with 3 restarts on p6,
            p7 and p8 (seeds 1-3 and 4-6) and on p8b, in 0.3 to 0.4 of the seconds
  ilpkw     ilpwide without the strip lines: restarts take turns, a change of route and a shake. With --restarts 8 it
            took 0.6 to 0.8 of the seconds of ilpwide with 6, but did not hold up: whole-set mean 18.82 on seeds 1-3
            and 18.48 on seeds 4-6, against ilpst's 18.53; weaker from zero on p6 and p7, where strip lines gain
  ilpmax    ilpfast and every other speed-up: the newer HiGHS of highspy and the model without travel nodes
            nothing further out needs (plan.reach_prune), both the same best value but maybe another plan within
            the gap; the root node's plan when PoB takes it (Plan early); in a round, no plan that gains the same
            way as one PoB found missing a constraint (Plan dedupe)
Each run also records, without changing anything: its planning steps (plan_log: each step's wall seconds, its
measuring and its solves, each plan's predicted value against PoB's), the solves a limit stopped (solve_limit_hits: a solve the time limit stops depends on the
machine), the first local search (first_local) and each restart's wall seconds and evaluations (phases). The solver
seconds (solver_seconds) add up the kick threads, so with kick_threads they can exceed the wall clock.
Timing: luajit processes this command did not start are counted before the first run and after the last; when there
are any, the seconds are only a reference (poe2opt/CLAUDE.md). At most 8 workers (engine.MAX_WORKERS).
After the searches, the best tree of each cell and method is written, linted and reloaded by PoB.
Writes <work>/<out>.json (bench.py's run format, so compare.py reads it) and <work>/<out>.md (the table).
"""
import argparse
import json
import os
import statistics
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import compare  # noqa: E402
import gems  # noqa: E402
import keep as K  # noqa: E402
import objective as O  # noqa: E402
import uptime  # noqa: E402

UNLIMITED = 10 ** 6
# a planning step's fields kept in the result (plan.Plan.plan_log): seconds are the step's own thread's wall clock
PLAN_FIELDS = ('step', 'best', 'value', 'solves', 'evals', 'memo', 'seconds', 'measure_seconds', 'measure_evals',
               'solve_seconds', 'max_solve', 'limit_hits')


def plan_results(step):
    """[[repair round, the model's predicted value, PoB's value, constraints PoB found missed]] of a planning step's
    plans; none for a step memo answered (its plans were the earlier step's)."""
    if step.get('memo'):
        return []
    return [[k, round(r['predicted'], 1), round(r['pob'], 1), r['broken']]
            for k, rnd in enumerate(step.get('rounds', ())) for r in rnd['results']]


def shake_for(budget):
    far = min(budget, 40)
    return max(3, far * 3 // 10), max(6, far * 6 // 10)


def run_search2(ctx, start, seed, a):
    import search2
    s = search2.Search2(ctx['pool'], ctx['tr'], ctx['alloc'], ctx['attrs'], ctx['groups'], ctx['objective'], 1.0,
                        ctx['budget'], 7, ctx['pool_limits'], log=lambda *_: None, start=start,
                        budget_from=(ctx['alloc'], ctx['attrs']), restarts=a.search2_restarts or a.restarts,
                        shake=shake_for(ctx['budget']), seed=seed, cache={}, **ctx.get('search_kw', {}))
    alloc, attrs, _ = s.run()
    return s, alloc, attrs


def run_c2(ctx, start, seed, a):
    import alternate
    s = alternate.Alternate(ctx, start, seed, a.restarts, shake_for(ctx['budget']), log=lambda *_: None)
    alloc, attrs = s.run()
    return s, alloc, attrs


def run_seq(ctx, start, seed, a):
    import alternate
    s = alternate.Alternate(ctx, start, seed, a.seq_restarts or 3 * a.restarts, shake_for(ctx['budget']), rounds=1,
                            log=lambda *_: None, tree_again=False)
    alloc, attrs = s.run()
    return s, alloc, attrs


def run_ilp(ctx, start, seed, a, **kw):
    import plan
    s = plan.Plan(ctx['pool'], ctx['tr'], ctx['alloc'], ctx['attrs'], ctx['groups'], ctx['objective'], 1.0,
                  ctx['budget'], 7, ctx['pool_limits'], log=lambda *_: None, start=start,
                  budget_from=(ctx['alloc'], ctx['attrs']), restarts=a.restarts, shake=shake_for(ctx['budget']),
                  seed=seed, cache={}, step=a.plan_step, radius=kw.pop('radius', a.plan_radius),
                  solutions=a.plan_solutions, **ctx.get('search_kw', {}), **kw)
    alloc, attrs, _ = s.run()
    return s, alloc, attrs


def run_ilp_repool(ctx, start, seed, a):
    return run_ilp(ctx, start, seed, a, repool=True)


def run_ilp_bridge(ctx, start, seed, a):
    return run_ilp(ctx, start, seed, a, repool=True, bridge=True)


def run_ilp_strip(ctx, start, seed, a):
    return run_ilp(ctx, start, seed, a, repool=True, bridge=True, strip=True)


def fork_seeds(seed, n):
    """The seeds of ilpsf's n branches for a run's seed: runs with different seeds share none."""
    return [(seed - 1) * n + j + 1 for j in range(n)]


def run_ilp_fork(ctx, start, seed, a):
    return run_ilp(ctx, start, seed, a, repool=True, bridge=True, strip=True, forks=fork_seeds(seed, a.forks))


def run_ilp_same(ctx, start, seed, a):
    return run_ilp(ctx, start, seed, a, repool=True, bridge=True, strip=True, skip_zero=True, memo=True,
                   kick_threads=a.kick_threads)


def run_ilp_fast(ctx, start, seed, a, **more):
    return run_ilp(ctx, start, seed, a, repool=True, bridge=True, strip=True, lazy=True, skip_zero=True, memo=True,
                   kick_threads=a.kick_threads, **more)


def run_ilp_fast4(ctx, start, seed, a):
    return run_ilp_fast(ctx, start, seed, a, radius=4)


def run_ilp_now(ctx, start, seed, a, **more):
    return run_ilp_fast(ctx, start, seed, a, radius=4, at_once=True, plan_repairs=5, **more)


def run_ilp_wide(ctx, start, seed, a):
    return run_ilp_now(ctx, start, seed, a, shakes=a.shakes)


def run_ilp_kw(ctx, start, seed, a):
    return run_ilp(ctx, start, seed, a, repool=True, bridge=True, lazy=True, skip_zero=True, memo=True, radius=4,
                   at_once=True, plan_repairs=5, kick_threads=a.kick_threads, shakes=a.shakes)


def run_ilp_max(ctx, start, seed, a):
    return run_ilp_fast(ctx, start, seed, a, solver='highs', reach=True, early=True, dedupe=True)


METHODS = {'search2': run_search2, 'c2': run_c2, 'seq': run_seq, 'ilp': run_ilp, 'ilprp': run_ilp_repool,
           'ilpbr': run_ilp_bridge, 'ilpst': run_ilp_strip, 'ilpsf': run_ilp_fork, 'ilpsame': run_ilp_same,
           'ilpfast': run_ilp_fast,
           'ilpmax': run_ilp_max, 'ilpfast4': run_ilp_fast4, 'ilpnow': run_ilp_now, 'ilpwide': run_ilp_wide,
           'ilpkw': run_ilp_kw}

SPLIT_PENALTY = 2.0     # search2's penalty: a split is scored as search2 scores a tree


def pick_split(srch, alloc, attrs, kind):
    """The bare start's attributes (roadmap E0): every split of its attribute nodes (tree.attr_splits), evaluated at
    once. A split that leaves no attribute short (under srch's limits) first, then the best scored as search2 scores a
    tree (value less penalty x the start's value x the constraint violation).
    The split steers the search, which changes one attribute node at a time: on p8's bare start (search2, seed 1),
    0 strength nodes, one short of the requirement, gave -8%; 1 to 15 gave +2% to +9%; 20 and 25, -9% and -24%. The
    score alone picks the first (it pays to be a little short), so meeting the requirements comes first. On the grown
    tree the split hardly matters: it is the path there that it changes.
    Returns (split, attrs, the start's split's score, the chosen split's score)."""
    import tree as T
    splits = T.attr_splits(srch.tr, alloc, attrs)
    res = srch.evaluate([(alloc, attrs)] + [(alloc, at) for _, at in splits])
    ref = abs(srch.value(res[0]))
    short = {a for a, _ in O.ATTRS}

    def score(r):
        return srch.value(r) - SPLIT_PENALTY * ref * srch.limits.violation(O.con_vector(r, kind))
    best = max(range(len(splits)), key=lambda k: (not short & set(srch.limits.broken(res[k + 1])), score(res[k + 1])))
    return splits[best][0], splits[best][1], score(res[0]), score(res[best + 1])


def bare_problems(tr, keep, srch, alloc, limits):
    """What a search from the bare start got wrong, [] when nothing (roadmap E0): it pins exactly the keep file's
    nodes (a subset test passes anything with an empty keep file), uses the case's limits file (when it has one), and
    its tree takes no main-tree keystone the keep file does not list."""
    out = []
    more, less = sorted(srch.pinned - set(keep)), sorted(set(keep) - srch.pinned)
    if more or less:
        out.append('pins %s that the keep file does not list, misses %s' % (more, less))
    if limits is not None and srch.limits is not limits:
        out.append("does not use the case's limits")
    ks = sorted(i for i in alloc if tr.nodes[i].get('type') == 'Keystone' and not tr.is_asc(i) and i not in keep)
    if ks:
        out.append('takes keystones the keep file does not list: %s' % ks)
    return out


def gem_edits(info, changes):
    """buildxml.set_gems's changes for gems.changes(...) of a gems command's info."""
    meta = {c['key']: c for v in info['candidates'].values() for c in v}
    gi = {g['index']: g for g in info['groups']}
    out = []
    for g, sl, key in changes:
        m = meta[key]
        out.append(([x['name'] for x in gi[g]['gems']], sl, {'name': m['name'], 'gameId': m['gameId'],
                                                            'variantId': m['variantId'], 'skillId': m['skillId'],
                                                            'level': m.get('level', 1)}))
    return out


def luajit_count():
    """luajit processes running now (Windows tasklist; elsewhere pgrep). None if it cannot tell."""
    try:
        if os.name == 'nt':
            # bytes: tasklist answers in the console's code page (its "no tasks" line is localized)
            out = subprocess.run(['tasklist', '/FI', 'IMAGENAME eq luajit.exe', '/FO', 'CSV', '/NH'],
                                 capture_output=True, timeout=30).stdout
            return sum(1 for line in out.splitlines() if b'luajit.exe' in line.lower())
        out = subprocess.run(['pgrep', '-c', 'luajit'], capture_output=True, timeout=30).stdout
        return int(out.strip() or 0)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def cells(runs):
    """{(task, method): [run, ...]} in the order they ran."""
    out = {}
    for r in runs:
        out.setdefault((r['task'], r['algo']), []).append(r)
    return out


def table(doc):
    runs = doc['runs']
    lines = ['| case/start | method | build | gain mean [min, max] | best | allowed | evaluations | seconds |',
             '|---|---|---|---|---|---|---|---|']
    for (task, m), rs in cells(runs).items():
        gains = [100.0 * (r['final'] / r['build_value'] - 1) for r in rs]
        lines.append('| %s | %s | %.0f | %+.2f%% [%+.2f, %+.2f] | %.0f | %d/%d | %.0f | %.1f |' % (
            task, m, rs[0]['build_value'], statistics.mean(gains), min(gains), max(gains),
            max(r['final'] for r in rs), sum(1 for r in rs if r['allowed']), len(rs),
            statistics.mean(r['evals'] for r in rs), statistics.mean(r['seconds'] for r in rs)))
    t = doc.get('timing') or {}
    lines.append('')
    if t.get('valid'):
        lines.append('Timing: no other luajit process before or after; %d workers.' % doc.get('workers', 0))
    else:
        lines.append('Timing: reference only (other luajit processes: before %s, after %s).' % (
            t.get('before'), t.get('after')))
    checks = doc.get('checks') or []
    bad = [c for c in checks if c['lint_errors'] or c['reload_max_rel_diff'] > 1e-6]
    if checks:
        lines.append('Best trees checked: %d, %s.' % (len(checks), 'all clean (lint 0, reload 0 difference)' if not bad
                                                       else 'PROBLEMS: ' + ', '.join(c['cell'] for c in bad)))
    methods = sorted({r['algo'] for r in runs})
    if len(methods) > 1:
        lines.append('')
        for case, ms in sorted(compare.groups(doc).items()):
            sums = {m: compare.summary(v) for m, v in ms.items()}
            names = sorted(sums)
            for i, x in enumerate(names):
                for y in names[i + 1:]:
                    lines.append('- %s, %s vs %s: %s' % (case, x, y, compare.verdict(x, sums[x], y, sums[y])))
        pooled = compare.overall([doc])
        if pooled:
            lines += [''] + ['- ' + x.strip() for x in pooled]
    return '\n'.join(lines)


def main():
    import buildxml
    import engine as E
    import lint as L
    import tree as T
    from budget import skeleton
    from fidelity import dps_groups
    from optimize import check_file
    from search import Search

    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--suite', default=None)
    ap.add_argument('--cases', default=None, help='names from the suite file (default: all)')
    ap.add_argument('--starts', default='build,scratch')
    ap.add_argument('--seeds', default='1,2,3')
    ap.add_argument('--methods', default='search2')
    ap.add_argument('--edits', default='all', help="edit budget from the build ('all': no limit)")
    ap.add_argument('--restarts', type=int, default=6)
    ap.add_argument('--seq-restarts', type=int, default=None, help='restarts of seq\'s tree search')
    ap.add_argument('--search2-restarts', type=int, default=None, help='restarts of search2 (default --restarts)')
    ap.add_argument('--plan-step', type=int, default=10)
    ap.add_argument('--plan-radius', type=int, default=10)
    ap.add_argument('--plan-solutions', type=int, default=4)
    ap.add_argument('--forks', type=int, default=3, help="ilpsf's branches")
    ap.add_argument('--kick-threads', type=int, default=4, help="ilpsame's and ilpfast's threads for a restart's kicks")
    ap.add_argument('--shakes', type=int, default=4, help='ilpwide: trees shaken at once, the best kept')
    ap.add_argument('--workers', type=int, default=8)
    ap.add_argument('--out', default='suite')
    ap.add_argument('--report', default=None, help='print the table of an earlier result')
    a = ap.parse_args()
    if a.report:
        with open(a.report, encoding='utf-8') as f:
            print(table(json.load(f)))
        return
    cfg = E.load_config()
    with open(a.suite or os.path.join(cfg['fixtures'], 'suite.json'), encoding='utf-8') as f:
        cases = json.load(f)['cases']
    if a.cases:
        want = a.cases.split(',')
        cases = [c for c in cases if c['name'] in want]
    starts, seeds, methods = a.starts.split(','), [int(x) for x in a.seeds.split(',')], a.methods.split(',')
    unknown = [m for m in methods if m not in METHODS] + [s for s in starts
                                                          if s not in ('build', 'scratch', 'zero', 'bare')]
    if unknown:
        raise SystemExit('unknown: %s' % ', '.join(unknown))
    if 'bare' in starts and {'c2', 'seq'} & set(methods):
        raise SystemExit('c2 and seq do not take the bare start')
    missing = [c['name'] for c in cases if 'bare' in starts and not c.get('keep')]
    if missing:
        raise SystemExit('the bare start needs a keep file ("keep" in the case): %s' % ', '.join(missing))
    budget = UNLIMITED if a.edits == 'all' else int(a.edits)

    before = luajit_count()
    t0 = time.time()
    runs, best, kept, bare_splits = [], {}, {}, {}
    for case in cases:
        path = os.path.join(cfg['fixtures'], case['build'])
        xml = buildxml.load(path)
        spec = buildxml.active(xml, 'Tree', 'activeSpec') or 1
        st = buildxml.read_spec(xml, spec)
        with E.Pool(path, a.workers, cfg) as pool:
            summ = pool.summary
            groups = dps_groups(summ, [x.strip() for x in case['dps'].split(',')])
            tr = T.Tree(pool.workers[0].call('tree')['nodes'], summ['startNode'], summ['ascendStartNode'])
            lim = L.limits_of(tr, st['alloc'])
            pool_limits = {p: lim[p] for p in ('shared', 'ws1', 'ws2', 'ws3')}
            for part in filter(None, case.get('ws_extra', '').split(',')):
                k, n = part.split(':')
                pool_limits['shared' if k == '0' else 'ws%s' % k] += int(n)
            ctx = {'pool': pool, 'tr': tr, 'alloc': st['alloc'], 'attrs': st['attrs'], 'groups': groups,
                   'objective': case.get('objective', 'orb'), 'budget': budget, 'pool_limits': pool_limits}
            case_limits = None
            if case.get('limits'):
                case_limits = O.Limits.load(os.path.join(cfg['fixtures'], case['limits']), ctx['objective'])
                ctx['search_kw'] = {'limits': case_limits}
            model = None
            if case.get('model'):
                model = uptime.Model.load(os.path.join(cfg['fixtures'], case['model']), groups, summ)
                ctx['search_kw'] = dict(ctx.get('search_kw', {}), model=model)
                print('%s: conditions from %s' % (case['name'], case['model']), flush=True)
            print('%s: limits %s' % (case['name'], 'from ' + case['limits'] if case_limits else 'relative to the build'),
                  flush=True)
            ref = Search(pool, tr, st['alloc'], st['attrs'], groups, ctx['objective'], 1.0, budget, 7, pool_limits,
                         log=lambda *_: None, limits=case_limits, model=model)
            ctx['ref'] = ref
            sk = skeleton(tr, st['alloc'], st['attrs'], ref.pinned)
            zero = None
            if 'zero' in starts:
                za, zat, left = T.from_start(tr, st['alloc'], st['attrs'], ref.pinned, ref.travel_attr)
                if left:
                    raise SystemExit('%s: pins the zero start cannot join: %s' % (case['name'], left))
                zero = (za, zat)
                print('%s: zero start %d nodes, skeleton %d, build %d' % (case['name'], len(za), len(sk[0]),
                                                                      len(st['alloc'])), flush=True)
            bare, bare_ctx = None, ctx
            if 'bare' in starts:
                keep = K.load(os.path.join(cfg['fixtures'], case['keep']), tr)
                ba, bat, left = T.bare_start(tr, st['alloc'], st['attrs'], keep, ref.travel_attr)
                if left:
                    raise SystemExit('%s: kept nodes the bare start cannot join: %s' % (case['name'], left))
                split, bat, before_score, best_score = pick_split(ref, ba, bat, ctx['objective'])
                bare_splits[case['name']] = split
                print('%s: bare start attributes %d/%d/%d (str/dex/int), score %.0f -> %.0f' % (
                    case['name'], split[0], split[1], split[2], before_score, best_score), flush=True)
                bare = (ba, bat)
                bare_ctx = dict(ctx, search_kw=dict(ctx.get('search_kw', {}), pins=(set(keep), set()),
                                                    keystones=K.keystones(keep, tr)))
                print('%s: bare start %d nodes (%d kept), build %d' % (case['name'], len(ba), len(keep),
                                                                       len(st['alloc'])), flush=True)
            for start in starts:
                for m in methods:
                    for seed in seeds:
                        t = time.time()
                        s, alloc, attrs = METHODS[m](bare_ctx if start == 'bare' else ctx,
                                                     {'scratch': sk, 'zero': zero, 'bare': bare}.get(start), seed, a)
                        bad = bare_problems(tr, keep, s, alloc, case_limits) if start == 'bare' else []
                        if bad:
                            raise SystemExit('%s %s from bare: %s' % (case['name'], m, '; '.join(bad)))
                        final = s.evaluate([(alloc, attrs)])[0]
                        r = {'task': '%s/%s' % (case['name'], start), 'algo': m, 'seed': seed,
                             'final': s.value(final), 'build_value': s.base_value, 'evals': s.evals,
                             'seconds': round(time.time() - t, 1), 'edits': s.edits(alloc, attrs),
                             'allowed': not s.limits.broken(final), 'broken': s.limits.broken(final),
                             'lint_errors': len([f for f in L.structural(tr, alloc, attrs) if f[0] == L.ERROR])}
                        if final.get('extra'):
                            r['floors'] = final['extra']
                        if model:
                            cy = O.cycle(final) if ctx['objective'] == 'orb' else None
                            r['shares'], r['off'] = uptime.shares(final, cy), uptime.check(final, cy)
                            if uptime.upkeep(final):
                                r['upkeep'] = uptime.upkeep(final)
                        if 'solver' in s.timing:
                            r['solver_seconds'] = round(s.timing['solver'], 1)
                        if hasattr(s, 'plan_log'):
                            r['plan_steps'] = len(s.plan_log)
                            r['plan_taken'] = sum(1 for x in s.plan_log if x['best'])
                            r['plan_evals'] = sum(x['evals'] for x in s.plan_log)
                            # record only: per planning step, and the solves a limit stopped (machine-dependent)
                            r['solve_limit_hits'] = sum(x.get('limit_hits', 0) for x in s.plan_log)
                            r['plan_log'] = [dict({k: x.get(k) for k in PLAN_FIELDS}, plans=plan_results(x))
                                             for x in s.plan_log]
                        if getattr(s, 'first_local', None) is not None:
                            r['first_local'] = s.first_local
                        if getattr(s, 'phase_log', None) is not None:
                            r['phases'] = s.phase_log
                        if getattr(s, 'fork_log', None) is not None:
                            r['prefix'] = s.prefix
                            r['branches'] = s.fork_log
                        gem_changes = getattr(s, 'gem_changes', None)
                        if gem_changes is not None:
                            r['gems'] = gem_changes
                        runs.append(r)
                        key = (r['task'], m)
                        if r['allowed'] and (key not in best or r['final'] > best[key]['final']):
                            best[key] = r
                            kept[key] = (case, path, xml, spec, alloc, attrs, final, groups, tr, pool_limits,
                                         s.limits, gem_changes, ctx.get('gem_info'), s.ask)
                        print('%-12s %-8s seed %d: %+.2f%%, %d evals, %.1fs%s%s' % (
                            r['task'], m, seed, 100.0 * (r['final'] / r['build_value'] - 1), r['evals'],
                            r['seconds'], ' (solver %.1fs)' % r['solver_seconds'] if 'solver_seconds' in r else '',
                            '' if r['allowed'] else ' (breaks a constraint)') + (
                            ' (%d solves stopped by a limit)' % r['solve_limit_hits'] if r.get('solve_limit_hits')
                            else ''), flush=True)
    after = luajit_count()
    search_seconds = time.time() - t0

    checks = []
    for key, (case, path, xml, spec, alloc, attrs, final, groups, tr, pool_limits, limits, gem_changes,
              gem_info, ask) in kept.items():
        out = os.path.join(cfg['work'], '%s_%s_%s_%s.xml' % (a.out, case['name'], key[0].split('/')[1], key[1]))
        new = buildxml.write_spec(xml, spec, alloc, attrs, title='poe2opt %s %s' % key)
        if gem_changes:
            new = buildxml.set_gems(new, buildxml.active(xml, 'Skills', 'activeSkillSet') or 1,
                                    gem_edits(gem_info, gem_changes))
        buildxml.save(out, new)
        errs, rel, reload = check_file(cfg, tr, out, path, pool_limits, groups, final, log_name='suite_check.log',
                                       full=True, ask=ask)
        if gem_changes is not None:
            # gems changed: every field must match, and the constraints must hold on what PoB reloads
            rel = max(rel, gems.max_rel_diff(final, reload)[0])
            if limits.broken(reload):
                rel = float('inf')
        checks.append({'cell': '%s %s' % key, 'file': os.path.basename(out), 'lint_errors': len(errs),
                       'reload_max_rel_diff': rel})

    doc = {'suite': [c['name'] for c in cases], 'starts': starts, 'seeds': seeds, 'methods': methods,
           'edits': a.edits, 'restarts': a.restarts, 'workers': a.workers,
           'timing': {'before': before, 'after': after, 'valid': before == 0 and after == 0},
           'search_seconds': round(search_seconds, 1), 'checks': checks, 'runs': runs}
    case_files = {c['name']: {k: c[k] for k in ('keep', 'limits', 'model') if c.get(k)} for c in cases
                  if c.get('keep') or c.get('limits') or c.get('model')}
    if case_files:
        doc['case_files'] = case_files
    if bare_splits:
        doc['bare_splits'] = bare_splits
    with open(os.path.join(cfg['work'], a.out + '.json'), 'w', encoding='utf-8') as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    text = table(doc)
    with open(os.path.join(cfg['work'], a.out + '.md'), 'w', encoding='utf-8') as f:
        f.write(text + '\n')
    print(text)
    print('searches %.0f s; wrote %s.json and .md in the work folder' % (search_seconds, a.out))


if __name__ == '__main__':
    for _s in (sys.stdout, sys.stderr):
        _s.reconfigure(encoding='utf-8')
    main()
