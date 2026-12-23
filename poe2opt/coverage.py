"""Which of a build's passives the evaluation gives credit for: the ruler for changes to the objective or the limits.

usage: python poe2opt/coverage.py BUILD.xml --dps "Spark,Orb of Storms" [--objective orb] [--limits FILE]
                                  [--model FILE] [--workers 4] [--out FILE.json]

A guide spends points on nodes for reasons the evaluation may not see. Each allocated node of the main tree that is
not an attribute node is taken out alone (whatever hangs on it stays: this asks what the node itself does):
  scored  the objective, or a number a limit looks at, gets worse
  worse   one of them gets better and none worse: the evaluation would pay to be rid of the node
  read    neither changes, but another number PoB answers with does (movement speed, stun threshold, ...)
  blind   nothing changes
A node with a line PoB does not read (`unread`), or reads only in part (`partly`), is marked as well: what it is scored
for is then only what PoB read. With --limits or --model the build is measured twice, as its config has it with no floors and
with them, so that a change to the evaluation shows as the nodes it moved.
Fewer blind nodes is what a better evaluation gives; a higher objective is not. Not every node of a guide has to be
scored: a guide can be wrong, and some nodes are for moving about or clearing, which nothing here measures.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import objective as O  # noqa: E402

UP_IS_BAD = ('ReqStr', 'ReqDex', 'ReqInt')
VERDICTS = ('scored', 'worse', 'read', 'blind')
LEAST_GAIN = 0.005     # %; less is no credit: a skill's hits shock a hair more often


def nodes_of(tr, alloc):
    """The allocated nodes coverage asks about."""
    return sorted(i for i in alloc if not tr.is_start(i) and not tr.is_asc(i) and not tr.nodes[i].get('attr'))


def verdict(base, without, kind):
    """(verdict, objective change in % of the base's, {limit number: change}) of a node, from the evaluations of the
    build and of the build without it. The changes are the node's: what having it adds."""
    v, w = O.value(base, kind), O.value(without, kind)
    gain = 100.0 * (v - w) / abs(v) if v else 0.0
    if abs(gain) < LEAST_GAIN:
        gain = 0.0
    a, b = O.con_vector(base, kind), O.con_vector(without, kind)
    moved = {f: a[f] - b[f] for f in a if abs(a[f] - b[f]) > 1e-6}
    good = gain > 0 or any((d < 0) == (f in UP_IS_BAD) for f, d in moved.items())
    if good:
        return 'scored', gain, moved
    if gain < 0 or moved:
        return 'worse', gain, moved
    return ('blind' if O.same(base, without) else 'read'), gain, moved


def measure(srch, tr, alloc, attrs):
    """{node: (verdict, gain, moved)} of a build's nodes, asked the way srch (a search.Search) asks."""
    ids = nodes_of(tr, alloc)
    # straight to the pool: a tree with a hole in it is no state of the search
    base = {'add': [], 'groups': srch.groups, 'ehp': True, **srch.ask}
    res = srch.pool.map([('eval', dict(base, remove=[i] if i is not None else [])) for i in [None] + ids])
    return {i: verdict(res[0], r, srch.kind) for i, r in zip(ids, res[1:])}


def gap(n):
    return 'unread' if n.get('unknown') else 'partly' if n.get('extra') else ''


def pins(pinned, got):
    """The nodes a search would have to be told to keep: those the plain evaluation pins because their value is not to
    be trusted (a line PoB does not read, or a leaf that changes nothing) and `got` does not score. pinned: the same
    list before and after, since a new evaluation also stops pinning a leaf it merely sees something move for."""
    return sorted(i for i in pinned if i in got and got[i][0] != 'scored')


def lines(tr, alloc, before, after=None):
    """The report: the counts, then every node that is not simply scored both times."""
    out = []
    for name, got in (('before', before), ('after', after)):
        if got is None:
            continue
        n = {v: sum(1 for x in got.values() if x[0] == v) for v in VERDICTS}
        out.append('%-6s %d nodes: %s; %d have a line PoB does not read in full' % (
            name, len(got), ', '.join('%d %s' % (n[v], v) for v in VERDICTS),
            sum(1 for i in got if gap(tr.nodes[i]))))
    for i in sorted(before, key=lambda i: (VERDICTS.index((after or before)[i][0]), tr.nodes[i].get('dn') or '')):
        b, a = before[i], (after or before)[i]
        g = gap(tr.nodes[i])
        if b[0] == a[0] == 'scored' and not g:
            continue
        moved = ', '.join('%s %+.4g' % kv for kv in sorted(a[2].items()))
        out.append('  %-7s-> %-7s %-26s ws%d %-7s %+7.2f%% -> %+7.2f%%  %s | %s' % (
            b[0], a[0], tr.nodes[i].get('dn'), alloc[i], g, b[1], a[1], moved, ' / '.join(tr.nodes[i].get('sd') or [])))
    return out


def main(argv=None):
    import buildxml
    import engine as E
    import lint as L
    import search
    import tree as T
    import uptime
    from fidelity import dps_groups
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('build')
    ap.add_argument('--dps', required=True)
    ap.add_argument('--objective', default='orb')
    ap.add_argument('--limits', default=None)
    ap.add_argument('--model', default=None)
    ap.add_argument('--workers', type=int, default=4)
    ap.add_argument('--out', default=None)
    a = ap.parse_args(argv)
    cfg = E.load_config()
    xml = buildxml.load(a.build)
    st = buildxml.read_spec(xml, buildxml.active(xml, 'Tree', 'activeSpec') or 1)
    with E.Pool(os.path.abspath(a.build), a.workers, cfg) as pool:
        s = pool.summary
        tr = T.Tree(pool.workers[0].call('tree')['nodes'], s['startNode'], s['ascendStartNode'])
        lim = L.limits_of(tr, st['alloc'])
        groups = dps_groups(s, [x.strip() for x in a.dps.split(',')])

        def run(limits, model):
            srch = search.Search(pool, tr, st['alloc'], st['attrs'], groups, a.objective, 1.0, 10, 7,
                                 {k: lim[k] for k in ('shared', 'ws1', 'ws2', 'ws3')}, log=lambda *_: None,
                                 limits=limits, model=model)
            return srch, measure(srch, tr, st['alloc'], st['attrs'])
        s0, before = run(None, None)
        s1 = after = None
        if a.limits or a.model:
            s1, after = run(O.Limits.load(a.limits, a.objective) if a.limits else None,
                            uptime.Model.load(a.model, groups, s) if a.model else None)
    print('%s: objective %.0f%s' % (os.path.basename(a.build), s0.base_value,
                                    ' -> %.0f' % s1.base_value if s1 else ''))
    shares = None
    if s1 and s1.uptime:
        c = O.cycle(s1.base) if a.objective == 'orb' else None
        shares = uptime.shares(s1.base, c)
        print('time shares: ' + ', '.join('%s %.1f%%' % (k, 100 * v) for k, v in shares.items()))
        up = uptime.upkeep(s1.base)
        if up:
            print('upkeep: %.1f%% of the time casting, %.1f mana and %.1f life per second, curse there %.0f%% of the time; '
                  'cast every %s' % (100 * up['time'], up['Mana'], up['Life'], 100 * up['there'],
                                     ', '.join('%s %.1f s' % kv for kv in up['every'].items())))
        off = uptime.check(s1.base, c)
        if off:
            print('fixed conditions this tree does not bear out: ' + '; '.join(off))
    if s1 and s1.limits.floors:
        print('limits it misses: %s' % (', '.join(s1.limits.broken(s1.base)) or 'none'))
    kept = [pins(s0.pinned, before)] + ([pins(s0.pinned, after)] if s1 else [])
    print('pinned without a score: %s' % ' -> '.join(str(len(k)) for k in kept))
    print('  still: ' + ', '.join('%s (ws%d)' % (tr.nodes[i].get('dn'), st['alloc'][i]) for i in kept[-1]))
    print('\n'.join(lines(tr, st['alloc'], before, after)))
    if a.out:
        def rows(got):
            return {str(i): {'verdict': v, 'gain': g, 'moved': m} for i, (v, g, m) in got.items()}
        with open(a.out, 'w', encoding='utf-8') as f:
            json.dump({'build': os.path.basename(a.build), 'limits': a.limits, 'model': a.model,
                       'before': rows(before), 'after': rows(after) if after else None, 'shares': shares,
                       'base': {'before': s0.base, 'after': s1.base if s1 else None},
                       'pins': kept, 'names': {str(i): tr.nodes[i].get('dn') for i in before}}, f, indent=1, ensure_ascii=False)
    return 0


if __name__ == '__main__':
    for _s in (sys.stdout, sys.stderr):
        _s.reconfigure(encoding='utf-8')
    sys.exit(main())
