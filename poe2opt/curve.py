"""DPS-EHP trade-off: the same tree search under several EHP floors, so the user sees what giving up some EHP buys.

usage: python poe2opt/curve.py BUILD.xml --dps "Spark,Orb of Storms" [--objective orb] [--ws-extra 2:2]
                               [--floors 1,0.95,0.9,0.85] [--edits 10] [--restarts 6] [--workers 8] [--keystones]
                               [--out NAME]

The floors run from the highest down, on one worker pool with one evaluation cache (an evaluation does not depend on
the floor). A tree allowed under a floor is allowed under every lower one, so each search starts from the tree the
one before it found; the edit budget always counts from the build. Every tree is linted and reloaded like optimize.py
does. Output in the work folder: NAME.json, NAME_<floor>.xml per tree, and NAME.xml, the build with one page per tree
added after its last page (titles say the floor, the objective's and EHP's change).
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import buildxml  # noqa: E402
import engine as E  # noqa: E402
import lint as L  # noqa: E402
import objective as O  # noqa: E402
import search2  # noqa: E402
import tree as T  # noqa: E402
from fidelity import dps_groups  # noqa: E402
from optimize import check_file, check_pages, describe  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('build')
    ap.add_argument('--dps', required=True, help='DPS groups by skill name, main skill first')
    ap.add_argument('--objective', default='sum', choices=('sum', 'main', 'orb'))
    ap.add_argument('--floors', default='1,0.95,0.9,0.85', help="EHP floors as fractions of the build's EHP")
    ap.add_argument('--edits', type=int, default=10)
    ap.add_argument('--restarts', type=int, default=6)
    ap.add_argument('--path-len', type=int, default=7)
    ap.add_argument('--ws-extra', default='', help='extra points per pool, e.g. 2:2')
    ap.add_argument('--keystones', action='store_true', help='let the search add and remove keystones')
    ap.add_argument('--workers', type=int, default=8)
    ap.add_argument('--out', default='curve')
    a = ap.parse_args()
    cfg = E.load_config()
    names = [x.strip() for x in a.dps.split(',')]
    xml = buildxml.load(a.build)
    spec = buildxml.active(xml, 'Tree', 'activeSpec') or 1
    st = buildxml.read_spec(xml, spec)
    floors = sorted({float(x) for x in a.floors.split(',')}, reverse=True)
    t0 = time.time()
    rows = []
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
        prev = None
        base = None
        for f in floors:
            t = time.time()
            srch = search2.Search2(pool, tr, st['alloc'], st['attrs'], groups, a.objective, f, a.edits, a.path_len,
                                   pool_limits, log=lambda *_: None, start=prev,
                                   budget_from=(st['alloc'], st['attrs']), restarts=a.restarts,
                                   keystones=a.keystones, cache=cache)
            base = srch.base
            alloc, attrs, steps = srch.run()
            final = srch.evaluate([(alloc, attrs)])[0]
            prev = (alloc, attrs)
            add, remove = T.diff(st['alloc'], st['attrs'], alloc, attrs)
            g = final['groups'][0]
            rows.append({
                'floor': f, 'value': srch.value(final), 'ehp': g.get('TotalEHP', 0),
                'sum': O.value(final, 'sum'), 'orb': O.value(final, 'orb'),
                'life': g.get('Life', 0), 'es': g.get('EnergyShield', 0), 'mana': g.get('Mana', 0),
                'edits': srch.edits(alloc, attrs), 'evals': srch.evals, 'seconds': round(time.time() - t, 1),
                'add': [[i, m, at, describe(tr, i)] for i, m, at in add],
                'remove': [[i, st['alloc'][i], describe(tr, i)] for i in remove],
                'alloc': alloc, 'attrs': attrs, 'final': final})
            print('EHP >= %3.0f%%: %s %.0f (%+.2f%%), EHP %.0f (%+.2f%%), edits %d, %d evals, %.1fs' % (
                f * 100, a.objective, rows[-1]['value'], (rows[-1]['value'] / srch.base_value - 1) * 100,
                rows[-1]['ehp'], (rows[-1]['ehp'] / base['groups'][0]['TotalEHP'] - 1) * 100, rows[-1]['edits'],
                srch.evals, rows[-1]['seconds']))
        base_value, base_ehp = srch.base_value, base['groups'][0]['TotalEHP']
    search_seconds = time.time() - t0

    # checks, and one page per tree for the user
    out = xml
    for r in rows:
        tag = '%d' % round(r['floor'] * 100)
        path = os.path.join(cfg['work'], '%s_%s.xml' % (a.out, tag))
        buildxml.save(path, buildxml.write_spec(xml, spec, r['alloc'], r['attrs'],
                                                title='poe2opt EHP floor %s%%' % tag))
        r['lint_errors'], r['reload_max_rel_diff'] = check_file(
            cfg, tr, path, a.build, dict(pool_limits, asc=lim['asc']), groups, r['final'])
        title = 'poe2opt EHP floor %s%%: %s %+.1f%%, EHP %+.1f%%' % (
            tag, a.objective, (r['value'] / base_value - 1) * 100, (r['ehp'] / base_ehp - 1) * 100)
        out, r['page'] = buildxml.add_spec(out, spec, r['alloc'], r['attrs'], title)
    out_xml = os.path.join(cfg['work'], '%s.xml' % a.out)
    buildxml.save(out_xml, out)
    paged = [r for r in rows if 'page' in r]
    page_diff = check_pages(cfg, out_xml, {r['page']: r['final'] for r in paged}, groups)
    for r in paged:
        r['page_reload_diff'] = page_diff[r['page']]

    pts = [(base_value, base_ehp)] + [(r['value'], r['ehp']) for r in rows]
    dom = O.dominated(pts)
    print('\n%-10s %10s %8s %8s %8s %6s %5s %5s  %s' % ('floor', a.objective, 'change', 'EHP', 'change', 'edits',
                                                         'lint', 'page', ''))
    print('%-10s %10.0f %8s %8.0f %8s %6s %5s %5d  %s' % ('build', base_value, '', base_ehp, '', '', '', spec,
                                                          'dominated' if 0 in dom else ''))
    for n, r in enumerate(rows, 1):
        print('%-10s %10.0f %+7.2f%% %8.0f %+7.2f%% %6d %5d %5d  %s' % (
            'EHP>=%d%%' % round(r['floor'] * 100), r['value'], (r['value'] / base_value - 1) * 100, r['ehp'],
            (r['ehp'] / base_ehp - 1) * 100, r['edits'], len(r['lint_errors']), r['page'],
            'dominated' if n in dom else ''))
    print('search %.0fs; file %s; every page reloaded, largest difference %.2g' % (
        search_seconds, out_xml, max(page_diff.values(), default=0)))
    for r in rows:
        r.pop('final')
        r['alloc'] = sorted(r['alloc'].items())
        r['attrs'] = sorted(r['attrs'].items())
    with open(os.path.join(cfg['work'], '%s.json' % a.out), 'w', encoding='utf-8') as fh:
        json.dump({'build': os.path.basename(a.build), 'objective': a.objective, 'edits_budget': a.edits,
                   'pool_limits': pool_limits, 'base': {'value': base_value, 'ehp': base_ehp, 'page': spec},
                   'search_seconds': round(search_seconds, 1), 'rows': rows,
                   'dominated': sorted(dom)}, fh, indent=1, ensure_ascii=False)


if __name__ == '__main__':
    main()
