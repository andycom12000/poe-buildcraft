"""Tree search, second version (v2): estimate many moves from single-node values, let PoB decide among the best.

Node values. What adding each nearby node alone changes, and what removing each allocated node alone changes, at the
current tree: the objective and every number the constraints look at (objective.con_vector). One PoB evaluation per
distinct (modKey, mode), because the worker adds and removes nodes whether or not they connect, so a node's effect does
not depend on where it sits. Values go stale as the tree changes; PoB checks every move anyway, so they are refreshed
only when no estimated move survives PoB, and nodes newly in reach get theirs on the way.

Moves, estimated by adding effects up; an estimate that misses a constraint (objective.Limits.violation) is marked
down by `penalty` x the current value per unit of violation:
  grow   a path of up to path_len new nodes in one pool, paid for, when the pool is full, by refunds from the same
         pool: twigs (a leaf and the chain of two-link nodes behind it), cheapest per point first, so a notable and
         its travel nodes can go together; a path of one node is a swap;
  attr   another attribute on an allocated attribute node.
A grow move whose estimate misses a constraint (the best `repair_top` of those per pool) gets up to `repairs` repairs:
the path of up to `repair_len` nodes, from any pool and refunded there, that improves the estimate most; so a node that
costs mana can come with a node that gives it back.
PoB evaluates the best estimates `verify` at a time (up to `chunks` batches) and the best allowed improvement is taken.

When nothing improves even with fresh values: kicks. Each removes a random twig of a few points and regrows them by
estimate; PoB evaluates a round of kicks together, and a better allowed tree is taken. The search stops after a kick
round that finds nothing.
"""
import random
import time

import lint as L
import objective as O
from search import Search

POOL_KEYS = {0: 'shared', 1: 'ws1', 2: 'ws2', 3: 'ws3'}


def vadd(a, b, sign=1):
    return {k: a[k] + sign * b.get(k, 0) for k in a}


class Search2(Search):
    def __init__(self, pool, tr, base_alloc, base_attrs, groups, kind, ehp_factor, max_edits, path_len,
                 pool_limits, log=print, start=None, verify=24, chunks=3, kicks=24, kick_size=(2, 5),
                 refund_top=60, repair_top=12, repairs=2, repair_len=4, penalty=2.0, seed=1):
        super().__init__(pool, tr, base_alloc, base_attrs, groups, kind, ehp_factor, max_edits, path_len,
                         pool_limits, log, start)
        self.verify, self.chunks, self.kicks, self.kick_size = verify, chunks, kicks, kick_size
        self.refund_top, self.penalty = refund_top, penalty
        self.repair_top, self.repairs, self.repair_len = repair_top, repairs, repair_len
        self.rng = random.Random(seed)
        self.modes = [m for m, k in POOL_KEYS.items() if self.pool_limits.get(k)]
        self.addv, self.remv = {}, {}       # key -> (objective change, con_vector change)
        self.node_eff = {}                  # node -> removal effect estimate for nodes added since the last refresh
        self.stale = True
        self.zero_vec = {k: 0.0 for k in O.con_vector(self.base, kind)}
        self.rounds = {'refresh': 0, 'grow': 0, 'kick': 0}

    # ---- node values --------------------------------------------------------------------------------------------
    def add_key(self, i, mode, attr=None):
        n = self.tr.nodes[i]
        if n.get('attr'):
            return ('attr', attr, mode)
        return (n.get('mk') or ('id', i), mode)

    def rem_key(self, i, alloc, attrs):
        n = self.tr.nodes[i]
        if n.get('attr'):
            return ('attr', attrs.get(i), alloc[i])
        return (n.get('mk') or ('id', i), alloc[i])

    def options(self, i):
        return self.tr.nodes[i].get('options') or ('Strength', 'Dexterity', 'Intelligence')

    def near(self, alloc):
        """{mode: {target: path}} for every pool."""
        return {m: self.tr.paths_from(alloc, m, self.path_len) for m in self.modes}

    def refresh(self, alloc, attrs, cur, full):
        """Node values at this tree: all of them (full) or only keys not known yet."""
        if full:
            self.addv, self.remv, self.node_eff = {}, {}, {}
            self.rounds['refresh'] += 1
        cv, cvec = self.value(cur), O.con_vector(cur, self.kind)
        states, keys = [], []
        seen_add, seen_rem = set(self.addv), set(self.remv)
        for m, paths in self.near(alloc).items():
            for v in paths:
                for opt in (self.options(v) if self.tr.nodes[v].get('attr') else (None,)):
                    k = self.add_key(v, m, opt)
                    if k in seen_add:
                        continue
                    seen_add.add(k)
                    a = dict(alloc)
                    a[v] = m
                    at = dict(attrs)
                    if opt:
                        at[v] = opt
                    states.append((a, at))
                    keys.append(('add', k))
        for i in alloc:
            if self.tr.is_start(i) or self.tr.is_asc(i) or i in self.pinned:
                continue
            k = self.rem_key(i, alloc, attrs)
            if k in seen_rem:
                continue
            seen_rem.add(k)
            a = dict(alloc)
            del a[i]
            states.append((a, {j: x for j, x in attrs.items() if j in a}))
            keys.append(('rem', k))
        for (kind, k), r in zip(keys, self.evaluate(states)):
            eff = (self.value(r) - cv, vadd(O.con_vector(r, self.kind), cvec, -1))
            (self.addv if kind == 'add' else self.remv)[k] = eff
        if full:
            self.stale = False

    def add_eff(self, i, mode, attr=None):
        return self.addv.get(self.add_key(i, mode, attr), (0.0, self.zero_vec))

    def rem_eff(self, i, alloc, attrs):
        if i in self.node_eff:
            return self.node_eff[i]
        return self.remv.get(self.rem_key(i, alloc, attrs), (0.0, self.zero_vec))

    def best_attr(self, i, mode):
        return max(self.options(i), key=lambda o: (self.add_eff(i, mode, o)[0], o == self.travel_attr))

    def score(self, dv, vec, cur_value):
        """An estimate's worth: the objective change, marked down for missing the constraints."""
        return dv - self.penalty * abs(cur_value) * self.limits.violation(vec)

    # ---- refunds ------------------------------------------------------------------------------------------------
    def twigs(self, alloc, mode, keep, most):
        """Removable units of this pool: a removable node and the two-link chain behind it, each prefix a unit."""
        tr = self.tr
        out = []
        for i in tr.removable(alloc, keep=keep):
            if alloc[i] != mode or i in self.pinned:
                continue
            chain = [i]
            cur = i
            while len(chain) < most:
                nb = [v for v in tr.adj[cur] if v in alloc and v not in chain]
                if len(nb) != 1:
                    break
                p = nb[0]
                if (alloc[p] != mode or p in self.pinned or p in keep or tr.is_start(p) or tr.is_asc(p)
                        or tr.is_global(p) or sum(1 for v in tr.adj[p] if v in alloc) != 2):
                    break
                chain.append(p)
                cur = p
            for k in range(1, len(chain) + 1):
                out.append(chain[:k])
        return out

    def refund(self, alloc, attrs, mode, r, keep, dv, vec, cur_value):
        """(alloc, removed, objective change, con_vector) after freeing r points of this pool: each step takes the
        unit whose removal lowers the score least per point. dv, vec: the estimate so far."""
        a = dict(alloc)
        removed = []
        while r > 0:
            units = self.twigs(a, mode, keep, r)
            if not units:
                return None
            here = self.score(dv, vec, cur_value)
            best = None
            for u in units:
                udv, uvec = dv, vec
                for i in u:
                    e = self.rem_eff(i, a, attrs)
                    udv += e[0]
                    uvec = vadd(uvec, e[1])
                loss = (here - self.score(udv, uvec, cur_value)) / len(u)
                if best is None or loss < best[0]:
                    best = (loss, u, udv, uvec)
            _, u, dv, vec = best
            for i in u:
                del a[i]
                removed.append(i)
            r -= len(u)
        if self.tr.unreachable(a):
            return None
        return a, removed, dv, vec

    # ---- moves --------------------------------------------------------------------------------------------------
    def path_eff(self, path, mode, pa):
        """(objective change, con_vector change) of adding a path, by adding up its nodes' effects."""
        dv, dvec = 0.0, self.zero_vec
        for v in path:
            e = self.add_eff(v, mode, pa.get(v))
            dv += e[0]
            dvec = vadd(dvec, e[1])
        return dv, dvec

    def repair(self, a, at, keep, dv, vec, cur_value, allp, cheap, helps):
        """Add up to `repairs` short paths (any pool, refunded in that pool) that bring the estimate back within the
        constraints. Returns (alloc, attrs, added, removed, objective change, con_vector)."""
        added, removed = [], []
        for _ in range(self.repairs):
            if self.limits.violation(vec) <= 0:
                break
            counts = self.tr.counts(a)
            here = self.score(dv, vec, cur_value)
            best = None
            idx = set()
            for f in self.limits.missed(vec):
                idx.update(helps.get(f, ()))
            for j in sorted(idx):
                m2, q, qa, qdv, qvec = allp[j]
                if len(q) > self.repair_len or any(v in a for v in q) or not any(
                        u in a for u in self.tr.adj[q[0]]):
                    continue
                r2 = max(0, len(q) - (self.pool_limits[POOL_KEYS[m2]] - counts[POOL_KEYS[m2]]))
                sc = self.score(dv + qdv - r2 * cheap.get(m2, 0.0), vadd(vec, qvec), cur_value)
                if sc > here and (best is None or sc > best[0]):
                    best = (sc, m2, q, qa, qdv, qvec, r2)
            if not best:
                break
            _, m2, q, qa, qdv, qvec, r2 = best
            a2 = dict(a)
            for v in q:
                a2[v] = m2
            if self.tr.unreachable(a2):
                break
            at2 = dict(at)
            at2.update(qa)
            dv2, vec2, rem2 = dv + qdv, vadd(vec, qvec), []
            if r2:
                rf = self.refund(a2, at2, m2, r2, keep | set(q), dv2, vec2, cur_value)
                if not rf:
                    break
                a2, rem2, dv2, vec2 = rf
            if self.tr.unreachable(a2):
                break
            a, at, dv, vec = a2, {i: x for i, x in at2.items() if i in a2}, dv2, vec2
            keep = keep | set(q)
            added += q
            removed += rem2
        return a, at, added, removed, dv, vec

    def grow_moves(self, alloc, attrs, cur):
        cur_value, cvec = self.value(cur), O.con_vector(cur, self.kind)
        counts = self.tr.counts(alloc)
        out = []
        near = self.near(alloc)
        allp = []           # every path in reach, for repairs: (mode, path, attrs, objective change, con change)
        for m, paths in near.items():
            for t, path in paths.items():
                pa = {v: self.best_attr(v, m) for v in path if self.tr.nodes[v].get('attr')}
                allp.append((m, path, pa) + self.path_eff(path, m, pa))
        helps = {}          # con_vector field -> the paths in allp that move it the good way (Req*: down)
        for j, (_, _, _, _, qvec) in enumerate(allp):
            for f, x in qvec.items():
                if (x < 0 if f.startswith('Req') else x > 0):
                    helps.setdefault(f, []).append(j)
        cheap = {}          # value lost by the cheapest one-point refund, per pool
        for m in near:
            pl = self.refund(alloc, attrs, m, 1, set(), 0.0, self.zero_vec, cur_value)
            cheap[m] = max(0.0, -pl[2]) if pl else 1e18
        for m in near:
            spare = self.pool_limits[POOL_KEYS[m]] - counts[POOL_KEYS[m]]
            # first pass: every gaining path with the refund planned on the tree without it (cheap, shared)
            plans = {}
            est = []
            for m_, path, pa, dv, dvec in allp:
                if m_ != m or dv <= 0:
                    continue
                r = max(0, len(path) - spare)
                if r not in plans:
                    plans[r] = self.refund(alloc, attrs, m, r, set(), 0.0, self.zero_vec, cur_value) if r else (
                        alloc, [], 0.0, self.zero_vec)
                pl = plans[r]
                if not pl:
                    continue
                vec = vadd(vadd(cvec, dvec), pl[3])
                est.append((self.score(dv + pl[2], vec, cur_value), dv + pl[2], dv, path, pa, dvec, r, pl))
            # second pass, for the best estimates and for the best ones held back only by the constraints: the refund
            # planned for the tree with the path, then repairs if the constraints are missed
            pick = sorted(est, key=lambda c: -c[0])[:self.refund_top]
            held = sorted((c for c in est if c[0] < c[1] - 1e-9), key=lambda c: -c[1])[:self.repair_top]
            seen = set()
            for _, _, dv, path, pa, dvec, r, pl in pick + held:
                if tuple(path) in seen:
                    continue
                seen.add(tuple(path))
                a = dict(alloc)
                for v in path:
                    a[v] = m
                at = dict(attrs)
                at.update(pa)
                vec = vadd(cvec, dvec)
                removed = []
                if r:
                    # the refund planned without the path, if the path does not hang on it and the constraints
                    # stay met (otherwise the refund should favour nodes that give back what the path costs)
                    a2 = {i: x for i, x in a.items() if i not in pl[1]}
                    if self.limits.violation(vadd(vec, pl[3])) <= 0 and not self.tr.unreachable(a2):
                        a, removed, dv, vec = a2, list(pl[1]), dv + pl[2], vadd(vec, pl[3])
                    else:
                        rf = self.refund(a, at, m, r, set(path), dv, vec, cur_value)
                        if not rf:
                            continue
                        a, removed, dv, vec = rf
                at = {i: x for i, x in at.items() if i in a}
                info = {'move': 'grow', 'mode': m, 'add': list(path), 'remove': removed}
                if self.limits.violation(vec) > 0:
                    a, at, fix, fix_rem, dv, vec = self.repair(a, at, set(path), dv, vec, cur_value, allp, cheap,
                                                               helps)
                    if fix:
                        info.update(add=list(path) + fix, remove=removed + fix_rem, repair=fix)
                out.append((self.score(dv, vec, cur_value), a, at, info))
        for i, x in attrs.items():
            if i not in alloc or i in self.pinned:
                continue
            for opt in self.options(i):
                if opt != x:
                    ea, er = self.add_eff(i, alloc[i], opt), self.rem_eff(i, alloc, attrs)
                    vec = vadd(vadd(cvec, ea[1]), er[1])
                    at = dict(attrs)
                    at[i] = opt
                    out.append((self.score(ea[0] + er[0], vec, cur_value), alloc, at,
                                {'move': 'attr', 'attr': i, 'to': opt}))
        return out

    def choose(self, cur_value, moves):
        """PoB evaluates the best estimates, `verify` at a time; the best allowed improvement of the first batch that
        has one, or None."""
        ranked = []
        for est, a, at, info in sorted(moves, key=lambda x: -x[0]):
            if est <= 0 or len(ranked) >= self.verify * self.chunks:
                break
            if self.edits(a, at) > self.max_edits or not self.pool_ok(a):
                continue
            if [f for f in L.structural(self.tr, a, at) if f[0] == L.ERROR]:
                continue
            ranked.append((est, a, at, info))
        for c in range(0, len(ranked), self.verify):
            batch = ranked[c:c + self.verify]
            best = None
            for (est, a, at, info), res in zip(batch, self.evaluate([(a, at) for _, a, at, _ in batch])):
                if self.limits.broken(res):
                    continue
                v = self.value(res)
                if v > cur_value * (1 + 1e-6) and (best is None or v > best[0]):
                    best = (v, a, at, dict(info, est=est), res)
            if best:
                return best
        return None

    # ---- kicks --------------------------------------------------------------------------------------------------
    def regrow(self, alloc, attrs, mode, points):
        a, at = dict(alloc), dict(attrs)
        while points > 0:
            best = None
            for t, path in self.tr.paths_from(a, mode, min(self.path_len, points)).items():
                pa = {v: self.best_attr(v, mode) for v in path if self.tr.nodes[v].get('attr')}
                g = sum(self.add_eff(v, mode, pa.get(v))[0] for v in path) / len(path)
                if best is None or g > best[0]:
                    best = (g, path, pa)
            if not best:
                break
            for v in best[1]:
                a[v] = mode
            at.update(best[2])
            points -= len(best[1])
        return a, at

    def kick_moves(self, alloc, attrs):
        out = []
        counts = self.tr.counts(alloc)
        modes = [m for m in self.modes if counts[POOL_KEYS[m]] > 2]
        for _ in range(self.kicks * 3):
            if len(out) >= self.kicks or not modes:
                break
            m = self.rng.choice(modes)
            size = self.rng.randint(*self.kick_size)
            units = [u for u in self.twigs(alloc, m, set(), size) if len(u) >= 2] or self.twigs(alloc, m, set(), size)
            if not units:
                continue
            u = self.rng.choice(units)
            a = {i: x for i, x in alloc.items() if i not in u}
            at = {i: x for i, x in attrs.items() if i in a}
            spare = self.pool_limits[POOL_KEYS[m]] - self.tr.counts(a)[POOL_KEYS[m]]
            a, at = self.regrow(a, at, m, spare)
            if a == alloc or self.tr.unreachable(a):
                continue
            out.append((1.0, a, at, {'move': 'kick', 'mode': m, 'remove': u,
                                     'add': sorted(i for i in a if i not in alloc)}))
        return out

    # ---- driver -------------------------------------------------------------------------------------------------
    def run(self):
        alloc, attrs = dict(self.start_alloc), dict(self.start_attrs)
        cur = self.evaluate([(alloc, attrs)])[0]
        self.refresh(alloc, attrs, cur, full=True)
        steps = []
        while True:
            t = time.time()
            self.rounds['grow'] += 1
            tg = time.time()
            moves = self.grow_moves(alloc, attrs, cur)
            self.clock('grow', tg)
            mv = self.choose(self.value(cur), moves)
            if not mv and self.stale:
                self.refresh(alloc, attrs, cur, full=True)
                continue
            if not mv:
                self.rounds['kick'] += 1
                tk = time.time()
                moves = self.kick_moves(alloc, attrs)
                self.clock('kick', tk)
                mv = self.choose(self.value(cur), moves)
                if not mv:
                    break
            v, new_alloc, new_attrs, info, res = mv
            for i in new_alloc:
                if i not in alloc:
                    e = self.add_eff(i, new_alloc[i], new_attrs.get(i))
                    self.node_eff[i] = (-e[0], {k: -x for k, x in e[1].items()})
            alloc, attrs, cur = new_alloc, new_attrs, res
            self.stale = True
            self.refresh(alloc, attrs, cur, full=False)
            info.update(value=v, edits=self.edits(alloc, attrs), seconds=round(time.time() - t, 1))
            steps.append(info)
            self.log('%s: %.0f (%+.2f%%) edits %d  %s  [%d evals]' % (
                info['move'], v, (v / self.base_value - 1) * 100, info['edits'],
                {k: info[k] for k in ('mode', 'add', 'remove', 'attr', 'to') if k in info}, self.evals))
        return alloc, attrs, steps
