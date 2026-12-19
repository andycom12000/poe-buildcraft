"""Nodes to keep (roadmap E0): a search's pins, from a file instead of the build's tree.

A search pins the nodes it cannot judge: by default the build's nodes PoB parses only in part and its leaves PoB
values at nothing (search.Search._pins), and it never adds a node PoB parses only in part (tree.Tree.addable). With
no build tree to read (E0 grows the tree from the class start), the user says which such nodes to have:
mechanics.py --base start nominates them. The keystones go here too: a search given a keep file may take exactly
these keystones.

File (JSON; keys starting with '_' are notes):
  {"keep": [{"id": 12345, "name": "Some Notable", "pool": "shared"}, ...]}
  pool  shared (the default), ws1, ws2 or ws3; a keystone or a jewel socket is always shared
  name  for reading; when given, it must be the node's name on the tree
Not allowed: class start and ascendancy nodes (the build file gives them), attribute nodes, a node twice.

usage:
  python poe2opt/keep.py pins BUILD.xml --dps "Spark,Orb of Storms" [--objective orb] [--workers 4] --out FILE
      the build's own pins, with their pools, as a keep file: suite.py's bare start from it is its zero start (a check
      of the bare path); start, ascendancy and attribute nodes among the pins are left out and listed
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

POOLS = {'shared': 0, 'ws1': 1, 'ws2': 2, 'ws3': 3}
POOL_OF = {m: p for p, m in POOLS.items()}
NOTE = {
    '_說明': '要留的點（roadmap E0）：搜尋不能拿掉、從起點一定接上的點；keystone 也寫在這裡，搜尋只能點這裡列的 keystone。',
    '_pool': 'shared（預設）、ws1、ws2、ws3；keystone 和珠寶插槽只能 shared。',
    '_name': '給人讀的；有寫就要和樹上的名字一樣。',
}


def from_dict(d, tr=None):
    """{node id: mode} from a dict in the file's form. With a tree (tree.Tree), every node is checked against it."""
    extra = sorted(k for k in d if not k.startswith('_') and k != 'keep')
    if extra or not isinstance(d.get('keep'), list):
        raise ValueError('keep: the file needs a list "keep" and nothing else (unknown: %s)' % extra)
    out = {}
    for e in d['keep']:
        bad = sorted(set(e) - {'id', 'name', 'pool'})
        if bad or 'id' not in e:
            raise ValueError('keep: an entry needs "id" and may have "name", "pool" (got %s)' % sorted(e))
        i, pool = int(e['id']), e.get('pool', 'shared')
        if pool not in POOLS:
            raise ValueError('keep: node %d: pool %r is not one of %s' % (i, pool, ', '.join(POOLS)))
        if i in out:
            raise ValueError('keep: node %d is there twice' % i)
        if tr is not None:
            n = tr.nodes.get(i)
            if n is None:
                raise ValueError('keep: node %d is not on the tree' % i)
            if e.get('name') is not None and e['name'] != n.get('dn'):
                raise ValueError('keep: node %d is %r on the tree, not %r' % (i, n.get('dn'), e['name']))
            if tr.is_start(i) or tr.is_asc(i):
                raise ValueError('keep: node %d (%s) is a start or ascendancy node: the build file gives those'
                                 % (i, n.get('dn')))
            if n.get('attr'):
                raise ValueError('keep: node %d (%s) is an attribute node' % (i, n.get('dn')))
            if tr.is_global(i) and pool != 'shared':
                raise ValueError('keep: node %d (%s) is a keystone or socket: it can only be shared' % (i, n.get('dn')))
        out[i] = POOLS[pool]
    return out


def load(path, tr=None):
    with open(path, encoding='utf-8') as f:
        return from_dict(json.load(f), tr)


def to_dict(keep, tr):
    """The file's form of {node id: mode}, with the nodes' names."""
    return {'keep': [{'id': i, 'name': tr.nodes[i].get('dn'), 'pool': POOL_OF[m]} for i, m in sorted(keep.items())]}


def text(d):
    out = dict(NOTE)
    out.update(d)
    return json.dumps(out, ensure_ascii=False, indent=2) + '\n'


def keystones(keep, tr):
    """The keystones of keep: the only ones a search from it may take (search.Search's keystones)."""
    return {i for i in keep if tr.nodes[i].get('type') == 'Keystone'}


def from_pins(tr, alloc, pinned):
    """({node id: mode} of the pins a keep file can hold, the pins it cannot: start, ascendancy and attribute nodes)."""
    keep, left = {}, []
    for i in sorted(pinned):
        if i not in alloc:
            continue
        if tr.is_start(i) or tr.is_asc(i) or tr.nodes[i].get('attr'):
            left.append(i)
        else:
            keep[i] = alloc[i]
    return keep, left


def main(argv=None):
    import buildxml
    import engine as E
    import lint as L
    import search
    import tree as T
    from fidelity import dps_groups
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('pins')
    p.add_argument('build')
    p.add_argument('--dps', required=True)
    p.add_argument('--objective', default='orb')
    p.add_argument('--workers', type=int, default=4)
    p.add_argument('--out', required=True)
    a = ap.parse_args(argv)
    cfg = E.load_config()
    xml = buildxml.load(a.build)
    st = buildxml.read_spec(xml, buildxml.active(xml, 'Tree', 'activeSpec') or 1)
    with E.Pool(os.path.abspath(a.build), a.workers, cfg) as pool:
        s = pool.summary
        tr = T.Tree(pool.workers[0].call('tree')['nodes'], s['startNode'], s['ascendStartNode'])
        lim = L.limits_of(tr, st['alloc'])
        srch = search.Search(pool, tr, st['alloc'], st['attrs'], dps_groups(s, [x.strip() for x in a.dps.split(',')]),
                             a.objective, 1.0, 10, 7, {k: lim[k] for k in ('shared', 'ws1', 'ws2', 'ws3')},
                             log=lambda *_: None)
        keep, left = from_pins(tr, st['alloc'], srch.pinned)
    with open(a.out, 'w', encoding='utf-8') as f:
        f.write(text(to_dict(keep, tr)))
    print('wrote %s: %d of the build\'s %d pins (%d keystones)' % (a.out, len(keep), len(srch.pinned),
                                                                  len(keystones(keep, tr))))
    if left:
        print('left out (start, ascendancy or attribute nodes): %s' % ', '.join(
            '%d %s' % (i, tr.nodes[i].get('dn')) for i in left))
    return 0


if __name__ == '__main__':
    for _s in (sys.stdout, sys.stderr):
        _s.reconfigure(encoding='utf-8')
    sys.exit(main())
