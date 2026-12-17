"""Top-down search: a value map of the whole tree picks far targets, the tree moves there, the local search refines.

usage: python poe2opt/topdown.py BUILD.xml --dps "Spark,Orb of Storms" [--objective orb] [--ws-extra 2:2]
                                 [--edits all] [--far 25] [--targets 4] [--verify 12] [--rounds 8] [--restarts 6]
                                 [--baseline] [--workers 4] [--out NAME]

The local search (search2) sees paths of up to --path-len new nodes: a notable 10 or 15 points away is never
proposed, however much it is worth. Here, after the first local search:
  1. value map: for every notable --far new nodes away at most and beyond the local search's reach, PoB evaluates the
     tree with the shortest path to it added (one evaluation each; PoB values a path like the tree tooltip does);
  2. each target's estimate: what its path is worth (objective, constraints marked down) less what giving back as many
     points costs (the search's refund for that many points);
  3. the --verify best estimates are made (path added, the cheapest points given back, the path kept) and evaluated,
     whatever their sign (an estimate leaves out what the local search then adds around the target); the --targets
     best start a local search each; the best that ends above the tree is taken;
  4. repeat from the new tree until no target gains (--rounds at most); then the random restarts of search2.
--baseline also runs search2 alone with the same budget, shakes and seed, for comparison; every run has its own
evaluation cache, so evaluations and seconds compare too. --scratch starts every run from the build's skeleton.
Gear, gems and keystones as the build has them. Output in the work folder: NAME.json (the moves taken), NAME_<run>.xml
per tree (linted, reloaded), NAME.xml with one page per tree.
"""
import argparse
import functools
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import objective as O  # noqa: E402
import search2  # noqa: E402

TARGET_TYPES = ('Notable',)
UNLIMITED = 10 ** 6


class TopDown(search2.Search2):
    def __init__(self, *args, far=25, targets=4, verify=12, rounds=8, **kw):
        super().__init__(*args, **kw)
        self.far, self.n_targets, self.n_verify, self.max_rounds = far, targets, verify, rounds
        self.maps = []      # per round: what the value map found

    # ---- the value map ------------------------------------------------------------------------------------------
    def cost_curve(self, alloc, attrs, cur, most):
        """[score lost by giving back d points of the shared pool, d = 0..most]: the search's refund for each d (it
        takes whole twigs, a notable with the small nodes leading to it, which cost less per point than leaves)."""
        cv, vec = self.value(cur), O.con_vector(cur, self.kind)
        here = self.score(0.0, vec, cv)
        out = [0.0]
        for d in range(1, most + 1):
            rf = self.refund(dict(alloc), dict(attrs), 0, d, set(), 0.0, vec, cv)
            if not rf:
                break
            out.append(here - self.score(rf[2], rf[3], cv))
        return out

    def value_map(self, alloc, attrs, cur):
        """[(estimate, target, path, PoB result of the tree with the path)], best first: notables beyond the local
        search's reach, within self.far."""
        tr = self.tr
        cv, cvec = self.value(cur), O.con_vector(cur, self.kind)
        here = self.score(0.0, cvec, cv)
        paths = {t: p for t, p in tr.paths_from(alloc, 0, self.far).items()
                 if tr.nodes[t].get('type') in TARGET_TYPES and len(p) > self.path_len}
        states = []
        for t, p in paths.items():
            a = dict(alloc)
            at = dict(attrs)
            for v in p:
                a[v] = 0
                if tr.nodes[v].get('attr'):
                    at[v] = self.best_attr(v, 0)
            states.append((a, at))
        res = self.evaluate(states)
        spare = self.pool_limits['shared'] - tr.counts(alloc)['shared']
        costs = self.cost_curve(alloc, attrs, cur, max([len(p) for p in paths.values()] + [0]))
        out = []
        for (t, p), (a, at), r in zip(paths.items(), states, res):
            need = max(0, len(p) - spare)
            if need >= len(costs):
                continue
            gain = self.score(self.value(r) - cv, O.con_vector(r, self.kind), cv) - here
            out.append((gain - costs[need], t, p, a, at, r))
        out.sort(key=lambda x: -x[0])
        return out

    def move_to(self, alloc, attrs, cur, path, a, at, res):
        """The tree with path added and the cheapest points given back (the path kept), or None."""
        need = self.tr.counts(a)['shared'] - self.pool_limits['shared']
        if need > 0:
            cv = self.value(cur)
            rf = self.refund(a, at, 0, need, set(path), self.value(res) - cv, O.con_vector(res, self.kind), cv)
            if not rf:
                return None
            a = rf[0]
            at = {i: x for i, x in at.items() if i in a}
        if self.tr.unreachable(a) or self.edits(a, at) > self.max_edits or not self.pool_ok(a):
            return None
        return a, at

    def macro(self, best, rnd):
        """One round: (the better tree, info) or (None, info)."""
        alloc, attrs, cur = best
        t = time.time()
        ranked = self.value_map(alloc, attrs, cur)
        info = {'round': rnd, 'map_size': len(ranked), 'map_seconds': round(time.time() - t, 2),
                'top': [[self.tr.nodes[x[1]]['dn'], len(x[2]), round(x[0], 4)] for x in ranked[:10]]}
        cands = []
        # estimates leave out what the local search adds around a target once there: the best are tried whatever
        # their sign, and judged by where the local search ends
        for est, tgt, path, a, at, res in ranked[:self.n_verify]:
            m = self.move_to(alloc, attrs, cur, path, dict(a), dict(at), res)
            if m:
                cands.append((tgt, path, m[0], m[1]))
        if not cands:
            self.maps.append(info)
            return None, info
        cv = self.value(cur)
        evals = self.evaluate([(a, at) for _, _, a, at in cands])
        scored = sorted(((self.score(self.value(r) - cv, O.con_vector(r, self.kind), cv), n)
                         for n, r in enumerate(evals)), reverse=True)
        found = None
        tried = []
        for _, n in scored[:self.n_targets]:
            tgt, path, a0, at0 = cands[n]
            c0 = evals[n]
            self.refresh(a0, at0, c0, full=False)
            trail = []
            got = self.local(a0, at0, c0, trail, 'target %s' % self.tr.nodes[tgt]['dn'])
            v = self.value(got[2])
            tried.append([self.tr.nodes[tgt]['dn'], len(path), round(self.value(c0)), round(v),
                          bool(self.limits.broken(got[2]))])
            if not self.limits.broken(got[2]) and v > cv * (1 + 1e-6) and (found is None or v > found[0]):
                found = (v, got, tgt, path, trail)
        info.update(tried=tried, seconds=round(time.time() - t, 1))
        self.maps.append(info)
        if not found:
            self.refresh(alloc, attrs, cur, full=False)
            return None, info
        v, got, tgt, path, trail = found
        info.update(move='target', target=self.tr.nodes[tgt]['dn'], path=len(path), value=v,
                    edits=self.edits(got[0], got[1]), steps=trail)
        self.log('round %d: to %s (%d new nodes): %.0f (%+.2f%%) edits %d  [%d evals]' % (
            rnd, info['target'], len(path), v, (v / self.base_value - 1) * 100, info['edits'], self.evals))
        self.refresh(got[0], got[1], got[2], full=False)
        return got, info

    # ---- driver -------------------------------------------------------------------------------------------------
    def run(self):
        t0 = time.time()
        alloc, attrs = dict(self.start_alloc), dict(self.start_attrs)
        cur = self.evaluate([(alloc, attrs)])[0]
        self.refresh(alloc, attrs, cur, full=True)
        steps = []
        best = self.local(alloc, attrs, cur, steps, 0)
        self.first_local = {'value': self.value(best[2]), 'evals': self.evals, 'seconds': round(time.time() - t0, 2)}
        self.refresh(*best, full=False)
        for rnd in range(1, self.max_rounds + 1):
            got, info = self.macro(best, rnd)
            if not got:
                break
            best = got
            steps.append(info)
        self.macro_done = {'value': self.value(best[2]), 'evals': self.evals, 'seconds': round(time.time() - t0, 2)}
        # search2's random restarts from the best tree
        for r in range(1, self.restarts + 1):
            self.rounds['restart'] += 1
            k = self.rng.randint(*self.shake_size)
            shaken = self.shake(best[0], best[1], k, self.rng)
            if not shaken:
                continue
            a0, at0 = shaken
            c0 = self.evaluate([(a0, at0)])[0]
            self.refresh(a0, at0, c0, full=False)
            trail = []
            got = self.local(a0, at0, c0, trail, r)
            if self.value(got[2]) > self.value(best[2]) * (1 + 1e-6):
                best = got
                steps.append({'move': 'restart', 'start': r, 'shake': k, 'value': self.value(got[2]),
                              'edits': self.edits(got[0], got[1]), 'steps': trail})
                self.log('restart %d (%d swaps): %.0f (%+.2f%%)  [%d evals]' % (
                    r, k, self.value(got[2]), (self.value(got[2]) / self.base_value - 1) * 100, self.evals))
        return best[0], best[1], steps


def main():
    # here, not at the top: the tests import TopDown without the engine (another `engine` module lives in plugins)
    import buildxml
    import engine as E
    import lint as L
    import tree as T
    from budget import skeleton
    from fidelity import dps_groups
    from optimize import check_file, check_pages, describe
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('build')
    ap.add_argument('--dps', required=True, help='DPS groups by skill name, main skill first')
    ap.add_argument('--objective', default='sum', choices=('sum', 'main', 'orb'))
    ap.add_argument('--edits', default='all', help="edit budget from the build ('all': no limit)")
    ap.add_argument('--ehp-factor', type=float, default=1.0)
    ap.add_argument('--far', type=int, default=25, help='targets at most this many new nodes away')
    ap.add_argument('--targets', type=int, default=4, help='local searches per round')
    ap.add_argument('--verify', type=int, default=12, help='moves made and evaluated per round')
    ap.add_argument('--rounds', type=int, default=8)
    ap.add_argument('--restarts', type=int, default=6)
    ap.add_argument('--path-len', type=int, default=7)
    ap.add_argument('--seeds', default='1', help='one run (and baseline) per seed, each with its own cache')
    ap.add_argument('--scratch', action='store_true', help="start from the build's skeleton (budget.py --scratch)")
    ap.add_argument('--ws-extra', default='', help='extra points per pool, e.g. 2:2')
    ap.add_argument('--baseline', action='store_true', help='also run search2 alone, same budget, shakes and seed')
    ap.add_argument('--baseline-restarts', type=int, default=None,
                    help='restarts of the baseline (default --restarts; more to match top-down\'s evaluations)')
    ap.add_argument('--workers', type=int, default=4)
    ap.add_argument('--out', default='topdown')
    a = ap.parse_args()
    cfg = E.load_config()
    names = [x.strip() for x in a.dps.split(',')]
    budget = UNLIMITED if a.edits == 'all' else int(a.edits)
    far = min(budget, 40)
    shake = (max(3, far * 3 // 10), max(6, far * 6 // 10))
    xml = buildxml.load(a.build)
    spec = buildxml.active(xml, 'Tree', 'activeSpec') or 1
    st = buildxml.read_spec(xml, spec)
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
        common = (pool, tr, st['alloc'], st['attrs'], groups, a.objective, a.ehp_factor, budget, a.path_len,
                  pool_limits)
        start = None
        if a.scratch:
            probe = search2.Search2(*common, log=lambda *_: None, restarts=0)
            start = skeleton(tr, st['alloc'], st['attrs'], probe.pinned)
            print('skeleton: %d nodes (the build %d)' % (len(start[0]), len(st['alloc'])), flush=True)
        runs = []
        for seed in [int(x) for x in a.seeds.split(',')]:
            runs.append(('topdown_s%d' % seed, functools.partial(
                TopDown, *common, log=print, start=start, budget_from=(st['alloc'], st['attrs']), restarts=a.restarts, shake=shake, seed=seed, cache={},
                far=a.far, targets=a.targets, verify=a.verify, rounds=a.rounds)))
            if a.baseline:
                runs.append(('search2_s%d' % seed, functools.partial(
                    search2.Search2, *common, log=lambda *_: None, start=start, budget_from=(st['alloc'], st['attrs']),
                    restarts=a.restarts if a.baseline_restarts is None else a.baseline_restarts, shake=shake,
                    seed=seed, cache={})))
        for label, make in runs:
            t = time.time()
            srch = make()
            alloc, attrs, steps = srch.run()
            final = srch.evaluate([(alloc, attrs)])[0]
            add, remove = T.diff(st['alloc'], st['attrs'], alloc, attrs)
            rows.append({
                'run': label, 'value': srch.value(final), 'ehp': final['groups'][0].get('TotalEHP', 0),
                'allowed': not srch.limits.broken(final), 'edits': srch.edits(alloc, attrs), 'evals': srch.evals,
                'seconds': round(time.time() - t, 1), 'first_local': srch.first_local,
                'macro_done': getattr(srch, 'macro_done', None), 'maps': getattr(srch, 'maps', None),
                'steps': steps, 'counts': tr.counts(alloc),
                'add': [[i, m, at, describe(tr, i)] for i, m, at in add],
                'remove': [[i, st['alloc'][i], describe(tr, i)] for i in remove],
                'alloc': alloc, 'attrs': attrs, 'final': final})
            r = rows[-1]
            print('%-8s %s %.0f (%+.2f%%), EHP %+.2f%%, edits %d, %d evals, %.1fs%s' % (
                label, a.objective, r['value'], (r['value'] / srch.base_value - 1) * 100,
                (r['ehp'] / srch.base['groups'][0]['TotalEHP'] - 1) * 100, r['edits'], r['evals'], r['seconds'],
                '' if r['allowed'] else ' MISSES ' + ','.join(srch.limits.broken(final))), flush=True)
        base_value, base_ehp = srch.base_value, srch.base['groups'][0]['TotalEHP']

    out = xml
    for r in rows:
        path = os.path.join(cfg['work'], '%s_%s.xml' % (a.out, r['run']))
        buildxml.save(path, buildxml.write_spec(xml, spec, r['alloc'], r['attrs'], title='poe2opt %s' % r['run']))
        r['lint_errors'], r['reload_max_rel_diff'] = check_file(
            cfg, tr, path, a.build, dict(pool_limits, asc=lim['asc']), groups, r['final'])
        title = 'poe2opt %s: %s %+.1f%%, EHP %+.1f%%' % (
            r['run'], a.objective, (r['value'] / base_value - 1) * 100, (r['ehp'] / base_ehp - 1) * 100)
        out, r['page'] = buildxml.add_spec(out, spec, r['alloc'], r['attrs'], title)
    out_xml = os.path.join(cfg['work'], '%s.xml' % a.out)
    buildxml.save(out_xml, out)
    page_diff = check_pages(cfg, out_xml, {r['page']: r['final'] for r in rows}, groups)
    for r in rows:
        print('%-8s lint %d, reload %.2g, page %d reload %.2g; points %s' % (
            r['run'], len(r['lint_errors']), r['reload_max_rel_diff'], r['page'], page_diff[r['page']],
            {k: r['counts'][k] for k in ('shared', 'ws1', 'ws2', 'asc')}))
        r.pop('final')
        r['alloc'] = sorted(r['alloc'].items())
        r['attrs'] = sorted(r['attrs'].items())
    for kind in ('topdown', 'search2'):
        rs = [r for r in rows if r['run'].startswith(kind)]
        if rs:
            print('%-8s mean %+.2f%%, best %+.2f%%, mean %.0f evals, %.1fs' % (
                kind, sum(r['value'] for r in rs) / len(rs) / base_value * 100 - 100,
                max(r['value'] for r in rs) / base_value * 100 - 100, sum(r['evals'] for r in rs) / len(rs),
                sum(r['seconds'] for r in rs) / len(rs)))
    with open(os.path.join(cfg['work'], '%s.json' % a.out), 'w', encoding='utf-8') as fh:
        json.dump({'build': os.path.basename(a.build), 'objective': a.objective, 'edits': a.edits,
                   'pool_limits': pool_limits, 'base': {'value': base_value, 'ehp': base_ehp, 'page': spec},
                   'rows': rows}, fh, indent=1, ensure_ascii=False, default=str)


if __name__ == '__main__':
    main()
