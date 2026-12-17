"""Improve a build's passive tree within a budget of refunded points, measured by PoB2.

usage: python poe2opt/optimize.py BUILD.xml --dps "Spark,Orb of Storms" [--edits 10] [--objective sum|orb]
                                  [--ehp-factor 1.0] [--workers 8] [--path-len 4] [--ws-extra 2:2] [--out NAME]

Each pool keeps its size (shared points, weapon set I points, weapon set II points; --ws-extra 2:2 gives pool 2 two
more points). Ascendancy nodes stay as they are. Nodes PoB cannot fully parse, and allocated leaves PoB gives no value
at all, are pinned: the optimizer never removes them, because their worth is outside what PoB measures.

Search, repeated while it finds a better allowed tree within the edit budget:
  1. what each removable node costs (remove it alone) and what each reachable target brings (add the path to it
     alone: single frontier nodes, and notables or keystones up to --path-len new nodes away);
  2. for the best targets, refund the same number of points from the same pool (less any points the pool has
     spare), cheapest first, and evaluate the whole move; keep the best move that breaks no constraint
     (objective.Limits);
  3. when no such move is left: one-for-one swaps and attribute re-choices.
Every evaluation is PoB's plain fast calculation (the accelerate flags are not used); the result is then written to a
build file, reloaded by PoB, recalculated and linted.
"""
import argparse
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import buildxml  # noqa: E402
import engine as E  # noqa: E402
import lint as L  # noqa: E402
import objective as O  # noqa: E402
import tree as T  # noqa: E402
from fidelity import dps_groups  # noqa: E402


class Search:
    def __init__(self, pool, tr, base_alloc, base_attrs, groups, kind, ehp_factor, max_edits, path_len,
                 pool_limits, log=print):
        self.pool, self.tr, self.groups, self.kind = pool, tr, groups, kind
        self.base_alloc, self.base_attrs = dict(base_alloc), dict(base_attrs)
        self.max_edits, self.path_len, self.pool_limits, self.log = max_edits, path_len, pool_limits, log
        self.cache = {}
        self.evals = 0
        # Orb count for the orb objective: 1 plus each allocated "Orb Skills have +N to Limit"
        self.orb_limit = {}
        for i, n in tr.nodes.items():
            m = re.search(r'Orb Skills have \+(\d+) to Limit', ' '.join(n.get('sd') or []))
            if m:
                self.orb_limit[i] = int(m.group(1))
        self.base = self.evaluate([(self.base_alloc, self.base_attrs)])[0]
        self.limits = O.Limits(self.base, ehp_factor)
        self.base_value = self.value(self.base)
        self.travel_attr = self._travel_attr()
        self.pinned, self.zero = self._pins()

    # ---- evaluation ---------------------------------------------------------------------------------------------
    def key(self, alloc, attrs):
        return (frozenset(alloc.items()), frozenset((i, a) for i, a in attrs.items() if i in alloc))

    def evaluate(self, states):
        todo, keys = [], []
        for alloc, attrs in states:
            k = self.key(alloc, attrs)
            keys.append(k)
            if k not in self.cache and k not in [t[0] for t in todo]:
                add, remove = T.diff(self.base_alloc, self.base_attrs, alloc, attrs)
                todo.append((k, ('eval', {'add': add, 'remove': remove, 'groups': self.groups, 'ehp': True})))
        if todo:
            for (k, _), r in zip(todo, self.pool.map([t[1] for t in todo])):
                r['orbs'] = 1 + sum(n for i, n in self.orb_limit.items() if any(j == i for j, _ in k[0]))
                self.cache[k] = r
            self.evals += len(todo)
        return [self.cache[k] for k in keys]

    def value(self, res):
        return O.value(res, self.kind, orbs=res.get('orbs', 1))

    def _travel_attr(self):
        b = self.base['groups'][0]
        short = sorted(((b.get(r, 0) - b.get(a, 0), name) for (a, r), name in
                        zip(O.ATTRS, ('Strength', 'Dexterity', 'Intelligence'))), reverse=True)
        return short[0][1] if short[0][0] > 0 else 'Intelligence'

    def _pins(self):
        """Parse-gap nodes of the build, and its leaves PoB gives no value (removing one changes nothing)."""
        tr = self.tr
        gaps = {i for i in self.base_alloc if tr.nodes[i].get('unknown') or tr.nodes[i].get('extra')}
        leaves = [i for i in tr.removable(self.base_alloc) if i not in gaps]
        states = []
        for i in leaves:
            a = dict(self.base_alloc)
            del a[i]
            states.append((a, self.base_attrs))
        zero = {i for i, r in zip(leaves, self.evaluate(states)) if O.same(r, self.base)}
        return gaps | zero, zero

    # ---- moves --------------------------------------------------------------------------------------------------
    def edits(self, alloc, attrs):
        return T.edits(self.base_alloc, self.base_attrs, alloc, attrs)

    def pool_ok(self, alloc):
        c = self.tr.counts(alloc)
        return all(c[p] <= lim for p, lim in self.pool_limits.items())

    def removal_costs(self, alloc, attrs, cur_value, nodes):
        states = []
        for i in nodes:
            a = dict(alloc)
            del a[i]
            states.append((a, attrs))
        return {i: cur_value - self.value(r) for i, r in zip(nodes, self.evaluate(states))}

    def targets(self, alloc, attrs, mode):
        """[(path, attrs for the path)] of additions in this mode."""
        tr = self.tr
        out = []
        for t, path in tr.paths_from(alloc, mode, self.path_len).items():
            n = tr.nodes[t]
            if len(path) > 1 and n.get('type') not in ('Notable', 'Keystone'):
                continue
            if mode and n.get('type') == 'Keystone':
                continue
            pa = {i: self.travel_attr for i in path if tr.nodes[i].get('attr')}
            if n.get('attr') and len(path) == 1:
                for opt in n.get('options') or ('Strength', 'Dexterity', 'Intelligence'):
                    out.append((path, {t: opt}))
            else:
                out.append((path, pa))
        return out

    def refund(self, alloc, attrs, mode, k, keep, cur_value, weight_ehp):
        """Remove k nodes of this mode, cheapest first, keeping the tree connected. None if impossible.
        weight_ehp > 0 also counts the EHP a removal costs below the floor."""
        a = dict(alloc)
        removed = []
        base_ehp = self.base['groups'][0].get('TotalEHP', 1)
        for _ in range(k):
            cand = [i for i in self.tr.removable(a, keep=keep) if a[i] == mode and i not in self.pinned]
            if not cand:
                return None
            costs = {}
            states = []
            for i in cand:
                b = dict(a)
                del b[i]
                states.append((b, attrs))
            for i, r in zip(cand, self.evaluate(states)):
                d = (cur_value - self.value(r)) / max(self.base_value, 1)
                e = (self.limits.ehp - r['groups'][0].get('TotalEHP', 0)) / base_ehp
                costs[i] = d + weight_ehp * max(e, -0.05) + (1.0 if O.Limits.broken(self.limits, r) else 0)
            i = min(costs, key=costs.get)
            del a[i]
            removed.append(i)
        return a, removed

    def improve(self, alloc, attrs, top=12):
        """The best allowed move from this state, or None."""
        cur = self.evaluate([(alloc, attrs)])[0]
        cur_value = self.value(cur)
        best = None
        counts = self.tr.counts(alloc)
        for mode in sorted(set(self.pool_limits) & {'shared', 'ws1', 'ws2', 'ws3'}, key=str):
            if not self.pool_limits[mode]:
                continue
            m = 0 if mode == 'shared' else int(mode[2])
            spare = self.pool_limits[mode] - counts[mode]
            tg = self.targets(alloc, attrs, m)
            states = []
            for path, pa in tg:
                a = dict(alloc)
                at = dict(attrs)
                for i in path:
                    a[i] = m
                at.update(pa)
                states.append((a, at))
            gains = sorted(((self.value(r) - cur_value) / len(p), j) for j, ((p, pa), r) in
                           enumerate(zip(tg, self.evaluate(states))))
            for g, j in reversed(gains[-top:]):
                if g <= 0:
                    continue
                path, pa = tg[j]
                a_add, at_add = states[j]
                for w in (0.0, 2.0):
                    r = self.refund(a_add, at_add, m, max(0, len(path) - spare), set(path), cur_value, w)
                    if not r:
                        continue
                    a2, removed = r
                    at2 = {i: v for i, v in at_add.items() if i in a2}
                    if self.edits(a2, at2) > self.max_edits or not self.pool_ok(a2):
                        continue
                    if [f for f in L.structural(self.tr, a2, at2) if f[0] == L.ERROR]:
                        continue
                    res = self.evaluate([(a2, at2)])[0]
                    if self.limits.broken(res):
                        continue
                    v = self.value(res)
                    if v > cur_value * (1 + 1e-6) and (best is None or v > best[0]):
                        best = (v, a2, at2, {'mode': m, 'add': path, 'remove': removed})
        return best

    def polish(self, alloc, attrs, top=15):
        cur = self.evaluate([(alloc, attrs)])[0]
        cur_value = self.value(cur)
        best = None
        states, moves = [], []
        for i, a in attrs.items():
            if i in alloc:
                for opt in self.tr.nodes[i].get('options') or ():
                    if opt != a:
                        at = dict(attrs)
                        at[i] = opt
                        states.append((alloc, at))
                        moves.append({'attr': i, 'to': opt})
        for m in sorted({v for v in alloc.values()}):
            rem = [i for i in self.tr.removable(alloc) if alloc[i] == m and i not in self.pinned]
            costs = self.removal_costs(alloc, attrs, cur_value, rem)
            cheap = sorted(rem, key=costs.get)[:top]
            front = [p[0] for p, _ in self.targets(alloc, attrs, m) if len(p) == 1]
            add_states = []
            for f in front:
                a = dict(alloc)
                a[f] = m
                at = dict(attrs)
                if self.tr.nodes[f].get('attr'):
                    at[f] = self.travel_attr
                add_states.append((a, at))
            gain = {f: self.value(r) - cur_value for f, r in zip(front, self.evaluate(add_states))}
            good = sorted(front, key=gain.get, reverse=True)[:top]
            for r_ in cheap:
                for f in good:
                    a = dict(alloc)
                    del a[r_]
                    a[f] = m
                    at = {i: v for i, v in attrs.items() if i in a}
                    if self.tr.nodes[f].get('attr'):
                        at[f] = self.travel_attr
                    if self.tr.unreachable(a):
                        continue
                    states.append((a, at))
                    moves.append({'mode': m, 'add': [f], 'remove': [r_]})
        for (a, at), mv, res in zip(states, moves, self.evaluate(states)):
            if self.edits(a, at) > self.max_edits or not self.pool_ok(a) or self.limits.broken(res):
                continue
            v = self.value(res)
            if v > cur_value * (1 + 1e-6) and (best is None or v > best[0]):
                best = (v, a, at, mv)
        return best

    def run(self):
        alloc, attrs = dict(self.base_alloc), dict(self.base_attrs)
        steps = []
        for phase in ('improve', 'polish'):
            while True:
                t = time.time()
                mv = self.improve(alloc, attrs) if phase == 'improve' else self.polish(alloc, attrs)
                if not mv:
                    break
                v, alloc, attrs, info = mv
                info.update(phase=phase, value=v, edits=self.edits(alloc, attrs), seconds=round(time.time() - t, 1))
                steps.append(info)
                self.log('%s: %.0f (%+.2f%%) edits %d  %s  [%d evals]' % (
                    phase, v, (v / self.base_value - 1) * 100, info['edits'],
                    {k: info[k] for k in ('mode', 'add', 'remove', 'attr', 'to') if k in info}, self.evals))
        return alloc, attrs, steps


def describe(tr, i):
    n = tr.nodes[i]
    return '%s %s' % (n.get('dn'), ('[' + '; '.join(n.get('sd') or []) + ']') if n.get('type') != 'Notable' else '')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('build')
    ap.add_argument('--dps', required=True)
    ap.add_argument('--edits', type=int, default=10)
    ap.add_argument('--objective', default='sum', choices=('sum', 'orb'))
    ap.add_argument('--ehp-factor', type=float, default=1.0)
    ap.add_argument('--workers', type=int, default=8)
    ap.add_argument('--path-len', type=int, default=4)
    ap.add_argument('--ws-extra', default='', help='POOL:N[,POOL:N] extra points, e.g. 2:2')
    ap.add_argument('--out', default='bc_opt')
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
        srch = Search(pool, tr, st['alloc'], st['attrs'], groups, a.objective, a.ehp_factor, a.edits, a.path_len,
                      pool_limits)
        print('base: %s %.0f, EHP %.0f; pinned %d (zero value %d); travel attribute %s; %d evals' % (
            a.objective, srch.base_value, srch.base['groups'][0]['TotalEHP'], len(srch.pinned), len(srch.zero),
            srch.travel_attr, srch.evals))
        alloc, attrs, steps = srch.run()
        final = srch.evaluate([(alloc, attrs)])[0]
        evals, seconds = srch.evals, time.time() - t0
    out_xml = os.path.join(cfg['work'], '%s.xml' % a.out)
    buildxml.save(out_xml, buildxml.write_spec(xml, spec, alloc, attrs, title='poe2opt %s' % a.objective))
    with E.Worker(cfg, log_name='opt_check.log') as w:
        found, _ = L.lint_file(w, tr, out_xml, a.build, limits=dict(pool_limits, asc=lim['asc']))
        reload = w.call('reload', path=out_xml.replace('\\', '/'), groups=groups)
    errs = [f for f in found if f[0] == L.ERROR]
    rel = max(abs(x.get('CombinedDPS', 0) - y.get('CombinedDPS', 0)) / max(y.get('CombinedDPS', 1), 1)
              for x, y in zip(final['groups'], reload['groups']))
    add, remove = T.diff(st['alloc'], st['attrs'], alloc, attrs)
    report = {
        'build': os.path.basename(a.build), 'objective': a.objective, 'edits_budget': a.edits,
        'ehp_factor': a.ehp_factor, 'pool_limits': pool_limits, 'evals': evals, 'seconds': round(seconds, 1),
        'base': {'value': srch.base_value, 'sum': O.value(srch.base, 'sum'),
                 'orb': O.value(srch.base, 'orb', orbs=srch.base['orbs']), 'orbs': srch.base['orbs'],
                 'groups': srch.base['groups']},
        'final': {'value': srch.value(final), 'sum': O.value(final, 'sum'),
                  'orb': O.value(final, 'orb', orbs=final['orbs']), 'orbs': final['orbs'],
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
