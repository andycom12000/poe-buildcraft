"""Check that two runs of bench.py, keystones.py or topdown.py gave the same results. A performance change must not
change any (poe2opt/CLAUDE.md): run the same command before and after the change, then compare the two JSON files.

usage: python -X utf8 poe2opt/identical.py BEFORE.json AFTER.json

Runs are matched by (task, seed, algo) in bench.py files and by scenario or run name in the others, both ways: a run
in one file only is a difference. Every field is compared except time: timing, any field whose name has "seconds"
in it (seconds, search_seconds, the summary's seconds_mean ...), and the seconds column of each trajectory point.
Prints the differences and the seconds before and after; exit 1 when anything differs.
"""
import json
import sys


def is_time(key):
    return key == 'timing' or 'seconds' in key


def strip_time(x, key=None):
    if isinstance(x, dict):
        return {k: strip_time(v, k) for k, v in x.items() if not is_time(k)}
    if isinstance(x, list):
        if key == 'trajectory':
            return [p[1:] for p in x]       # [seconds, evaluations, value]
        return [strip_time(v) for v in x]
    return x


def runs(doc):
    if 'runs' in doc:
        return {(r['task'], r['seed'], r['algo']): r for r in doc['runs']}
    return {r.get('scenario', r.get('run')): r for r in doc.get('rows') or []}


def seconds(doc):
    if 'search_seconds' in doc:
        return doc['search_seconds']
    return round(sum(r.get('seconds') or 0 for r in runs(doc).values()), 1)


def differences(a, b):
    """['what differs', ...] between two result documents; empty when they are the same."""
    out = []
    head_a = strip_time({k: v for k, v in a.items() if k not in ('runs', 'rows')})
    head_b = strip_time({k: v for k, v in b.items() if k not in ('runs', 'rows')})
    for k in sorted(set(head_a) | set(head_b)):
        if head_a.get(k) != head_b.get(k):
            out.append('setting %s' % k if isinstance(head_a.get(k), (list, dict)) else
                       'setting %s: %r -> %r' % (k, head_a.get(k), head_b.get(k)))
    ra, rb = runs(a), runs(b)
    for k in sorted(set(ra) | set(rb), key=repr):
        if k not in rb:
            out.append('%s: only in the first file' % (k,))
        elif k not in ra:
            out.append('%s: only in the second file' % (k,))
        else:
            x, y = strip_time(ra[k]), strip_time(rb[k])
            fields = sorted(f for f in set(x) | set(y) if x.get(f) != y.get(f))
            if fields:
                out.append('%s: %s' % (k, ', '.join(
                    '%s %r -> %r' % (f, x.get(f), y.get(f)) if not isinstance(x.get(f), (list, dict)) else f
                    for f in fields)))
    return out


def main(argv):
    if len(argv) != 2:
        print(__doc__)
        return 2
    docs = []
    for path in argv:
        with open(path, encoding='utf-8') as f:
            docs.append(json.load(f))
    diff = differences(*docs)
    for line in diff:
        print('DIFFERS ' + line)
    n = len(set(runs(docs[0])) | set(runs(docs[1])))
    print('%s: %d runs; seconds %s -> %s' % ('identical' if not diff else '%d differences' % len(diff), n,
                                             seconds(docs[0]), seconds(docs[1])))
    return 1 if diff else 0


if __name__ == '__main__':
    for _s in (sys.stdout, sys.stderr):
        _s.reconfigure(encoding='utf-8')
    sys.exit(main(sys.argv[1:]))
