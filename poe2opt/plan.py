"""ILP planning layer (roadmap I): choose a whole set of tree changes at once by integer programming on single-node
values, and let PoB decide.

The model, at the current tree (plan_model is pure Python; the solver, scipy's milp with HiGHS, is imported only in
solve()):
  variables  one binary per state a node may take, (node, mode, attribute): every allocated main-tree node as it is
             (and its other attributes), every node within `radius` new nodes of the tree in each pool it is in reach
             of; at most one state per node
  objective  the sum of log(value with the single change / current value), the log estimate of S0 (linearity.py):
             its error was far below the plain sum's
  rows       the constraints (objective.Limits) on the con_vector changes added up; the pool limits; the edit budget
             from the build; at most `step` allocated nodes go and at most `step` new states come (S0: the estimate
             holds up to about 10 points); pinned nodes stay; the connection, as tree.py's pathing (layer 0: shared
             nodes reach the class start through shared nodes; layer k: weapon set k's nodes through shared nodes
             and set k's), by distances: every node of a layer needs a chosen neighbour closer to the start, in a
             mode the layer may path through. Distances (per layer, layer_distances): an allocated node's along the
             tree as it is, so the tree as it is always qualifies; a new node's one more than its closest neighbour.
             Following closer neighbours ends at the start, so every solution is connected; the price is that a
             node can only hang on a closer one (a plan cannot reroute the tree the long way round). Cuts against
             groups cut off from the start (islands, connect_cuts) stay as a check, and never fire
  Dead ends are left out first (prune): a new node that gains nothing and helps no constraint, with nothing beyond it
  but other such nodes, can only cost a point. That leaves the same best plan with far fewer variables.
  When the current tree already misses a constraint (a skeleton, a keystone scenario), the constraint rows get slack,
  marked down by `penalty` per unit of objective.Limits.violation, as search2 marks its estimates down.
Repair rounds: the constraint rows are sums of single changes too, and PoB often finds a plan short of mana or EHP
that the model thought enough. When such a plan is better than every allowed one, each row it misses is raised by
the model's error on it (tighten) and the model gives its next plans; at most `plan_repairs` rounds.

Several plans: after each solution a cut excludes every solution that shares all but a quarter of its changed nodes
(at least 2; a node in another mode or with another attribute is the same node), and the model is solved again:
nodes of the same kind are worth the same to the model, and without this the next plans are the same plan through
another travel node or another weapon set. PoB evaluates the plans; only PoB's best allowed
improvement is taken.

class Plan (a search2.Search2): search2's local search, and when it is stuck, a planning step (the values of every
node within `radius` measured again at the tree, `solutions` plans of at most `step` points, PoB's best allowed
improvement), then the local search again. Restarts as search2's.
A planning step depends on the tree alone: every value it uses is measured again there. With `memo`, a step at a tree
already planned at (kicks and shakes often end on the same tree) gives the same answer and the same node values
without measuring or solving again.
With `early` (with lazy and the highs solver, at a tree that meets the constraints), each solve asks PoB about the root
node's best solution once the root is done, and stops there when PoB allows it and it is better than the tree: the
solver had usually found the best plan at the root (27 of 30 p8 models) and spent the rest proving it (p6: 2 s to
find, 17 s to prove). A plan PoB does not take costs the solve as before.
With `dedupe` (with lazy), a plan PoB finds missing a constraint is followed, for the rest of its round, by a cut on
its changes that gain or lose (change_effect): the next plans of the round must gain differently, not the same way
with other nodes for the constraints. About a third of the plans of a round had been the same plan to PoB (same value,
same verdict) through other nodes worth nothing to the objective: points for EHP, mana or attributes spent elsewhere,
or another of several equal attribute nodes switched. Before a repair round (tighten) those cuts are lifted. Equal
attribute switches are also made in one order (attr_order).
With `at_once`, a round is one plan: when PoB finds it missing a constraint, the rows are corrected (tighten) before
the next one is solved, up to plan_repairs times, and the cut that keeps the next plans away from it is lifted, since
the corrected rows leave it out and what mends it may be one node. Without, a round first solves `solutions` plans
that all share the model's error: with lazy and radius 4 on p6, p7 and p8, the first plan of 218 rounds missed a
constraint and in 178 of them none of the round's other plans was any better.

usage (stages 1 and 2 of the roadmap: how much the linear model thinks is left, what PoB says of its plans, and one
planning step against search2's local search from the same tree):
  python poe2opt/plan.py BUILD.xml --dps "Spark,Orb of Storms" [--objective orb] [--ws-extra 2:2]
                         [--start FILE.xml | --scratch] [--steps 10,20,30] [--radius 10] [--solutions 4]
                         [--repairs 2] [--local] [--workers 8] [--out NAME]
  --start: the active passive page of another file (a search's result) is the tree to plan from; the constraints,
  pins and the edit count stay the build's. --local: also search2's local search from the same tree, alone.
Writes <work>/<out>.json.
With the environment variable POE2OPT_DUMP_MODELS set to a folder (any command that plans), every solve's model,
options and answer is pickled there (dump_solve), to replay the solver without PoB.
"""
import argparse
import copy
import json
import math
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import lint as L  # noqa: E402
import objective as O  # noqa: E402
import search2  # noqa: E402
from search import POOL_KEYS  # noqa: E402

INF = float('inf')
UNLIMITED = 10 ** 6


def log_ratio(dv, cur):
    """log((cur + dv) / cur), floored so that a change that would take the value to zero still counts as very bad."""
    if cur <= 0:
        return dv
    return math.log(max(cur + dv, cur * 1e-6) / cur)


class Model:
    """A mixed integer program in plain Python: maximize const + c.x, lo <= A x <= hi, lb <= x <= ub."""
    def __init__(self):
        self.c, self.lb, self.ub, self.integer = [], [], [], []
        self.rows = []          # (coefficients {var: a}, lo, hi)
        self.const = 0.0

    def var(self, c=0.0, lb=0.0, ub=1.0, integer=True):
        self.c.append(c)
        self.lb.append(lb)
        self.ub.append(ub)
        self.integer.append(integer)
        return len(self.c) - 1

    def row(self, coefs, lo=-INF, hi=INF):
        coefs = {v: a for v, a in coefs.items() if a}
        if coefs:
            self.rows.append((coefs, lo, hi))
        elif lo > 1e-9 or hi < -1e-9:
            raise ValueError('a row with no variables cannot hold: %r <= 0 <= %r' % (lo, hi))

    def objective(self, x):
        return self.const + sum(c * v for c, v in zip(self.c, x))

    def feasible(self, x, tol=1e-6):
        """Whether x keeps every bound and row (for tests)."""
        if any(v < lo - tol or v > hi + tol for v, lo, hi in zip(x, self.lb, self.ub)):
            return False
        return all(lo - tol <= sum(a * x[v] for v, a in coefs.items()) <= hi + tol for coefs, lo, hi in self.rows)


def plan_model(tr, alloc, attrs, cur_value, cvec, limits, pool_limits, modes, pinned, add_eff, rem_eff, step,
               radius, budget=None, penalty=2.0, reach=False, sym=False):
    """(Model, meta) of the planning step at the tree (alloc, attrs).

    add_eff(i, mode, attr) -> (objective change, con_vector change) of adding node i alone, or None when not measured
    (the state is left out); rem_eff(i) -> the same for removing allocated node i alone. budget: (alloc, attrs,
    max_edits) of the tree the edit budget counts from, or None. meta: 'states' [(node, mode, attr, current)] by
    variable, 'region' (the nodes with variables), 'const_vec' (con_vector with every allocated node removed and
    nothing added: the constant part of the constraint rows), 'soft' (whether the constraint rows have slack),
    'con_rows' (the constraint rows: (row index, [(field, sign)], at least, constant, slack variable or None))."""
    m = Model()
    states = []                                         # by variable: (node, mode, attr, current)
    by_node = {}                                        # node -> [variable]
    vec_coef = {}                                       # variable -> con_vector change when it is 1
    const_vec = dict(cvec)
    options = lambda i: tr.nodes[i].get('options') or ('Strength', 'Dexterity', 'Intelligence')  # noqa: E731

    def new(i, mode, attr, current, c, vec, fixed=False):
        v = m.var(c, lb=1.0 if fixed else 0.0)
        states.append((i, mode, attr, current))
        by_node.setdefault(i, []).append(v)
        vec_coef[v] = vec
        return v

    keep = []                                           # variables of the allocated nodes as they are
    for i in sorted(alloc):
        if i not in tr.main_set:
            continue
        dv, dvec = rem_eff(i)
        r = log_ratio(dv, cur_value)
        # a removal's effect r counts when the node goes: r * (1 - x) = r - r * x
        m.const += r
        for f, x in dvec.items():
            const_vec[f] = const_vec.get(f, 0) + x
        v = new(i, alloc[i], attrs.get(i), True, -r, {f: -x for f, x in dvec.items()}, fixed=i in pinned)
        if i not in pinned:
            keep.append(v)
        if tr.nodes[i].get('attr') and i not in pinned:
            for o in options(i):
                if o == attrs.get(i):
                    continue
                e = add_eff(i, alloc[i], o)
                if e is not None:
                    new(i, alloc[i], o, False, log_ratio(e[0], cur_value), e[1])
    cand = {}                                           # new node -> [(mode, attr, effect)]
    for mode in modes:
        for t in sorted(tr.paths_from(alloc, mode, radius)):
            for o in (options(t) if tr.nodes[t].get('attr') else (None,)):
                e = add_eff(t, mode, o)
                if e is not None:
                    cand.setdefault(t, []).append((mode, o, e))
    for t in prune(tr, alloc, cand, cur_value):
        del cand[t]
    if reach:
        for t in reach_prune(tr, alloc, cand, cur_value, modes, budget):
            del cand[t]
    for t in sorted(cand):
        for mode, o, e in cand[t]:
            new(t, mode, o, False, log_ratio(e[0], cur_value), e[1])

    for i, vs in by_node.items():
        if len(vs) > 1:
            m.row({v: 1 for v in vs}, hi=1)
    if sym:
        for row in attr_order(tr, m, states, by_node, vec_coef, pinned, budget):
            m.row(row, hi=1)

    # constraints on the con_vector, added up
    def expr(fields):
        """{variable: sum of sign * change} and the constant, for [(field, sign)]."""
        coefs, const = {}, 0.0
        for f, sign in fields:
            const += sign * const_vec.get(f, 0)
            for v, vec in vec_coef.items():
                x = vec.get(f, 0)
                if x:
                    coefs[v] = coefs.get(v, 0) + sign * x
        return coefs, const

    rows = [([('TotalEHP', 1)], limits.ehp, max(limits.ehp, 1))]       # (fields, at least, scale)
    for a, r in O.ATTRS:
        rows.append(([(a, 1), (r, -1)], -limits.short[a], 10))          # Req - attr <= short
    rows.append(([('SpiritUnreserved', 1)], limits.spirit, 10))
    for r in O.RESISTS:
        rows.append(([(r, 1)], limits.res[r], 10))
    for r in O.RESOURCES:
        rows.append(([('net' + r, 1)], limits.sustain[r], limits.sustain_scale[r]))
    for f, least in limits.floors.items():
        rows.append(([(f, 1)], least, max(least, 1)))
    soft = bool(limits.missed(cvec))
    con_rows = []                                       # (row index, fields, at least, constant, slack variable)
    for fields, least, scale in rows:
        coefs, const = expr(fields)
        s = None
        if soft:
            s = m.var(-penalty / scale, lb=0.0, ub=INF, integer=False)
            coefs[s] = 1.0
        k = len(m.rows)
        m.row(coefs, lo=least - const)
        if len(m.rows) > k:
            con_rows.append((k, fields, least, const, s))

    # pool limits
    for mode in modes:
        cnt = {v: 1 for v, (i, md, _, _) in enumerate(states) if md == mode and tr.is_counted(i)}
        m.row(cnt, hi=pool_limits[POOL_KEYS[mode]])

    # edit budget from the build: each of its nodes not kept as it was is an edit
    if budget is not None and budget[2] < UNLIMITED:
        b_alloc, b_attrs, most = budget
        idx = {(i, md, at): v for v, (i, md, at, _) in enumerate(states)}
        coefs, n = {}, 0
        for i, md in b_alloc.items():
            if i not in tr.main_set:
                continue
            n += 1
            v = idx.get((i, md, b_attrs.get(i)))
            if v is not None:
                coefs[v] = -1
        m.row(coefs, hi=most - n)

    # the step: at most `step` allocated nodes go, at most `step` new states come
    m.row({v: -1 for v in keep}, hi=step - len(keep))
    m.row({v: 1 for v, s in enumerate(states) if not s[3]}, hi=step)

    # connection: every node of a layer needs a chosen neighbour closer to the start
    roots = {i for i in alloc if tr.nodes[i].get('type') == 'ClassStart'}
    for layer in sorted(set(modes) | {0}):
        use_modes = layer_modes(layer)
        usable = {i: [v for v in vs if states[v][1] in use_modes] for i, vs in by_node.items()}
        usable = {i: vs for i, vs in usable.items() if vs}
        dist = layer_distances(tr, alloc, roots, set(usable), use_modes)
        for i, vs in by_node.items():
            own = [v for v in vs if states[v][1] == layer]
            if not own:
                continue
            if i not in dist:
                for v in own:
                    if m.lb[v] < 1:
                        m.ub[v] = 0.0
                continue
            closer = [u for u in tr.adj[i] if u in dist and dist[u] < dist[i]]
            if any(u in roots for u in closer):
                continue
            row = {v: 1 for v in own}
            for u in closer:
                for v in usable.get(u, ()):
                    row[v] = row.get(v, 0) - 1
            m.row(row, hi=0)
    meta = {'states': states, 'region': set(by_node), 'by_node': by_node, 'roots': roots,
            'layers': sorted(set(modes) | {0}), 'const_vec': const_vec, 'soft': soft, 'vec_coef': vec_coef,
            'con_rows': con_rows}
    return m, meta


def attr_order(tr, m, states, by_node, vec_coef, pinned, budget):
    """Rows that leave one of each set of equal attribute switches: allocated attribute nodes alike in every state
    (mode, attribute, effects, which state the build had) can trade their switches, and the solver would offer each
    trade as another plan. In each group, sorted by node, a node switches only when no node before it stays as it
    is (a removed node does not count: removals are not alike, their neighbours differ). Rows {v: 1}, hi 1."""
    def sig(v):
        return round(m.c[v], 12), tuple(sorted((f, round(y, 9)) for f, y in vec_coef[v].items() if y))
    b_alloc, b_attrs = (budget[0], budget[1]) if budget is not None else ({}, {})
    groups = {}
    for i, vs in sorted(by_node.items()):
        cur = [v for v in vs if states[v][3]]
        other = [v for v in vs if not states[v][3]]
        if not tr.nodes[i].get('attr') or i in pinned or not cur or not other or m.lb[cur[0]] >= 1:
            continue
        md, at = states[cur[0]][1], states[cur[0]][2]
        built = b_attrs.get(i) if b_alloc.get(i) == md else None
        key = (md, at, built, sig(cur[0]), tuple(sorted((states[v][2], sig(v)) for v in other)))
        groups.setdefault(key, []).append((cur[0], other))
    rows = []
    for g in groups.values():
        for a in range(len(g)):
            for b in range(a + 1, len(g)):
                row = {g[a][0]: 1}
                for v in g[b][1]:
                    row[v] = 1
                rows.append(row)
    return rows


def change_effect(model, meta, i, x):
    """(objective change, con_vector change) of node i's change in the solution x."""
    d, vec = 0.0, {}
    for v in meta['by_node'][i]:
        dx = (1 if x[v] > 0.5 else 0) - (1 if meta['states'][v][3] else 0)
        if dx:
            d += model.c[v] * dx
            for f, y in meta['vec_coef'][v].items():
                vec[f] = vec.get(f, 0.0) + y * dx
    return d, vec


HELPS = {'TotalEHP': 1, 'Str': 1, 'Dex': 1, 'Int': 1, 'ReqStr': -1, 'ReqDex': -1, 'ReqInt': -1, 'SpiritUnreserved': 1,
         'FireResist': 1, 'ColdResist': 1, 'LightningResist': 1, 'netMana': 1, 'netLife': 1}
HELPS.update({f: 1 for f in O.FLOOR_FIELDS})


def useless(states, cur_value):
    """Whether no state of a new node gains anything or moves any constraint number the good way."""
    for _, _, (dv, vec) in states:
        if log_ratio(dv, cur_value) > 1e-12:
            return False
        if any(x * HELPS.get(f, 0) > 1e-9 for f, x in vec.items()):
            return False
    return True


def prune(tr, alloc, cand, cur_value):
    """The new nodes to leave out: useless ones with at most one neighbour left that is allocated or a candidate,
    taken off one by one until none is left (a dead end, however long, goes; a useless node between two useful
    places stays)."""
    left = set(cand)
    out = set()
    deg = {t: sum(1 for u in tr.adj[t] if u in left or u in alloc) for t in left}
    q = [t for t in left if deg[t] <= 1 and useless(cand[t], cur_value)]
    while q:
        t = q.pop()
        if t in out:
            continue
        out.add(t)
        left.discard(t)
        for u in tr.adj[t]:
            if u in left:
                deg[u] -= 1
                if deg[u] <= 1 and useless(cand[u], cur_value):
                    q.append(u)
    return out


def reach_prune(tr, alloc, cand, cur_value, modes, budget=None):
    """The new nodes to leave out once their useless states (`useless`, one state at a time) that no state further
    from the start may hang on are taken off cand (in place). The connection rows let a node hang only on a closer
    neighbour (layer_distances), so a useless state is chosen only for a node further out, in a layer it serves
    (a shared state serves every layer, a weapon set's only its own); the allocated nodes count as further out
    wherever they are. Taking off a state nothing needs and that gains nothing leaves the same best plan: setting
    it to 0 in any solution keeps every row (it helps none) and the objective (it adds nothing). With an edit budget,
    a state of the build's tree is never useless: it gives an edit back. Takes off far more than prune: the attribute
    nodes help a constraint and stay, but the travel nodes past the last useful node go."""
    roots = {i for i in alloc if tr.nodes[i].get('type') == 'ClassStart'}
    back = set()
    if budget is not None and budget[2] < UNLIMITED:
        back = {(i, md) for i, md in budget[0].items()}
    region = {t: {md for md, _, _ in sts} for t, sts in cand.items()}
    for i in alloc:
        if i in tr.main_set:
            region.setdefault(i, set()).add(alloc[i])
    dist = {}
    for layer in sorted(set(modes) | {0}):
        use = set(layer_modes(layer))
        dist[layer] = layer_distances(tr, alloc, roots, {i for i, ms in region.items() if ms & use}, tuple(use))
    need = {(t, md) for t, sts in cand.items() for md, o, e in sts
            if (t, md) in back or not useless([(md, o, e)], cur_value)}
    work = list(need) + [(i, alloc[i]) for i in alloc if i in tr.main_set]
    seen = set()
    while work:
        j, layer = work.pop()
        if (j, layer) in seen:
            continue
        seen.add((j, layer))
        d = dist[layer]
        if j not in d:
            continue
        use = layer_modes(layer)
        for t in tr.adj[j]:
            if t in cand and t in d and d[t] < d[j]:
                for md in region[t]:
                    if md in use and (t, md) not in need:
                        need.add((t, md))
                        work.append((t, md))
    out = set()
    for t in list(cand):
        cand[t] = [s for s in cand[t] if (t, s[0]) in need]
        if not cand[t]:
            out.add(t)
    return out


def layer_distances(tr, alloc, roots, region, use_modes):
    """{node: distance from the start} for one layer: allocated nodes of the layer's modes along the tree as it is
    (breadth first from the start), then the other region nodes one more than their closest neighbour with a
    distance (allocated distances stay as they are, so the tree as it is keeps a closer neighbour for every node)."""
    import heapq
    dist = {r: 0 for r in roots}
    q = list(roots)
    k = 0
    while k < len(q):
        u = q[k]
        k += 1
        for w in tr.adj[u]:
            if w not in dist and w in region and alloc.get(w) in use_modes:
                dist[w] = dist[u] + 1
                q.append(w)
    heap = [(d, u) for u, d in dist.items()]
    heapq.heapify(heap)
    while heap:
        d, u = heapq.heappop(heap)
        if d > dist[u]:
            continue
        for w in tr.adj[u]:
            if w in region and w not in alloc and d + 1 < dist.get(w, 1 << 30):
                dist[w] = d + 1
                heapq.heappush(heap, (d + 1, w))
    return dist


def layer_modes(layer):
    """The modes a path of this layer may pass: shared nodes, and the layer's own."""
    return (0,) if layer == 0 else (0, layer)


def islands(tr, meta, x):
    """[(layer, nodes)]: the groups of chosen nodes a layer may path through that do not reach the class start, and
    hold a node of the layer's own mode."""
    chosen = {}
    for v, (i, md, _, _) in enumerate(meta['states']):
        if x[v] > 0.5:
            chosen[i] = md
    out = []
    for layer in meta['layers']:
        use = {i for i, md in chosen.items() if md in layer_modes(layer)}
        seen = set()
        q = list(meta['roots'])
        reached = set(q)
        while q:
            u = q.pop()
            for w in tr.adj[u]:
                if w in use and w not in reached:
                    reached.add(w)
                    q.append(w)
        for i in sorted(use - reached):
            if i in seen:
                continue
            comp = {i}
            q = [i]
            while q:
                u = q.pop()
                for w in tr.adj[u]:
                    if w in use and w not in reached and w not in comp:
                        comp.add(w)
                        q.append(w)
            seen |= comp
            if any(chosen[j] == layer for j in comp):
                out.append((layer, comp))
    return out


def connect_cuts(tr, meta, layer, comp):
    """Rows for a group cut off from the start: each of its nodes of the layer's mode needs one of the nodes around
    the group, in a mode the layer may path through."""
    use_modes = layer_modes(layer)
    around = {}
    for i in comp:
        for u in tr.adj[i]:
            if u not in comp:
                for v in meta['by_node'].get(u, ()):
                    if meta['states'][v][1] in use_modes:
                        around[v] = -1
    rows = []
    for i in sorted(comp):
        own = [v for v in meta['by_node'][i] if meta['states'][v][1] == layer]
        if own:
            row = dict(around)
            for v in own:
                row[v] = 1
            rows.append(row)
    return rows


GAP = 1e-3         # the solver stops within this much of the best possible, in log units (0.1% of the value)
PRESOLVE = False   # HiGHS's presolve: mixed on these models (4 plans, gap 0.1%: p7 step 10 23.5 s without, 31.7 s
                   # with; step 20 38.2 s without, 31.9 s with; p8 at search2's result faster without at both steps)


def rel_gap(model):
    """GAP as the relative gap HiGHS takes: relative to the solver's objective, which leaves out model.const and so
    holds the kept value of every allocated node (p7: 1.16 in log units against a plan's 0.12)."""
    return GAP / max(abs(model.const), 1.0)


def solve(model, seconds=30.0, solver='scipy', early=None):
    """(x, status) of the best solution HiGHS finds within GAP or the time limit; x None when there is none. The time
    limit is only a guard: a solve it stops depends on the machine's speed. solver: 'scipy' (scipy's milp and the
    HiGHS it bundles) or 'highs' (the highspy package: a newer HiGHS, measured 1.7 times as fast on plan models from
    p8, same optimum; where several solutions are equally good it may return another one). early (highs only): when
    the root node is done, early(x) is asked about the best solution so far; when it says yes the solve stops there
    and x is that solution (status 'early')."""
    if solver == 'highs':
        return solve_highs(model, seconds, early)
    if early is not None:
        raise ValueError('early needs the highs solver')
    if solver != 'scipy':
        raise ValueError('unknown solver %r' % solver)
    import numpy as np
    from scipy.optimize import Bounds, LinearConstraint, milp
    from scipy.sparse import coo_array
    n = len(model.c)
    rows, cols, data, lo, hi = [], [], [], [], []
    for k, (coefs, a, b) in enumerate(model.rows):
        for v, x in coefs.items():
            rows.append(k)
            cols.append(v)
            data.append(x)
        lo.append(a)
        hi.append(b)
    A = coo_array((data, (rows, cols)), shape=(len(model.rows), n)).tocsr()
    res = milp(-np.array(model.c), constraints=LinearConstraint(A, lo, hi),
               integrality=np.array([1 if x else 0 for x in model.integer]),
               bounds=Bounds(np.array(model.lb), np.array(model.ub)),
               options={'time_limit': seconds, 'disp': False, 'mip_rel_gap': rel_gap(model),
                        'presolve': PRESOLVE})
    if res.x is None:
        return None, res.status
    return [float(v) for v in res.x], res.status


def solve_highs(model, seconds=30.0, early=None):
    """solve() through highspy, with the same options. early: see solve(). HiGHS calls the callbacks at the same
    points of its search every time, so a stop is not a matter of timing."""
    import highspy
    import numpy as np
    from scipy.sparse import coo_array
    n = len(model.c)
    rows, cols, data = [], [], []
    for k, (coefs, a, b) in enumerate(model.rows):
        for v, x in coefs.items():
            rows.append(k)
            cols.append(v)
            data.append(x)
    A = coo_array((data, (rows, cols)), shape=(len(model.rows), n)).tocsc()
    lp = highspy.HighsLp()
    lp.num_col_, lp.num_row_ = n, len(model.rows)
    lp.col_cost_ = -np.array(model.c, dtype=float)
    lp.col_lower_, lp.col_upper_ = np.array(model.lb, dtype=float), np.array(model.ub, dtype=float)
    lp.row_lower_ = np.array([r[1] for r in model.rows], dtype=float)
    lp.row_upper_ = np.array([r[2] for r in model.rows], dtype=float)
    lp.a_matrix_.format_ = highspy.MatrixFormat.kColwise
    lp.a_matrix_.start_, lp.a_matrix_.index_, lp.a_matrix_.value_ = A.indptr, A.indices, A.data
    lp.integrality_ = [highspy.HighsVarType.kInteger if x else highspy.HighsVarType.kContinuous
                       for x in model.integer]
    h = highspy.Highs()
    for k, v in (('output_flag', False), ('time_limit', float(seconds)), ('mip_rel_gap', rel_gap(model)),
                 ('presolve', 'on' if PRESOLVE else 'off')):
        h.setOptionValue(k, v)
    h.passModel(lp)
    if early is not None:
        seen = {'x': None, 'asked': False, 'stop': False}

        def improving(e):
            seen['x'] = [float(v) for v in e.data_out.mip_solution]

        def interrupt(e):
            # the first call past the root node: ask once about the root's best solution
            if not seen['asked'] and seen['x'] is not None and e.data_out.mip_node_count >= 1:
                seen['asked'] = True
                seen['stop'] = bool(early(seen['x']))
            if seen['stop']:
                e.interrupt = True
        h.cbMipImprovingSolution.subscribe(improving)
        h.cbMipInterrupt.subscribe(interrupt)
    h.run()
    if early is not None and seen['stop']:
        return seen['x'], 'early'
    status = h.getModelStatus()
    if h.getInfo().primal_solution_status != 2:        # kSolutionStatusFeasible
        return None, status
    return [float(v) for v in h.getSolution().col_value], status


def changes(meta, x):
    """The variables that change the tree: current states set to 0 and other states set to 1."""
    return [v for v, s in enumerate(meta['states']) if (x[v] > 0.5) != s[3]]


def decode(meta, alloc, attrs, x):
    """(alloc, attrs) of a solution."""
    a = {i: md for i, md in alloc.items() if i not in meta['region']}
    at = {i: o for i, o in attrs.items() if i not in meta['region']}
    for v, (i, md, o, _) in enumerate(meta['states']):
        if x[v] > 0.5:
            a[i] = md
            if o is not None:
                at[i] = o
    return a, at


def solve_connected(tr, model, meta, seconds=30.0, rounds=60, solver='scipy', early=None):
    """solve(), adding connect_cuts for every cut-off group of the solution until it has none: (x, solves), x None
    when no solution is found (or the rounds run out). early: see solve(); it is asked only about connected
    solutions."""
    ask = None
    if early is not None:
        ask = lambda x: not islands(tr, meta, x) and early(x)  # noqa: E731
    for n in range(1, rounds + 1):
        t = time.time()
        x, status = solve(model, seconds, solver, ask)
        # record only: each solve's seconds and status (a solve the time limit stops depends on the machine)
        meta.setdefault('solve_log', []).append((round(time.time() - t, 3), str(status)))
        if os.environ.get(DUMP_ENV):
            dump_solve(os.environ[DUMP_ENV], model, seconds, solver, x, status, time.time() - t)
        if x is None:
            return None, n
        cut = islands(tr, meta, x)
        if not cut:
            return x, n
        for layer, comp in cut:
            for row in connect_cuts(tr, meta, layer, comp):
                model.row(row, hi=0)
    return None, rounds


DUMP_ENV = 'POE2OPT_DUMP_MODELS'     # a folder: every solve's model and answer is pickled there (dump_solve)


def dump_solve(folder, model, seconds, solver, x, status, elapsed):
    """Pickle one solve, for replaying the solver without PoB: the model as it was solved (with the cuts so far), the
    options, and what came back. One file per solve; the name orders them within a process."""
    import pickle
    import threading
    os.makedirs(folder, exist_ok=True)
    doc = {'c': list(model.c), 'lb': list(model.lb), 'ub': list(model.ub), 'integer': list(model.integer),
           'rows': [(dict(cf), lo, hi) for cf, lo, hi in model.rows], 'const': model.const, 'seconds': seconds,
           'solver': solver, 'gap': GAP, 'presolve': PRESOLVE, 'x': x, 'status': str(status), 'elapsed': elapsed}
    name = '%d_%d_%d.pkl' % (os.getpid(), time.time_ns(), threading.get_ident())
    with open(os.path.join(folder, name), 'wb') as f:
        pickle.dump(doc, f, protocol=pickle.HIGHEST_PROTOCOL)


def stopped_by_limit(status):
    """Whether a solve's recorded status says a limit stopped it (scipy's milp: 1; highspy: kTimeLimit and the like)
    rather than the gap, infeasibility or early."""
    return status == '1' or 'Limit' in status


def differ(n):
    """How many of a plan's n changes the next plans must not share."""
    return max(2, n // 4) if n > 1 else 1


def plans(tr, model, meta, k, seconds=30.0, solver='scipy', early=None):
    """Up to k connected solutions, each followed by a cut that the next ones differ from it in differ(n) of its n
    changed nodes: [(predicted log change, x)], best first (a solution early took may not be the best left). Stops
    early when the best solution left changes nothing. The cuts are added to the model; meta['solves'] counts the
    solver calls."""
    out = []
    meta.setdefault('solves', 0)
    for _ in range(k):
        x, n = solve_connected(tr, model, meta, seconds, solver=solver, early=early)
        meta['solves'] += n
        if x is None:
            break
        ch = changes(meta, x)
        if not ch:
            break
        out.append((model.objective(x), x))
        meta['cut'] = no_good(model, meta, x)       # its row, or None
    return out


def no_good(model, meta, x, only=None):
    """Add the cut that the next solutions differ from x in differ(n) of its n changed nodes (only: of those of its
    changed nodes in it). Returns the row's index, or None when there is nothing to cut."""
    # per changed node: added (any of its new states) or gone (its current state off); the sum over the changed
    # nodes of those indicators <= n - differ(n)
    nodes = {}
    for v in changes(meta, x):
        i = meta['states'][v][0]
        if only is not None and i not in only:
            continue
        cur_v = [w for w in meta['by_node'][i] if meta['states'][w][3]]
        nodes[i] = ('gone', cur_v[0]) if cur_v and x[cur_v[0]] < 0.5 else ('added', None)
    if not nodes:
        return None
    coefs, const = {}, 0
    for i, (kind, cv) in nodes.items():
        if kind == 'gone':
            coefs[cv] = coefs.get(cv, 0) - 1
            const += 1
        else:
            for w in meta['by_node'][i]:
                if not meta['states'][w][3]:
                    coefs[w] = coefs.get(w, 0) + 1
    k = len(model.rows)
    model.row(coefs, hi=len(nodes) - differ(len(nodes)) - const)
    return k if len(model.rows) > k else None


def tighten(model, meta, results):
    """Correct the constraint rows by what PoB measured: results [(x, PoB's con_vector of that plan)]. A row a plan
    misses in PoB is raised by how far the model's sum for that plan was above PoB's (the largest such error over the
    plans), so the next solve leaves that much room. Returns how many rows changed."""
    n = 0
    for k, fields, least, const, slack in meta['con_rows']:
        coefs, lo, hi = model.rows[k]
        shift = 0.0
        for x, vec in results:
            actual = sum(sign * vec.get(f, 0) for f, sign in fields)
            if actual >= least - 1e-9:
                continue
            pred = const + sum(a * x[v] for v, a in coefs.items() if v != slack)
            shift = max(shift, pred - actual)
        if shift > 1e-9:
            model.rows[k] = (coefs, lo + shift, hi)
            n += 1
    return n


class Plan(search2.Search2):
    """search2 with a planning step when the local search is stuck (module docstring)."""
    def __init__(self, *args, step=10, radius=10, solutions=4, solve_seconds=30.0, plan_penalty=2.0, plan_repairs=2,
                 solver='scipy', reach=False, lazy=False, memo=False, early=False, dedupe=False, at_once=False, **kw):
        super().__init__(*args, **kw)
        self.step, self.radius, self.solutions = step, radius, solutions
        self.solve_seconds, self.plan_penalty, self.plan_repairs = solve_seconds, plan_penalty, plan_repairs
        self.solver, self.reach, self.lazy = solver, reach, lazy
        self.memo, self.memo_steps = memo, {}   # with memo: (tree key, step) -> (answer, node values, plan_log entry)
        self.early, self.dedupe = early, dedupe
        self.at_once = at_once      # one plan a round: a missed constraint is corrected before the next plan
        self.plan_log = []          # per planning step: plans, PoB's verdicts, solver seconds, evaluations
        self.timing.setdefault('solver', 0.0)

    def measure(self, alloc, attrs, cur):
        """The values of every node within radius (every attribute, every pool in reach) and of every allocated
        node's removal, measured again at this tree."""
        self.addv, self.remv, self.node_eff, self.repv = {}, {}, {}, {}
        self.rounds['refresh'] += 1
        cv, cvec = self.value(cur), O.con_vector(cur, self.kind)
        # adds and removals have keys of the same shape: each needs its own set
        states, keys, seen, seen_rem, zero = [], [], set(), set(), []
        for md in self.modes:
            for v in self.tr.paths_from(alloc, md, self.radius):
                for opt in (self.options(v) if self.tr.nodes[v].get('attr') else (None,)):
                    k = self.add_key(v, md, opt)
                    if k in seen:
                        continue
                    seen.add(k)
                    if k in self.zero_keys:
                        zero.append((k, v, md))
                        continue
                    a = dict(alloc)
                    a[v] = md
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
        # Another attribute on an allocated attribute node is its removal plus an add with that attribute: attribute
        # nodes share their add keys ('attr', attribute, mode), measured on the attribute nodes in reach.
        for (kind, k), r in zip(keys, self.evaluate(states)):
            eff = (self.value(r) - cv, search2.vadd(O.con_vector(r, self.kind), cvec, -1))
            (self.addv if kind == 'add' else self.remv)[k] = eff
            if kind == 'add':
                self.note_zero(k)
        self.check_zero(alloc, attrs, cv, cvec, zero)

    def model(self, alloc, attrs, cur, step=None):
        add = lambda i, md, o: self.addv.get(self.add_key(i, md, o))  # noqa: E731
        return plan_model(self.tr, alloc, attrs, self.value(cur), O.con_vector(cur, self.kind), self.limits,
                          self.pool_limits, self.modes, self.pinned, add,
                          lambda i: self.rem_eff(i, alloc, attrs), step or self.step, self.radius,
                          budget=(self.budget_alloc, self.budget_attrs, self.max_edits), penalty=self.plan_penalty,
                          reach=self.reach, sym=self.dedupe)

    def solutions_of(self, model, meta, alloc, attrs, cv, k=None, early=None):
        """[(predicted value, alloc, attrs, info, x)] of the model's next solutions, best first (by the model's
        objective, which marks down missed constraints; the predicted value leaves that out); no PoB evaluation. The
        solver's time goes to timing['solver']."""
        t = time.time()
        sols = plans(self.tr, model, meta, k or self.solutions, self.solve_seconds, solver=self.solver, early=early)
        self.clock('solver', t)
        out = []
        slack = [r[4] for r in meta['con_rows'] if r[4] is not None]
        for lg, x in sols:
            lg -= sum(model.c[v] * x[v] for v in slack)       # the estimate without the constraints' mark-down
            a, at = decode(meta, alloc, attrs, x)
            add, remove = [], []
            for v in changes(meta, x):
                i, md, o, current = meta['states'][v]
                (remove if current else add).append(i)
            est = cv * math.exp(lg)
            out.append((est, a, at, {'move': 'plan', 'add': sorted(add), 'remove': sorted(remove), 'est': est,
                                     'soft': meta['soft']}, x))
        return out

    def plan_bad(self, a, at):
        """Why a plan cannot be taken whatever PoB says of it: [reason], empty when it can be evaluated."""
        bad = []
        if self.tr.unreachable(a):
            bad.append('unreachable')
        if self.edits(a, at) > self.max_edits:
            bad.append('edits')
        if not self.pool_ok(a):
            bad.append('pool')
        if [f for f in L.structural(self.tr, a, at) if f[0] == L.ERROR]:
            bad.append('lint')
        return bad

    def plan_step(self, alloc, attrs, cur, step=None, measured=False):
        """Measure, plan, and PoB's best allowed improvement among the plans: (value, alloc, attrs, info, result),
        or None. When a plan PoB finds better than every allowed one misses a constraint, the rows it misses are
        corrected by what PoB measured (tighten) and the model gives its next plans, up to plan_repairs times. When the
        current tree misses the constraints, as search2's choose: any allowed plan, else the one closest to them if
        closer than the current tree. With lazy, the plans of a round are solved one at a time and the round ends at
        the first one PoB allows: on p8 the plan the model ranks first was the best allowed one whenever it was
        allowed, and the 4 plans of a round were often the same plan to PoB. The rounds go to plan_log. With memo, a
        tree planned at before gives its answer again (the module's note on memo)."""
        key = (self.key(alloc, attrs), step or self.step) if self.memo else None
        if key in self.memo_steps:
            got, values, log = self.memo_steps[key]
            self.addv, self.remv, self.node_eff, self.repv = (dict(d) for d in values)
            self.plan_log.append(dict(log, solves=0, evals=0, memo=True, seconds=0.0, measure_seconds=0.0,
                                      measure_evals=0, solve_seconds=0.0, max_solve=0.0, limit_hits=0))
            return copy.deepcopy(got)
        e0, t0 = self.evals, time.time()
        if not measured:
            self.measure(alloc, attrs, cur)
        measure_evals, measure_seconds = self.evals - e0, time.time() - t0
        cv = self.value(cur)
        ok = not self.limits.broken(cur)
        here = 0.0 if ok else self.score(0.0, O.con_vector(cur, self.kind), cv)
        t = time.time()
        model, meta = self.model(alloc, attrs, cur, step)
        self.clock('solver', t)
        meta['solves'] = 0
        stops = []

        def early(x):
            """With early: whether PoB takes the root node's best solution (allowed and better)."""
            a, at = decode(meta, alloc, attrs, x)
            if self.plan_bad(a, at):
                return False
            res = self.evaluate([(a, at)])[0]
            took = not self.limits.broken(res) and self.value(res) > cv * (1 + 1e-6)
            stops.extend([1] if took else [])
            return took
        best, closer, rounds = None, None, []
        for rnd in range(1 + self.plan_repairs):
            rec, missed, top_missed, n_plans, checked, bad, held = [], [], None, 0, 0, [], []
            left = 1 if self.at_once else self.solutions
            while left > 0:
                # lazy: one plan at a time, until PoB allows one (the next ones are predicted no better)
                cands = self.solutions_of(model, meta, alloc, attrs, cv, k=1 if self.lazy else left,
                                          early=early if self.early and self.lazy and ok else None)
                if not cands:
                    break
                left -= len(cands)
                n_plans += len(cands)
                good = [c for c in cands if not self.plan_bad(c[1], c[2])]
                bad += [self.plan_bad(c[1], c[2]) for c in cands if self.plan_bad(c[1], c[2])]
                checked += len(good)
                allowed = False
                for (est, a, at, info, x), res in zip(good, self.evaluate([(a, at) for _, a, at, _, _ in good])):
                    v = self.value(res)
                    broken = self.limits.broken(res)
                    rec.append({'predicted': est, 'pob': v, 'broken': broken, 'add': info['add'],
                                'remove': info['remove']})
                    if broken and self.dedupe and self.lazy:
                        # the rest of the round: not the same gains with other nodes for the constraints
                        core = {i for i in {meta['states'][w][0] for w in changes(meta, x)}
                                if abs(change_effect(model, meta, i, x)[0]) > 1e-12}
                        held.append(no_good(model, meta, x, only=core) if core else None)
                    if broken:
                        missed.append((x, O.con_vector(res, self.kind)))
                        top_missed = v if top_missed is None else max(top_missed, v)
                        if not ok:
                            sc = self.score(v - cv, O.con_vector(res, self.kind), cv)
                            if sc > here + 1e-9 and (closer is None or sc > closer[0]):
                                closer = (sc, (v, a, at, dict(info, closer=True), res))
                        continue
                    allowed = True
                    if (not ok or v > cv * (1 + 1e-6)) and (best is None or v > best[0]):
                        best = (v, a, at, dict(info), res)
                if not self.lazy or allowed:
                    break
            rounds.append({'plans': n_plans, 'checked': checked, 'results': rec, 'bad': bad})
            if not missed or top_missed <= (best[0] if best else cv) or rnd == self.plan_repairs:
                break
            for k in held:
                if k is not None:                       # tighten may give those gains a way to meet them
                    model.rows[k] = (model.rows[k][0], model.rows[k][1], INF)
            if not tighten(model, meta, missed):
                break
            if self.at_once and ok and meta['cut'] is not None:
                # the raised rows leave the plan out already: the next one may be the same but for what mends them
                k = meta['cut']
                model.rows[k] = (model.rows[k][0], model.rows[k][1], INF)
        self.last_solves = meta['solves']
        if best is None and closer is not None:
            best = closer[1]
        sl = meta.get('solve_log', [])
        self.plan_log.append({'value': cv, 'step': step or self.step, 'rounds': rounds, 'solves': meta['solves'],
                              'best': best[0] if best else None, 'evals': self.evals - e0,
                              **({'early': len(stops)} if self.early else {}),
                              # record only: this step's wall seconds (one thread), the measuring and the solves
                              'seconds': round(time.time() - t0, 2), 'measure_seconds': round(measure_seconds, 2),
                              'measure_evals': measure_evals, 'solve_seconds': round(sum(s for s, _ in sl), 2),
                              'max_solve': max((s for s, _ in sl), default=0.0),
                              'limit_hits': sum(1 for _, st in sl if stopped_by_limit(st))})
        if key is not None:
            self.memo_steps[key] = (copy.deepcopy(best), tuple(dict(d) for d in (self.addv, self.remv, self.node_eff,
                                                                                self.repv)), self.plan_log[-1])
        return best

    def branch(self, shared):
        """search2's branch, with its own planning log and a copy of the memo."""
        b = super().branch(shared)
        b.plan_log, b.memo_steps = [], dict(self.memo_steps)
        return b

    def merge_branch(self, b):
        super().merge_branch(b)
        self.plan_log += b.plan_log
        for k, v in b.memo_steps.items():
            self.memo_steps.setdefault(k, v)

    def local(self, alloc, attrs, cur, steps, tag):
        while True:
            alloc, attrs, cur = super().local(alloc, attrs, cur, steps, tag)
            mv = self.plan_step(alloc, attrs, cur)
            if not mv:
                return alloc, attrs, cur
            v, new_alloc, new_attrs, info, res = mv
            # as search2 does after a move: a node just added is estimated to cost what it gave when it goes again
            for i in new_alloc:
                if i not in alloc or alloc[i] != new_alloc[i] or attrs.get(i) != new_attrs.get(i):
                    e = self.add_eff(i, new_alloc[i], new_attrs.get(i))
                    self.node_eff[i] = (-e[0], {k: -x for k, x in e[1].items()})
            alloc, attrs, cur = new_alloc, new_attrs, res
            self.refresh(alloc, attrs, cur, full=False)
            info.update(value=v, edits=self.edits(alloc, attrs), start=tag)
            steps.append(info)


def main():
    import buildxml
    import engine as E
    import tree as T
    from budget import skeleton
    from fidelity import dps_groups

    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('build')
    ap.add_argument('--dps', required=True)
    ap.add_argument('--objective', default='orb')
    ap.add_argument('--ws-extra', default='')
    ap.add_argument('--start', default=None, help='a file whose active passive page is the tree to plan from')
    ap.add_argument('--scratch', action='store_true', help="plan from the build's skeleton")
    ap.add_argument('--steps', default='10,20,30')
    ap.add_argument('--radius', type=int, default=10)
    ap.add_argument('--solutions', type=int, default=4)
    ap.add_argument('--repairs', type=int, default=2, help='repair rounds per step (tighten)')
    ap.add_argument('--seconds', type=float, default=30.0, help='solver time limit per solve')
    ap.add_argument('--local', action='store_true', help="also search2's local search from the same tree")
    ap.add_argument('--workers', type=int, default=8)
    ap.add_argument('--limits', default=None, help='a limits file (limits.py) in place of the build\'s own')
    ap.add_argument('--out', default=None)
    a = ap.parse_args()
    cfg = E.load_config()
    path = os.path.abspath(a.build)
    xml = buildxml.load(path)
    st = buildxml.read_spec(xml, buildxml.active(xml, 'Tree', 'activeSpec') or 1)
    names = [x.strip() for x in a.dps.split(',')]
    t0 = time.time()
    out = {'build': os.path.basename(path), 'objective': a.objective, 'radius': a.radius, 'start': a.start,
           'scratch': a.scratch, 'steps': []}
    with E.Pool(path, a.workers, cfg) as pool:
        summ = pool.summary
        groups = dps_groups(summ, names)
        tr = T.Tree(pool.workers[0].call('tree')['nodes'], summ['startNode'], summ['ascendStartNode'])
        lim = L.limits_of(tr, st['alloc'])
        pool_limits = {p: lim[p] for p in ('shared', 'ws1', 'ws2', 'ws3')}
        for part in filter(None, a.ws_extra.split(',')):
            k, n = part.split(':')
            pool_limits['shared' if k == '0' else 'ws%s' % k] += int(n)
        quiet = lambda *_: None  # noqa: E731
        args = (pool, tr, st['alloc'], st['attrs'], groups, a.objective, 1.0, UNLIMITED, 7, pool_limits)
        ref = Plan(*args, log=quiet, cache={}, limits=O.Limits.load(a.limits, a.objective) if a.limits else None)
        if a.scratch:
            start = skeleton(tr, st['alloc'], st['attrs'], ref.pinned)
        elif a.start:
            sx = buildxml.load(a.start)
            ss = buildxml.read_spec(sx, buildxml.active(sx, 'Tree', 'activeSpec') or 1)
            start = (ss['alloc'], ss['attrs'])
        else:
            start = (dict(st['alloc']), dict(st['attrs']))
        common = dict(log=quiet, start=start, budget_from=(st['alloc'], st['attrs']), limits=ref.limits,
                      pins=(ref.pinned, ref.zero))
        p = Plan(*args, radius=a.radius, solutions=a.solutions, solve_seconds=a.seconds, plan_repairs=a.repairs,
                 cache={}, **common)
        alloc, attrs = p.start_alloc, p.start_attrs
        cur = p.evaluate([(alloc, attrs)])[0]
        cv = p.value(cur)
        e0, t1 = p.evals, time.time()
        p.measure(alloc, attrs, cur)
        out.update(build_value=p.base_value, start_value=cv, start_broken=p.limits.broken(cur),
                   measure_evals=p.evals - e0, measure_seconds=round(time.time() - t1, 1))
        print('%s: build %.0f, start %.0f (%+.2f%%)%s; measured %d values in %.0f s' % (
            os.path.basename(path), p.base_value, cv, 100 * (cv / p.base_value - 1),
            ' breaks %s' % ','.join(out['start_broken']) if out['start_broken'] else '', out['measure_evals'],
            out['measure_seconds']), flush=True)
        for step in [int(x) for x in a.steps.split(',')]:
            t1, e1, sv = time.time(), p.evals, p.timing['solver']
            got = p.plan_step(alloc, attrs, cur, step=step, measured=True)
            lg = p.plan_log[-1]
            out['steps'].append(dict(lg, solver_seconds=round(p.timing['solver'] - sv, 1),
                                     seconds=round(time.time() - t1, 1), evals=p.evals - e1))
            print('step %d: solver %.1f s (%d solves), best allowed %s' % (
                step, p.timing['solver'] - sv, lg['solves'],
                '%+.2f%%' % (100 * (got[0] / cv - 1)) if got else 'none'), flush=True)
            for k, rnd in enumerate(lg['rounds']):
                for r in rnd['results']:
                    print('  %s predicted %+6.2f%%  PoB %+6.2f%%  changes %d%s' % (
                        'repair %d' % k if k else 'plans   ', 100 * (r['predicted'] / cv - 1),
                        100 * (r['pob'] / cv - 1), len(r['add']) + len(r['remove']),
                        (' breaks ' + ','.join(r['broken'])) if r['broken'] else ''), flush=True)
                for b in rnd['bad']:
                    print('  %s (%s)' % ('repair %d' % k if k else 'plans   ', ','.join(b)), flush=True)
        if a.local:
            s2 = search2.Search2(*args, cache={}, restarts=0, seed=1, **common)
            c2 = s2.evaluate([(alloc, attrs)])[0]
            e1, t1 = s2.evals, time.time()
            s2.refresh(alloc, attrs, c2, full=True)
            trail = []
            got = s2.local(alloc, attrs, c2, trail, 0)
            out['local'] = {'value': s2.value(got[2]), 'evals': s2.evals - e1, 'moves': len(trail),
                            'seconds': round(time.time() - t1, 1)}
            print("search2's local search: %+.2f%% in %d moves, %d evaluations, %.0f s" % (
                100 * (out['local']['value'] / cv - 1), len(trail), out['local']['evals'], out['local']['seconds']))
        out['evals'], out['seconds'] = p.evals, round(time.time() - t0, 1)
    name = a.out or 'plan_%s' % os.path.splitext(os.path.basename(path))[0]
    dest = os.path.join(cfg['work'], name + '.json')
    with open(dest, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False)
    print('wrote', dest)


if __name__ == '__main__':
    main()
