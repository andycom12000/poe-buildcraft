"""Better support gems for the DPS skills, the passive tree and gear fixed (roadmap C1).

usage: python poe2opt/gems.py BUILD.xml --dps "Spark,Orb of Storms" [--objective orb] [--rounds 10] [--workers 8]
                              [--exclude "Gem A,Gem B"] [--free "Gem C"] [--config-gems] [--out NAME]

What can change: the supports of the --dps groups, slot for slot (no socket is added or taken away). The other groups
stay as they are: nothing the objective or the constraints read sees their costs. Constraints: objective.Limits of
the build, as for the tree.
Pinned: a support whose removal neither lowers the objective nor brings any constraint closer to its bound: its
worth is outside what PoB measures (projectile speed), like a passive PoB gives no value. Also pinned unless named in
--free: a support with stats no PoB stat map knows (Unleash's seal repeats): PoB values it at less than it is worth.
Candidates: every support PoB lets support one of the group's active skills (the GUI's gem list), except lineage
supports, a support already in the group, one of the family of another gem in the group (PoB keeps only one gem of
a family), and the --exclude names. Held back unless --config-gems: a support that reads config inputs the build
has set (ConfigOptions with ifSkill = the gem; PoB hides them until the gem is in, but applies them): its gain is
the player's claim, not PoB's. The output gives each one's gain alone at the build, as a scenario.
PoB itself lets a group hold more than 5 supports and lets gems repeat across groups; slot for slot keeps the build's
count, and repeats across groups are left alone (the builds repeat Efficiency II).
Search: each round PoB evaluates every slot x candidate at the current gems; the improvements, best first, are then
stacked one at a time, each kept only if PoB confirms that it gains (at least MIN_GAIN of the build's value) and
keeps the constraints. Until a round keeps none, or --rounds.
Output (work folder): NAME.json with every swap, the gem's text and its stats that no PoB stat map knows (a support
whose drawback PoB skips gains for nothing: read them before using a swap; the same for the gem taken out, whose
skipped effects are lost without PoB seeing it), the best 5 per slot at the build, mana before and after; NAME.xml,
the build with the new gems, which PoB reloads: every output field must match what the search saw, and the
constraints must still hold. Drawbacks outside the objective (moving slower, no ailments while the config still says
the enemy has them) are in the gem's text only: read it.
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import objective as O  # noqa: E402

REL = 1e-9          # removing a support "loses nothing" when the value drops by less than this share
MIN_GAIN = 1e-3     # a swap must gain this share of the build's value: a new gem for less is not worth suggesting


def changes(orig, state):
    """[[group, slot, key], ...] of the slots whose gem differs from the build's, sorted (the cache key)."""
    return sorted([g, s, k] for (g, s), k in state.items() if orig.get((g, s)) != k)


def normalize(orig, state):
    """state with the fewest slots changed: in each group, a gem of the build that is still in the group keeps its
    slot, and the gems put in take the freed slots in slot order (a group's gems have no order in PoB)."""
    out = dict(state)
    for g in sorted({g for g, _ in orig}):
        slots = sorted(sl for sl in orig if sl[0] == g)
        left = [state[sl] for sl in slots]
        keep, free = {}, []
        for sl in slots:
            if orig[sl] in left:
                left.remove(orig[sl])
                keep[sl] = orig[sl]
            else:
                free.append(sl)
        out.update(keep)
        out.update(zip(free, left))
    return out


def group_changes(orig, state):
    """{group: (keys taken out, keys put in)} for the groups whose gems differ, each list sorted."""
    out = {}
    for g in sorted({g for g, _ in orig}):
        a = sorted(orig[sl] for sl in orig if sl[0] == g)
        b = sorted(state[sl] for sl in orig if sl[0] == g)
        gone, new = list(a), []
        for k in b:
            if k in gone:
                gone.remove(k)
            else:
                new.append(k)
        if gone or new:
            out[g] = (gone, new)
    return out


def tighter(base, other, kind):
    """The constraints whose quantity is closer to its bound in other than in base: EHP, an attribute shortfall,
    spirit, a resistance, a resource's net, a floor's number (objective.Limits)."""
    a, b = O.con_vector(base, kind), O.con_vector(other, kind)
    out = []
    if b['TotalEHP'] < a['TotalEHP'] - 1e-6:
        out.append('EHP')
    for at, r in O.ATTRS:
        if max(0, b[r] - b[at]) > max(0, a[r] - a[at]) + 1e-6:
            out.append(at)
    if b['SpiritUnreserved'] < a['SpiritUnreserved'] - 1e-6:
        out.append('Spirit')
    for r in O.RESISTS:
        if b[r] < a[r] - 1e-6:
            out.append(r)
    for r in O.RESOURCES:
        if b['net' + r] < a['net' + r] - 1e-6:
            out.append(r)
    out += [f for f in base.get('extra', {}) if b[f] < a[f] - 1e-6]
    return out


def allowed(state, slot, cand, group_info, meta):
    """May cand go into slot at this state: not lineage, not the gem already there, not a gem or a family that
    another gem of the group has."""
    if cand.get('lineage') or state.get(slot) == cand['key']:
        return False
    g, s = slot
    for gem in group_info['gems']:
        if gem['slot'] == s:
            continue
        key = state.get((g, gem['slot']), gem['key'])
        if not gem['enabled'] and (g, gem['slot']) not in state:
            continue
        fam = (meta.get(key) or {}).get('family', gem.get('family') if key == gem['key'] else None)
        if key == cand['key'] or (cand.get('family') and fam == cand['family']):
            return False
    return True


class GemSearch:
    """Support gems of the DPS groups, on the loaded build or with a tree (add, remove) applied to it. limits and
    pinned ({slot: why} of another GemSearch): the build's, when the tree is not the build's (alternate.py)."""

    def __init__(self, pool, info, groups, kind, limits=None, ehp_factor=1.0, tree=None, start=None, log=print,
                 config_gems=False, exclude=(), free=(), pinned=None, model=None):
        self.pool, self.groups, self.kind, self.log = pool, list(groups), kind, log
        self.tree = tree or ([], [])
        self.ask = O.request(limits, model)
        self.cache, self.evals = {}, 0
        self.info = {g['index']: g for g in info['groups']}
        self.every = every = {int(k): v for k, v in info['candidates'].items()}
        self.meta = {c['key']: c for lst in every.values() for c in lst}
        self.held = {}          # key -> why it is not a candidate: 'excluded' or 'config'
        self.cands = {}
        for g, lst in every.items():
            self.cands[g] = []
            for c in lst:
                if c['name'] in exclude:
                    self.held[c['key']] = 'excluded'
                elif c.get('config') and not config_gems:
                    self.held[c['key']] = 'config'
                else:
                    self.cands[g].append(c)
        self.orig = {(g, gem['slot']): gem['key'] for g in self.groups for gem in self.info[g]['gems']
                     if gem['support'] and gem['enabled']}
        self.base = self.evaluate([dict(self.orig)])[0]
        self.limits = limits or O.Limits(self.base, ehp_factor, kind=kind)
        self.base_value = self.value(self.base)
        slots = sorted(self.orig)
        off = self.evaluate([self._with(self.orig, sl, None) for sl in slots]) if pinned is None else []
        self.removal = {sl: (self.value(r) / self.base_value - 1, tighter(self.base, r, kind))
                        for sl, r in zip(slots, off)}
        self.pinned = dict(pinned) if pinned is not None else {}        # slot -> why
        for sl in (slots if pinned is None else []):
            unmapped = (self.meta.get(self.orig[sl]) or {}).get('unmapped')
            if self.removal[sl][0] >= -REL and not self.removal[sl][1]:
                self.pinned[sl] = 'no value in PoB'
            elif unmapped and self.name(self.orig[sl]) not in free:
                self.pinned[sl] = 'PoB skips ' + ', '.join(unmapped)
        self.slots = [sl for sl in slots if sl not in self.pinned]
        self.state = dict(start) if start else dict(self.orig)
        self.first = None       # the first round's best 5 per slot

    def value(self, res):
        return O.value(res, self.kind)

    @staticmethod
    def _with(state, slot, key):
        s = dict(state)
        s[slot] = key
        return s

    def evaluate(self, states):
        todo, keys, queued = [], [], set()
        for st in states:
            k = tuple(tuple(c) for c in changes(self.orig, st))
            keys.append(k)
            if k not in self.cache and k not in queued:
                queued.add(k)
                todo.append((k, ('eval', {'add': self.tree[0], 'remove': self.tree[1], 'gems': [list(c) for c in k],
                                          'groups': self.groups, 'ehp': True, **self.ask})))
        if todo:
            for (k, _), r in zip(todo, self.pool.map([t[1] for t in todo])):
                self.cache[k] = r
            self.evals += len(todo)
        return [self.cache[k] for k in keys]

    def ok(self, res):
        return not self.limits.broken(res)

    def round(self, cur, cv):
        """One round from state cur (value cv): (state, value, swaps kept)."""
        moves = [(sl, c['key']) for sl in self.slots for c in self.cands.get(sl[0], [])
                 if allowed(cur, sl, c, self.info[sl[0]], self.meta)]
        res = self.evaluate([self._with(cur, sl, k) for sl, k in moves])
        if self.first is None:
            self.first = {}
            for (sl, k), r in zip(moves, res):
                self.first.setdefault(sl, []).append((self.value(r) / cv - 1, self.name(k), self.ok(r)))
            self.first = {sl: sorted(v, reverse=True)[:5] for sl, v in self.first.items()}
        step = MIN_GAIN * abs(self.base_value)
        good = sorted(((self.value(r) - cv, sl, k) for (sl, k), r in zip(moves, res)
                       if self.value(r) > cv + step and self.ok(r)), key=lambda x: (-x[0], x[1], x[2]))
        kept, done = [], set()
        for gain, sl, k in good:
            if sl in done or not allowed(cur, sl, self.meta[k], self.info[sl[0]], self.meta):
                continue
            st = self._with(cur, sl, k)
            r = self.evaluate([st])[0]
            v = self.value(r)
            if v > cv + step and self.ok(r):
                kept.append({'slot': list(sl), 'from': cur[sl], 'to': k, 'alone': gain, 'value': v})
                cur, cv = st, v
                done.add(sl)
        return cur, cv, kept, len(moves)

    def run(self, rounds=10):
        cur = self.state
        cv = self.value(self.evaluate([cur])[0])
        history = []
        for n in range(rounds):
            cur, cv, kept, tried = self.round(cur, cv)
            history.append({'round': n + 1, 'tried': tried, 'kept': kept, 'value': cv, 'evals': self.evals})
            self.log('round %d: %d moves tried, %d kept, %.0f (%+.2f%%), %d evals' % (
                n + 1, tried, len(kept), cv, 100.0 * (cv / self.base_value - 1), self.evals))
            if not kept:
                break
        self.state = cur
        return cur, history

    def held_scenarios(self):
        """Each held-back config candidate's best slot at the build's gems, alone (one that keeps the constraints if
        any does): [{name, slot, replaces, gain, ok, config, text}]."""
        out = []
        for key, why in sorted(self.held.items()):
            if why != 'config':
                continue
            c = self.meta[key]
            slots = [sl for sl in self.slots if any(x['key'] == key for x in self.every[sl[0]])
                     and allowed(self.orig, sl, c, self.info[sl[0]], self.meta)]
            if not slots:
                continue
            res = self.evaluate([self._with(self.orig, sl, key) for sl in slots])
            best = max(zip(slots, res), key=lambda x: (self.ok(x[1]), self.value(x[1])))
            out.append({'name': c['name'], 'slot': list(best[0]), 'replaces': self.name(self.orig[best[0]]),
                        'gain': self.value(best[1]) / self.base_value - 1, 'ok': self.ok(best[1]),
                        'config': c['config'], 'text': c.get('description')})
        return out

    def name(self, key):
        m = self.meta.get(key)
        if m:
            return m['name']
        for g in self.info.values():
            for gem in g['gems']:
                if gem['key'] == key:
                    return gem['name']
        return key


def max_rel_diff(a, b):
    """Largest relative difference over the fields both results have, group by group, and its field. (The fast
    calculation leaves the defence fields out of every group but the first; the full one has them all.)"""
    worst = (0.0, None)
    for x, y in zip(a['groups'], b['groups']):
        for k in sorted(set(x) & set(y)):
            u, v = x.get(k), y.get(k)
            if u == v:
                continue
            if isinstance(u, (int, float)) and isinstance(v, (int, float)):
                d = abs(u - v) / max(abs(u), abs(v), 1e-9)
            else:
                d = float('inf')
            if d > worst[0]:
                worst = (d, k)
    return worst


def pct(x):
    return '%+.2f%%' % (100.0 * x)


def main():
    import buildxml
    import engine as E
    from fidelity import dps_groups

    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('build')
    ap.add_argument('--dps', required=True)
    ap.add_argument('--objective', default='orb')
    ap.add_argument('--ehp-factor', type=float, default=1.0)
    ap.add_argument('--rounds', type=int, default=10)
    ap.add_argument('--workers', type=int, default=8)
    ap.add_argument('--exclude', default='', help='support names, comma separated, never to put in')
    ap.add_argument('--free', default='', help='supports with stats PoB skips that may still be taken out')
    ap.add_argument('--config-gems', action='store_true', help='also put in supports that read config inputs')
    ap.add_argument('--limits', default=None, help='a limits file (limits.py) in place of the build\'s own')
    ap.add_argument('--out', default=None)
    a = ap.parse_args()
    cfg = E.load_config()
    out = a.out or 'gems_%s' % os.path.splitext(os.path.basename(a.build))[0]
    build = os.path.abspath(a.build)
    xml = buildxml.load(build)
    t0 = time.time()
    with E.Pool(build, a.workers, cfg) as pool:
        groups = dps_groups(pool.summary, [x.strip() for x in a.dps.split(',')])
        info = pool.workers[0].call('gems', groups=groups)
        names = lambda t: {x.strip() for x in t.split(',') if x.strip()}  # noqa: E731
        s = GemSearch(pool, info, groups, a.objective, ehp_factor=a.ehp_factor, config_gems=a.config_gems,
                      exclude=names(a.exclude), free=names(a.free),
                      limits=O.Limits.load(a.limits, a.objective) if a.limits else None)
        print('build %.0f; %d slots free, %d pinned; candidates per group %s; %d held back' % (
            s.base_value, len(s.slots), len(s.pinned), {g: len(v) for g, v in s.cands.items()}, len(s.held)),
            flush=True)
        for sl in sorted(s.removal):
            dv, tight = s.removal[sl]
            print('  %-16s slot %d %-26s removed: %s%s%s' % (
                s.info[sl[0]]['gems'][0]['name'], sl[1], s.name(s.orig[sl]), pct(dv),
                ', closer to the bound: ' + ', '.join(tight) if tight else '',
                '  pinned: ' + s.pinned[sl] if sl in s.pinned else ''))
        state, history = s.run(a.rounds)
        state = normalize(s.orig, state)
        final = s.evaluate([state])[0]
        by_group = group_changes(s.orig, state)
        alone = {g: s.evaluate([{sl: (state[sl] if sl[0] == g else k) for sl, k in s.orig.items()}])[0]
                 for g in by_group}
        held = s.held_scenarios()
    seconds = time.time() - t0

    swaps = [{'group': g, 'skill': s.info[g]['gems'][0]['name'], 'slot': sl, 'from': s.name(s.orig[(g, sl)]),
              'to': s.name(key), 'to_key': key} for g, sl, key in changes(s.orig, state)]
    groups_out = []
    for g, (gone, new) in by_group.items():
        r = alone[g]
        groups_out.append({
            'group': g, 'skill': s.info[g]['gems'][0]['name'], 'gain_alone': s.value(r) / s.base_value - 1,
            'alone_ok': s.ok(r),
            'out': [{'name': s.name(k), 'unmapped': (s.meta.get(k) or {}).get('unmapped', [])} for k in gone],
            'in': [{'name': s.name(k), 'text': (s.meta.get(k) or {}).get('description'),
                    'unmapped': (s.meta.get(k) or {}).get('unmapped', [])} for k in new]})
    skill_set = buildxml.active(xml, 'Skills', 'activeSkillSet') or 1
    edits = []
    for w in swaps:
        m = s.meta[w['to_key']]
        names = [gem['name'] for gem in s.info[w['group']]['gems']]
        edits.append((names, w['slot'], {'name': m['name'], 'gameId': m['gameId'], 'variantId': m['variantId'],
                                         'skillId': m['skillId'], 'level': m.get('level', 1)}))
    path = os.path.join(cfg['work'], out + '.xml')
    buildxml.save(path, buildxml.set_gems(xml, skill_set, edits))
    with E.Worker(cfg, log_name='gems_check.log') as w:
        reload = w.call('reload', path=path.replace('\\', '/'), groups=groups)
    diff, field = max_rel_diff(final, reload)
    broken = s.limits.broken(final)     # the reload has no floors or scenes; diff says whether it is the same

    value = s.value(final)
    mana = {'net_base': O.net(s.base, a.objective, 'Mana'), 'net_final': O.net(final, a.objective, 'Mana'),
            'net_floor': s.limits.sustain['Mana'],
            'cost': [[s.info[g]['gems'][0]['name'], x.get('ManaCost'), y.get('ManaCost')]
                     for g, x, y in zip(groups, s.base['groups'], final['groups'])]}
    print('final %.0f (%s), %d swaps, %d evals, %.0f s' % (value, pct(value / s.base_value - 1), len(swaps), s.evals,
                                                         seconds))
    for c in groups_out:
        print('  %s: out %s; in %s (this group alone %s%s)' % (
            c['skill'], ', '.join(x['name'] + (' [PoB skips: %s]' % ', '.join(x['unmapped']) if x['unmapped'] else '')
                                  for x in c['out']),
            ', '.join(x['name'] + (' [PoB skips: %s]' % ', '.join(x['unmapped']) if x['unmapped'] else '')
                      for x in c['in']), pct(c['gain_alone']), '' if c['alone_ok'] else ', breaks a constraint'))
        for x in c['in']:
            print('      %s: %s' % (x['name'], x['text']))
    print('mana: net %.1f -> %.1f (floor %.1f); cost %s' % (
        mana['net_base'], mana['net_final'], mana['net_floor'],
        ', '.join('%s %s -> %s' % tuple(c) for c in mana['cost'])))
    for h in held:
        print('held back (reads config %s): %s in %s slot %d for %s, alone %s%s' % (
            ', '.join('%s=%s' % (c['var'], c['value']) for c in h['config']), h['name'],
            s.info[h['slot'][0]]['gems'][0]['name'], h['slot'][1], h['replaces'], pct(h['gain']),
            '' if h['ok'] else ', breaks'))
    print('reload: largest relative difference %.2g (%s); constraints %s' % (diff, field, broken or 'kept'))
    with open(os.path.join(cfg['work'], out + '.json'), 'w', encoding='utf-8') as f:
        json.dump({'build': os.path.basename(a.build), 'objective': a.objective, 'base': s.base_value, 'value': value,
                   'evals': s.evals, 'seconds': round(seconds, 1), 'exclude': a.exclude, 'config_gems': a.config_gems,
                   'free': a.free,
                   'removal': [[g, sl, s.name(s.orig[(g, sl)]), dv, tight, s.pinned.get((g, sl))]
                               for (g, sl), (dv, tight) in sorted(s.removal.items())],
                   'groups': groups_out, 'swaps': swaps, 'held': held, 'mana': mana,
                   'first_round_top5': [[g, sl, s.name(s.orig[(g, sl)]), top]
                                        for (g, sl), top in sorted((s.first or {}).items())],
                   'history': history, 'reload_max_rel_diff': diff, 'reload_field': field,
                   'reload_broken': broken, 'file': os.path.basename(path)}, f, ensure_ascii=False, indent=1)
    print('wrote %s.json and %s.xml in the work folder' % (out, out))


if __name__ == '__main__':
    for _s in (sys.stdout, sys.stderr):
        _s.reconfigure(encoding='utf-8')
    main()
