"""Edit budget ladder: the tree search with more and more edits allowed (gear and gems as the build has them).

usage: python poe2opt/budget.py BUILD.xml --dps "Spark,Orb of Storms" [--objective orb] [--ws-extra 2:2]
                                [--budgets 10,20,30,all] [--restarts 6] [--path-len 7] [--best VALUE]
                                [--workers 8] [--out NAME]

Each budget's search starts from the last one's tree, its restarts shaking it by more changes the larger the budget, (which it may keep: the value cannot go down) and counts edits from
the build; `all` is no limit, the whole tree within the build's points. One evaluation cache for all of them. --scratch adds a last row: the search
with no limit from the build's skeleton (its start nodes, ascendancy and pinned nodes: keystones, parse gaps, and what
connects them), which misses the constraints, so the search first walks back to them.
Besides the objective and the constraints, the table shows the fields no objective or constraint reads (chaos
resistance, stun and ailment threshold, movement speed, avoidance...): what the search is free to give up, for the user
to judge. --best: a value known reachable (with how many edits): the table says which budgets reach it.
Output in the work folder: NAME.json, NAME_<budget>.xml per tree (linted, reloaded), NAME.xml with one page per tree.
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

UNLIMITED = 10 ** 6
# (label, worker field): read by no objective or constraint
WATCH = (('Life', 'Life'), ('ES', 'EnergyShield'), ('Mana', 'Mana'), ('Chaos res', 'ChaosResist'),
         ('Armour', 'Armour'), ('Evasion', 'Evasion'), ('Stun thr', 'StunThreshold'),
         ('Ailment thr', 'AilmentThreshold'), ('Move %', 'EffectiveMovementSpeedMod'), ('Block', 'BlockChance'),
         ('Evade', 'EvadeChance'), ('Deflect', 'DeflectChance'))


def watched(res):
    g = res['groups'][0]
    return {f: g.get(f) or 0 for _, f in WATCH}


def skeleton(tr, alloc, attrs, keep):
    """The build without every node it can lose one at a time but its start nodes, ascendancy and keep."""
    sk = dict(alloc)
    while True:
        rem = [i for i in tr.removable(sk) if i not in keep and not tr.is_asc(i) and not tr.is_start(i)]
        if not rem:
            return sk, {i: x for i, x in attrs.items() if i in sk}
        del sk[rem[0]]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('build')
    ap.add_argument('--dps', required=True, help='DPS groups by skill name, main skill first')
    ap.add_argument('--objective', default='sum', choices=('sum', 'main', 'orb'))
    ap.add_argument('--budgets', default='10,20,30,all', help="edit budgets from the build ('all': no limit)")
    ap.add_argument('--ehp-factor', type=float, default=1.0)
    ap.add_argument('--restarts', type=int, default=6)
    ap.add_argument('--path-len', type=int, default=7)
    ap.add_argument('--ws-extra', default='', help='extra points per pool, e.g. 2:2')
    ap.add_argument('--best', type=float, default=None, help='a value known reachable')
    ap.add_argument('--scratch', action='store_true', help='also grow the tree from the build\'s skeleton')
    ap.add_argument('--workers', type=int, default=8)
    ap.add_argument('--limits', default=None, help='a limits file (limits.py) in place of the build\'s own')
    ap.add_argument('--out', default='budget')
    a = ap.parse_args()
    cfg = E.load_config()
    names = [x.strip() for x in a.dps.split(',')]
    budgets = [UNLIMITED if x.strip() == 'all' else int(x) for x in a.budgets.split(',')]
    xml = buildxml.load(a.build)
    spec = buildxml.active(xml, 'Tree', 'activeSpec') or 1
    st = buildxml.read_spec(xml, spec)
    base_tree = (st['alloc'], st['attrs'])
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
        runs = [(str(b) if b != UNLIMITED else 'all', b) for b in sorted(budgets)]
        if a.scratch:
            runs.append(('scratch', UNLIMITED))
        for n, (label, b) in enumerate(runs):
            t = time.time()
            # restarts shake the tree as far as the budget allows (3-6 changes at 10 edits), each rung its own seed
            far = min(b, 40)
            shake = (max(3, far * 3 // 10), max(6, far * 6 // 10))
            if label == 'scratch':
                prev = skeleton(tr, st['alloc'], st['attrs'], srch.pinned)
                print('skeleton: %d nodes (the build %d)' % (len(prev[0]), len(st['alloc'])), flush=True)
            srch = search2.Search2(pool, tr, st['alloc'], st['attrs'], groups, a.objective, a.ehp_factor, b,
                                   a.path_len, pool_limits, log=lambda *_: None, start=prev, budget_from=base_tree,
                                   restarts=a.restarts, shake=shake, seed=n + 1, cache=cache,
                                   limits=O.Limits.load(a.limits, a.objective) if a.limits else None)
            alloc, attrs, steps = srch.run()
            final = srch.evaluate([(alloc, attrs)])[0]
            prev = (alloc, attrs)
            add, remove = T.diff(st['alloc'], st['attrs'], alloc, attrs)
            rows.append({
                'budget': label, 'value': srch.value(final), 'ehp': final['groups'][0].get('TotalEHP', 0),
                'watched': watched(final), 'edits': srch.edits(alloc, attrs), 'evals': srch.evals,
                'seconds': round(time.time() - t, 1),
                'add': [[i, m, at, describe(tr, i)] for i, m, at in add],
                'remove': [[i, st['alloc'][i], describe(tr, i)] for i in remove],
                'alloc': alloc, 'attrs': attrs, 'final': final})
            r = rows[-1]
            r['allowed'] = not srch.limits.broken(final)
            r['shake'], r['seed'], r['counts'] = shake, n + 1, tr.counts(alloc)
            print('edits <= %-4s %s %.0f (%+.2f%%), EHP %+.2f%%, edits %d, %d evals, %.1fs' % (
                label, a.objective, r['value'], (r['value'] / srch.base_value - 1) * 100,
                (r['ehp'] / srch.base['groups'][0]['TotalEHP'] - 1) * 100, r['edits'], srch.evals, r['seconds']),
                flush=True)
        base_value, base_ehp, base_w = srch.base_value, srch.base['groups'][0]['TotalEHP'], watched(srch.base)
    search_seconds = time.time() - t0

    out = xml
    for r in rows:
        path = os.path.join(cfg['work'], '%s_%s.xml' % (a.out, r['budget']))
        buildxml.save(path, buildxml.write_spec(xml, spec, r['alloc'], r['attrs'],
                                                title='poe2opt edits %s' % r['budget']))
        r['lint_errors'], r['reload_max_rel_diff'] = check_file(
            cfg, tr, path, a.build, dict(pool_limits, asc=lim['asc']), groups, r['final'])
        title = 'poe2opt edits up to %s: %s %+.1f%%, EHP %+.1f%%' % (
            r['budget'], a.objective, (r['value'] / base_value - 1) * 100, (r['ehp'] / base_ehp - 1) * 100)
        out, r['page'] = buildxml.add_spec(out, spec, r['alloc'], r['attrs'], title)
    out_xml = os.path.join(cfg['work'], '%s.xml' % a.out)
    buildxml.save(out_xml, out)
    page_diff = check_pages(cfg, out_xml, {r['page']: r['final'] for r in rows}, groups)
    for r in rows:
        r['page_reload_diff'] = page_diff[r['page']]

    head = ['budget', a.objective, 'change', 'EHP', 'edits', 'lint', 'page'] + [lb for lb, _ in WATCH]
    for r in rows:
        if not r['allowed']:
            print('%s: MISSES the constraints' % r['budget'])
    print('\n' + ' | '.join(head))
    print(' | '.join(['build', '%.0f' % base_value, '', '%.0f' % base_ehp, '', '', str(spec)] +
                     ['%.4g' % base_w[f] for _, f in WATCH]))
    for r in rows:
        print(' | '.join([r['budget'], '%.0f' % r['value'], '%+.2f%%' % ((r['value'] / base_value - 1) * 100),
                          '%+.2f%%' % ((r['ehp'] / base_ehp - 1) * 100), str(r['edits']), str(len(r['lint_errors'])),
                          str(r['page'])] +
                         ['%+.4g' % (r['watched'][f] - base_w[f]) if r['watched'][f] != base_w[f] else '='
                          for _, f in WATCH]))
    if a.best is not None:
        print('known reachable %.0f: reached with budget %s' % (
            a.best, ', '.join(r['budget'] for r in rows if r['value'] >= a.best - 0.5) or 'none'))
    print('search %.0fs; file %s; every page reloaded, largest difference %.2g' % (
        search_seconds, out_xml, max(page_diff.values(), default=0)))
    for r in rows:
        r.pop('final')
        r['alloc'] = sorted(r['alloc'].items())
        r['attrs'] = sorted(r['attrs'].items())
    with open(os.path.join(cfg['work'], '%s.json' % a.out), 'w', encoding='utf-8') as fh:
        json.dump({'build': os.path.basename(a.build), 'objective': a.objective, 'pool_limits': pool_limits,
                   'base': {'value': base_value, 'ehp': base_ehp, 'watched': base_w, 'page': spec},
                   'search_seconds': round(search_seconds, 1), 'rows': rows}, fh, indent=1, ensure_ascii=False)


if __name__ == '__main__':
    main()
