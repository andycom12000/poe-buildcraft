"""How much of a fight the enemy spends shocked, frozen, ...: worked out from the tree, in place of the build's config.

PoB takes "the enemy is shocked" from a check box: a tree gets the bonus whether or not it can shock, and a node that
makes freezing faster is worth nothing. With a model (Model, a JSON file) an evaluation asks PoB for the same tree
under several configs (`scenes`) and for what each skill inflicts (`ailments`: chances, buildup, durations, hits per
second), and the objective becomes the average over the time spent in each state.

States
  shock   a hit shocks with PoB's chance p. Hits land at a steady rate h, so within any t seconds at least one shocked
          with probability 1 - (1 - p)^(h t), or h t p for a skill that hits less than once in that time; all skills
          together. Shocked: t = the shock's duration; "shocked an
          enemy Recently": t = 4. So the enemy is freshly shocked (both), shocked only, or not shocked.
  freeze  PoB's own model of repeated freezes (CalcTriggers calcFreezeRate): each hit adds buildup, a frozen enemy
          gains none, and every freeze adds 500% to the threshold for 14 seconds, stacking. Here the buildup is
          continuous instead of hit by hit, so that a small gain in buildup is a small gain in time frozen. Frozen
          and "Recently frozen" are taken as one state: a freeze lasts the same 4 seconds "Recently" does.
  chill, ignite, crit  taken as the model file says (`config`); check() says when a tree's own numbers do not bear that
          out. A critical hit Recently is among them because PoB's default is none: a search then takes the nodes for
          "if you haven't dealt a Critical Hit Recently", which a build that hits several times a second never has.
  mana flask  "if you've used a Mana Flask in the past 8 seconds" is taken as met. A full flask of the last tier holds 7
          uses (75 charges, 10 each), 56 seconds' worth, so this is a boss fight of about a minute; the builds this
          was written for spend more mana than they regenerate and drink anyway. The limits read it as met too. PoB
          has one check box for this and for "during a flask's effect" (3 seconds a use); no passive has the second
          kind for a mana flask.
  spells  "for each different Spell you've Cast in the last eight seconds" counts the model's skills: each is taken to
          be cast at least that often. It is a fixed number, not worked out from `upkeep`: Mana Tempest and a curse are
          spells too and are left out, and a Firestorm that lasts longer than 8 seconds still counts.
Upkeep (the model file's `upkeep`): the skills that are not in the cycle but that the numbers above take as there, such
as a curse or Firestorm. Each is cast again when it has run out and its cooldown is over, every max(duration, cooldown):
  time    the casts take their time from the cycle, so its damage, its hits and what it spends shrink by that share.
  cost    their mana and life count in the net of both (objective.net).
  curse   one that ends before its cooldown does is gone for the rest: the objective is averaged with what PoB gives
          without it. While it lasts long enough, its duration only decides how often it is cast.
  Mana Tempest  costs 1% of maximum mana a second, and 30% of the mana and life spent inside it are added to that for as
          long as it stands (the gem's text; players report the same), so it is left and cast again: it stands for the
          model's `storm` seconds, and its effects linger for 2 more. PoB counts neither its cost nor the lingering.
Not counted: switching weapon sets to cast one (PoB's base is a quarter of a second each way), the same for the build
and the trees compared with it. Without `upkeep` nothing is taken off for casting other skills.
What a second gives and costs (mana, life: objective.net) is averaged over the same states, so a node that regenerates
mana "if you have Shocked an Enemy Recently" counts for the time that holds. The other limits read the first state.
The objective: the shock states' values (each a full PoB calculation) averaged by time, times 1 + frozen share x what
frozen adds in the freshly shocked state. So one approximation is made: that being frozen multiplies the damage
equally in the three shock states.

A model file:
  {"skills": {"Spark": 1, "Orb of Storms": 1, "Firestorm": 0.25}, "config": {...}}
  skills  the skills that hit the enemy, and for each what share of the hits PoB counts really lands on it: 1 for the
          DPS skills, as in PoB's DPS; less for one that rains over an area. The DPS skills hit only during their part
          of the cycle (objective.cycle); the others all the time.
  upkeep  {"Elemental Weakness": {"curse": true}, "Firestorm": {}, "Mana Tempest": {"storm": 2}}: see above.
  config  config inputs that hold in every scene (CONFIG when left out); false for one the build's config has on and
          its skills cannot keep up. Those of the shock and freeze states cannot be set here.
"""
import json
import math

RECENTLY = 4.0              # seconds: the game's "Recently"
FREEZE_SECONDS = 4.0        # PoB gameConstants FreezeDuration
FREEZE_PENALTY = 5.0        # FreezeThresholdModifier: +500% threshold per freeze ...
FREEZE_PENALTY_SECONDS = 14.0       # ... for FreezeModifierDuration
SHOCK_SECONDS = 8.0         # BaseShockDuration, for a skill PoB gives no duration
STORM_MANA = 0.01           # Mana Tempest: this share of maximum mana a second ...
STORM_GROWTH = 0.3          # ... plus this share of the mana and life spent inside it, for as long as it stands
STORM_LINGER = 2.0          # seconds its effects stay after it ends

SHOCKED, SHOCKED_RECENTLY = 'conditionEnemyShocked', 'conditionShockedEnemyRecently'
FROZEN, FROZEN_RECENTLY = 'conditionEnemyFrozen', 'conditionFrozenEnemyRecently'
FRESH = {SHOCKED: True, SHOCKED_RECENTLY: True, FROZEN: False, FROZEN_RECENTLY: False}
# on top of FRESH, in the order of the answer's `scenes`
SCENES = ({SHOCKED_RECENTLY: False}, {SHOCKED: False, SHOCKED_RECENTLY: False}, {FROZEN: True, FROZEN_RECENTLY: True})
CONFIG = {'conditionEnemyChilled': True, 'conditionChilledEnemyRecently': True, 'conditionIgnitedEnemyRecently': True,
          'conditionCritRecently': True, 'conditionUsingManaFlask': True}
SPELLS_CAST = 'multiplierDifferentSpellCastPast8Sec'     # needs the engine fork's parser for these lines


class Model:
    """A model file on one build: which socket groups its skills are, and what an evaluation must be asked."""
    def __init__(self, d, groups, names):
        """groups: the DPS groups' socket group indexes, main skill first; names: {socket group index: skill name}."""
        bad = sorted(k for k in d if not k.startswith('_') and k not in ('skills', 'config', 'upkeep'))
        if bad or not d.get('skills'):
            raise ValueError('uptime: a model needs skills, and may have config and upkeep; unknown: %s' % bad)
        self.skills = {k: float(v) for k, v in d['skills'].items()}
        self.config = dict(d.get('config', CONFIG))
        clash = sorted(set(self.config) & set(FRESH))
        if clash:
            raise ValueError('uptime: %s are the states the model works out, not config' % clash)
        if any(v < 0 for v in self.skills.values()):
            raise ValueError('uptime: a share of hits is not negative')
        self.groups, self.share = [], []
        for g in groups:
            if names.get(g) not in self.skills:
                raise ValueError('uptime: the model says nothing about the DPS skill %s' % names.get(g))
            self.groups.append(g)
            self.share.append(self.skills[names[g]])
        for name, share in self.skills.items():
            if name in [names[g] for g in groups]:
                continue
            at = [g for g, n in names.items() if n == name]
            if not at:
                raise ValueError('uptime: the build has no skill %s' % name)
            self.groups.append(at[0])
            self.share.append(share)
        self.upkeep = []            # {'name', 'group', and 'curse': True or 'storm': seconds}
        for name, how in d.get('upkeep', {}).items():
            at = [g for g, n in names.items() if n == name]
            if not at or at[0] in groups:
                raise ValueError('uptime: upkeep is for the build\'s other skills, not %s' % name)
            if set(how) - {'curse', 'storm'} or len(how) > 1 or how.get('storm', 1) <= 0:
                raise ValueError('uptime: upkeep of %s: nothing, "curse": true or "storm": seconds' % name)
            self.upkeep.append(dict({k: v for k, v in how.items() if v}, name=name, group=at[0]))
        if sum(1 for u in self.upkeep if u.get('curse')) > 1:
            raise ValueError('uptime: upkeep of one curse only')
        self.dps = len(groups)
        self.config.setdefault(SPELLS_CAST, len(self.groups))

    @classmethod
    def load(cls, path, groups, summary):
        """The model file for a loaded build (summary: the worker's answer to `load`)."""
        with open(path, encoding='utf-8') as f:
            d = json.load(f)
        return cls(d, groups, {g['index']: g['name'] for g in summary['groups'] if g['enabled']})

    def request(self):
        """What an eval command needs on top (objective.request)."""
        out = {'config': {**self.config, **FRESH}, 'scenes': [dict(s) for s in SCENES], 'ailments': self.groups,
               'model': {'share': self.share, 'dps': self.dps, 'config': self.config}}
        if self.upkeep:
            out['upkeep'] = [{k: u[k] for k in ('group', 'curse') if k in u} for u in self.upkeep]
            out['model']['upkeep'] = self.upkeep
        return out


def period(u, k):
    """Seconds from one cast of an upkeep skill to the next. u: its entry of the model, k: the worker's numbers."""
    if u.get('storm'):
        if (k.get('Cooldown') or 0) > STORM_LINGER:
            raise ValueError('uptime: the storm is gone before its cooldown is over, which the model does not count')
        return u['storm'] + STORM_LINGER
    return max(k.get('Duration') or 0, k.get('Cooldown') or 0)


def upkeep(res):
    """What keeping the model's other skills up takes: {'time': the share of the time spent casting them, 'Mana' and
    'Life': their cost per second, 'there': the share of the time the curse is there, 'every': {name: seconds}}. The
    storm's own drain is not in it (storm_drain). None when the model lists none."""
    us = (res.get('model') or {}).get('upkeep')
    if not us:
        return None
    out = {'time': 0.0, 'Mana': 0.0, 'Life': 0.0, 'there': 1.0, 'every': {}}
    for u, k in zip(us, res['upkeep']):
        t = period(u, k)
        if t <= 0 or not k.get('CastRate'):
            raise ValueError('uptime: PoB gives %s no duration, cooldown or cast rate: it cannot be kept up' % u['name'])
        out['time'] += 1 / k['CastRate'] / t
        out['Mana'] += (k.get('ManaCost') or 0) / t
        out['Life'] += (k.get('LifeCost') or 0) / t
        out['every'][u['name']] = t
        if u.get('curse'):
            out['there'] = min(1.0, (k.get('Duration') or 0) / t)
    out['time'] = min(out['time'], 1.0)
    return out


def storm_drain(res, spent):
    """Mana per second that Mana Tempest itself takes, averaged over standing and lingering. spent: the mana and life
    everything else spends per second."""
    for u, k in zip((res.get('model') or {}).get('upkeep') or (), res.get('upkeep') or ()):
        if u.get('storm'):
            s = u['storm']
            return (STORM_MANA * (res['groups'][0].get('Mana') or 0) * s + STORM_GROWTH * spent * s * s / 2) / period(u, k)
    return 0.0


def hit_rates(res, cycle):
    """Hits per second on the enemy of each skill of `ailments`. cycle: objective.cycle's answer, None without one."""
    share, dps = res['model']['share'], res['model']['dps']
    out = [a.get('HitRate', 0) * s * a.get('HitChance', 100) / 100 for a, s in zip(res['ailments'], share)]
    if cycle and dps > 1:
        n, t_orb, t_main, per_orb = cycle
        whole = t_orb + t_main
        out[0] *= t_main / whole
        out[1] = n * per_orb / whole * share[1] * res['ailments'][1].get('HitChance', 100) / 100
    up = upkeep(res)
    if up:
        out[:dps] = [h * (1 - up['time']) for h in out[:dps]]
    return out


def seen_within(rates, chances, seconds):
    """The probability that at least one hit inflicted it within the last `seconds` (one length per skill)."""
    none = 1.0
    for h, p, t in zip(rates, chances, seconds):
        n, p = h * t, min(max(p, 0.0), 100.0) / 100
        none *= 1 - n * p if n < 1 else (1 - p) ** n
    return 1 - none


def frozen_share(buildup, seconds=FREEZE_SECONDS):
    """The share of the time the enemy is frozen when hits add `buildup` percent per second to an enemy without
    penalties, each freeze lasting `seconds`: PoB's calcFreezeRate with continuous buildup, averaged over 32 freezes
    after 32 that let the penalties settle."""
    if buildup <= 0 or seconds <= 0:
        return 0.0
    t, expiries, start = 0.0, [], 0.0
    for k in range(64):
        if k == 32:
            start = t
        expiries.append(t + FREEZE_PENALTY_SECONDS)
        t += seconds
        need = 100.0
        while True:
            expiries = [e for e in expiries if e > t + 1e-12]
            rate = buildup / (1 + FREEZE_PENALTY * len(expiries))
            left = expiries[0] - t if expiries else math.inf
            if need <= rate * left:
                t += need / rate
                break
            need -= rate * left
            t = expiries[0]
    return 32 * seconds / (t - start)


def shares(res, cycle):
    """{'fresh', 'shocked', 'none', 'frozen'}: shares of the time (the first three add up to 1)."""
    ail = res['ailments']
    rates = hit_rates(res, cycle)
    chance = [a.get('ShockChance') or 0 for a in ail]
    recently = seen_within(rates, chance, [RECENTLY] * len(ail))
    shocked = max(recently, seen_within(rates, chance, [a.get('ShockDuration') or SHOCK_SECONDS for a in ail]))
    build = [h * (a.get('FreezeBuildupAvg') or 0) for h, a in zip(rates, ail)]
    total = sum(build)
    mod = sum(b * (a.get('FreezeDurationMod') or 1) for b, a in zip(build, ail)) / total if total > 0 else 1.0
    return {'fresh': recently, 'shocked': shocked - recently, 'none': 1 - shocked,
            'frozen': frozen_share(total, FREEZE_SECONDS * mod)}


def average(res, value, cycle):
    """A number averaged over the states by time, for one that adds up (mana regenerated per second); the damage
    multiplies instead (expected). value(evaluation) -> the number under that evaluation's config."""
    s = shares(res, cycle)
    fresh = value(res)
    shocked, none, frozen = (value(x) for x in res['scenes'])
    return s['fresh'] * fresh + s['shocked'] * shocked + s['none'] * none + s['frozen'] * (frozen - fresh)


def expected(res, value, cycle):
    """The objective averaged over the states. value(evaluation) -> the objective under that evaluation's config."""
    s = shares(res, cycle)
    fresh = value(res)
    shocked, none, frozen = (value(x) for x in res['scenes'])
    out = s['fresh'] * fresh + s['shocked'] * shocked + s['none'] * none
    if fresh > 0:
        out *= 1 + s['frozen'] * (frozen / fresh - 1)
    up = upkeep(res)
    if up:
        out *= 1 - up['time']
        if up['there'] < 1 and fresh > 0:
            out *= up['there'] + (1 - up['there']) * value(res['without']) / fresh
    return out


def unmodelled(ticked, config):
    """The Config inputs a build has on (buildxml.ticked) that the model leaves as they are: true in every scene, for
    the build and for every tree, with nothing here to say whether they hold."""
    return [v for v in ticked if v not in FRESH and v not in config]


FIXED = (('chilled', 'conditionEnemyChilled', 'ChillChanceOnHit', 'ChillDuration'),
         ('chilled recently', 'conditionChilledEnemyRecently', 'ChillChanceOnHit', None),
         ('ignited recently', 'conditionIgnitedEnemyRecently', 'IgniteChancePerHit', None),
         ('crit recently', 'conditionCritRecently', 'CritChance', None))


def check(res, cycle, least=0.9):
    """Where the model's fixed conditions are not what this tree does: ['chilled 0% of the time, taken as always'],
    [] when each one taken as always holds at least `least` of the time and each one taken as never at most the rest."""
    ail, rates, config, out = res['ailments'], hit_rates(res, cycle), res['model']['config'], []
    for name, var, key, dur in FIXED:
        t = [(a.get(dur) if dur else None) or RECENTLY for a in ail]
        p = seen_within(rates, [a.get(key) or 0 for a in ail], t)
        if var not in config:
            if p < least:
                out.append('%s %.0f%% of the time, left to the build\'s config' % (name, 100 * p))
            continue
        on = config[var]
        if (p < least) if on else (p > 1 - least):
            out.append('%s %.0f%% of the time, taken as %s' % (name, 100 * p, 'always' if on else 'never'))
    return out
