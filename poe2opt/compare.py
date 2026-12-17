"""Say whether one method beat another, under the rules of poe2opt/CLAUDE.md: the same compute (evaluations within
10%), at least 3 seeds each, and a gap larger than the spread between seeds. Reads the JSON of topdown.py (methods by
run name: topdown_s1, search2_s2 ...) or bench.py (methods by algorithm, one comparison per task).

usage: python -X utf8 poe2opt/compare.py RESULT.json [RESULT.json ...]

Prints, per file and task, each method's gain over the build (mean and range over seeds) and evaluations, then a
verdict for every pair of methods: "cannot conclude" with the reason, "no difference" when the seed ranges overlap,
or which one is better. Exit 0 either way; the verdict is the output.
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


def main(paths):
    if not paths:
        print(__doc__)
        return 2
    for path in paths:
        with open(path, encoding='utf-8') as f:
            print('\n'.join(report(path, json.load(f))))
    return 0


if __name__ == '__main__':
    for _s in (sys.stdout, sys.stderr):
        _s.reconfigure(encoding='utf-8')
    sys.exit(main(sys.argv[1:]))
