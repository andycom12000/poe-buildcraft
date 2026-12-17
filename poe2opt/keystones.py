"""Keystone scenarios, the search's outer loop: the tree search once per keystone set near the build, side by side.

usage: python poe2opt/keystones.py BUILD.xml --dps "Spark,Orb of Storms" [--objective orb] [--ws-extra 2:2]
                                   [--reach 10] [--edits 10] [--restarts 6] [--ehp-factor 1.0] [--lock NAME,NAME]
                                   [--workers 8] [--jobs 3] [--out NAME]

Scenarios:
  keep      the build's keystones as they are (the same as optimize.py)
  -NAME     one of the build's keystones removed (not one PoB does not fully parse, nor one in --lock)
  +NAME     one keystone within --reach new nodes added: the build plus the shortest path to it, the points over the
            shared pool's limit given back by the refund the search uses (the least valuable removable nodes)
Each scenario searches with exactly its keystones (the others may not be taken) and gets --edits more edits than its
start costs, so scenarios compare on the same freedom. A start may miss the constraints (Eldritch Battery doubles mana
costs): the search then looks for an allowed tree first; a scenario that finds none says so.
--jobs scenarios run at once, on threads sharing the worker pool, so one scenario's Python work overlaps another's
evaluations; a scenario's result does not depend on it (only its evaluation count can: the shared cache may hold an
evaluation another scenario made first). The written files are checked afterwards on up to --workers fresh workers.

Nothing here picks a keystone: some of a keystone's costs are outside what PoB measures (Chaos Inoculation's chaos
immunity is not in TotalEHP; Zealot's Oath stops Energy Shield recharge, which TotalEHP does not count), so the table
lists each keystone's own text for the user to judge. Output in the work folder: NAME.json, NAME_<scenario>.xml per
allowed result (linted, reloaded), and NAME.xml with one page per allowed result.
"""
import argparse
import copy
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import buildxml  # noqa: E402
import engine as E  # noqa: E402
import lint as L  # noqa: E402
import search2  # noqa: E402
import tree as T  # noqa: E402
from fidelity import dps_groups  # noqa: E402
from optimize import check_many, describe  # noqa: E402


def slug(name):
    return re.sub(r'[^A-Za-z0-9]+', '_', name).strip('_')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('build')
    ap.add_argument('--dps', required=True, help='DPS groups by skill name, main skill first')
    ap.add_argument('--objective', default='sum', choices=('sum', 'main', 'orb'))
    ap.add_argument('--reach', type=int, default=10, help='keystones at most this many new nodes away')
    ap.add_argument('--edits', type=int, default=10, help='edits on top of what reaching the scenario costs')
    ap.add_argument('--restarts', type=int, default=6)
    ap.add_argument('--path-len', type=int, default=7)
    ap.add_argument('--ehp-factor', type=float, default=1.0)
    ap.add_argument('--ws-extra', default='', help='extra points per pool, e.g. 2:2')
    ap.add_argument('--lock', default='', help='keystones (names) the scenarios leave as the build has them')
    ap.add_argument('--workers', type=int, default=8)
    ap.add_argument('--jobs', type=int, default=3,
                    help='scenarios searched at once on the worker pool (threads; the results are the same)')
    ap.add_argument('--out', default='keystones')
    a = ap.parse_args()
    cfg = E.load_config()
    names = [x.strip() for x in a.dps.split(',')]
    locked_names = {x.strip() for x in a.lock.split(',') if x.strip()}
    xml = buildxml.load(a.build)
    spec = buildxml.active(xml, 'Tree', 'activeSpec') or 1
    st = buildxml.read_spec(xml, spec)
    base = (st['alloc'], st['attrs'])
    t0 = time.time()
    rows, skipped = [], []
    with E.Pool(a.build, a.workers, cfg) as pool:
        s = pool.summary
        groups = dps_groups(s, names)
        tr = T.Tree(pool.workers[0].call('tree')['nodes'], s['startNode'], s['ascendStartNode'])
        lim = L.limits_of(tr, st['alloc'])
        pool_limits = {p: lim[p] for p in ('shared', 'ws1', 'ws2', 'ws3')}
        for part in filter(None, a.ws_extra.split(',')):
            k, n = part.split(':')
            pool_limits['shared' if k == '0' else 'ws%s' % k] += int(n)
        cache = {}

        def make(tree, keys, start, extra):
            return search2.Search2(pool, tree, st['alloc'], st['attrs'], groups, a.objective, a.ehp_factor,
                                   a.edits + extra, a.path_len, pool_limits, log=lambda *_: None, start=start,
                                   budget_from=base, restarts=a.restarts, keystones=frozenset(keys), cache=cache)

        ks = {i for i, n in tr.nodes.items() if n.get('type') == 'Keystone'}
        have = ks & set(st['alloc'])
        # node values at the build, for the refunds that make room for a keystone's path
        probe = make(tr, have, None, 0)
        cur = probe.evaluate([base])[0]
        probe.refresh(st['alloc'], st['attrs'], cur, full=True)
        base_value, base_ehp = probe.base_value, probe.base['groups'][0]['TotalEHP']

        scenarios = [('keep', 'keep', set(have), None)]
        for k in sorted(have, key=lambda i: tr.nodes[i]['dn']):
            name = tr.nodes[k]['dn']
            if name in locked_names:
                skipped.append((name, 'locked (--lock)'))
            elif tr.nodes[k].get('unknown') or k in probe.zero or k not in tr.removable(st['alloc']):
                why = ('PoB does not fully parse it' if tr.nodes[k].get('unknown') else
                       'not a leaf' if k not in tr.removable(st['alloc']) else 'PoB gives it no value')
                skipped.append((name, 'kept: ' + why))
            else:
                a2 = {i: m for i, m in st['alloc'].items() if i != k}
                scenarios.append(('-' + name, name, have - {k}, (a2, {i: x for i, x in st['attrs'].items()
                                                                      if i in a2})))
        blocked, tr.blocked = tr.blocked, set()     # the probe blocks the keystones the build lacks
        near = tr.paths_from(st['alloc'], 0, a.reach)
        tr.blocked = blocked
        for k in sorted(ks - have, key=lambda i: (len(near.get(i, ())) or 99, tr.nodes[i]['dn'])):
            name = tr.nodes[k]['dn']
            if k not in near:
                continue
            if tr.nodes[k].get('unknown'):
                skipped.append((name, 'not tried: PoB does not fully parse it'))
                continue
            path = near[k]
            a2 = dict(st['alloc'])
            for v in path:
                a2[v] = 0
            at2 = dict(st['attrs'])
            at2.update({v: probe.travel_attr for v in path if tr.nodes[v].get('attr')})
            over = max(0, tr.counts(a2)['shared'] - pool_limits['shared'])
            if over:
                rf = probe.refund(a2, at2, 0, over, set(path), 0.0, probe.zero_vec, base_value)
                if not rf:
                    skipped.append((name, 'not tried: no room for its path'))
                    continue
                a2 = rf[0]
            scenarios.append(('+' + name, name, have | {k}, (a2, {i: x for i, x in at2.items() if i in a2})))

        def scenario(label, name, keys, start):
            t = time.time()
            extra = probe.edits(*start) if start else 0
            # each search on its own copy of the tree: a search sets the keystones it may not take (tree.blocked)
            srch = make(copy.copy(tr), keys, start, extra)
            alloc, attrs, steps = srch.run()
            final = srch.evaluate([(alloc, attrs)])[0]
            broken = srch.limits.broken(final)
            k = next((i for i in ks if tr.nodes[i]['dn'] == name), None)
            if ks & set(alloc) != keys:
                raise RuntimeError('%s: the tree holds keystones %s' % (
                    label, sorted(tr.nodes[i]['dn'] for i in ks & set(alloc))))
            add, remove = T.diff(st['alloc'], st['attrs'], alloc, attrs)
            return {
                'scenario': label, 'keystone': name if label != 'keep' else None,
                'text': list(tr.nodes[k].get('sd') or []) if k is not None and label != 'keep' else [],
                'start_edits': extra, 'value': srch.value(final), 'ehp': final['groups'][0].get('TotalEHP', 0),
                'allowed': not broken, 'broken': broken, 'edits': srch.edits(alloc, attrs),
                'evals': srch.evals, 'seconds': round(time.time() - t, 1),
                'add': [[i, m, at, describe(tr, i)] for i, m, at in add],
                'remove': [[i, st['alloc'][i], describe(tr, i)] for i in remove],
                'alloc': alloc, 'attrs': attrs, 'final': final}

        # --jobs scenarios at once, on threads sharing the pool: while one works out its moves in Python, the
        # workers evaluate another's. A search's result does not depend on what else runs (evaluations are cached,
        # not changed); rows stay in scenario order.
        with ThreadPoolExecutor(max(1, a.jobs)) as ex:
            for r in ex.map(lambda s: scenario(*s), scenarios):
                rows.append(r)
                print('%-28s %s %.0f (%+.2f%%), EHP %+.2f%%, edits %d (start %d)%s, %.1fs' % (
                    r['scenario'], a.objective, r['value'], (r['value'] / base_value - 1) * 100,
                    (r['ehp'] / base_ehp - 1) * 100, r['edits'], r['start_edits'],
                    '' if r['allowed'] else ', MISSES ' + ','.join(r['broken']), r['seconds']), flush=True)
    search_seconds = time.time() - t0

    rows.sort(key=lambda r: (not r['allowed'], -r['value']))
    out = xml
    files = []
    for r in rows:
        if not r['allowed']:
            continue
        path = os.path.join(cfg['work'], '%s_%s.xml' % (a.out, slug(r['scenario'].replace('-', 'minus ')
                                                                     .replace('+', 'plus '))))
        buildxml.save(path, buildxml.write_spec(xml, spec, r['alloc'], r['attrs'],
                                                title='poe2opt keystones %s' % r['scenario']))
        files.append((r, path))
        r['lint_errors'] = r['reload_max_rel_diff'] = None      # filled in by the checks below
        title = 'poe2opt keystones %s: %s %+.1f%%, EHP %+.1f%%' % (
            r['scenario'], a.objective, (r['value'] / base_value - 1) * 100, (r['ehp'] / base_ehp - 1) * 100)
        out, r['page'] = buildxml.add_spec(out, spec, r['alloc'], r['attrs'], title)
    out_xml = os.path.join(cfg['work'], '%s.xml' % a.out)
    buildxml.save(out_xml, out)
    paged = [r for r in rows if 'page' in r]
    checked, page_diff = check_many(cfg, tr, a.build, dict(pool_limits, asc=lim['asc']), groups,
                                    [(p, r['final']) for r, p in files], out_xml,
                                    {r['page']: r['final'] for r in paged}, a.workers)
    for (r, _), (errs, rel) in zip(files, checked):
        r['lint_errors'], r['reload_max_rel_diff'] = errs, rel
    for r in paged:
        r['page_reload_diff'] = page_diff[r['page']]

    print('\n%-28s %10s %8s %8s %6s %5s %5s  %s' % ('scenario', a.objective, 'change', 'EHP', 'edits', 'lint', 'page',
                                                   'keystone text'))
    for r in rows:
        print('%-28s %10.0f %+7.2f%% %+7.2f%% %6d %5s %5s  %s' % (
            r['scenario'], r['value'], (r['value'] / base_value - 1) * 100, (r['ehp'] / base_ehp - 1) * 100,
            r['edits'], len(r.get('lint_errors', [])) if r['allowed'] else '-', r.get('page', '-'),
            ('' if r['allowed'] else '[misses %s] ' % ','.join(r['broken'])) + '; '.join(r['text'])[:90]))
    for name, why in skipped:
        print('%-28s %s' % (name, why))
    print('search %.0fs; file %s; every page reloaded, largest difference %.2g' % (
        search_seconds, out_xml, max(page_diff.values(), default=0)))
    for r in rows:
        r.pop('final')
        r['alloc'] = sorted(r['alloc'].items())
        r['attrs'] = sorted(r['attrs'].items())
    with open(os.path.join(cfg['work'], '%s.json' % a.out), 'w', encoding='utf-8') as fh:
        json.dump({'build': os.path.basename(a.build), 'objective': a.objective, 'edits': a.edits,
                   'reach': a.reach, 'pool_limits': pool_limits,
                   'base': {'value': base_value, 'ehp': base_ehp, 'page': spec},
                   'search_seconds': round(search_seconds, 1), 'rows': rows, 'skipped': skipped},
                  fh, indent=1, ensure_ascii=False)


if __name__ == '__main__':
    main()
