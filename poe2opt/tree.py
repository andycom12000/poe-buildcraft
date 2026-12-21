"""The passive tree as a graph, and the rules a tree state must keep. Pure Python: no engine needed.

A state is (alloc, attrs): alloc {node id: mode} with mode 0 shared, 1/2/3 weapon set; attrs {node id: attribute}.
Pathing follows PoB2 (Classes/PassiveSpec.lua, CanPathThroughAllocMode and FindStartFromNode):
  - a shared node reaches the class start through shared nodes only;
  - a weapon-set node reaches it through shared nodes and nodes of its own set;
  - an ascendancy node reaches its ascendancy start through nodes of the same ascendancy;
  - keystones and jewel sockets are always shared, and a weapon-set path cannot pass an unallocated one.
"""
from collections import deque

START_TYPES = ('ClassStart', 'AscendClassStart')
GLOBAL_TYPES = ('Keystone', 'Socket')


class Tree:
    def __init__(self, nodes, start, ascend_start=None):
        """nodes: the worker's tree dump (list of dicts); start: the class start node id."""
        self.nodes = {n['id']: n for n in nodes}
        self.adj = {i: set() for i in self.nodes}
        for n in nodes:
            for o in n.get('linked') or ():
                if o in self.nodes:
                    self.adj[n['id']].add(o)
                    self.adj[o].add(n['id'])
        self.start = start
        self.ascend_start = ascend_start
        self.asc_set = {i for i, n in self.nodes.items() if n.get('asc')}
        self.start_set = {i for i, n in self.nodes.items() if n.get('type') in START_TYPES}
        self.main_set = set(self.nodes) - self.asc_set - self.start_set
        self.class_starts = {i for i, n in self.nodes.items() if n.get('type') == 'ClassStart'}
        self.asc_starts = {i for i, n in self.nodes.items() if n.get('type') == 'AscendClassStart'}
        self.blocked = set()    # nodes the optimizer may not allocate (set by the search: keystones the build lacks)
        self.uncounted = {i for i, n in self.nodes.items() if n.get('type') in START_TYPES or n.get('free')}

    def is_global(self, i):
        n = self.nodes[i]
        return n.get('type') in GLOBAL_TYPES or bool(n.get('socket'))

    def is_asc(self, i):
        return i in self.asc_set

    def is_start(self, i):
        return i in self.start_set

    def is_counted(self, i):
        """Costs a passive point (PassiveSpec:CountAllocNodes)."""
        n = self.nodes[i]
        return n.get('type') not in START_TYPES and not n.get('free')

    # ---- reachability -------------------------------------------------------------------------------------------
    def _bfs(self, alloc, roots, ok):
        seen = set(r for r in roots if r in alloc)
        q = deque(seen)
        while q:
            u = q.popleft()
            for v in self.adj[u]:
                if v not in seen and v in alloc and ok(v):
                    seen.add(v)
                    q.append(v)
        return seen

    def reach(self, alloc):
        """{mode: set of allocated main-tree nodes reachable for a node of that mode} for shared and every weapon set,
        plus 'asc'. A weapon set with no nodes yet reaches what shared does, so paths_from, frontier and nearest_path
        may start it from any shared node (roadmap E0: when it grew only from the class start, weapon set 2 never got
        a node from the bare start)."""
        adj, main = self.adj, self.main_set
        r0 = {i for i in self.class_starts if i in alloc}
        q = list(r0)
        while q:
            for v in adj[q.pop()]:
                if v not in r0 and alloc.get(v) == 0 and v in main:
                    r0.add(v)
                    q.append(v)
        r = {0: r0}
        for k in set(alloc.values()) - {0}:
            # a weapon set reaches everything shared does, and on from there through shared nodes and its own
            rk = set(r0)
            q = list(r0)
            while q:
                for v in adj[q.pop()]:
                    if v not in rk and alloc.get(v) in (0, k) and v in main:
                        rk.add(v)
                        q.append(v)
            r[k] = rk
        for k in (1, 2, 3):
            r.setdefault(k, set(r0))
        asc = self.asc_set - self.start_set
        ra = {i for i in self.asc_starts if i in alloc}
        q = list(ra)
        while q:
            for v in adj[q.pop()]:
                if v not in ra and v in alloc and v in asc:
                    ra.add(v)
                    q.append(v)
        r['asc'] = ra
        return r

    def unreachable(self, alloc):
        """Allocated nodes that cannot reach their start under the pathing rules: those outside reach() for their mode
        (unreachable_slow), found with less work. A weapon set's search in reach() walks the shared part again; here
        it starts from its own nodes next to the shared part (a shared node next to the shared part is in it), so it
        only walks what the set adds."""
        adj, main = self.adj, self.main_set
        r0 = {i for i in self.class_starts if i in alloc}
        q = list(r0)
        while q:
            for v in adj[q.pop()]:
                if v not in r0 and alloc.get(v) == 0 and v in main:
                    r0.add(v)
                    q.append(v)
        bad, sets, asc = [], {}, []
        start_set, asc_set = self.start_set, self.asc_set
        for i, m in alloc.items():
            if i in start_set:
                continue
            if i in asc_set:
                asc.append(i)
            elif m == 0:
                if i not in r0:
                    bad.append(i)
            else:
                sets.setdefault(m, []).append(i)
        for k, own in sets.items():
            seen = {i for i in own if i in main and any(u in r0 for u in adj[i])}
            q = list(seen)
            while q:
                for v in adj[q.pop()]:
                    if v not in seen and v not in r0 and alloc.get(v) in (0, k) and v in main:
                        seen.add(v)
                        q.append(v)
            bad += [i for i in own if i not in seen]
        if asc:
            ra = {i for i in self.asc_starts if i in alloc}
            q = list(ra)
            while q:
                for v in adj[q.pop()]:
                    if v not in ra and v in alloc and v in asc_set and v not in start_set:
                        ra.add(v)
                        q.append(v)
            bad += [i for i in asc if i not in ra]
        return sorted(bad)

    def unreachable_slow(self, alloc):
        """unreachable from reach(): the reference (dev/tests/test_poe2opt.py compares them)."""
        r = self.reach(alloc)
        bad = []
        for i, m in alloc.items():
            if self.is_start(i):
                continue
            if self.is_asc(i):
                if i not in r['asc']:
                    bad.append(i)
            elif i not in r.get(m, ()):
                bad.append(i)
        return sorted(bad)

    # ---- points -------------------------------------------------------------------------------------------------
    def counts(self, alloc):
        """{'used', 'asc', 'ws1', 'ws2', 'ws3', 'shared'} like PassiveSpec:CountAllocNodes (used includes weapon-set
        nodes; shared = used minus weapon-set nodes)."""
        free, asc_set, nodes = self.uncounted, self.asc_set, self.nodes
        used = asc = 0
        ws = [0, 0, 0, 0]
        for i, m in alloc.items():
            if i in free or i not in nodes:
                if i not in nodes:
                    raise KeyError(i)
                continue
            if i in asc_set:
                asc += 1
            else:
                used += 1
            if m in (1, 2, 3):
                ws[int(m)] += 1
        return {'used': used, 'asc': asc, 'ws1': ws[1], 'ws2': ws[2], 'ws3': ws[3],
                'shared': used - ws[1] - ws[2] - ws[3]}

    # ---- moves --------------------------------------------------------------------------------------------------
    def addable(self, i):
        """Whether the optimizer may allocate node i at all (main tree, parsed, an ordinary node)."""
        n = self.nodes.get(i)
        if not n or self.is_asc(i) or self.is_start(i):
            return False
        if n.get('type') not in ('Normal', 'Notable', 'Keystone'):
            return False
        return not (n.get('unknown') or n.get('extra') or n.get('free') or n.get('unlock') or i in self.blocked)

    def modes_for(self, i, modes):
        """Modes node i may take: keystones and sockets are shared only."""
        return [0] if self.is_global(i) else list(modes)

    def frontier(self, alloc, mode):
        """Unallocated nodes adjacent to a node a path of this mode may use."""
        r = self.reach(alloc).get(mode, set()) | {i for i in alloc if self.nodes[i].get('type') == 'ClassStart'}
        out = set()
        for u in r:
            for v in self.adj[u]:
                if v not in alloc and self.addable(v) and mode in self.modes_for(v, (0, 1, 2, 3)):
                    out.add(v)
        return out

    def paths_from(self, alloc, mode, max_len):
        """Shortest unallocated paths of this mode from the allocated tree: {target: [node, ..., target]} for every
        addable node within max_len new nodes. A weapon-set path does not pass unallocated keystones or sockets."""
        r = self.reach(alloc).get(mode, set()) | {i for i in alloc if self.nodes[i].get('type') == 'ClassStart'}
        prev = {}
        dist = {}
        q = deque()
        for u in r:
            for v in self.adj[u]:
                if v not in alloc and v not in dist and self.addable(v) and mode in self.modes_for(v, (0, 1, 2, 3)):
                    dist[v] = 1
                    prev[v] = None
                    q.append(v)
        while q:
            u = q.popleft()
            if dist[u] >= max_len:
                continue
            if mode and self.is_global(u):
                continue            # a weapon-set path cannot go through an unallocated keystone or socket
            if self.nodes[u].get('type') == 'Keystone':
                continue            # keystones are dead ends in practice; never path through one
            for v in self.adj[u]:
                if v not in alloc and v not in dist and self.addable(v) and mode in self.modes_for(v, (0, 1, 2, 3)):
                    dist[v] = dist[u] + 1
                    prev[v] = u
                    q.append(v)
        out = {}
        for t in dist:
            p, u = [], t
            while u is not None:
                p.append(u)
                u = prev[u]
            out[t] = p[::-1]
        return out

    def nearest_path(self, alloc, mode, targets, avoid=()):
        """The shortest path of new nodes from the tree to one of targets ({node: its mode}): [node, ..., target], or
        None. The path's nodes take `mode` and start from what a path of that mode may use (shared nodes, and the
        mode's own); they are addable nodes, the target may be one the search cannot add (a parse gap). A target of
        another mode than the path's is allowed only at the end of a shared path. A path does not pass avoid, nor,
        like paths_from, keystones, nor in a weapon set unallocated sockets."""
        roots = self.reach(alloc).get(mode, set()) | {i for i in alloc if self.nodes[i].get('type') == 'ClassStart'}

        def ok(v):
            if v in alloc or v in prev or (v in avoid and v not in targets):
                return False
            if v in targets:
                return targets[v] in self.modes_for(v, (0, 1, 2, 3)) and (mode == 0 or targets[v] == mode)
            return self.addable(v) and mode in self.modes_for(v, (0, 1, 2, 3))
        prev, q = {}, deque()
        for u in roots:
            for v in self.adj[u]:
                if ok(v):
                    prev[v] = None
                    q.append(v)
        while q:
            u = q.popleft()
            if u in targets:
                p = []
                while u is not None:
                    p.append(u)
                    u = prev[u]
                return p[::-1]
            if (mode and self.is_global(u)) or self.nodes[u].get('type') == 'Keystone':
                continue
            for v in self.adj[u]:
                if ok(v):
                    prev[v] = u
                    q.append(v)
        return None

    def removable(self, alloc, keep=()):
        """Allocated main-tree nodes whose removal alone leaves every other node reachable.

        One depth-first search per layer instead of a search per node: layer 0 is the shared nodes, which must all
        stay connected; layer k is the shared nodes plus weapon set k's, of which set k's must stay connected (the
        shared ones are layer 0's concern, and layer 0 is part of layer k). A node can go unless, in a layer it
        belongs to, it is an articulation point whose cut-off part holds a node that layer must keep connected.
        Same answer as removable_slow, which stays as the reference (dev/tests/test_poe2opt.py compares them)."""
        main = [i for i in alloc if i in self.main_set]
        roots = [i for i in alloc if self.nodes[i].get('type') == 'ClassStart']
        blocked = set()
        for layer in sorted({0} | {alloc[i] for i in main}):
            allowed = (0,) if layer == 0 else (0, layer)
            members = {i for i in main if alloc[i] in allowed}
            required = {i for i in members if alloc[i] == layer}
            cuts, seen = self._cuts(members, roots, required)
            if not required <= seen:
                # the tree already has unreachable nodes: the layer reasoning does not hold
                return self.removable_slow(alloc, keep)
            blocked |= cuts
        return [i for i in main if i not in blocked and i not in keep]

    def _cuts(self, members, roots, required):
        """(nodes of members whose removal disconnects a required node from the roots, nodes reached) by an
        iterative Tarjan search."""
        adj = self.adj
        disc, low, need = {}, {}, {}
        cuts = set()
        t = 0
        for r in roots:
            if r in disc:
                continue
            disc[r] = low[r] = t
            t += 1
            need[r] = 0
            stack = [(r, iter([v for v in adj[r] if v in members]), None)]
            while stack:
                u, it, parent = stack[-1]
                for v in it:
                    if v == parent:
                        continue
                    d = disc.get(v)
                    if d is not None:
                        if d < low[u]:
                            low[u] = d
                        continue
                    disc[v] = low[v] = t
                    t += 1
                    need[v] = 1 if v in required else 0
                    stack.append((v, iter([w for w in adj[v] if w in members]), u))
                    break
                else:
                    stack.pop()
                    if stack:
                        p = stack[-1][0]
                        lu = low[u]
                        if lu < low[p]:
                            low[p] = lu
                        need[p] += need[u]
                        if lu >= disc[p] and need[u] and p in members:
                            cuts.add(p)
        return cuts, set(disc)

    def repoolable(self, alloc, keep=()):
        """{node: weapon set} for the shared main-tree nodes that only one weapon set needs: removing the node cuts off
        some nodes, all of that one set, so the node may move to that set and every node still reaches its start (a
        weapon set's nodes path through shared nodes and their own). A leaf cuts off nothing and is not one; keystones
        and sockets (shared only), start nodes and keep are not either. A chain to a weapon set's nodes moves from its
        far end: once a node has moved, the one before it may qualify."""
        out = {}
        main = self.main_set
        for i, m in alloc.items():
            if m != 0 or i not in main or i in keep or self.is_global(i):
                continue
            rest = dict(alloc)
            del rest[i]
            cut = {alloc[j] for j in self.unreachable(rest) if j in main}
            if len(cut) == 1 and 0 not in cut:
                out[i] = cut.pop()
        return out

    def bridges(self, alloc, max_len):
        """[(u, path, w)]: shared paths of unallocated nodes, at most max_len long, from an allocated node u that a
        shared path may start from to another such node w. Adding one closes a cycle, so nodes on the tree between u
        and w may go (cycle_runs): the tree takes another route. A path ends at its first node next to an allocated
        node other than u; it does not pass keystones or nodes the optimizer may not allocate. Each bridge once, from
        its lower end."""
        r = self.reach(alloc).get(0, set()) | {i for i in alloc if self.nodes[i].get('type') == 'ClassStart'}

        def ok(v, p=()):
            return v not in alloc and v not in p and self.addable(v) and self.nodes[v].get('type') != 'Keystone'
        out, seen = [], set()
        for u in sorted(r):
            stack = [[v] for v in sorted(self.adj[u], reverse=True) if ok(v)]
            while stack:
                p = stack.pop()
                others = sorted(w for w in self.adj[p[-1]] if w in alloc and w != u)
                if others:
                    for w in others:
                        k = (frozenset(p), frozenset((u, w)))
                        if w in r and k not in seen:
                            seen.add(k)
                            out.append((u, p, w))
                    continue
                if len(p) < max_len:
                    stack.extend(p + [v] for v in sorted(self.adj[p[-1]], reverse=True) if ok(v, p))
        return out

    def cycle_runs(self, alloc, u, w, keep=()):
        """The nodes that may go once a bridge joins u and w: on the tree's shared path between them, the runs of
        consecutive inner nodes that are shared main-tree nodes with nothing else hanging on them (two allocated
        neighbours) and are not keystones, sockets or keep. Removing part of a run, with the bridge in, leaves every
        node connected."""
        runs, cur = [], []
        for i in self.shared_path(alloc, u, w)[1:-1]:
            if (alloc[i] == 0 and i in self.main_set and i not in keep and not self.is_global(i)
                    and sum(1 for v in self.adj[i] if v in alloc) == 2):
                cur.append(i)
            elif cur:
                runs.append(cur)
                cur = []
        if cur:
            runs.append(cur)
        return runs

    def shared_path(self, alloc, u, w):
        """[u, ..., w]: a shortest path between two allocated nodes through allocated shared nodes (and the class
        start); [] if there is none."""
        prev, q = {u: None}, deque([u])
        while q and w not in prev:
            x = q.popleft()
            for v in self.adj[x]:
                if v not in prev and v in alloc and (alloc[v] == 0 or self.is_start(v)):
                    prev[v] = x
                    q.append(v)
        if w not in prev:
            return []
        path, x = [], w
        while x is not None:
            path.append(x)
            x = prev[x]
        return path[::-1]

    def skeleton(self, alloc, attrs, keep):
        """(alloc, attrs): the tree without every node it can lose one at a time but its start nodes, ascendancy and
        keep."""
        sk = dict(alloc)
        while True:
            rem = [i for i in self.removable(sk) if i not in keep and not self.is_asc(i) and not self.is_start(i)]
            if not rem:
                return sk, {i: x for i, x in attrs.items() if i in sk}
            del sk[rem[0]]

    def kicks(self, alloc, max_len, keep=()):
        """[(path, gone)]: changes of route for a restart, which may lose value and break constraints at first (the
        search grows back from them). For every bridge (bridges) whose cycle has a run (cycle_runs) longer than the
        bridge, so that it frees points, the bridge goes in and either (1) the longest run goes, or (2) of the
        contiguous stretches of the tree path between its ends (shared main-tree nodes, not keep, keystones or
        sockets), the one that frees most points goes, with the branches it alone holds, unless they hold a keep or
        ascendancy node (ties: the first found). Duplicates dropped."""
        keep = set(keep)
        out, seen = [], set()
        for u, p, w in self.bridges(alloc, max_len):
            runs = self.cycle_runs(alloc, u, w, keep)
            if not runs or max(len(r) for r in runs) <= len(p):
                continue
            base = dict(alloc)
            for v in p:
                base[v] = 0
            opts = [set(max(runs, key=len))]
            inner = self.shared_path(alloc, u, w)[1:-1]
            best = None
            for i in range(len(inner)):
                for j in range(i, len(inner)):
                    x = inner[j]
                    if alloc[x] != 0 or x not in self.main_set or x in keep or self.is_global(x):
                        break
                    seg = set(inner[i:j + 1])
                    cut = set(self.unreachable({y: m for y, m in base.items() if y not in seg}))
                    if cut & keep or any(self.is_asc(c) for c in cut):
                        continue
                    if best is None or len(seg | cut) > len(best):
                        best = seg | cut
            if best:
                opts.append(best)
            for gone in opts:
                k = (frozenset(p), frozenset(gone))
                if k not in seen:
                    seen.add(k)
                    out.append((p, sorted(gone)))
        return out

    def removable_slow(self, alloc, keep=()):
        """removable by brute force: drop each node and search again."""
        out = []
        for i in alloc:
            if self.is_start(i) or self.is_asc(i) or i in keep:
                continue
            rest = dict(alloc)
            del rest[i]
            if not self.unreachable(rest):
                out.append(i)
        return out


def from_start(tr, alloc, attrs, keep, travel_attr):
    """The build cut back to its class start and ascendancy, with the nodes of keep it has (the pins: nodes the search
    cannot judge) joined to them again by shortest paths, nearest pin first; every other node goes, the build's paths
    to the pins too (roadmap G). Shared pins first, so that no weapon-set path stands in their way; a pin keeps its
    mode, and its path is shared unless a path in the pin's weapon set is shorter or the only one. Attribute nodes take
    their attribute in the build, or travel_attr. Returns (alloc, attrs, the pins it could not join)."""
    sk = {i: m for i, m in alloc.items() if tr.is_start(i) or tr.is_asc(i)}
    at = {i: x for i, x in attrs.items() if i in sk}
    left = []
    pending = {i for i in keep if i in alloc and i not in sk}       # a path does not pass a pin not joined yet
    for shared in (True, False):
        todo = {i for i in keep if i in alloc and i not in sk and (alloc[i] == 0) == shared}
        while todo:
            best = None
            for mode in [0] + sorted({alloc[i] for i in todo} - {0}):
                targets = {i: alloc[i] for i in todo if mode == 0 or alloc[i] == mode}
                path = tr.nearest_path(sk, mode, targets, avoid=pending)
                if path and (best is None or len(path) < len(best[1])):
                    best = (mode, path)
            if best is None:
                left += sorted(todo)
                break
            mode, path = best
            for i in path:
                sk[i] = alloc[i] if i == path[-1] else mode
                if tr.nodes[i].get('attr'):
                    at[i] = attrs.get(i) if i in alloc and attrs.get(i) else travel_attr
            todo -= set(path)
            pending -= set(path)
    return sk, at, sorted(left)


def bare_start(tr, alloc, attrs, keep, travel_attr):
    """The build's class start and ascendancy, with the nodes of keep ({node id: mode}, a keep file: keep.py) joined
    to them by shortest paths as from_start joins the build's pins (roadmap E0). No other node of the build's tree is
    read: keep's nodes need not be in it, and attribute nodes on the new paths take travel_attr. Returns (alloc, attrs,
    the nodes it could not join)."""
    own = {i: m for i, m in alloc.items() if tr.is_start(i) or tr.is_asc(i)}
    base = dict(own)
    for i, m in keep.items():
        base.setdefault(i, m)
    return from_start(tr, base, {i: x for i, x in attrs.items() if i in own}, set(keep), travel_attr)


ATTR_NAMES = ('Strength', 'Dexterity', 'Intelligence')


def attr_splits(tr, alloc, attrs):
    """Every split of alloc's attribute nodes among the three attributes: [((strength, dexterity, intelligence),
    attrs)]. Only how many take each attribute matters, not which (roadmap E0: on the bare start of p8, the guide's
    split on other nodes gave the same search result), so the nodes take them in id order: strength first, then
    dexterity, then intelligence. A node whose options leave out an attribute keeps its own and is not counted."""
    ids = sorted(i for i in alloc if tr.nodes[i].get('attr')
                 and set(ATTR_NAMES) <= set(tr.nodes[i].get('options') or ATTR_NAMES))
    n, out = len(ids), []
    for s in range(n + 1):
        for d in range(n - s + 1):
            at = dict(attrs)
            for k, i in enumerate(ids):
                at[i] = ATTR_NAMES[0] if k < s else ATTR_NAMES[1] if k < s + d else ATTR_NAMES[2]
            out.append(((s, d, n - s - d), at))
    return out


def diff(base_alloc, base_attrs, alloc, attrs):
    """(add, remove) for the worker: add [[id, mode, attr]], remove [id]. A node whose mode or attribute changed is
    in both."""
    add, remove = [], []
    for i, m in alloc.items():
        a = attrs.get(i)
        if i not in base_alloc:
            add.append([i, m, a])
        elif base_alloc[i] != m or base_attrs.get(i) != a:
            remove.append(i)
            add.append([i, m, a])
    for i in base_alloc:
        if i not in alloc:
            remove.append(i)
    return sorted(add), sorted(remove)


def edits(base_alloc, base_attrs, alloc, attrs):
    """Points refunded from the base: base nodes removed or changed (mode or attribute)."""
    return sum(1 for i, m in base_alloc.items()
               if i not in alloc or alloc[i] != m or base_attrs.get(i) != attrs.get(i))
