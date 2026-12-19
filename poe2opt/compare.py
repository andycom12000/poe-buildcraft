"""Say whether one method beat another, under the rules of poe2opt/CLAUDE.md: the same compute (evaluations within
10%), at least 3 seeds each, and a gap larger than the spread between seeds. Reads the JSON of topdown.py (methods by
run name: topdown_s1, search2_s2 ...) or bench.py (methods by algorithm, one comparison per task).

usage: python -X utf8 poe2opt/compare.py [--methods A,B] RESULT.json [RESULT.json ...]

Prints, per file and task, each method's gain over the build (mean and range over seeds) and evaluations, then a
verdict for every pair of methods: "cannot conclude" with the reason, "no difference" when the seed ranges overlap,
or which one is better. Exit 0 either way; the verdict is the output.

For suite.py results over more than one task, it then pools every file: each method's mean gain, evaluations and
seconds over the runs (task and seed) all methods have, and for every pair the difference of the means and the tasks
where each one's mean is higher. That is how a speed-up that changes the search path is judged: it may end lower on
one task and higher on another, so no single task decides (suite.py ilpfast). --methods pools only those methods, so
a method some files lack does not shrink the runs the others are compared on.
"""
import json
import os
import re
import statistics
import sys

MIN_SEEDS = 3
EVALS_TOLERANCE = 0.10


def groups(doc):
    """{case: {method: [(gain %, evals), ...]}} of a topdown.py or bench.py result."""
    out = {}
    if 'runs' in doc:
        for r in doc['runs']:
            gain = 100.0 * (r['final'] / r['build_value'] - 1)
            out.setdefault(r['task'], {}).setdefault(r['algo'], []).append((gain, r['evals']))
        return out
    base = doc['base']['value']
    for r in doc.get('rows') or []:
        m = re.match(r'(.+)_s\d+$', r['run'])
        method = m.group(1) if m else r['run']
        out.setdefault('', {}).setdefault(method, []).append((100.0 * (r['value'] / base - 1), r['evals']))
    return out


def summary(results):
    gains = [g for g, _ in results]
    return {'seeds': len(results), 'mean': statistics.mean(gains), 'min': min(gains), 'max': max(gains),
            'evals': statistics.mean(e for _, e in results)}


def verdict(name_a, a, name_b, b):
    """a, b: summary() of two methods on the same case."""
    problems = []
    few = [n for n, s in ((name_a, a), (name_b, b)) if s['seeds'] < MIN_SEEDS]
    if few:
        problems.append('fewer than %d seeds (%s)' % (MIN_SEEDS, ', '.join(few)))
    lo, hi = sorted((a['evals'], b['evals']))
    if lo <= 0 or hi / lo - 1 > EVALS_TOLERANCE:
        problems.append('compute not matched (evaluations %.0f vs %.0f, %+.0f%%): give the cheaper one more restarts'
                        % (a['evals'], b['evals'], 100.0 * (b['evals'] / a['evals'] - 1) if a['evals'] else 0))
    if problems:
        return 'cannot conclude: ' + '; '.join(problems)
    if a['min'] <= b['max'] and b['min'] <= a['max']:
        return 'no difference: the seed ranges overlap'
    better, worse = (name_a, name_b) if a['mean'] > b['mean'] else (name_b, name_a)
    return '%s is better than %s' % (better, worse)


def report(path, doc):
    lines = []
    for case, methods in sorted(groups(doc).items()):
        lines.append('%s%s' % (os.path.basename(path), ' / ' + case if case else ''))
        sums = {m: summary(r) for m, r in methods.items()}
        for m, s in sums.items():
            lines.append('  %-12s %d seeds  gain %+.2f%% [%+.2f, %+.2f]  evaluations %.0f'
                         % (m, s['seeds'], s['mean'], s['min'], s['max'], s['evals']))
        names = list(sums)
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                lines.append('  %s vs %s: %s' % (a, b, verdict(a, sums[a], b, sums[b])))
    return lines


def pooled(docs, methods=None):
    """{method: {(task, seed): (gain %, evals, seconds)}} of the suite.py runs of every doc (of methods, when given),
    restricted to the runs every method has."""
    out = {}
    for doc in docs:
        for r in doc.get('runs') or []:
            if methods and r['algo'] not in methods:
                continue
            out.setdefault(r['algo'], {})[(r['task'], r.get('seed'))] = (
                100.0 * (r['final'] / r['build_value'] - 1), r['evals'], r.get('seconds', 0.0))
    common = set.intersection(*(set(v) for v in out.values())) if out else set()
    return {m: {k: v[k] for k in common} for m, v in out.items()}


def overall(docs, methods=None):
    """Lines pooling every task: each method's means, then every pair's difference and per-task wins."""
    runs = pooled(docs, methods)
    keys = sorted(next(iter(runs.values()), {}))
    tasks = sorted({t for t, _ in keys})
    if len(tasks) < 2:
        return []
    lines = ['all tasks: %d (%d runs each)' % (len(tasks), len(keys))]
    means = {}
    for m, r in runs.items():
        means[m] = [statistics.mean(r[k][i] for k in keys) for i in range(3)]
        lines.append('  %-12s gain %+.2f%%  evaluations %.0f  seconds %.0f' % (m, means[m][0], means[m][1],
                                                                            means[m][2]))
    names = list(runs)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            per = [(statistics.mean(runs[a][k][0] for k in keys if k[0] == t),
                    statistics.mean(runs[b][k][0] for k in keys if k[0] == t)) for t in tasks]
            ratio = ['%s %.2fx' % (what, means[b][j] / means[a][j]) for j, what in ((1, 'evaluations'), (2, 'seconds'))
                     if means[a][j]]
            lines.append('  %s vs %s: mean gain %+.2f points; tasks %s higher %d, %s higher %d, same %d; %s'
                         % (b, a, means[b][0] - means[a][0], a, sum(x > y + 1e-9 for x, y in per), b,
                            sum(y > x + 1e-9 for x, y in per), sum(abs(x - y) <= 1e-9 for x, y in per),
                            ', '.join(ratio)))
    return lines


def main(args):
    methods = None
    if args[:1] == ['--methods'] and len(args) > 1:
        methods, args = set(args[1].split(',')), args[2:]
    paths = args
    if not paths:
        print(__doc__)
        return 2
    docs = []
    for path in paths:
        with open(path, encoding='utf-8') as f:
            docs.append(json.load(f))
        print('\n'.join(report(path, docs[-1])))
    lines = overall(docs, methods)
    if lines:
        print('\n'.join(lines))
    return 0


if __name__ == '__main__':
    for _s in (sys.stdout, sys.stderr):
        _s.reconfigure(encoding='utf-8')
    sys.exit(main(sys.argv[1:]))
