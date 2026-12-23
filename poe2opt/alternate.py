"""Passive tree and support gems in turn (roadmap C2): a tree search, then the gems for that tree, then the tree for
those gems ... until neither changes.

usage: python poe2opt/alternate.py BUILD.xml --dps "Spark,Orb of Storms" [--objective orb] [--ws-extra 2:2]
                                   [--rounds 4] [--restarts 6] [--seed 1] [--scratch] [--workers 8] [--out NAME]
                                   [--exclude "Gem A,Gem B"] [--free "Gem C"] [--config-gems]

The first step is the tree search alone (search2, the same seed and restarts as suite.py's search2), so it starts
where the tree-only search ends; every later step keeps what it finds only when PoB says it is better. Gems follow
gems.py's rules (pins, held-back config gems; --exclude, --free, --config-gems as there). Constraints and pins, of
the tree and of the gems, are the build's (objective.Limits of the build with its own gems) in every round: a round's
result is never the new base, or each round would grant itself the 5% mana slack again. The edit budget counts tree
edits from the build. In suite.py: --methods search2,c2 (and seq, the control with the same compute).
Output (work folder): NAME.xml, the build with the tree (in the active passive page) and the gems; PoB reloads it and
every output field must match, and the constraints must hold. NAME.json: each step's value and evaluations, the
gems changed (with their text, as gems.py gives them).
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import gems as G  # noqa: E402
import objective as O  # noqa: E402

MIN_GAIN = 1e-3


def same_tree(a, b):
    return a[0] == b[0] and {i: v for i, v in a[1].items() if i in a[0]} == {i: v for i, v in b[1].items() if i in b[0]}


class Alternate:
    """ctx: suite.py's (pool, tr, alloc, attrs, groups, objective, budget, pool_limits, and ref: a Search of the build
    with its own gems, for the constraints and the tree pins). start: (alloc, attrs) or None (the build's tree)."""

    def __init__(self, ctx, start, seed, restarts, shake, rounds=4, log=print, tree_again=True, gem_opts=None):
        """tree_again False: the tree search once, then the gems once (suite.py's seq, the control). gem_opts:
        GemSearch's exclude, free and config_gems."""
        self.gem_opts = dict(gem_opts or {})
        self.ctx, self.seed, self.restarts, self.shake, self.rounds, self.log = ctx, seed, restarts, shake, rounds, log
        self.tree_again = tree_again
        self.final_cache = {}
        ref = ctx['ref']
        self.limits, self.base, self.base_value = ref.limits, ref.base, ref.base_value
        self.pins, self.uptime, self.ask = (ref.pinned, ref.zero), ref.uptime, ref.ask
        if 'gem_info' not in ctx:
            ctx['gem_info'] = ctx['pool'].workers[0].call('gems', groups=ctx['groups'])
        g0 = G.GemSearch(ctx['pool'], ctx['gem_info'], ctx['groups'], ctx['objective'], limits=self.limits,
                         log=lambda *_: None, model=self.uptime, **self.gem_opts)
        self.gem_pins = g0.pinned
        self.orig = g0.orig
        self.evals = g0.evals
        self.start = start
        self.caches = {}
        self.steps = []
        self.last = None
        self.gem_state = dict(self.orig)

    def value(self, res):
        return self.last.value(res)

    def evaluate(self, states):
        """PoB's results for trees (alloc, attrs) with the gems run() ended with."""
        import tree as T
        c, todo, keys = self.ctx, [], []
        for alloc, attrs in states:
            k = self.last.key(alloc, attrs)
            keys.append(k)
            if k not in self.final_cache:
                add, remove = T.diff(c['alloc'], c['attrs'], alloc, attrs)
                cmd = {'add': add, 'remove': remove, 'groups': c['groups'], 'ehp': True, **self.ask}
                if self.gem_changes:
                    cmd['gems'] = self.gem_changes
                todo.append((k, ('eval', cmd)))
                self.final_cache[k] = None
        if todo:
            for (k, _), r in zip(todo, c['pool'].map([t[1] for t in todo])):
                self.final_cache[k] = r
        return [self.final_cache[k] for k in keys]

    def edits(self, alloc, attrs):
        return self.last.edits(alloc, attrs)

    @property
    def gem_changes(self):
        return G.changes(self.orig, self.gem_state)

    def tree_search(self, tree, gems, n):
        import search2
        c = self.ctx
        ch = G.changes(self.orig, gems)
        key = tuple(tuple(x) for x in ch)
        s = search2.Search2(c['pool'], c['tr'], c['alloc'], c['attrs'], c['groups'], c['objective'], 1.0, c['budget'],
                            7, c['pool_limits'], log=lambda *_: None, start=tree,
                            budget_from=(c['alloc'], c['attrs']), restarts=self.restarts, shake=self.shake,
                            seed=self.seed if n == 0 else self.seed * 1000 + n, cache=self.caches.setdefault(key, {}),
                            gems=ch, limits=self.limits, pins=self.pins, model=self.uptime)
        alloc, attrs, _ = s.run()
        self.evals += s.evals
        self.last = s
        v = s.value(s.evaluate([(alloc, attrs)])[0])
        self.steps.append({'step': 'tree', 'round': n, 'value': v, 'evals': self.evals,
                           'edits': s.edits(alloc, attrs)})
        self.log('round %d tree: %.0f (%+.2f%%), %d evals' % (n, v, 100 * (v / self.base_value - 1), self.evals))
        return (alloc, attrs), v

    def gem_search(self, tree, gems, n):
        import tree as T
        c = self.ctx
        add, remove = T.diff(c['alloc'], c['attrs'], tree[0], tree[1])
        gs = G.GemSearch(c['pool'], c['gem_info'], c['groups'], c['objective'], limits=self.limits,
                         tree=(add, remove), start=gems, pinned=self.gem_pins, log=lambda *_: None,
                         model=self.uptime, **self.gem_opts)
        state, _ = gs.run()
        state = G.normalize(self.orig, state)
        self.evals += gs.evals
        v = gs.value(gs.evaluate([state])[0])
        self.steps.append({'step': 'gems', 'round': n, 'value': v, 'evals': self.evals,
                           'gems': G.changes(self.orig, state)})
        self.log('round %d gems: %.0f (%+.2f%%), %d evals, %d gems changed' % (
            n, v, 100 * (v / self.base_value - 1), self.evals, len(G.changes(self.orig, state))))
        return state, v

    def run(self):
        c = self.ctx
        tree = self.start or (dict(c['alloc']), dict(c['attrs']))
        gems = dict(self.orig)
        tree, v = self.tree_search(tree, gems, 0)
        for n in range(1, self.rounds + 1):
            g2, gv = self.gem_search(tree, gems, n)
            if g2 == gems or gv < v + MIN_GAIN * abs(self.base_value):
                break
            gems, v = g2, gv
            if not self.tree_again:
                break
            t2, tv = self.tree_search(tree, gems, n)
            if same_tree(t2, tree) or tv <= v:
                break
            tree, v = t2, tv
        self.gem_state = gems
        return tree[0], tree[1]


def main():
    import buildxml
    import engine as E
    import lint as L
    import tree as T
    from budget import skeleton
    from fidelity import dps_groups
    from search import Search
    from suite import UNLIMITED, shake_for

    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('build')
    ap.add_argument('--dps', required=True)
    ap.add_argument('--objective', default='orb')
    ap.add_argument('--ws-extra', default='')
    ap.add_argument('--rounds', type=int, default=4)
    ap.add_argument('--restarts', type=int, default=6)
    ap.add_argument('--seed', type=int, default=1)
    ap.add_argument('--scratch', action='store_true', help='start from the skeleton of the build')
    ap.add_argument('--workers', type=int, default=8)
    ap.add_argument('--exclude', default='', help='support names never to put in (gems.py)')
    ap.add_argument('--free', default='', help='supports with stats PoB skips that may be taken out (gems.py)')
    ap.add_argument('--config-gems', action='store_true', help='also put in supports that read config inputs')
    ap.add_argument('--limits', default=None, help='a limits file (limits.py) in place of the build\'s own')
    ap.add_argument('--out', default=None)
    a = ap.parse_args()
    names = lambda t: {x.strip() for x in t.split(',') if x.strip()}  # noqa: E731
    gem_opts = {'exclude': names(a.exclude), 'free': names(a.free), 'config_gems': a.config_gems}
    cfg = E.load_config()
    path = os.path.abspath(a.build)
    out = a.out or 'c2_%s' % os.path.splitext(os.path.basename(path))[0]
    xml = buildxml.load(path)
    spec = buildxml.active(xml, 'Tree', 'activeSpec') or 1
    st = buildxml.read_spec(xml, spec)
    t0 = time.time()
    with E.Pool(path, a.workers, cfg) as pool:
        summ = pool.summary
        groups = dps_groups(summ, [x.strip() for x in a.dps.split(',')])
        tr = T.Tree(pool.workers[0].call('tree')['nodes'], summ['startNode'], summ['ascendStartNode'])
        lim = L.limits_of(tr, st['alloc'])
        pool_limits = {p: lim[p] for p in ('shared', 'ws1', 'ws2', 'ws3')}
        for part in filter(None, a.ws_extra.split(',')):
            k, n = part.split(':')
            pool_limits['shared' if k == '0' else 'ws%s' % k] += int(n)
        ctx = {'pool': pool, 'tr': tr, 'alloc': st['alloc'], 'attrs': st['attrs'], 'groups': groups,
               'objective': a.objective, 'budget': UNLIMITED, 'pool_limits': pool_limits}
        limits = O.Limits.load(a.limits, a.objective) if a.limits else None
        ctx['ref'] = Search(pool, tr, st['alloc'], st['attrs'], groups, a.objective, 1.0, UNLIMITED, 7, pool_limits,
                            log=lambda *_: None, limits=limits)
        start = skeleton(tr, st['alloc'], st['attrs'], ctx['ref'].pinned) if a.scratch else None
        alt = Alternate(ctx, start, a.seed, a.restarts, shake_for(UNLIMITED), a.rounds,
                        log=lambda *x: print(*x, flush=True), gem_opts=gem_opts)
        alloc, attrs = alt.run()
        final = alt.evaluate([(alloc, attrs)])[0]
        info = ctx['gem_info']
    seconds = time.time() - t0
    meta = {c['key']: c for v in info['candidates'].values() for c in v}
    gi = {g['index']: g for g in info['groups']}
    edits = []
    for g, sl, key in alt.gem_changes:
        m = meta[key]
        edits.append(([x['name'] for x in gi[g]['gems']], sl, {
            'name': m['name'], 'gameId': m['gameId'], 'variantId': m['variantId'], 'skillId': m['skillId'],
            'level': m.get('level', 1)}))
    file = os.path.join(cfg['work'], out + '.xml')
    new = buildxml.write_spec(xml, spec, alloc, attrs, title='poe2opt c2')
    new = buildxml.set_gems(new, buildxml.active(xml, 'Skills', 'activeSkillSet') or 1, edits)
    buildxml.save(file, new)
    with E.Worker(cfg, log_name='c2_check.log') as w:
        found, _ = L.lint_file(w, tr, file, path, limits=pool_limits)
        reload = w.call('reload', path=file.replace('\\', '/'), groups=groups)
    diff, field = G.max_rel_diff(final, reload)
    broken = alt.limits.broken(final)   # the reload has no floors or scenes; diff says whether it is the same
    errs = [f for f in found if f[0] == L.ERROR]
    value = alt.value(final)
    changed = G.group_changes(alt.orig, alt.gem_state)
    name = lambda k: (meta.get(k) or {}).get('name', k)  # noqa: E731
    print('final %.0f (%+.2f%%), tree edits %d, %d evals, %.0f s' % (
        value, 100 * (value / alt.base_value - 1), alt.edits(alloc, attrs), alt.evals, seconds))
    for g, (gone, new_) in changed.items():
        print('  %s: out %s; in %s' % (gi[g]['gems'][0]['name'], ', '.join(map(name, gone)),
                                       ', '.join(map(name, new_))))
    print('lint errors %d; reload: largest relative difference %.2g (%s); constraints %s' % (
        len(errs), diff, field, broken or 'kept'))
    with open(os.path.join(cfg['work'], out + '.json'), 'w', encoding='utf-8') as f:
        json.dump({'build': os.path.basename(path), 'objective': a.objective, 'seed': a.seed, 'scratch': a.scratch,
                   'exclude': a.exclude, 'free': a.free, 'config_gems': a.config_gems,
                   'base': alt.base_value, 'value': value, 'evals': alt.evals, 'seconds': round(seconds, 1),
                   'edits': alt.edits(alloc, attrs), 'steps': alt.steps,
                   'gems': [{'skill': gi[g]['gems'][0]['name'], 'out': [name(k) for k in gone],
                             'in': [{'name': name(k), 'text': (meta.get(k) or {}).get('description')} for k in new_]}
                            for g, (gone, new_) in changed.items()],
                   'lint_errors': len(errs), 'reload_max_rel_diff': diff, 'reload_field': field,
                   'reload_broken': broken, 'file': os.path.basename(file)}, f, ensure_ascii=False, indent=1)
    print('wrote %s.json and %s.xml in the work folder' % (out, out))


if __name__ == '__main__':
    for _s in (sys.stdout, sys.stderr):
        _s.reconfigure(encoding='utf-8')
    main()
