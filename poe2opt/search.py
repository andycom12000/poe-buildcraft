"""Tree search, first version (v1), and what the searches share: evaluation through a worker pool, the constraints,
pinned nodes, the edit budget. optimize.py runs a search from the command line; search2.py is the second version.
"""
import threading
import time

import lint as L
import objective as O
import tree as T

POOL_KEYS = {0: 'shared', 1: 'ws1', 2: 'ws2', 3: 'ws3'}


class Search:
    """The first search (v1): best path-plus-refund move per step, then one-for-one swaps.

    base_alloc/base_attrs are the tree the workers loaded: evaluations are sent as differences from it, and the
    constraints (objective.Limits) and the pinned nodes come from it. start is where the search begins (default: the
    loaded tree); budget_from is the tree the edit budget counts from: the loaded tree when there is no start, and
    required with a start (pass start itself when the budget counts from there; the usual case is the build's tree).
    gems: support gem changes ([[group, slot, key], ...], gems.py) put into every evaluation; a cache must then hold
    evaluations with those gems only. limits and pins ((pinned, zero) of another Search): instead of computing them
    from the base, as when the gems changed but the constraints and pins must stay the build's (alternate.py).
    model: an uptime.Model, for an objective averaged over the enemy's conditions; a cache holds evaluations asked
    with the same limits file and model only."""
    def __init__(self, pool, tr, base_alloc, base_attrs, groups, kind, ehp_factor, max_edits, path_len,
                 pool_limits, log=print, start=None, budget_from=None, keystones=False, cache=None, gems=None,
                 limits=None, pins=None, model=None):
        if start is not None and budget_from is None:
            raise ValueError('a search with a start needs budget_from: the build\'s tree, so the edits count from the '
                             'build, or start itself')
        self.pool, self.tr, self.groups, self.kind = pool, tr, groups, kind
        self.base_alloc, self.base_attrs = dict(base_alloc), dict(base_attrs)
        self.start_alloc, self.start_attrs = (dict(start[0]), dict(start[1])) if start else (
            dict(base_alloc), dict(base_attrs))
        self.budget_alloc, self.budget_attrs = (dict(budget_from[0]), dict(budget_from[1])) if budget_from else (
            self.start_alloc, self.start_attrs)
        self.max_edits, self.path_len, self.pool_limits, self.log = max_edits, path_len, pool_limits, log
        self.cache = {} if cache is None else cache     # may be shared by searches of the same build and base
        self.evals = 0
        self.gems = [list(c) for c in gems] if gems else None
        self.uptime = model         # uptime.Model, or None: the conditions as the build's config has them
        self.ask = O.request(limits, model)
        self.timing = {}            # seconds by phase; 'pob' is time spent waiting for evaluations
        self.base = self.evaluate([(self.base_alloc, self.base_attrs)])[0]
        self.limits = limits if limits is not None else O.Limits(self.base, ehp_factor, kind=kind)
        self.base_value = self.value(self.base)
        self.travel_attr = self._travel_attr()
        self.pinned, self.zero = (set(pins[0]), set(pins[1])) if pins is not None else self._pins()
        # Keystones stay as the build has them (keystones False), or exactly the given set (pinned when allocated,
        # the others not allowed: keystones.py's scenarios), or free (True). What makes a keystone worth it is often
        # outside what PoB measures (Chaos Inoculation's chaos immunity is not in TotalEHP; some downsides, like not
        # being able to dodge roll, are not modelled at all), so the search does not decide them on its own.
        ks = {i for i, n in tr.nodes.items() if n.get('type') == 'Keystone'}
        self.keystones = keystones
        if keystones is True:
            tr.blocked = set()
        else:
            keep = ks & (set(self.base_alloc) if keystones in (None, False) else set(keystones))
            self.pinned |= keep
            tr.blocked = ks - keep

    # ---- evaluation ---------------------------------------------------------------------------------------------
    def key(self, alloc, attrs):
        return (frozenset(alloc.items()), frozenset((i, a) for i, a in attrs.items() if i in alloc))

    def evaluate(self, states):
        todo, keys, queued = [], [], set()
        for alloc, attrs in states:
            k = self.key(alloc, attrs)
            keys.append(k)
            if k not in self.cache and k not in queued:
                queued.add(k)
                todo.append((k, self.command(alloc, attrs)))
        if todo:
            t = time.time()
            for (k, _), r in zip(todo, self.pool.map([t[1] for t in todo])):
                self.cache[k] = r
            self.evals += len(todo)
            self.clock('pob', t)
        return [self.cache[k] for k in keys]

    def command(self, alloc, attrs):
        """The worker's eval command for a tree."""
        add, remove = T.diff(self.base_alloc, self.base_attrs, alloc, attrs)
        cmd = {'add': add, 'remove': remove, 'groups': self.groups, 'ehp': True, **self.ask}
        if self.gems:
            cmd['gems'] = self.gems
        return 'eval', cmd

    def evaluate_shared(self, states, shared):
        """evaluate() for copies of one search running in threads on its cache (search2's kick_threads); shared:
        (lock, {key: event} of the states being evaluated). A state another copy is evaluating is waited for, not
        evaluated again: each state is evaluated and counted once, by the copy that asked first."""
        lock, busy = shared
        keys = [self.key(alloc, attrs) for alloc, attrs in states]
        todo, wait = [], []
        with lock:
            for (alloc, attrs), k in zip(states, keys):
                if k in busy:
                    wait.append(busy[k])
                elif k not in self.cache:
                    busy[k] = threading.Event()
                    todo.append((k, self.command(alloc, attrs)))
        if todo:
            t = time.time()
            try:
                answers = self.pool.map([c for _, c in todo])
                with lock:
                    for (k, _), r in zip(todo, answers):
                        self.cache[k] = r
            finally:
                with lock:
                    for k, _ in todo:
                        busy.pop(k).set()
            self.evals += len(todo)
            self.clock('pob', t)
        for ev in wait:
            ev.wait()
        return [self.cache[k] for k in keys]

    def clock(self, phase, since):
        self.timing[phase] = self.timing.get(phase, 0.0) + time.time() - since

    def value(self, res):
        return O.value(res, self.kind)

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

    # ---- random trees -------------------------------------------------------------------------------------------
    def feasible(self, alloc, attrs):
        """Connected, no structural error, and every constraint met (one evaluation)."""
        if self.tr.unreachable(alloc) or [f for f in L.structural(self.tr, alloc, attrs) if f[0] == L.ERROR]:
            return False
        return not self.limits.broken(self.evaluate([(alloc, attrs)])[0])

    def movable(self, alloc, mode):
        return [i for i in self.tr.removable(alloc)
                if alloc[i] == mode and i not in self.pinned and not self.tr.is_global(i)]

    def random_swaps(self, alloc, attrs, k, rng, ok=None, tries=200):
        """k random one-for-one swaps inside random pools (a movable node out, a frontier node in), feasible and
        passing ok(alloc, attrs); None if `tries` attempts find none."""
        modes = [m for m, p in POOL_KEYS.items() if self.pool_limits.get(p)]
        for _ in range(tries):
            a, at = dict(alloc), dict(attrs)
            for _ in range(k):
                m = rng.choice(modes)
                rem = self.movable(a, m)
                if not rem:
                    break
                r = rng.choice(rem)
                del a[r]
                at.pop(r, None)
                front = [i for i in self.tr.frontier(a, m) if i != r and not (m and self.tr.is_global(i))]
                if not front:
                    break
                n = rng.choice(front)
                a[n] = m
                if self.tr.nodes[n].get('attr'):
                    at[n] = rng.choice(self.tr.nodes[n].get('options') or ['Strength', 'Dexterity', 'Intelligence'])
            else:
                if (ok is None or ok(a, at)) and self.feasible(a, at):
                    return a, at
        return None

    # ---- moves --------------------------------------------------------------------------------------------------
    def edits(self, alloc, attrs):
        return T.edits(self.budget_alloc, self.budget_attrs, alloc, attrs)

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
        alloc, attrs = dict(self.start_alloc), dict(self.start_attrs)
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
