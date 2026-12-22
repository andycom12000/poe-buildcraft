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
With `repool`, a shared path the shared pool has no room for may also be paid for by repooling instead of refunds:
shared nodes that only one weapon set needs (tree.repoolable: the chain to that set's nodes) move into that set while
it has room, the move that loses least by its estimate first. A node's move to a weapon set is measured like a
removal (one PoB evaluation per distinct key and set). Repooling alone changes little or nothing (the nodes stay), so
it is a way to pay for a path, not a move of its own: the shared points it frees are what it is worth.
With `bridge`, a shared path may also join two allocated nodes (tree.bridges): the nodes on the tree between them
that nothing else hangs on (tree.cycle_runs) may then go, so the tree takes another route; the run removed is the one
that frees most points, up to the path's cost, and loses least by its estimate; refunds pay for the rest. Paths from
the tree (paths_from) end at an unallocated node and refunds take only nodes nothing needs, so without it the route
to the pinned nodes never changes. A bridge that changes the route usually pays for itself only once the points it
frees are grown again, so with `bridge` every other restart (the odd ones) kicks instead of shaking: for every change
of route at the best tree (tree.kicks: a bridge that frees points goes in, part of the tree path it replaces goes),
the local search grows back from the changed tree, which may lose value and miss the constraints at first, with every
node value measured afresh; the best result that meets them is that restart's. Trying all of them costs a local search
each (there were 7 on a grown p7 tree), but one picked at random missed the one route that paid.
With `strip`, odd restarts may strip the best tree instead: back to its skeleton (tree.skeleton: start nodes,
ascendancy, pinned nodes and the paths joining them) and grown again, bridge moves off (as measured), then
`strip_shakes` shakes, each from the line's own best: on p7 the tree first grown back was worse than the one stripped
and only a shake after it gained, so it must not be judged against the best at once. The line's best counts if it
meets the constraints. With both, the odd restarts take turns: kick, strip, kick ...
With `forks` (a list of seeds), the part no seed changes runs once: the first local search and, when restart 1 kicks,
its kicks (they draw nothing). The rest runs once per seed, from the same tree and node values, with a generator of
that seed that first draws what restart 1 drew: each branch is the run with that seed (node values and skip_zero's
keys are copied back before each), and the best branch (allowed first, then value; the first of equals) is the result. The evaluation cache is shared, so a later branch may cost less
than its run alone. `prefix` and `fork_log` record the shared part and each branch.
A grow move whose estimate misses a constraint (the best `repair_top` of those per pool) gets up to `repairs` repairs:
the path of up to `repair_len` nodes, from any pool and refunded there, that improves the estimate most; so a node that
costs mana can come with a node that gives it back.
PoB evaluates the best estimates `verify` at a time (up to `chunks` batches) and the best allowed improvement is taken.

When no estimated move survives PoB: the values the best estimates rely on, and every allocated node's removal, are
measured again at the current tree, and one more try; then the tree is a local optimum. Restarts (iterated local
search): `restarts` times, the best tree so far is shaken by a few random changes (one-for-one swaps, and pool
changes of nodes the constraints do not depend on; feasible, within the edit budget) and searched from again; a better
result becomes the best. The number of changes is random in `shake`, or with `vns` (variable neighbourhood search) it
starts at the low end, grows by one after each restart that finds nothing better (up to 9) and goes back after one that
does. The evaluation cache and the node values are kept
across restarts, so a restart costs far less than the first search.
With `skip_zero`, the add keys once measured to change nothing at all are measured together, a pool at a time, and
alone only when their group changes something (check_zero).
With `kick_threads` > 1, a restart's kicks run in that many threads (kick_branches): each kick measures every node
value afresh at its own tree, so the trees are the same as one kick at a time. Each kick starts from the skip_zero
keys known before the kicks (one at a time, a kick starts from those the kicks before it left), so with skip_zero
the evaluations may differ a little; every state is still evaluated once. The solvers release the GIL, and PoB's
workers are shared.
With `shakes` > 1, wherever one tree is shaken (a shake restart, each of a strip's strip_shakes) that many are, drawn
one after the other from the same tree, and the best local search of them counts (allowed first, then value; the first
of equals). They run in kick_threads threads, each on a branch with a copy of the node values, so the trees do not
depend on the timing; afterwards the search holds the node values of the one kept, or those from before when none is
better. On p6, p7 and p8 the seeds differ only by their shakes, and most of what the restarts gained came from them.
"""
import copy
import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import lint as L
import objective as O
from search import POOL_KEYS, Search


NOT_RUN = object()     # restarts_from: restart 1's kick has not run yet


def vadd(a, b, sign=1):
    return {k: a[k] + sign * b.get(k, 0) for k in a}


def did(how, kicked, stripped):
    """What a restart did, for phase_log: its kicks, its strip line, or a shake (after kicks that grew back to
    nothing allowed, or a strip over the budget, the shake is the restart's)."""
    if kicked:
        return 'kick'
    if stripped:
        return 'strip'
    return '%s+shake' % how if how else 'shake'


class Search2(Search):
    def __init__(self, pool, tr, base_alloc, base_attrs, groups, kind, ehp_factor, max_edits, path_len,
                 pool_limits, log=print, start=None, budget_from=None, verify=24, chunks=3, restarts=6,
                 shake=(3, 6), refresh_top=80, refund_top=60, repair_top=12, repairs=2, repair_len=4, penalty=2.0,
                 seed=1, keystones=False, vns=False, cache=None, gems=None, limits=None, pins=None, repool=False,
                 bridge=False, strip=False, strip_shakes=3, forks=None, skip_zero=False, kick_threads=1,
                 shakes=1, model=None):
        super().__init__(pool, tr, base_alloc, base_attrs, groups, kind, ehp_factor, max_edits, path_len,
                         pool_limits, log, start, budget_from, keystones, cache, gems, limits, pins, model)
        self.verify, self.chunks, self.restarts, self.shake_size = verify, chunks, restarts, shake
        self.refresh_top = refresh_top
        self.vns, self.vns_max = vns, 9
        self.refund_top, self.penalty = refund_top, penalty
        self.repair_top, self.repairs, self.repair_len = repair_top, repairs, repair_len
        self.rng = random.Random(seed)
        self.modes = [m for m, k in POOL_KEYS.items() if self.pool_limits.get(k)]
        self.addv, self.remv = {}, {}       # key -> (objective change, con_vector change)
        self.repool_on = repool
        self.bridge_on = bridge
        self.strip_on, self.strip_shakes = strip, strip_shakes
        self.forks = list(forks) if forks else None
        self.prefix, self.fork_log = None, None     # with forks: what ran once, and each seed's branch
        self.skip_zero = skip_zero
        self.zero_keys = set()              # with skip_zero: add keys once measured to change nothing at all
        self.kick_threads = kick_threads
        self.shakes = shakes
        self.repv = {}                      # (removal key, weapon set) -> effect of moving the node into that set
        self.node_eff = {}                  # node -> removal effect estimate for nodes added since the last refresh
        self.zero_vec = {k: 0.0 for k in O.con_vector(self.base, kind)}
        self.rounds = {'refresh': 0, 'grow': 0, 'restart': 0}
        self.phase_log = []                 # record only: per restart, what it did, its wall seconds and evaluations
        self._near = (None, None)           # near(): the last tree and its paths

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
        """{mode: {target: path}} for every pool. The last tree's answer is kept: refresh and grow_moves ask for the
        same tree one after the other (callers do not change it)."""
        k = frozenset(alloc.items())
        if self._near[0] != k:
            self._near = (k, {m: self.tr.paths_from(alloc, m, self.path_len) for m in self.modes})
        return self._near[1]

    def refresh(self, alloc, attrs, cur, full):
        """Node values at this tree: all of them (full) or only keys not known yet."""
        if full:
            self.addv, self.remv, self.node_eff, self.repv = {}, {}, {}, {}
            self.rounds['refresh'] += 1
        cv, cvec = self.value(cur), O.con_vector(cur, self.kind)
        states, keys, zero = [], [], []
        seen_add, seen_rem = set(self.addv), set(self.remv)
        for m, paths in self.near(alloc).items():
            for v in paths:
                for opt in (self.options(v) if self.tr.nodes[v].get('attr') else (None,)):
                    k = self.add_key(v, m, opt)
                    if k in seen_add:
                        continue
                    seen_add.add(k)
                    if k in self.zero_keys:
                        zero.append((k, v, m))
                        continue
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
        if self.repool_on:
            seen_rep = set(self.repv)
            for i, k in sorted(self.tr.repoolable(alloc, self.pinned).items()):
                rk = self.rep_key(i, alloc, attrs, k)
                if rk in seen_rep:
                    continue
                seen_rep.add(rk)
                a = dict(alloc)
                a[i] = k
                states.append((a, attrs))
                keys.append(('rep', rk))
        dicts = {'add': self.addv, 'rem': self.remv, 'rep': self.repv}
        for (kind, k), r in zip(keys, self.evaluate(states)):
            dicts[kind][k] = (self.value(r) - cv, vadd(O.con_vector(r, self.kind), cvec, -1))
            if kind == 'add':
                self.note_zero(k)
        self.check_zero(alloc, attrs, cv, cvec, zero)

    @staticmethod
    def nothing(eff):
        return eff[0] == 0.0 and all(x == 0.0 for x in eff[1].values())

    def note_zero(self, k):
        """With skip_zero, remember an add key whose effect was measured exactly nothing (PoB gave the same numbers
        with the node as without): later it is checked with the others like it (check_zero) instead of alone. On p8
        76% of the add keys in a planning step's reach were such keys."""
        if self.skip_zero and self.nothing(self.addv[k]):
            self.zero_keys.add(k)

    def check_zero(self, alloc, attrs, cv, cvec, pend):
        """The add keys pend [(key, node, mode)], once measured to change nothing, at this tree: all their nodes of a
        pool go on the tree at once, one evaluation; a group that changes nothing keeps its keys at nothing, any other
        is split in halves and checked again, down to single keys, which take their own effect (and leave zero_keys
        when it is not nothing). A key that was nothing does not stay so: on p6, conditional notables (spell damage
        while skills cost life, cold damage) gained their value once other nodes were taken, and taking them as
        nothing lost 4.5 points of the result. Only an exact cancellation inside a group could still hide one."""
        by_mode = {}
        for item in pend:
            by_mode.setdefault(item[2], []).append(item)
        groups = [by_mode[m] for m in sorted(by_mode)]
        while groups:
            states = []
            for g in groups:
                a = dict(alloc)
                for _, v, m in g:
                    a[v] = m
                states.append((a, attrs))
            split = []
            for g, r in zip(groups, self.evaluate(states)):
                eff = (self.value(r) - cv, vadd(O.con_vector(r, self.kind), cvec, -1))
                if len(g) == 1:
                    self.addv[g[0][0]] = eff
                    if not self.nothing(eff):
                        self.zero_keys.discard(g[0][0])
                elif self.nothing(eff):
                    for k, _, _ in g:
                        self.addv[k] = (eff[0], dict(eff[1]))
                else:
                    h = len(g) // 2
                    split += [g[:h], g[h:]]
            groups = split

    def add_eff(self, i, mode, attr=None):
        return self.addv.get(self.add_key(i, mode, attr), (0.0, self.zero_vec))

    def rem_eff(self, i, alloc, attrs):
        if i in self.node_eff:
            return self.node_eff[i]
        return self.remv.get(self.rem_key(i, alloc, attrs), (0.0, self.zero_vec))

    def rep_key(self, i, alloc, attrs, k):
        return (self.rem_key(i, alloc, attrs), k)

    def rep_eff(self, i, k, alloc, attrs):
        """Moving shared node i into weapon set k: measured (repv), or else its removal plus its add in that set."""
        e = self.repv.get(self.rep_key(i, alloc, attrs, k))
        if e is not None:
            return e
        er, ea = self.rem_eff(i, alloc, attrs), self.add_eff(i, k, attrs.get(i))
        return er[0] + ea[0], vadd(er[1], ea[1])

    def best_attr(self, i, mode):
        return max(self.options(i), key=lambda o: (self.add_eff(i, mode, o)[0], o == self.travel_attr))

    def score(self, dv, vec, cur_value):
        """An estimate's worth: the objective change, marked down for missing the constraints."""
        return dv - self.penalty * abs(cur_value) * self.limits.violation(vec)

    # ---- refunds ------------------------------------------------------------------------------------------------
    def twigs(self, alloc, mode, keep, most, rem=None):
        """Removable units of this pool: a removable node and the two-link chain behind it, each prefix a unit.
        rem: the removable nodes, if known (else tree.removable)."""
        tr = self.tr
        out = []
        for i in (rem if rem is not None else tr.removable(alloc, keep=keep)):
            if alloc.get(i) != mode or i in self.pinned or i in keep:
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

    def refund(self, alloc, attrs, mode, r, keep, dv, vec, cur_value, rem=None):
        """(alloc, removed, objective change, con_vector) after freeing r points of this pool: each step takes the
        unit whose removal lowers the score least per point. dv, vec: the estimate so far. rem: the removable nodes of
        alloc, if known; it is kept up to date as units go (a node left as a leaf joins it), and the result is checked
        for connection at the end."""
        tr = self.tr
        a = dict(alloc)
        R = set(rem) if rem is not None else set(tr.removable(a, keep=keep))
        removed = []
        mark = self.penalty * abs(cur_value)
        viol = self.limits.violation_sum
        while r > 0:
            units = self.twigs(a, mode, keep, r, R)
            if not units:
                return None
            here = self.score(dv, vec, cur_value)
            # score(dv', vec') <= dv', so (here - dv') / len is a lower bound of a unit's loss per point: units are
            # tried in that order, and the search stops once the bound passes the best loss found. Same choice as
            # trying them all (ties: the first unit in twigs order).
            effs = {}
            cand = []
            for n, u in enumerate(units):
                udv = dv
                for i in u:
                    e = effs.get(i)
                    if e is None:
                        e = effs[i] = self.rem_eff(i, a, attrs)
                    udv += e[0]
                cand.append(((here - udv) / len(u), n, u, udv))
            cand.sort(key=lambda c: (c[0], c[1]))
            best = None
            for lb, n, u, udv in cand:
                if best is not None and lb > best[0]:
                    break
                # score(udv, vec + the unit's effects), the last effect added inside violation_sum
                pre = vec
                for i in u[:-1]:
                    pre = vadd(pre, effs[i][1])
                loss = (here - (udv - mark * viol(pre, effs[u[-1]][1]))) / len(u)
                if best is None or (loss, n) < (best[0], best[1]):
                    best = (loss, n, u, udv, pre)
            _, _, u, dv, pre = best
            vec = vadd(pre, effs[u[-1]][1])
            for i in u:
                del a[i]
                removed.append(i)
                R.discard(i)
            for p in tr.adj[u[-1]]:
                if (p in a and p in tr.main_set and p not in keep
                        and sum(1 for v in tr.adj[p] if v in a) == 1):
                    R.add(p)
            r -= len(u)
        if tr.unreachable(a):
            return None
        return a, removed, dv, vec

    def repool(self, alloc, attrs, r, keep, dv, vec, cur_value):
        """(alloc, moved, objective change, con_vector) after freeing r shared points by moving shared nodes that only
        one weapon set needs into that set while it has room (tree.repoolable), each step the one whose estimate loses
        least (ties: the lower node id); None if r points cannot be freed so. dv, vec: the estimate so far."""
        tr = self.tr
        a = dict(alloc)
        counts = tr.counts(a)
        room = {k: self.pool_limits.get(POOL_KEYS[k], 0) - counts[POOL_KEYS[k]] for k in (1, 2, 3)}
        keep = set(keep) | self.pinned
        moved = []
        while r > 0:
            here = self.score(dv, vec, cur_value)
            best = None
            for i, k in sorted(tr.repoolable(a, keep).items()):
                if room[k] <= 0:
                    continue
                e = self.rep_eff(i, k, a, attrs)
                loss = here - self.score(dv + e[0], vadd(vec, e[1]), cur_value)
                if best is None or loss < best[0]:
                    best = (loss, i, k, e)
            if best is None:
                return None
            _, i, k, e = best
            a[i] = k
            room[k] -= 1
            dv, vec = dv + e[0], vadd(vec, e[1])
            moved.append(i)
            r -= 1
        return a, moved, dv, vec

    def attached(self, path, mode, alloc, gone=()):
        """Whether a path of this mode, from paths_from on alloc, still hangs on alloc once the nodes `gone` are
        removed: some node next to it is allocated, not gone, and one the path's mode may connect through."""
        tr = self.tr
        for v in path:
            for u in tr.adj[v]:
                if u in alloc and u not in gone and (
                        u in tr.start_set and not tr.is_asc(u) or alloc[u] == 0 or (mode and alloc[u] == mode)):
                    return True
        return False

    # ---- moves --------------------------------------------------------------------------------------------------
    def path_eff(self, path, mode, pa):
        """(objective change, con_vector change) of adding a path, by adding up its nodes' effects."""
        dv, dvec = 0.0, self.zero_vec
        for v in path:
            e = self.add_eff(v, mode, pa.get(v))
            dv += e[0]
            dvec = vadd(dvec, e[1])
        return dv, dvec

    def repair(self, a, at, keep, dv, vec, cur_value, allp, cheap, helps, tried=None):
        """Add up to `repairs` short paths (any pool, refunded in that pool) that bring the estimate back within the
        constraints. Returns (alloc, attrs, added, removed, objective change, con_vector).
        tried: a dict kept for one grow_moves round (allp and helps fixed): missed fields -> the paths to try."""
        added, removed = [], []
        adj = self.tr.adj
        mark = self.penalty * abs(cur_value)
        viol = self.limits.violation_sum
        for _ in range(self.repairs):
            if self.limits.violation(vec) <= 0:
                break
            counts = self.tr.counts(a)
            here = self.score(dv, vec, cur_value)
            best = None
            missed = tuple(self.limits.missed(vec))
            cand = tried.get(missed) if tried is not None else None
            if cand is None:
                idx = set()
                for f in missed:
                    idx.update(helps.get(f, ()))
                cand = [j for j in sorted(idx) if len(allp[j][1]) <= self.repair_len]
                if tried is not None:
                    tried[missed] = cand
            # A path is taken if its score beats `top` (here, then the best so far): the same choice as scoring every
            # path in this order. The score is the objective change x marked down by mark x violation >= 0, so it is
            # at most x (in floating point too): a path with x <= top is skipped without working out its violation.
            top = here
            spare = {}
            for j in cand:
                m2, q, qa, qdv, qvec = allp[j]
                s = spare.get(m2)
                if s is None:
                    s = spare[m2] = self.pool_limits[POOL_KEYS[m2]] - counts[POOL_KEYS[m2]]
                r2 = max(0, len(q) - s)
                x = dv + qdv - r2 * cheap.get(m2, 0.0)
                if x <= top and mark >= 0:
                    continue
                if any(v in a for v in q) or not any(u in a for u in adj[q[0]]):
                    continue
                sc = x - mark * viol(vec, qvec)
                if sc > top:
                    best = (sc, m2, q, qa, qdv, qvec, r2)
                    top = sc
            if not best:
                break
            _, m2, q, qa, qdv, qvec, r2 = best
            # a is connected, so the path is iff it hangs on a node of a it may connect through
            if not self.attached(q, m2, a):
                break
            a2 = dict(a)
            for v in q:
                a2[v] = m2
            at2 = dict(at)
            at2.update(qa)
            dv2, vec2, rem2 = dv + qdv, vadd(vec, qvec), []
            if r2:
                rf = self.refund(a2, at2, m2, r2, keep | set(q), dv2, vec2, cur_value)
                if not rf:
                    break
                a2, rem2, dv2, vec2 = rf      # refund checked the connection
            a, at, dv, vec = a2, {i: x for i, x in at2.items() if i in a2}, dv2, vec2
            keep = keep | set(q)
            added += q
            removed += rem2
        return a, at, added, removed, dv, vec

    def grow_moves(self, alloc, attrs, cur, mend=False):
        cur_value, cvec = self.value(cur), O.con_vector(cur, self.kind)
        counts = self.tr.counts(alloc)
        out = []
        near = self.near(alloc)
        allp = []           # every path in reach, for repairs: (mode, path, attrs, objective change, con change)
        nodes = self.tr.nodes
        for m, paths in near.items():
            # A path is the path to its second-to-last node plus its target (paths_from), and that one comes first:
            # each path's attributes and effect (path_eff) are its prefix's plus the target's, the same sums in the
            # same order.
            got = {}
            for t, path in paths.items():
                if len(path) > 1:
                    ppa, dv, dvec = got[path[-2]]
                    pa = dict(ppa)
                else:
                    pa, dv, dvec = {}, 0.0, self.zero_vec
                if nodes[t].get('attr'):
                    pa[t] = self.best_attr(t, m)
                e = self.add_eff(t, m, pa.get(t))
                dv, dvec = dv + e[0], vadd(dvec, e[1])
                got[t] = (pa, dv, dvec)
                allp.append((m, path, pa, dv, dvec))
        tried = {}          # repair: missed constraints -> the paths to try
        helps = {}          # con_vector field -> the paths in allp that move it the good way (Req*: down)
        for f in self.zero_vec:
            if f.startswith('Req'):
                h = [j for j, p in enumerate(allp) if p[4][f] < 0]
            else:
                h = [j for j, p in enumerate(allp) if p[4][f] > 0]
            if h:
                helps[f] = h
        # mend: on a tree that misses the constraints, paths that only help with them are moves too
        mending = set()
        for f in (self.limits.missed(cvec) if mend else ()):
            mending.update(helps.get(f, ()))
        R0 = self.tr.removable(alloc)   # once per round; each use below adjusts it
        cheap = {}          # value lost by the cheapest one-point refund, per pool
        for m in near:
            pl = self.refund(alloc, attrs, m, 1, set(), 0.0, self.zero_vec, cur_value, R0)
            cheap[m] = max(0.0, -pl[2]) if pl else 1e18
        for m in near:
            spare = self.pool_limits[POOL_KEYS[m]] - counts[POOL_KEYS[m]]
            # first pass: every gaining path with the refund planned on the tree without it (cheap, shared)
            plans = {}
            rplans = {}     # with repool: the shared points freed by moving nodes into a weapon set instead
            est = []
            for j, (m_, path, pa, dv, dvec) in enumerate(allp):
                if m_ != m or (dv <= 0 and j not in mending):
                    continue
                r = max(0, len(path) - spare)
                if r not in plans:
                    plans[r] = self.refund(alloc, attrs, m, r, set(), 0.0, self.zero_vec, cur_value, R0) if r else (
                        alloc, [], 0.0, self.zero_vec)
                pl = plans[r]
                if pl:
                    vec = vadd(vadd(cvec, dvec), pl[3])
                    est.append((self.score(dv + pl[2], vec, cur_value), dv + pl[2], dv, path, pa, dvec, r, pl,
                                'refund'))
                if r and m == 0 and self.repool_on:
                    if r not in rplans:
                        rplans[r] = self.repool(alloc, attrs, r, set(), 0.0, self.zero_vec, cur_value)
                    rp = rplans[r]
                    if rp:
                        vec = vadd(vadd(cvec, dvec), rp[3])
                        est.append((self.score(dv + rp[2], vec, cur_value), dv + rp[2], dv, path, pa, dvec, r, rp,
                                    'repool'))
            if m == 0 and self.bridge_on:
                for u, path, w in self.tr.bridges(alloc, self.path_len):
                    pa = {v: self.best_attr(v, m) for v in path if nodes[v].get('attr')}
                    dv, dvec = self.path_eff(path, m, pa)
                    need = max(1, len(path) - spare)
                    best = None
                    for run in self.tr.cycle_runs(alloc, u, w, self.pinned):
                        k = min(need, len(run))
                        for j in range(len(run) - k + 1):
                            win = run[j:j + k]
                            sdv, svec = 0.0, self.zero_vec
                            for i in win:
                                e = self.rem_eff(i, alloc, attrs)
                                sdv, svec = sdv + e[0], vadd(svec, e[1])
                            key = (k, self.score(dv + sdv, vadd(vadd(cvec, dvec), svec), cur_value))
                            if best is None or key > best[0]:
                                best = (key, win, sdv, svec)
                    if best is None:
                        continue
                    _, win, sdv, svec = best
                    extra = max(0, len(path) - spare - len(win))
                    xdv, xvec = 0.0, self.zero_vec
                    if extra:
                        if extra not in plans:
                            plans[extra] = self.refund(alloc, attrs, m, extra, set(), 0.0, self.zero_vec, cur_value,
                                                       R0)
                        if not plans[extra]:
                            continue
                        xdv, xvec = plans[extra][2], plans[extra][3]
                    tot = dv + sdv + xdv
                    if tot <= 0:
                        continue
                    vec = vadd(vadd(vadd(cvec, dvec), svec), xvec)
                    est.append((self.score(tot, vec, cur_value), tot, dv, path, pa, dvec, extra, (win, sdv, svec),
                                'bridge'))
            # second pass, for the best estimates and for the best ones held back only by the constraints: the refund
            # planned for the tree with the path, then repairs if the constraints are missed
            pick = sorted(est, key=lambda c: -c[0])[:self.refund_top]
            held = sorted((c for c in est if c[0] < c[1] - 1e-9), key=lambda c: -c[1])[:self.repair_top]
            seen = set()
            for _, _, dv, path, pa, dvec, r, pl, how in pick + held:
                if (tuple(path), how) in seen:
                    continue
                seen.add((tuple(path), how))
                a = dict(alloc)
                for v in path:
                    a[v] = m
                at = dict(attrs)
                at.update(pa)
                vec = vadd(cvec, dvec)
                removed, moved, bridged = [], [], []
                if how == 'bridge':
                    # the run on the cycle goes; refunds on the tree with the path pay for the rest
                    win, sdv, svec = pl
                    for i in win:
                        del a[i]
                    dv, vec, removed, bridged = dv + sdv, vadd(vec, svec), list(win), list(win)
                    if r:
                        rf = self.refund(a, at, m, r, set(path), dv, vec, cur_value)
                        if not rf:
                            continue
                        a, more, dv, vec = rf
                        removed += more
                    if self.tr.unreachable(a):
                        continue
                elif how == 'repool':
                    # the repool planned without the path: the path must hang on a node still shared
                    if not self.attached(path, m, pl[0]):
                        continue
                    a = dict(pl[0])
                    for v in path:
                        a[v] = m
                    if self.tr.unreachable(a):
                        continue
                    moved, dv, vec = list(pl[1]), dv + pl[2], vadd(vec, pl[3])
                elif r:
                    # the refund planned without the path, if the path does not hang on it and the constraints
                    # stay met (otherwise the refund should favour nodes that give back what the path costs)
                    gone = set(pl[1])
                    if (self.limits.violation(vadd(vec, pl[3])) <= 0 and not gone & set(path)
                            and self.attached(path, m, alloc, gone)):
                        a = {i: x for i, x in a.items() if i not in gone}
                        a, removed, dv, vec = a, list(pl[1]), dv + pl[2], vadd(vec, pl[3])
                    else:
                        # the nodes the path hangs on are no longer removable
                        hang = {u for v in path for u in self.tr.adj[v] if u in alloc}
                        rf = self.refund(a, at, m, r, set(path), dv, vec, cur_value, [i for i in R0 if i not in hang])
                        if not rf:
                            continue
                        a, removed, dv, vec = rf
                at = {i: x for i, x in at.items() if i in a}
                info = {'move': 'grow', 'mode': m, 'add': list(path), 'remove': removed}
                if moved:
                    info['repool'] = moved
                if bridged:
                    info['bridge'] = bridged
                if self.limits.violation(vec) > 0:
                    a, at, fix, fix_rem, dv, vec = self.repair(a, at, set(path), dv, vec, cur_value, allp, cheap,
                                                               helps, tried)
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

    def choose(self, cur_value, moves, cur=None, closer_ok=False):
        """PoB evaluates the best estimates, `verify` at a time; the best allowed improvement of the first batch that
        has one, or None. When the current tree (cur) misses the constraints (a keystone scenario's start, a tree grown
        from a skeleton), estimates are measured against its own marked-down score and any allowed tree is an
        improvement; with closer_ok, if none is allowed, the one with the best marked-down score, if better than the
        current tree's: the search walks towards the constraints a move at a time."""
        ok = cur is None or not self.limits.broken(cur)
        here = 0.0 if ok else self.score(0.0, O.con_vector(cur, self.kind), cur_value)
        ranked = []
        for est, a, at, info in sorted(moves, key=lambda x: -x[0]):
            if est <= here or len(ranked) >= self.verify * self.chunks:
                break
            if self.edits(a, at) > self.max_edits or not self.pool_ok(a):
                continue
            if [f for f in L.structural(self.tr, a, at) if f[0] == L.ERROR]:
                continue
            ranked.append((est, a, at, info))
        closer = None       # current tree broken and nothing allowed yet: the one that misses by the least
        for c in range(0, len(ranked), self.verify):
            batch = ranked[c:c + self.verify]
            best = None
            for (est, a, at, info), res in zip(batch, self.evaluate([(a, at) for _, a, at, _ in batch])):
                v = self.value(res)
                if self.limits.broken(res):
                    if not ok and closer_ok:
                        sc = self.score(v - cur_value, O.con_vector(res, self.kind), cur_value)
                        if sc > here + 1e-9 and (closer is None or sc > closer[0]):
                            closer = (sc, (v, a, at, dict(info, est=est, closer=True), res))
                    continue
                if (not ok or v > cur_value * (1 + 1e-6)) and (best is None or v > best[0]):
                    best = (v, a, at, dict(info, est=est), res)
            if best:
                return best
        return closer[1] if closer else None

    # ---- restarts -----------------------------------------------------------------------------------------------
    def con_free(self, i, alloc, attrs):
        """Whether removing node i changes none of the numbers the constraints look at (so it may change pool: the
        constraints are read with weapon set I active, and a defence or sustain node moved to a weapon set would only
        count while that set is)."""
        return all(abs(x) < 1e-6 for x in self.rem_eff(i, alloc, attrs)[1].values())

    def shake(self, alloc, attrs, k, rng, tries=50):
        """k random changes, each either a one-for-one swap inside a pool or a pool change: a node the constraints do
        not depend on (con_free) moves to another pool, which gives up a random node, and its old pool takes a random
        frontier node. Feasible and within the edit budget, or None."""
        modes = [m for m in self.modes if self.pool_limits.get(POOL_KEYS[m])]
        for _ in range(tries):
            a, at = dict(alloc), dict(attrs)
            for _ in range(k):
                if len(modes) > 1 and rng.random() < 0.5:
                    m = rng.choice(modes)
                    cand = [i for i in self.movable(a, m)
                            if alloc.get(i) == m and attrs.get(i) == at.get(i) and self.con_free(i, alloc, attrs)]
                    if not cand:
                        continue
                    j = rng.choice(cand)
                    b = rng.choice([x for x in modes if x != m])
                    a[j] = b
                    if self.tr.unreachable(a):
                        a[j] = m
                        continue
                    out = [i for i in self.movable(a, b) if i != j]
                    if not out:
                        a[j] = m
                        continue
                    o = rng.choice(out)
                    del a[o]
                    at.pop(o, None)
                    front = [i for i in self.tr.frontier(a, m) if i != o and not (m and self.tr.is_global(i))]
                    if not front:
                        break
                    n = rng.choice(front)
                    a[n] = m
                else:
                    r = self.random_swaps(a, at, 1, rng, tries=1)
                    if not r:
                        continue
                    a, at = r
                    continue
                if self.tr.nodes[n].get('attr'):
                    at[n] = self.travel_attr
            else:
                if self.edits(a, at) <= self.max_edits and not self.tr.unreachable(a) and self.feasible(a, at):
                    return a, at
        return None

    # ---- driver -------------------------------------------------------------------------------------------------
    def kicks(self, alloc, attrs):
        """[(alloc, attrs)]: every change of route (tree.kicks), new attribute nodes on travel_attr, within the edit
        budget and the pools. Unlike shake, they need not meet the constraints."""
        out = []
        for path, gone in self.tr.kicks(alloc, self.path_len, self.pinned):
            a = {i: m for i, m in alloc.items() if i not in gone}
            at = {i: x for i, x in attrs.items() if i in a}
            for v in path:
                a[v] = 0
                if self.tr.nodes[v].get('attr'):
                    at[v] = self.travel_attr
            if self.edits(a, at) <= self.max_edits and self.pool_ok(a) and not self.tr.unreachable(a):
                out.append((a, at))
        return out

    def kick(self, alloc, attrs, r):
        """(the best allowed tree grown back from a change of route, its steps, how many were tried), or None when
        there is no change of route or none grows back to an allowed tree."""
        got, n = None, 0
        self.rounds['kick'] = self.rounds.get('kick', 0) + 1
        starts = self.kicks(alloc, attrs)
        if self.kick_threads > 1 and len(starts) > 1:
            runs = self.kick_branches(starts, r)
        else:
            runs = (self.kick_run(self, a0, at0, r) for a0, at0 in starts)
        for res, trail in runs:
            n += 1
            self.log('restart %d kick %d: %.0f (%+.2f%%)%s  [%d evals]' % (
                r, n, self.value(res[2]), (self.value(res[2]) / self.base_value - 1) * 100,
                ' (breaks a constraint)' if self.limits.broken(res[2]) else '', self.evals))
            if not self.limits.broken(res[2]) and (got is None or self.value(res[2]) > self.value(got[0][2])):
                got = (res, trail)
        return got and got + (n,)

    @staticmethod
    def kick_run(s, a0, at0, r, full=True):
        """One kick's (or, full False, one shake's) local search on the search s: (result, its steps)."""
        c0 = s.evaluate([(a0, at0)])[0]
        s.refresh(a0, at0, c0, full=full)
        trail = []
        return s.local(a0, at0, c0, trail, r), trail

    def kick_branches(self, starts, r):
        """With kick_threads: the kicks' local searches in threads, each on a branch (a copy of the search sharing
        its pool and cache), in the order of starts. Each kick refreshes every node value first, so a kick's result
        does not depend on the ones before it: the trees are those of one kick at a time (the module's note on
        kick_threads). Afterwards the search holds the last kick's node values, as after one at a time."""
        shared = (threading.Lock(), {})
        branches = [self.branch(shared) for _ in starts]
        with ThreadPoolExecutor(min(self.kick_threads, len(starts))) as ex:
            outs = list(ex.map(lambda bs: self.kick_run(bs[0], bs[1][0], bs[1][1], r), zip(branches, starts)))
        for b in branches:
            self.merge_branch(b)
        last = branches[-1]
        self.addv, self.remv, self.node_eff, self.repv, self._near = last.addv, last.remv, last.node_eff, last.repv, \
            last._near
        return outs

    def shake_branches(self, best, sizes, r):
        """With shakes: the best local search from this tree (alloc, attrs, result) shaken by each of sizes, and its
        steps, or None when no shake was found (the module's note on shakes)."""
        starts = [s for s in [self.shake(best[0], best[1], k, self.rng) for k in sizes] if s]
        if not starts:
            return None
        shared = (threading.Lock(), {})
        branches = [self.branch(shared) for _ in starts]
        for b in branches:
            b.addv, b.remv, b.node_eff, b.repv = dict(self.addv), dict(self.remv), dict(self.node_eff), dict(self.repv)
        with ThreadPoolExecutor(min(self.kick_threads, len(starts))) as ex:
            outs = list(ex.map(lambda bs: self.kick_run(bs[0], bs[1][0], bs[1][1], r, full=False),
                               zip(branches, starts)))
        for b in branches:
            self.merge_branch(b)
        n = max(range(len(outs)), key=lambda i: (self.rank(outs[i][0]), -i))
        if self.beats(outs[n][0], best):
            b = branches[n]
            self.addv, self.remv, self.node_eff, self.repv, self._near = b.addv, b.remv, b.node_eff, b.repv, b._near
        return outs[n]

    def rank(self, res):
        """How good a result (alloc, attrs, PoB's answer) is: allowed first, then its value."""
        return not self.limits.broken(res[2]), self.value(res[2])

    def beats(self, got, best):
        """An allowed tree beats one that misses a constraint, whatever their values; else the value decides."""
        ok, v = self.rank(best)
        return self.rank(got) > (ok, v * (1 + 1e-6))

    def branch(self, shared):
        """A copy of the search for one thread of kick_branches: its own node values, skip_zero keys (a copy of
        the search's), counters and timing; the pool, cache and everything read-only shared."""
        b = copy.copy(self)
        b.addv, b.remv, b.node_eff, b.repv = {}, {}, {}, {}
        b.zero_keys = set(self.zero_keys)
        b._near = (None, None)
        b.rounds = dict.fromkeys(self.rounds, 0)
        b.timing = {}
        b.evals = 0
        b.evaluate = lambda states: b.evaluate_shared(states, shared)
        return b

    def merge_branch(self, b):
        """Add what a branch counted and learned to the search."""
        self.evals += b.evals
        for d, src in ((self.rounds, b.rounds), (self.timing, b.timing)):
            for k, v in src.items():
                d[k] = d.get(k, 0) + v
        self.zero_keys |= b.zero_keys

    def strip_line(self, alloc, attrs, r):
        """(the best allowed tree of a line from the skeleton of this tree, its steps), or None when the skeleton is
        over the edit budget or the line ends missing a constraint (see the module's note on `strip`)."""
        a, at = self.tr.skeleton(alloc, attrs, self.pinned)
        if self.edits(a, at) > self.max_edits:
            return None
        self.rounds['strip'] = self.rounds.get('strip', 0) + 1
        bridge, self.bridge_on = self.bridge_on, False
        try:
            c = self.evaluate([(a, at)])[0]
            self.refresh(a, at, c, full=True)
            trail = []
            got = self.local(a, at, c, trail, r)
            self.log('restart %d strip: %.0f (%+.2f%%)  [%d evals]' % (
                r, self.value(got[2]), (self.value(got[2]) / self.base_value - 1) * 100, self.evals))
            line = [round(self.value(got[2]), 1)]       # record only: the line's value after each search
            if self.phase_log:
                self.phase_log[-1]['line'] = line
            for _ in range(self.strip_shakes):
                if self.shakes > 1:
                    out = self.shake_branches(got, [self.rng.randint(*self.shake_size) for _ in range(self.shakes)], r)
                    if not out:
                        continue
                    res, more = out
                else:
                    shaken = self.shake(got[0], got[1], self.rng.randint(*self.shake_size), self.rng)
                    if not shaken:
                        continue
                    c0 = self.evaluate([shaken])[0]
                    self.refresh(shaken[0], shaken[1], c0, full=False)
                    more = []
                    res = self.local(shaken[0], shaken[1], c0, more, r)
                line.append(round(self.value(res[2]), 1))
                if self.beats(res, got):
                    got = res
                    trail += more
                    self.log('restart %d strip, shaken: %.0f (%+.2f%%)  [%d evals]' % (
                        r, self.value(got[2]), (self.value(got[2]) / self.base_value - 1) * 100, self.evals))
        finally:
            self.bridge_on = bridge
        return None if self.limits.broken(got[2]) else (got, trail)

    def refresh_for(self, alloc, attrs, cur, moves):
        """Measure again, at this tree, the values the best estimated moves rely on (their new nodes) and every
        allocated node's removal; the rest stay as they are."""
        drop_add = set()
        for est, a, at, info in sorted(moves, key=lambda x: -x[0])[:self.refresh_top]:
            for v in info.get('add', ()):
                drop_add.add(self.add_key(v, a[v], at.get(v)) if v in a else None)
            if info.get('move') == 'attr':
                drop_add.add(self.add_key(info['attr'], alloc[info['attr']], info['to']))
        for k in drop_add:
            self.addv.pop(k, None)
        self.remv = {}
        self.repv = {}
        self.node_eff = {}
        self.rounds['refresh'] += 1
        self.refresh(alloc, attrs, cur, full=False)

    def local(self, alloc, attrs, cur, steps, tag):
        """Grow moves until none is left; when stuck, one refresh_for and another try."""
        refreshed = False
        while True:
            t = time.time()
            self.rounds['grow'] += 1
            tg = time.time()
            moves = self.grow_moves(alloc, attrs, cur)
            mv = self.choose(self.value(cur), moves, cur)
            if not mv and self.limits.broken(cur):
                # nothing allowed within a gaining move: moves that only mend, and steps that only get closer
                moves = self.grow_moves(alloc, attrs, cur, mend=True)
                mv = self.choose(self.value(cur), moves, cur, closer_ok=True)
            self.clock('grow', tg)
            if not mv:
                if refreshed:
                    return alloc, attrs, cur
                self.refresh_for(alloc, attrs, cur, moves)
                refreshed = True
                continue
            refreshed = False
            v, new_alloc, new_attrs, info, res = mv
            for i in new_alloc:
                if i not in alloc:
                    e = self.add_eff(i, new_alloc[i], new_attrs.get(i))
                    self.node_eff[i] = (-e[0], {k: -x for k, x in e[1].items()})
            alloc, attrs, cur = new_alloc, new_attrs, res
            self.refresh(alloc, attrs, cur, full=False)
            info.update(value=v, edits=self.edits(alloc, attrs), seconds=round(time.time() - t, 1), start=tag)
            steps.append(info)

    def run(self):
        t0 = time.time()
        alloc, attrs = dict(self.start_alloc), dict(self.start_attrs)
        cur = self.evaluate([(alloc, attrs)])[0]
        self.refresh(alloc, attrs, cur, full=True)
        trail = []
        best = self.local(alloc, attrs, cur, trail, 0)
        self.first_local = {'value': self.value(best[2]), 'evals': self.evals, 'seconds': round(time.time() - t0, 2)}
        steps = []
        for info in trail:
            steps.append(info)
            self.log('%s: %.0f (%+.2f%%) edits %d  %s  [%d evals]' % (
                info['move'], info['value'], (info['value'] / self.base_value - 1) * 100, info['edits'],
                {k: info[k] for k in ('mode', 'add', 'remove', 'repool', 'bridge', 'attr', 'to') if k in info},
                self.evals))
        if self.forks:
            return self.fork(best, steps, t0)
        best, steps = self.restarts_from(best, steps, NOT_RUN)
        return best[0], best[1], steps

    def how(self, r):
        """What restart r does instead of a shake: 'kick', 'strip' or None (the module's note on bridge and strip)."""
        odd = (['kick'] if self.bridge_on else []) + (['strip'] if self.strip_on else [])
        return odd[(r - 1) // 2 % len(odd)] if odd and r % 2 else None

    def fork(self, best, steps, t0):
        """With forks: restart 1's kicks once, then restarts_from once per seed from the same tree and node values
        (the module's note on forks). The best branch's (alloc, attrs, steps)."""
        first = self.kick(best[0], best[1], 1) if self.restarts and self.how(1) == 'kick' else NOT_RUN
        self.prefix = {'value': self.value(best[2]), 'evals': self.evals, 'seconds': round(time.time() - t0, 1),
                       'kick': self.value(first[0][2]) if first is not NOT_RUN and first else None}
        saved = (self.addv, self.remv, self.repv, self.node_eff, self.zero_keys)
        out, self.fork_log = None, []
        for seed in self.forks:
            # each branch gets copies: what one branch measures (zero_keys too) must not reach the next
            self.addv, self.remv, self.repv, self.node_eff, self.zero_keys = (type(d)(d) for d in saved)
            self.rng = random.Random(seed)
            e0, t1 = self.evals, time.time()
            got, trail = self.restarts_from(best, list(steps), first)
            ok, v = not self.limits.broken(got[2]), self.value(got[2])
            self.fork_log.append({'seed': seed, 'final': v, 'allowed': ok, 'edits': self.edits(got[0], got[1]),
                                  'evals': self.evals - e0, 'seconds': round(time.time() - t1, 1)})
            self.log('branch seed %d: %.0f (%+.2f%%)%s  [%d evals]' % (
                seed, v, (v / self.base_value - 1) * 100, '' if ok else ' (breaks a constraint)', self.evals))
            if out is None or (ok, v) > out[0]:
                out = ((ok, v), got, trail)
        return out[1][0], out[1][1], out[2]

    def restarts_from(self, best, steps, first):
        """Restarts 1 .. restarts from the best tree (iterated local search, the module's note); `first` is restart
        1's kick when it has run already (fork), else NOT_RUN. Steps taken are appended to steps. (best, steps)"""
        k = self.shake_size[0]
        for r in range(1, self.restarts + 1):
            t_r, e_r = time.time(), self.evals
            self.rounds['restart'] += 1
            if not self.vns:
                k = self.rng.randint(*self.shake_size)
            how = self.how(r)
            self.phase_log.append({'restart': r, 'how': how or 'shake'})
            if r == 1 and first is not NOT_RUN:
                kicked = first
            else:
                kicked = self.kick(best[0], best[1], r) if how == 'kick' else None
            stripped = self.strip_line(best[0], best[1], r) if how == 'strip' else None
            if kicked:
                got, trail, _ = kicked
            elif stripped:
                got, trail = stripped
            elif self.shakes > 1:
                sizes = [k] + [k if self.vns else self.rng.randint(*self.shake_size) for _ in range(self.shakes - 1)]
                got, trail = self.shake_branches(best, sizes, r) or (best, [])
            else:
                shaken = self.shake(best[0], best[1], k, self.rng)
                if not shaken:
                    self.phase_log[-1].update(how=did(how, kicked, stripped), seconds=round(time.time() - t_r, 2),
                                              evals=self.evals - e_r)
                    continue
                a0, at0 = shaken
                c0 = self.evaluate([(a0, at0)])[0]
                self.refresh(a0, at0, c0, full=False)
                trail = []
                got = self.local(a0, at0, c0, trail, r)
            self.phase_log[-1].update(how=did(how, kicked, stripped), seconds=round(time.time() - t_r, 2),
                                      evals=self.evals - e_r, value=round(self.value(got[2]), 1),
                                      best=round(self.value(best[2]), 1))
            if self.beats(got, best):
                best = got
                info = {'move': 'restart', 'start': r, 'shake': k, 'value': self.value(got[2]),
                        'edits': self.edits(got[0], got[1]), 'steps': trail}
                if kicked:
                    info['kick'] = kicked[2]
                if stripped:
                    info['strip'] = True
                steps.append(info)
                how = 'best of %d kicks' % kicked[2] if kicked else 'strip' if stripped else '%d swaps' % k
                self.log('restart %d (%s): %.0f (%+.2f%%) edits %d  [%d evals]' % (
                    r, how, info['value'], (info['value'] / self.base_value - 1) * 100, info['edits'], self.evals))
                k = self.shake_size[0]
            elif self.vns:
                k = min(k + 1, self.vns_max)
        return best, steps
