"""Measure every on/off combination of a list of --set changes on one build, and write the grid as JSON.

usage: python tools/ruler_grid.py OUT.json SPEC CHANGE [CHANGE ...]

SPEC and CHANGE are the same as for tools/dissect.py (CHANGE is what its --set takes).
With n changes it measures 2**n builds in one engine run; bit i of a row's index says whether CHANGE i is applied.
It is how the interactive guide's "same build, different rules" demo gets numbers that are all measured,
because the changes are not independent and their single-removal percentages cannot be multiplied.

The scratch builds live in a private temp directory outside the Builds folder, removed before the command returns.
"""
import io
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import dissect as D  # noqa: E402
import measure as M  # noqa: E402
import pobxml as L  # noqa: E402
from engine import run_lua, workdir  # noqa: E402
from paths import BUILDS, plan_path  # noqa: E402


def main():
    out, spec, changes = sys.argv[1], sys.argv[2], sys.argv[3:]
    assert changes and len(changes) <= 8, 'give 1 to 8 changes'
    src, title = spec.split(':', 1)
    base = L.cut_loadout(L.load(plan_path() if src == 'plan' else src), title)
    with workdir() as tmp:
        names = []
        for i in range(2 ** len(changes)):
            s = base
            for b, c in enumerate(changes):
                if i >> b & 1:
                    s = D.change(s, c)
            fn = '%s/_tmp_m_g%03d.xml' % (tmp, i)
            L.save(fn, s)
            names.append(fn)
        text = run_lua('batch_stats.lua', [BUILDS] + names)
    rows, _ = M.parse(text)
    grid = []
    for i in range(2 ** len(changes)):
        d = rows['g%03d' % i]
        fails, _ = M.judge(d, 60)
        grid.append({'comb': int(d['comb'] or 0), 'hit': int(d['hit'] or 0), 'ehp': int(d['ehp']),
                     'physMax': int(d['physMax']), 'fails': fails})
    io.open(out, 'w', encoding='utf-8', newline='\n').write(
        json.dumps({'spec': spec, 'changes': changes, 'grid': grid}, ensure_ascii=False, indent=0))
    print('%d builds measured -> %s' % (len(grid), out))
    print('none applied: comb=%d  all applied: comb=%d' % (grid[0]['comb'], grid[-1]['comb']))


if __name__ == '__main__':
    main()
