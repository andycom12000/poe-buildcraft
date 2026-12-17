"""Check a tree before anyone trusts its numbers: pathing, points, weapon-set rules, attribute choices, parse gaps.

usage: python poe2opt/lint.py BUILD.xml [--base BASE.xml] [--asc-max 8]

Two layers:
  structural(...)  pure Python on the tree graph (tree.py): what the optimizer itself must never produce;
  engine(...)      PoB's own view after loading the file: the nodes it dropped while loading (it drops nodes it
                   cannot path to the start), its point counts, the nodes it still cannot reach. Both must agree; a disagreement is reported as its own finding.
With --base, nodes that BUILD.xml adds over BASE.xml must be fully parsed by PoB (no unknown or partly parsed line),
and each pool (shared, weapon set I, II) may not exceed the base's.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import buildxml  # noqa: E402
import tree as T  # noqa: E402

ERROR, WARN, INFO = 'ERROR', 'WARN', 'INFO'


def structural(tr, alloc, attrs, limits=None, base_alloc=None, asc_max=8):
    """Findings [(level, code, text, [node ids])] for one tree state.
    limits: {'shared', 'ws1', 'ws2', 'ws3', 'asc'} upper bounds; None skips the pool check."""
    out = []
    unknown = [i for i in alloc if i not in tr.nodes]
    if unknown:
        out.append((ERROR, 'UNKNOWN_NODE', 'node ids not on this tree', sorted(unknown)))
        alloc = {i: m for i, m in alloc.items() if i in tr.nodes}
    bad_mode = [i for i, m in alloc.items() if m not in (0, 1, 2, 3)]
    if bad_mode:
        out.append((ERROR, 'BAD_MODE', 'mode outside 0..3', sorted(bad_mode)))
    ws_global = [i for i, m in alloc.items() if m and tr.is_global(i)]
    if ws_global:
        out.append((ERROR, 'WS_GLOBAL', 'keystones and jewel sockets cannot be weapon-set nodes', sorted(ws_global)))
    ws_asc = [i for i, m in alloc.items() if m and tr.is_asc(i)]
    if ws_asc:
        out.append((ERROR, 'WS_ASC', 'ascendancy nodes cannot be weapon-set nodes', sorted(ws_asc)))
    unreach = tr.unreachable(alloc)
    if unreach:
        out.append((ERROR, 'UNREACHABLE', 'cannot reach the class start under the weapon-set pathing rules', unreach))
    c = tr.counts(alloc)
    if limits:
        for pool in ('shared', 'ws1', 'ws2', 'ws3', 'asc'):
            if pool in limits and c[pool] > limits[pool]:
                out.append((ERROR, 'POINTS', '%s uses %d points, limit %d' % (pool, c[pool], limits[pool]), []))
    if c['asc'] > asc_max:
        out.append((ERROR, 'POINTS', 'ascendancy uses %d points, limit %d' % (c['asc'], asc_max), []))
    for i in alloc:
        n = tr.nodes[i]
        if n.get('attr'):
            a = attrs.get(i)
            if a is None:
                out.append((WARN, 'ATTR_UNSET', 'attribute node without a chosen attribute (PoB uses the tree '
                            'default)', [i]))
            elif n.get('options') and a not in n['options']:
                out.append((ERROR, 'ATTR_BAD', 'attribute %s is not an option of this node' % a, [i]))
    stray = [i for i in attrs if i not in alloc]
    if stray:
        out.append((INFO, 'ATTR_STRAY', 'attribute choices for unallocated nodes (ignored)', sorted(stray)))
    gaps = [i for i in alloc if tr.nodes[i].get('unknown') or tr.nodes[i].get('extra')]
    if base_alloc is not None:
        new_gaps = [i for i in gaps if i not in base_alloc]
        if new_gaps:
            out.append((ERROR, 'PARSE_GAP_NEW', 'added nodes PoB cannot fully parse: their value is not measured',
                        sorted(new_gaps)))
        old = [i for i in gaps if i in base_alloc]
        if old:
            out.append((INFO, 'PARSE_GAP', 'kept nodes PoB cannot fully parse (pinned, value not measured)',
                        sorted(old)))
    elif gaps:
        out.append((INFO, 'PARSE_GAP', 'nodes PoB cannot fully parse (value not measured)', sorted(gaps)))
    return out


def engine(worker, path, tr, alloc):
    """Load path in the worker and compare PoB's view with the intended tree state. Returns findings."""
    s = worker.load(path)
    out = []
    pob_alloc = {i: m for i, m in s['alloc']}
    # PoB drops nodes it cannot path to the start while loading, so a gap shows up here, not in check().
    dropped = sorted(set(alloc) - set(pob_alloc))
    if dropped:
        out.append((ERROR, 'POB_DROPPED', 'PoB did not allocate these nodes when loading', dropped))
    expect_drop = set(tr.unreachable({i: m for i, m in alloc.items() if i in tr.nodes}))
    if set(dropped) != expect_drop:
        out.append((ERROR, 'RULES_DISAGREE', 'PoB dropped %s on load, tree.py expects %s unreachable' % (
            dropped, sorted(expect_drop)), sorted(set(dropped) ^ expect_drop)))
    extra = sorted(set(pob_alloc) - set(alloc))
    if extra:
        out.append((ERROR, 'POB_EXTRA', 'PoB allocated nodes the tree state does not have', extra))
    moved = sorted(i for i in set(alloc) & set(pob_alloc) if alloc[i] != pob_alloc[i])
    if moved:
        out.append((ERROR, 'POB_MODE', 'PoB loaded these nodes in another weapon set', moved))
    chk = worker.call('check')
    if chk['unreachable']:
        out.append((ERROR, 'POB_UNREACHABLE', 'PoB cannot path these nodes to the start', sorted(chk['unreachable'])))
    py_unreach = set(tr.unreachable(pob_alloc))
    if py_unreach != set(chk['unreachable']):
        out.append((ERROR, 'RULES_DISAGREE', 'tree.py and PoB disagree on reachability',
                    sorted(py_unreach ^ set(chk['unreachable']))))
    py = tr.counts(pob_alloc)
    pob = chk['counts']
    if any(py[k] != pob[k] for k in ('used', 'asc', 'ws1', 'ws2', 'ws3')):
        out.append((ERROR, 'COUNTS_DISAGREE', 'tree.py counts %s, PoB counts %s' % (
            {k: py[k] for k in pob if k in py}, pob), []))
    return out, s


def limits_of(tr, alloc):
    c = tr.counts(alloc)
    return {k: c[k] for k in ('shared', 'ws1', 'ws2', 'ws3', 'asc')}


def lint_file(worker, tr, path, base_path=None, asc_max=8, limits=None):
    """limits overrides the pool sizes taken from base_path (e.g. a pool given extra points)."""
    xml = buildxml.load(path)
    spec = buildxml.active(xml, 'Tree', 'activeSpec') or 1
    st = buildxml.read_spec(xml, spec)
    base_alloc = None
    if base_path:
        bxml = buildxml.load(base_path)
        bst = buildxml.read_spec(bxml, buildxml.active(bxml, 'Tree', 'activeSpec') or 1)
        base_alloc = bst['alloc']
        limits = limits or limits_of(tr, base_alloc)
    found = structural(tr, st['alloc'], st['attrs'], limits, base_alloc, asc_max)
    eng, summary = engine(worker, path, tr, st['alloc'])
    return found + eng, summary


def main():
    import engine as E
    ap = argparse.ArgumentParser()
    ap.add_argument('file')
    ap.add_argument('--base')
    ap.add_argument('--asc-max', type=int, default=8)
    a = ap.parse_args()
    with E.Worker(log_name='lint.log') as w:
        s = w.load(a.file)
        tr = T.Tree(w.call('tree')['nodes'], s['startNode'], s['ascendStartNode'])
        found, _ = lint_file(w, tr, a.file, a.base, a.asc_max)
    for level, code, text, nodes in found:
        print('%-5s %-16s %s %s' % (level, code, text, nodes if nodes else ''))
    errors = sum(1 for f in found if f[0] == ERROR)
    print(json.dumps({'errors': errors, 'warnings': sum(1 for f in found if f[0] == WARN)}))
    sys.exit(1 if errors else 0)


if __name__ == '__main__':
    main()
