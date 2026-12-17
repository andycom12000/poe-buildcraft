"""What a tree is worth, and which trees are allowed: the objective and the constraints, from worker answers.

An evaluation answer has one output table per DPS group (eval with groups=[main, second, ...], ehp=True): the first
table also carries the defences.

Objectives
  sum  the DPS groups' CombinedDPS added up, as PoB shows them. For Spark + Orb of Storms this counts casting time
       twice: PoB rates each skill as if it were cast all the time, and it rates Orb of Storms by its cast rate,
       not by its bolts.
  orb  a cycle for "main skill + Orb of Storms" in PoE2 1.0: cast the orbs, then cast the main skill; every
       Lightning skill used near an orb makes each orb fire a bolt, and an orb ends after BOLTS bolts.
         T   = orbs / orb_rate + BOLTS / main_rate
         DPS = (main_DPS * (BOLTS / main_rate) + orbs * BOLTS * orb_hit) / T
       orb_hit = PoB's Orb of Storms CombinedDPS / its cast rate (damage of one bolt). The orb's own 4-second
       bolts are left out. BOLTS is an assumption to confirm in game; optimize.py counts orbs from the tree
       (1 plus every allocated "Orb Skills have +N to Limit").

Constraints (each against the starting build, so a guide that already misses a requirement is not rejected)
  EHP          TotalEHP >= ehp_floor (default: the build's)
  attributes   the shortfall Req - attribute may not grow, for Str, Dex and Int
  spirit       SpiritUnreserved may not drop below min(0, the build's)
  resistances  each elemental resistance >= min(the build's, 75)
  mana         ManaRegenRecovery - ManaPerSecondCost >= the build's - 5% of the build's cost
"""

ATTRS = (('Str', 'ReqStr'), ('Dex', 'ReqDex'), ('Int', 'ReqInt'))
RESISTS = ('FireResist', 'ColdResist', 'LightningResist')


def value(res, kind='sum', orbs=1, bolts=6):
    g = res['groups']
    if kind == 'sum':
        return sum(x.get('CombinedDPS', 0) for x in g)
    if kind == 'orb':
        main, orb = g[0], g[1]
        mr, orr = main.get('Speed') or 0, orb.get('Speed') or 0
        if mr <= 0 or orr <= 0:
            return main.get('CombinedDPS', 0)
        hit = orb.get('CombinedDPS', 0) / orr
        t = orbs / orr + bolts / mr
        return (main.get('CombinedDPS', 0) * (bolts / mr) + orbs * bolts * hit) / t
    raise ValueError(kind)


class Limits:
    def __init__(self, base, ehp_factor=1.0, mana_slack=0.05):
        b = base['groups'][0]
        self.ehp = b.get('TotalEHP', 0) * ehp_factor
        self.short = {a: max(0, b.get(r, 0) - b.get(a, 0)) for a, r in ATTRS}
        self.spirit = min(0, b.get('SpiritUnreserved', 0))
        self.res = {r: min(b.get(r, 0), 75) for r in RESISTS}
        self.mana = (b.get('ManaRegenRecovery', 0) - b.get('ManaPerSecondCost', 0)
                     - mana_slack * b.get('ManaPerSecondCost', 0))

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
        if g.get('ManaRegenRecovery', 0) - g.get('ManaPerSecondCost', 0) < self.mana - 1e-6:
            out.append('Mana')
        return out


SAME_FIELDS = ('CombinedDPS', 'TotalEHP', 'Life', 'EnergyShield', 'Mana', 'ManaRegenRecovery', 'ManaPerSecondCost',
               'SpiritUnreserved', 'Str', 'Dex', 'Int', 'FireResist', 'ColdResist', 'LightningResist', 'ChaosResist',
               'Armour', 'Evasion', 'Speed', 'CritChance')


def same(a, b):
    """True when two evaluations agree on every field the optimizer looks at (a node PoB gives no value)."""
    for ga, gb in zip(a['groups'], b['groups']):
        for f in SAME_FIELDS:
            if abs((ga.get(f) or 0) - (gb.get(f) or 0)) > 1e-6:
                return False
    return True
