"""Improve a build's passive tree within a budget of refunded points, measured by PoB2.

usage: python poe2opt/optimize.py BUILD.xml --dps "Spark,Orb of Storms" [--edits 10] [--objective sum|orb]
                                  [--ehp-factor 1.0] [--workers 8] [--path-len N] [--ws-extra 2:2] [--out NAME]
                                  [--algo v2|v1] [--restarts 6] [--keystones]

Each pool keeps its size (shared points, weapon set I points, weapon set II points; --ws-extra 2:2 gives pool 2 two
more points). Ascendancy nodes stay as they are. Nodes PoB cannot fully parse, and allocated leaves PoB gives no value
at all, are pinned: the optimizer never removes them, because their worth is outside what PoB measures.

The search itself is search2.py (v2, the default: single-node effects added up, PoB checks the best estimates,
repairs for moves that miss a constraint) or search.py (v1: every move evaluated by PoB). Constraints are
objective.Limits, measured against the loaded build.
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
import engine as E  # noqa: E402
import lint as L  # noqa: E402
import objective as O  # noqa: E402
import search2  # noqa: E402
import tree as T  # noqa: E402
from fidelity import dps_groups  # noqa: E402
from search import Search  # noqa: E402


def describe(tr, i):
    n = tr.nodes[i]
    return '%s %s' % (n.get('dn'), ('[' + '; '.join(n.get('sd') or []) + ']') if n.get('type') != 'Notable' else '')


def check_file(cfg, tr, path, build, limits, groups, final, log_name='opt_check.log', full=False):
    """(lint errors, largest relative CombinedDPS difference) of a written build file: lint against the build it came
    from, and PoB loading it afresh must give the numbers the search saw (final). full: the reload's result too, as a
    third item (to compare every field, gems.max_rel_diff)."""
    with E.Worker(cfg, log_name=log_name) as w:
        found, _ = L.lint_file(w, tr, path, build, limits=limits)
        reload = w.call('reload', path=path.replace('\\', '/'), groups=groups)
    errs = [f for f in found if f[0] == L.ERROR]
    rel = max(abs(x.get('CombinedDPS', 0) - y.get('CombinedDPS', 0)) / max(y.get('CombinedDPS', 1), 1)
              for x, y in zip(final['groups'], reload['groups']))
    return (errs, rel, reload) if full else (errs, rel)


def check_pages(cfg, path, pages, groups, tag=''):
    """{page: largest relative CombinedDPS difference} of a build file with several pages: each page made the active one
    in a copy, which PoB loads afresh; pages: {page number: the result the search saw for it}. tag: names the copy and
    the log, for several checks at once."""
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


def main():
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
    ap.add_argument('--keystones', action='store_true',
                    help='let the search add and remove keystones (default: keep the build\'s keystones as they are)')
    ap.add_argument('--algo', default='v2', choices=('v1', 'v2'), help='search version (default v2, search2.py)')
    a = ap.parse_args()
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
        kw = {'restarts': a.restarts} if a.algo == 'v2' else {}
        kw['keystones'] = a.keystones
        srch = cls(pool, tr, st['alloc'], st['attrs'], groups, a.objective, a.ehp_factor, a.edits, a.path_len,
                   pool_limits, **kw)
        print('base: %s %.0f, EHP %.0f; pinned %d (zero value %d); travel attribute %s; %d evals' % (
            a.objective, srch.base_value, srch.base['groups'][0]['TotalEHP'], len(srch.pinned), len(srch.zero),
            srch.travel_attr, srch.evals))
        alloc, attrs, steps = srch.run()
        final = srch.evaluate([(alloc, attrs)])[0]
        evals, seconds = srch.evals, time.time() - t0
    out_xml = os.path.join(cfg['work'], '%s.xml' % a.out)
    buildxml.save(out_xml, buildxml.write_spec(xml, spec, alloc, attrs, title='poe2opt %s' % a.objective))
    errs, rel = check_file(cfg, tr, out_xml, a.build, dict(pool_limits, asc=lim['asc']), groups, final)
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
