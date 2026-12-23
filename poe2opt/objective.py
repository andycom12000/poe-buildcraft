"""What a tree is worth, and which trees are allowed: the objective and the constraints, from worker answers.

An evaluation answer has one output table per DPS group (eval with groups=[main, second, ...], ehp=True): the first
table also carries the defences.

Objectives
  sum  the DPS groups' CombinedDPS added up, as PoB shows them. For Spark + Orb of Storms this counts casting time
       twice: PoB rates each skill as if it were cast all the time, and it rates Orb of Storms by its cast rate,
       not by its bolts.
  orb  a cycle for "main skill + Orb of Storms" in PoE2 1.0 (poe2db: an orb fires a bolt every 4 seconds and when you
       cast a Spell near it, and expires after firing BOLTS bolts): cast the orbs, then cast the main skill near them;
       each cast makes every orb fire a bolt.
         T   = orbs / orb_rate + t_main,  t_main = BOLTS / main_rate (no longer than the orb duration)
         DPS = (main_DPS * t_main + orbs * bolts_per_orb * orb_hit) / T
       orbs = 1 + the orb group's LimitExtra (PoB's "+N to Limit" from supports, the tree and items, which the worker
       reports); orb_hit = PoB's Orb of Storms CombinedDPS / its cast rate (damage of one bolt). Casting an orb near
       the others also makes them fire, which changes when the bolts come but not how many. The 4-second bolts are
       left out (they count toward the same BOLTS). Standing near the orbs and enemies in range are assumptions.
Constraints (each against the starting build, so a guide that already misses a requirement is not rejected)
  EHP          TotalEHP >= ehp_floor (default: the build's)
  attributes   the shortfall Req - attribute may not grow, for Str, Dex and Int
  spirit       SpiritUnreserved may not drop below min(0, the build's)
  resistances  each elemental resistance >= min(the build's, 75)
  sustain      for mana and life: net (regeneration - cost per second; for orb, the cycle's cost) >= min(the
               build's, 0) - 5% of the build's main-skill cost. A build that pays its costs keeps paying them; one that
               runs short (spends mana faster than it regenerates) may not run shorter. So spells may cost life only
               as far as life regeneration covers it, unless the build already pays life.
  floors       only from a limits file, and only the fields it lists: a number PoB works out that nothing above reads,
               at least so much (FLOOR_FIELDS). ChaosMaximumHitTaken is the one that matters most: chaos is a tenth of
               the hit TotalEHP is measured with, so without a floor chaos resistance and Chaos Inoculation are worth
               next to nothing.
With an uptime model (uptime.py) the objective is the average over the time the enemy spends shocked, frozen, ...
in place of the build's config, which takes the conditions as always met.
"""
import uptime

ATTRS = (('Str', 'ReqStr'), ('Dex', 'ReqDex'), ('Int', 'ReqInt'))
RESISTS = ('FireResist', 'ColdResist', 'LightningResist')


def cycle(res, orbs=None, bolts=6):
    """The orb cycle's (orbs, seconds casting orbs, seconds casting the main skill, bolts per orb), or None when either
    skill has no cast rate. Unleash's seals are not counted here: they come in through PoB's DPS factor, which takes Orb
    of Storms as cast without a pause, so nodes for seal frequency can be worth too much (at most about 4%)."""
    main, orb = res['groups'][0], res['groups'][1]
    mr, orr = main.get('Speed') or 0, orb.get('Speed') or 0
    if mr <= 0 or orr <= 0:
        return None
    n = orbs if orbs is not None else 1 + (orb.get('LimitExtra') or 0)
    t_main, per_orb = bolts / mr, bolts
    dur = orb.get('Duration')
    if dur and t_main > dur:
        t_main, per_orb = dur, dur * mr
    return n, n / orr, t_main, per_orb


def value(res, kind='sum', orbs=None, bolts=6):
    """The objective of an evaluation: averaged over the enemy's conditions when it was asked with an uptime model
    (the answer then carries the model and the scenes: uptime.request), as the build's config has them otherwise."""
    if res.get('model'):
        return uptime.expected(res, lambda r: plain_value(r, kind, orbs, bolts),
                               cycle(res, orbs, bolts) if kind == 'orb' else None)
    return plain_value(res, kind, orbs, bolts)


def plain_value(res, kind='sum', orbs=None, bolts=6):
    """The objective under one config: the evaluation's own groups."""
    g = res['groups']
    if kind == 'sum':
        return sum(x.get('CombinedDPS', 0) for x in g)
    if kind == 'orb':
        c = cycle(res, orbs, bolts)
        if not c:
            return g[0].get('CombinedDPS', 0)
        n, t_orb, t_main, per_orb = c
        hit = g[1].get('CombinedDPS', 0) / g[1]['Speed']
        return (g[0].get('CombinedDPS', 0) * t_main + n * per_orb * hit) / (t_orb + t_main)
    raise ValueError(kind)


def orbs_of(res):
    return 1 + (res['groups'][1].get('LimitExtra') or 0) if len(res['groups']) > 1 else None


RESOURCES = ('Mana', 'Life')


def net(res, kind='sum', resource='Mana'):
    """(regeneration - cost) per second of a resource. For the orb cycle the cost is the cycle's: the main skill's
    while it is cast, Orb of Storms' while the orbs are cast. Asked with an uptime model: averaged over the enemy's
    conditions, as the objective is, and with what the model's upkeep costs."""
    if not res.get('model'):
        return plain_net(res, kind, resource)
    up = uptime.upkeep(res)
    rest = 1 - up['time'] if up else 1
    out = uptime.average(res, lambda r: plain_net(r, kind, resource, rest), cycle(res) if kind == 'orb' else None)
    if up:
        out -= up[resource]
        if resource == 'Mana':
            out -= uptime.storm_drain(res, sum(rest * spending(res, kind, r) + up[r] for r in RESOURCES))
    return out


def plain_net(res, kind, resource, rest=1):
    """net under one config: the evaluation's own groups. rest: the share of the time left for the cycle."""
    return (res['groups'][0].get(resource + 'RegenRecovery', 0) or 0) - rest * spending(res, kind, resource)


def spending(res, kind, resource):
    """What the DPS skills cost per second, over the cycle for orb."""
    g = res['groups']
    cost = g[0].get(resource + 'PerSecondCost', 0) or 0
    c = cycle(res) if kind == 'orb' and len(g) > 1 else None
    if c:
        _, t_orb, t_main, _ = c
        cost = (cost * t_main + (g[1].get(resource + 'PerSecondCost', 0) or 0) * t_orb) / (t_main + t_orb)
    return cost


def mana_net(res, kind='sum'):
    return net(res, kind, 'Mana')


LIMIT_FIELDS = ('objective', 'ehp', 'attribute_short', 'spirit', 'resists', 'net_per_second', 'net_scale')
# what a limits file may put a floor under (its optional `floors`): fields of PoB's output, more is better
FLOOR_FIELDS = tuple(t + 'MaximumHitTaken' for t in ('Physical', 'Fire', 'Cold', 'Lightning', 'Chaos')) + (
    'ChaosDotEHP', 'ChaosResist', 'StunThreshold', 'AilmentThreshold', 'EffectiveMovementSpeedMod')


def request(limits=None, model=None):
    """The fields to add to an eval command so that its answer has what these limits and this uptime model read.
    Nothing when neither asks for more, so those commands stay as they were."""
    out = {'extra': sorted(limits.floors)} if limits is not None and limits.floors else {}
    if model is not None:
        out.update(model.request())
    return out


class Limits:
    """The constraints a tree must keep. Made from a build (relative: the build's own numbers, so the build always
    passes), or read from a file (absolute: from_dict, load; limits.py writes one from a build to edit by hand)."""
    def __init__(self, base, ehp_factor=1.0, cost_slack=0.05, kind='sum'):
        self.kind = kind
        self.floors = {}
        b = base['groups'][0]
        self.ehp = b.get('TotalEHP', 0) * ehp_factor
        self.short = {a: max(0, b.get(r, 0) - b.get(a, 0)) for a, r in ATTRS}
        self.spirit = min(0, b.get('SpiritUnreserved', 0))
        self.res = {r: min(b.get(r, 0), 75) for r in RESISTS}
        self.sustain, self.sustain_scale = {}, {}
        for r in RESOURCES:
            cost, regen = b.get(r + 'PerSecondCost', 0) or 0, b.get(r + 'RegenRecovery', 0) or 0
            self.sustain[r] = min(net(base, kind, r), 0) - cost_slack * cost
            self.sustain_scale[r] = max(1.0, 0.1 * max(cost, regen))

    def as_dict(self):
        """The limits in the file's form (from_dict reads it back)."""
        out = {'objective': self.kind, 'ehp': self.ehp, 'attribute_short': dict(self.short), 'spirit': self.spirit,
               'resists': dict(self.res), 'net_per_second': dict(self.sustain), 'net_scale': dict(self.sustain_scale)}
        if self.floors:
            out['floors'] = dict(self.floors)
        return out

    @classmethod
    def from_dict(cls, d, kind=None):
        """Absolute limits from a dict in as_dict's form; keys starting with '_' are notes. kind: the objective the
        search uses, which must be the file's (the net of a resource depends on it: objective.net)."""
        extra = sorted(k for k in d if not k.startswith('_') and k not in LIMIT_FIELDS + ('floors',))
        missing = [k for k in LIMIT_FIELDS if k not in d]
        if extra or missing:
            raise ValueError('limits: unknown %s, missing %s (fields: %s)' % (extra, missing, ', '.join(LIMIT_FIELDS)))
        if kind is not None and d['objective'] != kind:
            raise ValueError("limits: written for objective %r, the search's is %r (net mana is counted differently)"
                             % (d['objective'], kind))

        def part(name, keys):
            got = d[name]
            bad = sorted(set(got) - set(keys))
            if bad or set(keys) - set(got):
                raise ValueError('limits: %s needs exactly %s, got %s' % (name, list(keys), sorted(got)))
            return {k: float(got[k]) for k in keys}

        self = cls.__new__(cls)
        self.kind = d['objective']
        self.ehp = float(d['ehp'])
        self.short = part('attribute_short', [a for a, _ in ATTRS])
        self.spirit = float(d['spirit'])
        self.res = part('resists', RESISTS)
        self.sustain = part('net_per_second', RESOURCES)
        self.sustain_scale = part('net_scale', RESOURCES)
        if any(v <= 0 for v in self.sustain_scale.values()):
            raise ValueError('limits: net_scale must be above 0')
        self.floors = {k: float(v) for k, v in d.get('floors', {}).items()}
        bad = sorted(set(self.floors) - set(FLOOR_FIELDS))
        if bad:
            raise ValueError('limits: no floor for %s (fields: %s)' % (bad, ', '.join(FLOOR_FIELDS)))
        return self

    @classmethod
    def load(cls, path, kind=None):
        import json
        with open(path, encoding='utf-8') as f:
            return cls.from_dict(json.load(f), kind)

    def report(self, res):
        """[(name, value, limit, ok)] of every constraint for an evaluation: what limits.py check prints."""
        g = res['groups'][0]
        out = [('EHP', g.get('TotalEHP', 0), self.ehp, g.get('TotalEHP', 0) >= self.ehp - 1e-6)]
        for a, r in ATTRS:
            gap = max(0, g.get(r, 0) - g.get(a, 0))
            out.append((a + ' short', gap, self.short[a], gap <= self.short[a]))
        out.append(('Spirit', g.get('SpiritUnreserved', 0), self.spirit, g.get('SpiritUnreserved', 0) >= self.spirit))
        for r in RESISTS:
            out.append((r, g.get(r, 0), self.res[r], g.get(r, 0) >= self.res[r] - 1e-6))
        for r in RESOURCES:
            v = net(res, self.kind, r)
            out.append(('net ' + r, v, self.sustain[r], v >= self.sustain[r] - 1e-6))
        for f, least in self.floors.items():
            v = floor_value(res, f)
            out.append((f, v, least, v >= least - 1e-6))
        return out

    def violation(self, vec):
        """How far a con_vector misses the constraints, in rough relative units (0: allowed): EHP as a fraction of the
        floor; attributes, resistances and spirit per 10 points; mana per 10% of the build's main-skill cost."""
        out = max(0.0, self.ehp - vec['TotalEHP']) / max(self.ehp, 1)
        for a, r in ATTRS:
            out += max(0.0, max(0, vec[r] - vec[a]) - self.short[a]) / 10
        out += max(0.0, self.spirit - vec['SpiritUnreserved']) / 10
        for r in RESISTS:
            out += max(0.0, self.res[r] - vec[r]) / 10
        for r in RESOURCES:
            out += max(0.0, self.sustain[r] - vec['net' + r]) / self.sustain_scale[r]
        for f, least in self.floors.items():
            out += max(0.0, least - vec[f]) / max(least, 1)
        return out

    def violation_sum(self, vec, d):
        """violation(search2.vadd(vec, d)) without building the sum: the same operations in the same order, so the
        same number to the last bit (the search's hot loop)."""
        g = d.get
        out = max(0.0, self.ehp - (vec['TotalEHP'] + g('TotalEHP', 0))) / max(self.ehp, 1)
        for a, r in ATTRS:
            out += max(0.0, max(0, (vec[r] + g(r, 0)) - (vec[a] + g(a, 0))) - self.short[a]) / 10
        out += max(0.0, self.spirit - (vec['SpiritUnreserved'] + g('SpiritUnreserved', 0))) / 10
        for r in RESISTS:
            out += max(0.0, self.res[r] - (vec[r] + g(r, 0))) / 10
        for r in RESOURCES:
            k = 'net' + r
            out += max(0.0, self.sustain[r] - (vec[k] + g(k, 0))) / self.sustain_scale[r]
        for f, least in self.floors.items():
            out += max(0.0, least - (vec[f] + g(f, 0))) / max(least, 1)
        return out

    def missed(self, vec):
        """The con_vector fields that would bring a missed constraint closer by going up (a Req* field: going down)."""
        out = []
        if vec['TotalEHP'] < self.ehp - 1e-6:
            out.append('TotalEHP')
        for a, r in ATTRS:
            if max(0, vec[r] - vec[a]) > self.short[a]:
                out += [a, r]
        if vec['SpiritUnreserved'] < self.spirit:
            out.append('SpiritUnreserved')
        for r in RESISTS:
            if vec[r] < self.res[r] - 1e-6:
                out.append(r)
        for r in RESOURCES:
            if vec['net' + r] < self.sustain[r] - 1e-6:
                out.append('net' + r)
        out += [f for f, least in self.floors.items() if vec[f] < least - 1e-6]
        return out

    def broken(self, res):
        """Names of the constraints this evaluation breaks (empty: allowed)."""
        g = res['groups'][0]
        out = []
        if g.get('TotalEHP', 0) < self.ehp - 1e-6:
            out.append('EHP')
        for a, r in ATTRS:
            if max(0, g.get(r, 0) - g.get(a, 0)) > self.short[a]:
                out.append(a)
        if g.get('SpiritUnreserved', 0) < self.spirit:
            out.append('Spirit')
        for r in RESISTS:
            if g.get(r, 0) < self.res[r] - 1e-6:
                out.append(r)
        for r in RESOURCES:
            if net(res, self.kind, r) < self.sustain[r] - 1e-6:
                out.append(r)
        out += [f for f, least in self.floors.items() if floor_value(res, f) < least - 1e-6]
        return out


def floor_value(res, field):
    """A floor's number in an evaluation, which must have been asked for it (request): a missing one is an error of
    the caller, not a zero."""
    if field not in res.get('extra', {}):
        raise ValueError('limits: the evaluation was not asked for %s (objective.request)' % field)
    return res['extra'][field]


CON_FIELDS = ('TotalEHP', 'Str', 'Dex', 'Int', 'ReqStr', 'ReqDex', 'ReqInt', 'SpiritUnreserved', 'FireResist',
              'ColdResist', 'LightningResist')


def con_vector(res, kind='sum'):
    """The numbers the constraints look at, so that changes can be added up: group 0's fields, each resource's net
    (netMana, netLife) and the floors' fields when the evaluation was asked for them."""
    g = res['groups'][0]
    v = {f: g.get(f, 0) or 0 for f in CON_FIELDS}
    for r in RESOURCES:
        v['net' + r] = net(res, kind, r)
    v.update(res.get('extra', {}))
    return v


SAME_FIELDS = ('CombinedDPS', 'TotalEHP', 'Life', 'EnergyShield', 'Mana', 'ManaRegenRecovery', 'ManaPerSecondCost',
               'LifeRegenRecovery', 'LifePerSecondCost', 'SpiritUnreserved', 'Str', 'Dex', 'Int', 'ReqStr', 'ReqDex',
               'ReqInt', 'FireResist', 'ColdResist', 'LightningResist', 'ChaosResist',
               'Armour', 'Evasion', 'Speed', 'CritChance', 'LimitExtra', 'Duration')


def same(a, b):
    """True when two evaluations agree on every field the optimizer looks at (a node PoB gives no value): the groups,
    and what the limits' floors and the uptime model had asked for (request)."""
    def close(x, y, fields):
        return all(abs((x.get(f) or 0) - (y.get(f) or 0)) <= 1e-6 for f in fields)
    for ra, rb in [(a, b)] + list(zip(a.get('scenes', ()), b.get('scenes', ()))):
        if not all(close(ga, gb, SAME_FIELDS) for ga, gb in zip(ra['groups'], rb['groups'])):
            return False
    for k in ('ailments', 'upkeep'):
        if not all(close(x, y, set(x) | set(y)) for x, y in zip(a.get(k, ()), b.get(k, ()))):
            return False
    wa, wb = a.get('without'), b.get('without')
    if bool(wa) != bool(wb) or wa and not all(close(x, y, SAME_FIELDS) for x, y in zip(wa['groups'], wb['groups'])):
        return False
    ea, eb = a.get('extra', {}), b.get('extra', {})
    return close(ea, eb, set(ea) | set(eb))


def dominated(points):
    """Indexes of the (value, EHP) points that another point matches on both and beats on one."""
    out = set()
    for i, (v, e) in enumerate(points):
        for j, (w, f) in enumerate(points):
            if j != i and w >= v and f >= e and (w > v or f > e):
                out.add(i)
                break
    return out
