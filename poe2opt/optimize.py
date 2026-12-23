"""Improve a build's passive tree within a budget of refunded points, measured by PoB2.

usage: python poe2opt/optimize.py BUILD.xml --dps "Spark,Orb of Storms" [--edits 10] [--objective sum|orb]
                                  [--ehp-factor 1.0] [--workers 8] [--path-len N] [--ws-extra 2:2] [--out NAME]
                                  [--algo v2|v1] [--restarts 6] [--seeds 1|1,2,3] [--keystones]
                                  [--limits FILE] [--model FILE]

Each pool keeps its size (shared points, weapon set I points, weapon set II points; --ws-extra 2:2 gives pool 2 two
more points). Ascendancy nodes stay as they are. Nodes PoB cannot fully parse, and allocated leaves PoB gives no value
at all, are pinned: the optimizer never removes them, because their worth is outside what PoB measures.

The search itself is search2.py (v2, the default: single-node effects added up, PoB checks the best estimates,
repairs for moves that miss a constraint) or search.py (v1: every move evaluated by PoB). Constraints are
objective.Limits, measured against the loaded build.
--seeds (v2): one seed is one search with that seed (1, the default, is the search as it always ran). Several seeds
take the best of their searches without running what no seed changes more than once (search2's forks): the first
local search runs once and the restarts once per seed, each seed's line the search that seed alone would give; the
best tree that meets the constraints is kept (the first of equals). The report's `forks` has the shared part, every
seed's branch (its value, evaluations, seconds) and the seed kept; the evaluations count them all.
v2 runs with search2's skip_zero (add keys once measured to change nothing are measured together). On p6, p7 and p8 it
gave the same trees as without it, for 0.4% fewer evaluations and no measurable time: this search measures every node
once, at the start, and few of those keys again. bench.py --algos v2,v2sz compares the two.
Every evaluation is PoB's plain fast calculation (the accelerate flags are not used); the result is then written to a
build file, reloaded by PoB, recalculated and linted.
"""
import argparse
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import buildxml  # noqa: E402
import lint as L  # noqa: E402
import objective as O  # noqa: E402
import search2  # noqa: E402
import tree as T  # noqa: E402
import uptime  # noqa: E402
from search import Search  # noqa: E402


def describe(tr, i):
    n = tr.nodes[i]
    return '%s %s' % (n.get('dn'), ('[' + '; '.join(n.get('sd') or []) + ']') if n.get('type') != 'Notable' else '')


def check_file(cfg, tr, path, build, limits, groups, final, log_name='opt_check.log', full=False, ask=None):
    """(lint errors, largest relative CombinedDPS difference) of a written build file: lint against the build it came
    from, and PoB loading it afresh must give the numbers the search saw (final). full: the reload's result too, as a
    third item (to compare every field, gems.max_rel_diff). ask: what the search's evaluations asked on top
    (search.Search.ask): the file is then evaluated the same way, scenes and all, since PoB's own page shows the
    build's config (fidelity.py --model checks the scenes against that page)."""
    import engine as E
    with E.Worker(cfg, log_name=log_name) as w:
        found, _ = L.lint_file(w, tr, path, build, limits=limits)
        reload = w.call('reload', path=path.replace('\\', '/'), groups=groups)
        if ask:
            reload = w.call('eval', add=[], remove=[], groups=groups, ehp=True, **ask)
    errs = [f for f in found if f[0] == L.ERROR]
    rel = max(abs(x.get('CombinedDPS', 0) - y.get('CombinedDPS', 0)) / max(y.get('CombinedDPS', 1), 1)
              for p, q in zip([final] + final.get('scenes', []), [reload] + reload.get('scenes', []))
              for x, y in zip(p['groups'], q['groups']))
    return (errs, rel, reload) if full else (errs, rel)


def check_pages(cfg, path, pages, groups, tag=''):
    """{page: largest relative CombinedDPS difference} of a build file with several pages: each page made the active one
    in a copy, which PoB loads afresh; pages: {page number: the result the search saw for it}. tag: names the copy and
    the log, for several checks at once."""
    import engine as E
    xml = buildxml.load(path)
    out = {}
    tmp = os.path.join(cfg['work'], '_page_check%s.xml' % tag)
    with E.Worker(cfg, log_name='opt_check%s.log' % tag) as w:
        for n, final in sorted(pages.items()):
            buildxml.save(tmp, buildxml.select(xml, spec=n))
            reload = w.call('reload', path=tmp.replace('\\', '/'), groups=groups)
            out[n] = max(abs(x.get('CombinedDPS', 0) - y.get('CombinedDPS', 0)) / max(y.get('CombinedDPS', 1), 1)
                         for x, y in zip(final['groups'], reload['groups']))
    os.remove(tmp)
    return out


def check_many(cfg, tr, build, limits, groups, files, path, pages, workers=8, per_worker=3):
    """check_file for every (file, final) in files and check_pages for path's pages, at once: each file on a fresh
    worker of its own, as check_file does, and the pages `per_worker` to a fresh worker; at most `workers` workers at a
    time (run it after the search's pool is closed). Same answers as calling them one after the other.
    Returns ([(lint errors, largest difference)] in the order of files, {page: largest difference})."""
    items = sorted(pages.items())
    chunks = [dict(items[i:i + per_worker]) for i in range(0, len(items), per_worker)]
    jobs = [('pages', n, c) for n, c in enumerate(chunks)] + [('file', n, f) for n, f in enumerate(files)]

    def run(job):
        kind, n, x = job
        if kind == 'pages':
            return check_pages(cfg, path, x, groups, tag='_%d' % n)
        return check_file(cfg, tr, x[0], build, limits, groups, x[1], log_name='opt_check_file_%d.log' % n)

    with ThreadPoolExecutor(max(1, min(workers, len(jobs)))) as ex:
        res = list(ex.map(run, jobs))
    diff = {}
    for d in res[:len(chunks)]:
        diff.update(d)
    return res[len(chunks):], diff


def parse_seeds(text):
    """--seeds: '1' or '1,2,3' as a list of distinct positive seeds."""
    try:
        seeds = [int(x) for x in text.split(',')]
    except ValueError:
        raise SystemExit('--seeds: whole numbers separated by commas, e.g. 1,2,3')
    if len(set(seeds)) != len(seeds) or min(seeds) < 1:
        raise SystemExit('--seeds: distinct seeds of 1 or more')
    return seeds


def search_kw(algo, restarts, keystones, seeds):
    """The search's keyword arguments. Seed 1 alone passes none (the search's own default, as before --seeds); another
    seed alone is that seed; several seeds are search2's forks (v2 only: v1 has no restarts). skip_zero is v2's too."""
    kw = {'restarts': restarts, 'skip_zero': True} if algo == 'v2' else {}
    kw['keystones'] = keystones
    if seeds != [1]:
        if algo != 'v2':
            raise SystemExit('--seeds: v2 only')
        kw.update({'seed': seeds[0]} if len(seeds) == 1 else {'forks': seeds})
    return kw


def fork_report(srch):
    """With several seeds: the shared part, every branch and the seed kept (search2 keeps the first of the branches
    that are best, allowed ones first), or None."""
    if not getattr(srch, 'fork_log', None):
        return None
    kept = max(srch.fork_log, key=lambda b: (b['allowed'], b['final']))
    return {'seeds': list(srch.forks), 'prefix': srch.prefix, 'branches': srch.fork_log, 'chosen': kept['seed']}


def main():
    import engine as E
    from fidelity import dps_groups

    ap = argparse.ArgumentParser()
    ap.add_argument('build')
    ap.add_argument('--dps', required=True)
    ap.add_argument('--edits', type=int, default=10)
    ap.add_argument('--objective', default='sum', choices=('sum', 'orb'))
    ap.add_argument('--ehp-factor', type=float, default=1.0)
    ap.add_argument('--workers', type=int, default=8)
    ap.add_argument('--path-len', type=int, default=None, help='longest path to a target (default: v1 4, v2 7)')
    ap.add_argument('--ws-extra', default='', help='POOL:N[,POOL:N] extra points, e.g. 2:2')
    ap.add_argument('--out', default='bc_opt')
    ap.add_argument('--restarts', type=int, default=6, help='v2: restarts from the best tree shaken (0: none)')
    ap.add_argument('--seeds', default='1', help='v2: one seed, or several to keep the best of (e.g. 1,2,3)')
    ap.add_argument('--keystones', action='store_true',
                    help='let the search add and remove keystones (default: keep the build\'s keystones as they are)')
    ap.add_argument('--limits', default=None, help='a limits file (limits.py) in place of limits relative to the build')
    ap.add_argument('--model', default=None,
                    help='an uptime model file (uptime.py): the objective averaged over the time the enemy is shocked, '
                         'frozen, ... in place of the build\'s config')
    ap.add_argument('--algo', default='v2', choices=('v1', 'v2'), help='search version (default v2, search2.py)')
    a = ap.parse_args()
    seeds = parse_seeds(a.seeds)
    cfg = E.load_config()
    names = [x.strip() for x in a.dps.split(',')]
    xml = buildxml.load(a.build)
    spec = buildxml.active(xml, 'Tree', 'activeSpec') or 1
    st = buildxml.read_spec(xml, spec)
    t0 = time.time()
    with E.Pool(a.build, a.workers, cfg) as pool:
        s = pool.summary
        groups = dps_groups(s, names)
        tr = T.Tree(pool.workers[0].call('tree')['nodes'], s['startNode'], s['ascendStartNode'])
        lim = L.limits_of(tr, st['alloc'])
        pool_limits = {p: lim[p] for p in ('shared', 'ws1', 'ws2', 'ws3')}
        for part in filter(None, a.ws_extra.split(',')):
            k, n = part.split(':')
            key = 'shared' if k == '0' else 'ws%s' % k
            pool_limits[key] += int(n)
        cls = Search if a.algo == 'v1' else search2.Search2
        if a.path_len is None:
            a.path_len = 4 if a.algo == 'v1' else 7
        kw = search_kw(a.algo, a.restarts, a.keystones, seeds)
        srch = cls(pool, tr, st['alloc'], st['attrs'], groups, a.objective, a.ehp_factor, a.edits, a.path_len,
                   pool_limits, limits=O.Limits.load(a.limits, a.objective) if a.limits else None,
                   model=uptime.Model.load(a.model, groups, s) if a.model else None, **kw)
        print('base: %s %.0f, EHP %.0f; pinned %d (zero value %d); travel attribute %s; %d evals' % (
            a.objective, srch.base_value, srch.base['groups'][0]['TotalEHP'], len(srch.pinned), len(srch.zero),
            srch.travel_attr, srch.evals))
        alloc, attrs, steps = srch.run()
        final = srch.evaluate([(alloc, attrs)])[0]
        evals, seconds = srch.evals, time.time() - t0
        forks = fork_report(srch)
    out_xml = os.path.join(cfg['work'], '%s.xml' % a.out)
    buildxml.save(out_xml, buildxml.write_spec(xml, spec, alloc, attrs, title='poe2opt %s' % a.objective))
    errs, rel = check_file(cfg, tr, out_xml, a.build, dict(pool_limits, asc=lim['asc']), groups, final, ask=srch.ask)
    add, remove = T.diff(st['alloc'], st['attrs'], alloc, attrs)
    report = {
        'build': os.path.basename(a.build), 'algo': a.algo, 'objective': a.objective, 'edits_budget': a.edits,
        'ehp_factor': a.ehp_factor, 'pool_limits': pool_limits, 'evals': evals, 'seconds': round(seconds, 1),
        'base': {'value': srch.base_value, 'sum': O.value(srch.base, 'sum'),
                 'orb': O.value(srch.base, 'orb'), 'orbs': O.orbs_of(srch.base),
                 'groups': srch.base['groups']},
        'final': {'value': srch.value(final), 'sum': O.value(final, 'sum'),
                  'orb': O.value(final, 'orb'), 'orbs': O.orbs_of(final),
                  'groups': final['groups']},
        'edits': T.edits(st['alloc'], st['attrs'], alloc, attrs),
        'add': [[i, m, at, describe(tr, i)] for i, m, at in add],
        'remove': [[i, st['alloc'][i], describe(tr, i)] for i in remove],
        'steps': steps,
        'pinned_zero_value': [[i, describe(tr, i)] for i in sorted(srch.zero)],
        'pinned_parse_gap': [[i, describe(tr, i)] for i in sorted(srch.pinned - srch.zero)],
        'lint_errors': errs, 'reload_max_rel_diff': rel, 'file': out_xml,
    }
    if a.limits or a.model:
        report['limits'], report['model'], report['broken'] = a.limits, a.model, srch.limits.broken(final)
    if srch.uptime:
        cy = O.cycle(final) if a.objective == 'orb' else None
        report['shares'], report['off'] = uptime.shares(final, cy), uptime.check(final, cy)
        if uptime.upkeep(final):
            report['upkeep'] = uptime.upkeep(final)
        for x in report['off']:
            print('uptime model: %s' % x)
    if seeds != [1]:
        report['seeds'] = seeds
    if forks:
        report['forks'] = forks
        print('seeds %s: shared part %d evals; %s; kept seed %d' % (
            ','.join(map(str, seeds)), forks['prefix']['evals'],
            ', '.join('seed %d %+.2f%%%s %d evals' % (b['seed'], (b['final'] / srch.base_value - 1) * 100,
                                                      '' if b['allowed'] else ' (breaks a constraint)', b['evals'])
                      for b in forks['branches']), forks['chosen']))
    with open(os.path.join(cfg['work'], '%s.json' % a.out), 'w', encoding='utf-8') as f:
        json.dump(report, f, indent=1, ensure_ascii=False)
    print('final: %s %.0f (%+.2f%%); sum %.0f -> %.0f; orb %.0f -> %.0f; EHP %.0f -> %.0f; edits %d; '
          'lint errors %d; reload diff %.5f%%; %d evals in %.0fs' % (
              a.objective, report['final']['value'], (report['final']['value'] / srch.base_value - 1) * 100,
              report['base']['sum'], report['final']['sum'], report['base']['orb'], report['final']['orb'],
              srch.base['groups'][0]['TotalEHP'], final['groups'][0]['TotalEHP'], report['edits'], len(errs),
              rel * 100, evals, seconds))


if __name__ == '__main__':
    main()
