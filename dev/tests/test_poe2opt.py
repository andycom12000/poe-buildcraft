"""poe2opt pieces that need no PoB: tree rules (tree.py), the lint's structural layer, build file rewriting (passives
and support gems), the tools that check results (identical.py, compare.py), deliver.py, the statistics of
linearity.py, suite.py's table, gems.py's rules for which supports may go where, alternate.py's tree test and
plan.py's model (its solver tests need scipy, which CI does not install: they are skipped without it)."""
import copy
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, 'poe2opt'))

import alternate  # noqa: E402
import buildxml  # noqa: E402
import compare  # noqa: E402
import coverage  # noqa: E402
import givenup  # noqa: E402
import deliver  # noqa: E402
import gems  # noqa: E402
import identical  # noqa: E402
import keep as K  # noqa: E402
import limits as LF  # noqa: E402
import linearity  # noqa: E402
import lint  # noqa: E402
import mechanics  # noqa: E402
import objective as O  # noqa: E402
import optimize  # noqa: E402
import plan  # noqa: E402
import search  # noqa: E402
import search2  # noqa: E402
import suite  # noqa: E402
import topdown  # noqa: E402
import tree as T  # noqa: E402
import uptime  # noqa: E402


def node(i, typ='Normal', linked=(), **kw):
    d = {'id': i, 'type': typ, 'linked': list(linked), 'dn': 'n%d' % i, 'sd': []}
    d.update(kw)
    return d


#   S1 - a2 - b3 - c4            a2 - d5 - K6 (keystone) - e8
#             b3 - t7 (attribute)
#   A10 - x11 - y12 (ascendancy)
NODES = [
    node(1, 'ClassStart', [2]), node(2, linked=[1, 3, 5]), node(3, linked=[2, 4, 7]), node(4, 'Notable', [3]),
    node(5, linked=[2, 6]), node(6, 'Keystone', [5, 8]), node(8, 'Notable', [6]),
    node(7, linked=[3], attr=True, options=['Strength', 'Dexterity', 'Intelligence']),
    node(10, 'AscendClassStart', [11], asc='Stormweaver'), node(11, linked=[10, 12], asc='Stormweaver'),
    node(12, 'Notable', [11], asc='Stormweaver'),
    node(20, 'Notable', [4], extra=True),
]


def tr():
    return T.Tree(NODES, 1, 10)


class TreeRules(unittest.TestCase):
    def test_shared_chain(self):
        self.assertEqual(tr().unreachable({1: 0, 2: 0, 3: 0, 4: 0}), [])

    def test_shared_cannot_path_through_weapon_set(self):
        self.assertEqual(tr().unreachable({1: 0, 2: 0, 3: 2, 4: 0}), [4])

    def test_weapon_set_paths_through_shared_and_own_set(self):
        self.assertEqual(tr().unreachable({1: 0, 2: 0, 3: 2, 4: 2}), [])
        self.assertEqual(tr().unreachable({1: 0, 2: 1, 3: 2, 4: 2}), [3, 4])

    def test_gap(self):
        self.assertEqual(tr().unreachable({1: 0, 2: 0, 4: 0}), [4])

    def test_ascendancy(self):
        self.assertEqual(tr().unreachable({1: 0, 10: 0, 11: 0, 12: 0}), [])
        self.assertEqual(tr().unreachable({1: 0, 10: 0, 12: 0}), [12])

    def test_counts(self):
        c = tr().counts({1: 0, 2: 0, 3: 1, 4: 1, 5: 2, 10: 0, 11: 0})
        self.assertEqual(c, {'used': 4, 'asc': 1, 'ws1': 2, 'ws2': 1, 'ws3': 0, 'shared': 1})

    def test_keystones_are_shared_only(self):
        alloc = {1: 0, 2: 0, 5: 0}
        self.assertEqual(tr().paths_from(alloc, 0, 3)[6], [6])
        self.assertNotIn(6, tr().paths_from(alloc, 2, 3))

    def test_empty_weapon_set_grows_from_shared(self):
        # a weapon set with no nodes yet may hang its first node on any shared node, not only on the class start
        alloc = {1: 0, 2: 0}
        self.assertEqual(sorted(tr().paths_from(alloc, 2, 3)), [3, 4, 5, 7])
        self.assertEqual(tr().paths_from(alloc, 2, 3)[4], [3, 4])
        self.assertEqual(tr().frontier(alloc, 1), {3, 5})
        self.assertEqual(tr().reach(alloc)[2], {1, 2})

    def test_paths_never_pass_a_keystone(self):
        self.assertNotIn(8, tr().paths_from({1: 0, 2: 0, 5: 0}, 0, 3))

    def test_paths_skip_parse_gaps(self):
        self.assertNotIn(20, tr().paths_from({1: 0, 2: 0, 3: 0, 4: 0}, 0, 3))

    def test_removable(self):
        self.assertEqual(sorted(tr().removable({1: 0, 2: 0, 3: 0, 4: 0, 5: 0})), [4, 5])

    def test_repoolable(self):
        t = tr()
        # b3 leads only to c4 of weapon set 1; a2 also to the shared b3
        self.assertEqual(t.repoolable({1: 0, 2: 0, 3: 0, 4: 1}), {3: 1})
        # once b3 has moved, a2 leads only to weapon set 1
        self.assertEqual(t.repoolable({1: 0, 2: 0, 3: 1, 4: 1}), {2: 1})
        # a shared node behind it, nodes of two sets behind it, kept, or a leaf: none
        self.assertEqual(t.repoolable({1: 0, 2: 0, 3: 0, 4: 1, 7: 0}), {})
        self.assertEqual(t.repoolable({1: 0, 2: 0, 3: 0, 4: 1, 7: 2}), {})
        self.assertEqual(t.repoolable({1: 0, 2: 0, 3: 0, 4: 1}, keep={3}), {})
        self.assertEqual(t.repoolable({1: 0, 2: 0, 3: 0, 4: 0}), {})
        # a keystone stays shared even when only a weapon set's node is behind it
        self.assertEqual(t.repoolable({1: 0, 2: 0, 5: 0, 6: 0, 8: 1}), {})
        # moving what it names leaves every node reachable
        for alloc in ({1: 0, 2: 0, 3: 0, 4: 1}, {1: 0, 2: 0, 3: 1, 4: 1}):
            for i, k in t.repoolable(alloc).items():
                self.assertEqual(t.unreachable({**alloc, i: k}), [])

    def test_removable_matches_brute_force_on_graphs_with_cycles(self):
        import random
        rng = random.Random(7)
        w = 7                                   # a 7x7 grid with some diagonals: plenty of cycles
        def nid(x, y):
            return 100 + y * w + x
        nodes = [node(1, 'ClassStart', [nid(0, 0)])]
        for y in range(w):
            for x in range(w):
                links = [nid(x + dx, y + dy) for dx, dy in ((1, 0), (0, 1), (1, 1)) if x + dx < w and y + dy < w]
                if (x, y) == (0, 0):
                    links.append(1)
                nodes.append(node(nid(x, y), linked=links))
        t = T.Tree(nodes, 1)
        for _ in range(300):
            alloc = {1: 0}
            for _ in range(rng.randrange(3, 40)):
                edge = [(u, v) for u in alloc for v in t.adj[u] if v not in alloc]
                if not edge:
                    break
                u, v = rng.choice(edge)
                alloc[v] = rng.choice((0, 0, 1, 2)) if alloc[u] == 0 else alloc[u]
            self.assertEqual(t.unreachable(alloc), [])
            self.assertEqual(sorted(t.removable(alloc)), sorted(t.removable_slow(alloc)), alloc)

    def test_unreachable_matches_reach(self):
        # random allocations, connected or not, every mode: the fast check against the one from reach()
        import random
        rng = random.Random(11)
        w = 6
        def nid(x, y):
            return 100 + y * w + x
        nodes = [node(1, 'ClassStart', [nid(0, 0)]), node(10, 'AscendClassStart', [11], asc='S'),
                 node(11, linked=[10, 12], asc='S'), node(12, linked=[11], asc='S'), node(13, asc='S')]
        for y in range(w):
            for x in range(w):
                links = [nid(x + dx, y + dy) for dx, dy in ((1, 0), (0, 1), (1, 1)) if x + dx < w and y + dy < w]
                if (x, y) == (0, 0):
                    links.append(1)
                nodes.append(node(nid(x, y), linked=links))
        t = T.Tree(nodes, 1, 10)
        ids = [n['id'] for n in nodes]
        for _ in range(500):
            alloc = {i: rng.choice((0, 0, 1, 2, 3)) for i in rng.sample(ids, rng.randrange(1, len(ids)))}
            if rng.random() < 0.7:
                alloc[1] = 0
            self.assertEqual(t.unreachable(alloc), t.unreachable_slow(alloc), alloc)

    def test_diff_and_edits(self):
        base, battr = {1: 0, 2: 0, 3: 0, 7: 0}, {7: 'Strength'}
        alloc, attrs = {1: 0, 2: 2, 3: 0, 4: 0, 7: 0}, {7: 'Intelligence'}
        add, remove = T.diff(base, battr, alloc, attrs)
        self.assertEqual(add, [[2, 2, None], [4, 0, None], [7, 0, 'Intelligence']])
        self.assertEqual(remove, [2, 7])
        self.assertEqual(T.edits(base, battr, alloc, attrs), 2)


class LintStructural(unittest.TestCase):
    def codes(self, alloc, attrs=None, limits=None, base=None):
        return [c for _, c, _, _ in lint.structural(tr(), alloc, attrs or {}, limits, base)]

    def test_clean(self):
        self.assertEqual(self.codes({1: 0, 2: 0, 3: 0, 7: 0}, {7: 'Strength'}), [])

    def test_keystone_in_weapon_set(self):
        self.assertIn('WS_GLOBAL', self.codes({1: 0, 2: 0, 5: 0, 6: 1}))

    def test_unreachable(self):
        self.assertIn('UNREACHABLE', self.codes({1: 0, 2: 0, 3: 2, 4: 0}))

    def test_points(self):
        self.assertIn('POINTS', self.codes({1: 0, 2: 0, 3: 0}, limits={'shared': 1}))

    def test_attribute_unset(self):
        self.assertIn('ATTR_UNSET', self.codes({1: 0, 2: 0, 3: 0, 7: 0}))

    def test_attribute_bad(self):
        self.assertIn('ATTR_BAD', self.codes({1: 0, 2: 0, 3: 0, 7: 0}, {7: 'Spirit'}))

    def test_new_parse_gap(self):
        self.assertIn('PARSE_GAP_NEW', self.codes({1: 0, 2: 0, 3: 0, 4: 0, 20: 0}, base={1: 0, 2: 0, 3: 0, 4: 0}))
        self.assertIn('PARSE_GAP', self.codes({1: 0, 2: 0, 3: 0, 4: 0, 20: 0}, base={1: 0, 2: 0, 3: 0, 4: 0, 20: 0}))


SPEC_XML = '''<PathOfBuilding2>
<Build level="90" mainSocketGroup="2"/>
<Tree activeSpec="2">
<Spec title="One" nodes="1,2" treeVersion="1_0"><URL>x</URL><Sockets/><Overrides/></Spec>
<Spec title="Two" nodes="1,2,3,4,7" treeVersion="1_0">
\t\t\t<URL>
\t\t\t\thttps://example/AAAA
\t\t\t</URL>
\t\t\t<WeaponSet1 nodes="3"/>
\t\t\t<WeaponSet2 nodes="4"/>
\t\t\t<Sockets/>
\t\t\t<Overrides>
\t\t\t\t<AttributeOverride dexNodes="" intNodes="" strNodes="7"/>
\t\t\t</Overrides>
\t\t</Spec>
</Tree>
<Items activeItemSet="1"/>
<Config activeConfigSet="1">
<ConfigSet id="1" title="Default">
<Input boolean="true" name="conditionEnemyShocked"/>
</ConfigSet>
</Config>
<Skills activeSkillSet="5">
<SkillSet id="5" title="Main">
<Skill enabled="true" set1="true" set2="true" set3="true"><Gem nameSpec="Frost Bomb"/><Gem nameSpec="Potent Exposure"/></Skill>
<Skill enabled="true" set1="true" set2="true" set3="true"><Gem nameSpec="Spark"/></Skill>
</SkillSet>
</Skills>
</PathOfBuilding2>'''


class BuildXml(unittest.TestCase):
    def test_read(self):
        st = buildxml.read_spec(SPEC_XML, 2)
        self.assertEqual(st['alloc'], {1: 0, 2: 0, 3: 1, 4: 2, 7: 0})
        self.assertEqual(st['attrs'], {7: 'Strength'})
        self.assertEqual(buildxml.read_spec(SPEC_XML, 1)['alloc'], {1: 0, 2: 0})

    def test_write_round_trip(self):
        xml = buildxml.write_spec(SPEC_XML, 2, {1: 0, 2: 0, 3: 2, 5: 0, 7: 0}, {7: 'Intelligence', 9: 'Strength'})
        st = buildxml.read_spec(xml, 2)
        self.assertEqual(st['alloc'], {1: 0, 2: 0, 3: 2, 5: 0, 7: 0})
        self.assertEqual(st['attrs'], {7: 'Intelligence'})
        self.assertNotIn('example/AAAA', xml)
        self.assertIn('<Sockets/>', xml)
        self.assertEqual(buildxml.read_spec(xml, 1), buildxml.read_spec(SPEC_XML, 1))
        self.assertEqual(xml.count('<Spec '), 2)

    def test_select(self):
        xml = buildxml.select(SPEC_XML, spec=1, item_set=3, skill_set=5, main_group=1)
        self.assertEqual(buildxml.active(xml, 'Tree', 'activeSpec'), 1)
        self.assertEqual(buildxml.active(xml, 'Items', 'activeItemSet'), 3)
        self.assertEqual(buildxml.active(xml, 'Build', 'mainSocketGroup'), 1)

    def test_add_spec(self):
        before = buildxml.read_spec(SPEC_XML, 1)
        alloc = dict(before['alloc'])
        alloc.pop(sorted(alloc)[-1])
        xml, n = buildxml.add_spec(SPEC_XML, 1, alloc, before['attrs'], 'copy')
        self.assertEqual(n, len(buildxml.specs(SPEC_XML)) + 1)
        self.assertEqual(buildxml.read_spec(xml, n)['alloc'], alloc)
        self.assertEqual(buildxml.read_spec(xml, n)['title'], 'copy')
        self.assertEqual(buildxml.read_spec(xml, 1), before)

    def test_config(self):
        xml = buildxml.set_config(SPEC_XML, {'conditionShockedEnemyRecently': True, 'conditionEnemyShocked': False})
        self.assertIn('<Input boolean="true" name="conditionShockedEnemyRecently"/>', xml)
        self.assertNotIn('conditionEnemyShocked', xml)

    def test_skill_sets(self):
        xml, found = buildxml.set_skill_sets(SPEC_XML, 5, {'Frost Bomb': (False, True, False)})
        self.assertEqual(found, {'Frost Bomb'})
        self.assertIn('<Skill enabled="true" set1="false" set2="true" set3="false"><Gem nameSpec="Frost Bomb"/>', xml)
        self.assertIn('<Skill enabled="true" set1="true" set2="true" set3="true"><Gem nameSpec="Spark"/>', xml)



class Objective(unittest.TestCase):
    def res(self, duration=7.0, extra=2):
        return {'groups': [{'CombinedDPS': 3000, 'Speed': 3, 'TotalEHP': 100},
                           {'CombinedDPS': 2000, 'Speed': 2, 'LimitExtra': extra, 'Duration': duration}]}

    def test_sum(self):
        self.assertEqual(O.value(self.res(), 'sum'), 5000)

    def test_orb_cycle(self):
        # 3 orbs at 2 casts/s, 6 main casts at 3/s: (3000 * 2 + 3 * 6 * 1000) / (1.5 + 2)
        self.assertAlmostEqual(O.value(self.res(), 'orb'), 24000 / 3.5)
        self.assertEqual(O.orbs_of(self.res()), 3)
        self.assertAlmostEqual(O.value(self.res(extra=0), 'orb'), (6000 + 6000) / 2.5)

    def test_orb_duration_caps_bolts(self):
        # the orbs last 1 s: 3 main casts, 3 bolts per orb
        self.assertAlmostEqual(O.value(self.res(duration=1.0), 'orb'), (3000 + 9000) / 2.5)

    def test_mana_net_over_the_cycle(self):
        r = self.res()
        r['groups'][0].update(ManaRegenRecovery=50, ManaPerSecondCost=30)
        r['groups'][1]['ManaPerSecondCost'] = 60
        self.assertEqual(O.mana_net(r, 'sum'), 20)
        # 1.5 s of orbs at 60/s and 2 s of the main skill at 30/s
        self.assertAlmostEqual(O.mana_net(r, 'orb'), 50 - (60 * 1.5 + 30 * 2) / 3.5)

    def test_same_sees_the_orb_limit(self):
        self.assertFalse(O.same(self.res(extra=2), self.res(extra=1)))
        self.assertTrue(O.same(self.res(), self.res()))

    def test_violation(self):
        base = {'groups': [{'TotalEHP': 1000, 'Str': 10, 'ReqStr': 10, 'Dex': 0, 'ReqDex': 0, 'Int': 100,
                            'ReqInt': 120, 'SpiritUnreserved': 0, 'FireResist': 75, 'ColdResist': 75,
                            'LightningResist': 60, 'ManaRegenRecovery': 50, 'ManaPerSecondCost': 40}]}
        lim = O.Limits(base)
        vec = O.con_vector(base)
        self.assertEqual(lim.violation(vec), 0)
        self.assertEqual(lim.broken(base), [])
        worse = dict(vec, TotalEHP=900, Int=95, LightningResist=55)
        # EHP 10% under the floor, Int shortfall 5 points more (per 10), lightning 5 under (per 10)
        self.assertAlmostEqual(lim.violation(worse), 0.1 + 0.5 + 0.5)
        # mana: limit min(10, 0) - 5% of 40 = -2, scale 10% of max(cost 40, regen 50) = 5
        self.assertAlmostEqual(lim.violation(dict(vec, netMana=-4)), 2 / 5)
        self.assertEqual(lim.violation(dict(vec, netMana=-1)), 0)

    def test_life_cost_up_to_regeneration(self):
        base = {'groups': [{'TotalEHP': 1000, 'LifeRegenRecovery': 30}]}
        lim = O.Limits(base)
        ok = {'groups': [{'TotalEHP': 1000, 'LifeRegenRecovery': 30, 'LifePerSecondCost': 25}]}
        bad = {'groups': [{'TotalEHP': 1000, 'LifeRegenRecovery': 30, 'LifePerSecondCost': 35}]}
        self.assertEqual(lim.broken(ok), [])
        self.assertEqual(lim.broken(bad), ['Life'])


LIMITS_BASE = {'groups': [{'TotalEHP': 1000.4, 'Str': 10, 'ReqStr': 10, 'Dex': 0, 'ReqDex': 0, 'Int': 100,
                           'ReqInt': 120.5, 'SpiritUnreserved': 0, 'FireResist': 75, 'ColdResist': 75,
                           'LightningResist': 60.5, 'ManaRegenRecovery': 50, 'ManaPerSecondCost': 40.3}]}


class LimitsFile(unittest.TestCase):
    def test_a_file_reads_back_the_same_limits(self):
        lim = O.Limits(LIMITS_BASE)
        back = O.Limits.from_dict(json.loads(json.dumps(lim.as_dict())), 'sum')
        self.assertEqual(back.as_dict(), lim.as_dict())
        vec = dict(O.con_vector(LIMITS_BASE), TotalEHP=900, netMana=-9)
        self.assertEqual(back.violation(vec), lim.violation(vec))
        self.assertEqual(back.violation_sum(vec, {'Int': -3}), lim.violation_sum(vec, {'Int': -3}))

    def test_the_written_file_keeps_the_build_in(self):
        d = LF.rounded(O.Limits(LIMITS_BASE).as_dict())
        self.assertEqual((d['ehp'], d['attribute_short']['Int'], d['resists']['LightningResist']), (1000, 21, 60))
        lim = O.Limits.from_dict(json.loads(LF.text(d)), 'sum')
        self.assertEqual(lim.broken(LIMITS_BASE), [])
        self.assertTrue(all(ok for *_, ok in lim.report(LIMITS_BASE)))

    def test_report_agrees_with_broken(self):
        d = dict(O.Limits(LIMITS_BASE).as_dict(), ehp=2000, resists={'FireResist': 75, 'ColdResist': 76,
                                                                      'LightningResist': 0})
        lim = O.Limits.from_dict(d)
        self.assertEqual(lim.broken(LIMITS_BASE), ['EHP', 'ColdResist'])
        self.assertEqual([name for name, _, _, ok in lim.report(LIMITS_BASE) if not ok], ['EHP', 'ColdResist'])

    def test_a_wrong_file_is_refused(self):
        d = O.Limits(LIMITS_BASE).as_dict()
        with self.assertRaises(ValueError):
            O.Limits.from_dict(dict(d, ehp_floor=1))              # a misspelt field
        with self.assertRaises(ValueError):
            O.Limits.from_dict({k: v for k, v in d.items() if k != 'spirit'})
        with self.assertRaises(ValueError):
            O.Limits.from_dict(dict(d, resists={'FireResist': 75}))
        with self.assertRaises(ValueError):
            O.Limits.from_dict(d, 'orb')                           # written for 'sum'
        O.Limits.from_dict(dict(d, _note='notes are kept out'), 'sum')


class LimitFloors(unittest.TestCase):
    FIELD = 'ChaosMaximumHitTaken'

    def res(self, chaos):
        return dict(LIMITS_BASE, extra={self.FIELD: chaos})

    def limits(self, least=1000):
        return O.Limits.from_dict(dict(O.Limits(LIMITS_BASE).as_dict(), floors={self.FIELD: least}))

    def test_every_view_of_a_floor_agrees(self):
        lim = self.limits()
        low, high = self.res(900), self.res(1000)
        self.assertEqual((lim.broken(low), lim.broken(high)), ([self.FIELD], []))
        self.assertEqual([n for n, _, _, ok in lim.report(low) if not ok], [self.FIELD])
        a, b = O.con_vector(low), O.con_vector(high)
        self.assertEqual((lim.missed(a), lim.missed(b)), ([self.FIELD], []))
        self.assertAlmostEqual(lim.violation(a) - lim.violation(b), 0.1)
        self.assertEqual(lim.violation_sum(b, {self.FIELD: -100}), lim.violation(a))

    def test_the_file_keeps_floors_and_leaves_them_out_when_there_are_none(self):
        lim = self.limits()
        self.assertEqual(O.Limits.from_dict(json.loads(json.dumps(lim.as_dict()))).floors, {self.FIELD: 1000})
        self.assertNotIn('floors', O.Limits(LIMITS_BASE).as_dict())
        with self.assertRaises(ValueError):
            O.Limits.from_dict(dict(lim.as_dict(), floors={'ChaosHit': 1}))

    def test_only_limits_with_floors_ask_for_more(self):
        self.assertEqual(O.request(O.Limits(LIMITS_BASE)), {})
        self.assertEqual(O.request(self.limits()), {'extra': [self.FIELD]})
        with self.assertRaises(ValueError):
            self.limits().broken(LIMITS_BASE)                       # not asked for: not a zero

    def test_chaos_floor(self):
        hits = {'PhysicalMaximumHitTaken': 2500, 'FireMaximumHitTaken': 5000, 'ColdMaximumHitTaken': 5000,
                'LightningMaximumHitTaken': 5000}
        self.assertEqual(LF.chaos_floor(dict(hits, ChaosMaximumHitTaken=1e6)), 1000)    # immune
        self.assertEqual(LF.chaos_floor(dict(hits, ChaosMaximumHitTaken=700)), 700)     # the build still passes

    def test_the_default_command_takes_a_chaos_floor(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, 'limits.json')
            self.assertEqual(LF.main(['default', '--ehp', '2500', '--chaos-hit', '900', '--out', out]), 0)
            self.assertEqual(O.Limits.load(out).floors, {self.FIELD: 900})


def uptime_answer(shock=5.0, freeze=0.0, values=(100, 80, 50, 130), rate=2.0, **more):
    """An evaluation asked with an uptime model: one DPS skill; values: fresh, shocked, not shocked, frozen."""
    g = [{'groups': [{'CombinedDPS': v}]} for v in values]
    return dict(g[0], scenes=g[1:], model={'share': [1.0], 'dps': 1, 'config': uptime.CONFIG},
                ailments=[dict({'HitRate': rate, 'HitChance': 100, 'ShockChance': shock, 'ShockDuration': 8,
                                'FreezeBuildupAvg': freeze, 'FreezeDurationMod': 1}, **more)])


class Uptime(unittest.TestCase):
    def test_the_freeze_share_follows_pobs_model(self):
        # numbers from running PoB's calcFreezeRate (hit by hit) at 1000 hits per second, times 4 seconds
        for per_second, frozen in ((0.5, 1.8838), (2, 6.4171), (10, 17.9107), (60, 28.5735)):
            self.assertAlmostEqual(100 * uptime.frozen_share(per_second), frozen, delta=0.003)
        got = [uptime.frozen_share(b / 10) for b in range(1, 3000)]
        self.assertTrue(all(0 < x < 1 for x in got))
        self.assertEqual((uptime.frozen_share(0), uptime.frozen_share(5, 0)), (0, 0))
        self.assertGreater(uptime.frozen_share(5, 6), uptime.frozen_share(5, 4))        # longer freezes

    def test_shares_add_up_and_follow_the_chance(self):
        s = uptime.shares(uptime_answer(shock=5), None)
        self.assertAlmostEqual(s['fresh'], 1 - 0.95 ** 8)
        self.assertAlmostEqual(s['fresh'] + s['shocked'], 1 - 0.95 ** 16)
        self.assertAlmostEqual(s['fresh'] + s['shocked'] + s['none'], 1)
        never, always = uptime.shares(uptime_answer(shock=0), None), uptime.shares(uptime_answer(shock=100), None)
        self.assertEqual((never['none'], always['fresh']), (1, 1))

    def test_the_objective_is_the_average_over_the_states(self):
        self.assertEqual(O.value(uptime_answer(shock=0)), 50)       # cannot shock: no bonus for a shocked enemy
        self.assertEqual(O.value(uptime_answer(shock=100)), 100)
        r = uptime_answer(shock=5)
        s = uptime.shares(r, None)
        self.assertAlmostEqual(O.value(r), 100 * s['fresh'] + 80 * s['shocked'] + 50 * s['none'])
        # frozen part of the time: that share of what frozen adds
        f = uptime.frozen_share(2.0 * 3)
        self.assertAlmostEqual(O.value(uptime_answer(shock=100, freeze=3)), 100 * (1 + 0.3 * f))

    def test_net_mana_is_averaged_over_the_states(self):
        # 20 mana a second only while an enemy was shocked recently (the scenes' first two entries lack it)
        def res(shock):
            r = uptime_answer(shock=shock)
            for x, regen in zip([r] + r['scenes'], (120, 100, 100, 120)):
                x['groups'][0].update(ManaRegenRecovery=regen, ManaPerSecondCost=110)
            return r
        self.assertAlmostEqual(O.net(res(0)), -10)
        self.assertAlmostEqual(O.net(res(100)), 10)
        self.assertAlmostEqual(O.net(res(5)), -10 + 20 * (1 - 0.95 ** 8))
        self.assertAlmostEqual(O.con_vector(res(5))['netMana'], O.net(res(5)))
        plain = res(0)
        del plain['model']
        self.assertEqual(O.net(plain), 10)          # no model: the config as the build has it

    def kept(self, duration=10.0, cooldown=8.0, curse=True, storm=None, **more):
        """An answer whose model keeps a curse up (2 casts a second, 40 mana, 4 life), and a storm when asked."""
        r = uptime_answer(shock=100)
        for x in [r] + r['scenes']:
            x['groups'][0].update(Mana=1000, ManaRegenRecovery=100, ManaPerSecondCost=60, LifePerSecondCost=6)
        r['model'] = dict(r['model'], upkeep=[dict({'name': 'Weakness', 'group': 3}, **({'curse': True} if curse else {}))])
        r['upkeep'] = [dict({'Duration': duration, 'Cooldown': cooldown, 'CastRate': 2, 'ManaCost': 40, 'LifeCost': 4}, **more)]
        if duration < cooldown:
            r['without'] = {'groups': [{'CombinedDPS': 60}]}
        if storm:
            r['model']['upkeep'].append({'name': 'Mana Tempest', 'group': 4, 'storm': storm})
            r['upkeep'].append({'Cooldown': 1, 'CastRate': 4})
        return r

    def test_upkeep_takes_time_mana_and_life(self):
        r = self.kept()                             # every 10 s: half a second, 40 mana, 4 life
        self.assertEqual(uptime.period(r['model']['upkeep'][0], r['upkeep'][0]), 10)
        self.assertAlmostEqual(O.value(r), 100 * 0.95)
        self.assertAlmostEqual(O.net(r), 100 - 0.95 * 60 - 4)
        self.assertAlmostEqual(O.net(r, resource='Life'), -0.95 * 6 - 0.4)
        self.assertAlmostEqual(O.con_vector(r)['netLife'], O.net(r, resource='Life'))
        self.assertEqual(uptime.hit_rates(r, None), [2 * 0.95])
        plain = uptime_answer(shock=100)
        self.assertIsNone(uptime.upkeep(plain))
        self.assertEqual((O.value(plain), uptime.hit_rates(plain, None)), (100, [2]))

    def test_a_curse_shorter_than_its_cooldown_is_gone_for_the_rest(self):
        r = self.kept(duration=6)                   # every 8 s, there for 6: 100 with it, 60 without
        self.assertAlmostEqual(O.value(r), (1 - 0.5 / 8) * (0.75 * 100 + 0.25 * 60))
        near = self.kept(duration=7.999999)
        self.assertAlmostEqual(O.value(near), O.value(self.kept(duration=8)), places=3)     # no step at the cooldown
        self.assertGreater(O.value(self.kept(duration=7)), O.value(r))
        self.assertAlmostEqual(O.value(self.kept(duration=6, curse=False)), 100 * (1 - 0.5 / 8))    # not a curse

    def test_the_storm_drains_what_is_spent_in_it(self):
        r = self.kept(storm=2)                      # 2 s standing, 2 lingering: cast every 4 s, a quarter second each
        rest = 1 - 0.05 - 0.0625
        spent = rest * 66 + 4.4
        drain = (10 * 2 + 0.3 * spent * 2 * 2 / 2) / 4
        self.assertAlmostEqual(uptime.storm_drain(r, spent), drain)
        self.assertAlmostEqual(O.net(r), 100 - rest * 60 - 4 - drain)
        self.assertEqual(uptime.storm_drain(self.kept(), 50), 0)

    def test_same_sees_what_only_moves_upkeep(self):
        self.assertTrue(O.same(self.kept(), self.kept()))
        for change in ({'duration': 11.0}, {'cooldown': 9.0}, {'ManaCost': 41}, {'LifeCost': 5}, {'CastRate': 2.1},
                       {'duration': 6.0}):
            self.assertFalse(O.same(self.kept(), self.kept(**change)), change)

    def test_a_model_names_its_upkeep(self):
        names = {1: 'Spark', 2: 'Orb of Storms', 5: 'Weakness', 6: 'Mana Tempest'}
        d = {'skills': {'Spark': 1, 'Orb of Storms': 1}}
        self.assertNotIn('upkeep', uptime.Model(d, [1, 2], names).request())
        ask = uptime.Model(dict(d, upkeep={'Weakness': {'curse': True}, 'Mana Tempest': {'storm': 2}}), [1, 2], names).request()
        self.assertEqual(ask['upkeep'], [{'group': 5, 'curse': True}, {'group': 6}])
        self.assertEqual([u['name'] for u in ask['model']['upkeep']], ['Weakness', 'Mana Tempest'])
        for bad in ({'Spark': {}}, {'Comet': {}}, {'Weakness': {'hex': True}}, {'Mana Tempest': {'storm': 0}},
                    {'Weakness': {'curse': True}, 'Mana Tempest': {'curse': True}}):
            with self.assertRaises(ValueError):
                uptime.Model(dict(d, upkeep=bad), [1, 2], names)
        r = self.kept(CastRate=0)
        with self.assertRaises(ValueError):
            O.value(r)                              # cannot be cast: an error, not free

    def test_the_scenes_are_the_states(self):
        shocked, none, frozen = [dict(uptime.FRESH, **s) for s in uptime.SCENES]
        S, R, F, FR = uptime.SHOCKED, uptime.SHOCKED_RECENTLY, uptime.FROZEN, uptime.FROZEN_RECENTLY
        self.assertEqual(shocked, {S: True, R: False, F: False, FR: False})
        self.assertEqual(none, {S: False, R: False, F: False, FR: False})       # nothing for free when never shocked
        self.assertEqual(frozen, {S: True, R: True, F: True, FR: True})

    def test_the_whole_cycle_by_hand(self):
        # main 2 casts/s, orbs 1/s, one orb: 1 s casting it, 3 s of the main skill, 6 bolts; the curse takes half a
        # second every 10; the third skill hits all the time
        def groups(main, orb):
            return {'groups': [{'CombinedDPS': main, 'Speed': 2, 'ManaPerSecondCost': 40, 'ManaRegenRecovery': 30},
                               {'CombinedDPS': orb, 'Speed': 1, 'ManaPerSecondCost': 80, 'Duration': 8}]}
        r = dict(groups(100, 60), scenes=[groups(100, 60), groups(50, 30), groups(200, 120)],
                 model={'share': [1, 0.5, 0.25], 'dps': 2, 'config': uptime.CONFIG,
                        'upkeep': [{'name': 'Weakness', 'group': 3, 'curse': True}]},
                 ailments=[{'HitRate': 2, 'ShockChance': 0}, {'HitRate': 1, 'ShockChance': 100}, {'HitRate': 4}],
                 upkeep=[{'Duration': 10, 'Cooldown': 8, 'CastRate': 2, 'ManaCost': 40}])
        rates = uptime.hit_rates(r, O.cycle(r))
        for got, want in zip(rates, (2 * 0.75 * 0.95, 6 / 4 * 0.5 * 0.95, 1.0)):
            self.assertAlmostEqual(got, want)       # the upkeep takes nothing from the third skill
        # the orb's bolts always shock and come more than once in 4 s: always freshly shocked
        self.assertAlmostEqual(O.value(r, 'orb'), (100 * 3 + 6 * 60) / 4 * 0.95)
        self.assertAlmostEqual(O.net(r, 'orb'), 30 - 0.95 * (40 * 3 + 80) / 4 - 4)

    def test_how_long_a_shock_and_a_freeze_last(self):
        self.assertGreater(uptime.shares(uptime_answer(ShockDuration=16), None)['shocked'],
                           uptime.shares(uptime_answer(), None)['shocked'])
        self.assertGreater(uptime.shares(uptime_answer(freeze=2, FreezeDurationMod=1.5), None)['frozen'],
                           uptime.shares(uptime_answer(freeze=2), None)['frozen'])

    def test_same_sees_every_part_of_an_answer(self):
        base = self.kept(duration=6)
        base['extra'] = {'ChaosMaximumHitTaken': 900}
        def changed(path, v):
            r = copy.deepcopy(base)
            at = r
            for k in path[:-1]:
                at = at[k]
            at[path[-1]] = v
            return r
        self.assertTrue(O.same(base, copy.deepcopy(base)))
        for path in (('scenes', 1, 'groups', 0, 'CombinedDPS'), ('without', 'groups', 0, 'CombinedDPS'),
                     ('extra', 'ChaosMaximumHitTaken'), ('groups', 0, 'LifeRegenRecovery'),
                     ('groups', 0, 'LifePerSecondCost'), ('groups', 0, 'ReqInt'), ('ailments', 0, 'CritChance')):
            self.assertFalse(O.same(base, changed(path, 7)), path)

    def test_a_storm_that_ends_before_its_cooldown_is_refused(self):
        r = self.kept(storm=2)
        r['upkeep'][1]['Cooldown'] = 3
        with self.assertRaises(ValueError):
            O.value(r)

    def test_the_search_asks_for_what_the_objective_reads(self):
        asked = []

        class Pool(FakePool):
            def map(self, items):
                asked.extend(q for _, q in items)
                out = super().map(items)
                for r in out:
                    r.update(extra={'ChaosMaximumHitTaken': 900}, model=model.request()['model'],
                             ailments=[{'HitRate': 1, 'ShockChance': 100}],
                             scenes=[{'groups': r['groups']} for _ in uptime.SCENES])
                return out
        model = uptime.Model({'skills': {'Spark': 1}}, [1], {1: 'Spark'})
        lim = O.Limits.from_dict(dict(O.Limits(LIMITS_BASE).as_dict(), floors={'ChaosMaximumHitTaken': 800}))
        search.Search(Pool({1: 0, 2: 0}, {}), T.Tree(SEARCH_NODES, 1), {1: 0, 2: 0}, {}, [1], 'sum', 1.0, 10, 3,
                      {'shared': 9}, log=lambda *_: None, limits=lim, model=model)
        self.assertTrue(asked)
        for q in asked:
            self.assertEqual((q['extra'], q['scenes'], q['ailments'], q['config'][uptime.SPELLS_CAST]),
                             (['ChaosMaximumHitTaken'], list(uptime.SCENES), [1], 1))

    def test_faster_freezing_is_worth_something(self):
        # what the build's config cannot see: a node that only adds buildup (Inescapable Cold)
        self.assertGreater(O.value(uptime_answer(freeze=1.4)), O.value(uptime_answer(freeze=1.0)))
        self.assertFalse(O.same(uptime_answer(freeze=1.4), uptime_answer(freeze=1.0)))
        self.assertTrue(O.same(uptime_answer(), uptime_answer()))

    def test_hits_of_the_orb_cycle(self):
        r = uptime_answer()
        r['ailments'] = [{'HitRate': 4, 'HitChance': 100}, {'HitRate': 1, 'HitChance': 50},
                         {'HitRate': 5, 'HitChance': 100}]
        r['model'] = {'share': [1, 1, 0.25], 'dps': 2}
        # 3 orbs, 1 s casting orbs, 3 s of the main skill, 6 bolts per orb
        self.assertEqual(uptime.hit_rates(r, (3, 1, 3, 6)), [3, 18 / 4 * 0.5, 1.25])

    def test_a_model_names_every_dps_skill(self):
        names = {1: 'Spark', 2: 'Orb of Storms', 5: 'Firestorm'}
        m = uptime.Model({'skills': {'Spark': 1, 'Orb of Storms': 1, 'Firestorm': 0.25}}, [2, 1], names)
        self.assertEqual((m.groups, m.share, m.dps), ([2, 1, 5], [1, 1, 0.25], 2))
        ask = m.request()
        self.assertEqual(len(ask['scenes']), 3)
        self.assertTrue(ask['config'][uptime.SHOCKED] and not ask['config'][uptime.FROZEN])
        self.assertEqual(ask['config'][uptime.SPELLS_CAST], 3)          # each skill of the model, cast within 8 s
        for bad in ({'skills': {'Spark': 1}}, {'skills': {'Spark': 1, 'Orb of Storms': 1, 'Comet': 1}},
                    {'skills': {'Spark': 1, 'Orb of Storms': 1}, 'config': {uptime.SHOCKED: True}},
                    {'skills': {'Spark': 1, 'Orb of Storms': 1}, 'skill': 1}, {}):
            with self.assertRaises(ValueError):
                uptime.Model(bad, [1, 2], names)

    def test_check_names_what_the_tree_does_not_do(self):
        both = uptime_answer(ChillChanceOnHit=100, IgniteChancePerHit=100, CritChance=30)
        self.assertEqual(uptime.check(both, None), [])
        self.assertEqual(uptime.check(uptime_answer(ChillChanceOnHit=100, CritChance=30), None),
                         ['ignited recently 0% of the time, taken as always'])
        rare = uptime_answer(ChillChanceOnHit=100, IgniteChancePerHit=100, CritChance=5)     # 8 hits in 4 s
        self.assertEqual(uptime.check(rare, None), ['crit recently 34% of the time, taken as always'])
        both['model']['config'] = {k: v for k, v in uptime.CONFIG.items() if k != 'conditionCritRecently'}
        self.assertEqual(uptime.check(both, None), [])              # 8 hits at 30% in 4 s: it holds anyway
        rare['model']['config'] = both['model']['config']
        self.assertEqual(uptime.check(rare, None), ["crit recently 34% of the time, left to the build's config"])
        both['model']['config'] = dict(uptime.CONFIG, conditionEnemyChilled=False)
        self.assertEqual(uptime.check(both, None), ['chilled 100% of the time, taken as never'])

    def test_a_skill_that_hits_less_often_than_that(self):
        # one hit every 6 s that always chills: within the last 4 s two times in three, within 8 s always
        self.assertAlmostEqual(uptime.seen_within([1 / 6], [100], [4]), 2 / 3)
        self.assertEqual(uptime.seen_within([1 / 6], [100], [8]), 1)
        self.assertAlmostEqual(uptime.seen_within([1 / 6, 2], [100, 5], [4, 4]), 1 - 1 / 3 * 0.95 ** 8)
        self.assertEqual(uptime.seen_within([0, 3], [100, 0], [4, 4]), 0)


class Coverage(unittest.TestCase):
    def verdict(self, dps=0, **fields):
        base = dict(LIMITS_BASE['groups'][0], CombinedDPS=1000, StunThreshold=500)
        w = dict(base, CombinedDPS=1000 - dps)
        for k, v in fields.items():
            w[k] = w.get(k, 0) - v
        return coverage.verdict({'groups': [base]}, {'groups': [w]}, 'sum')[0]

    def test_verdicts(self):
        self.assertEqual(self.verdict(dps=5), 'scored')
        self.assertEqual(self.verdict(FireResist=10), 'scored')
        self.assertEqual(self.verdict(ReqInt=-5), 'scored')         # having it lowers a requirement
        self.assertEqual(self.verdict(dps=-5), 'worse')
        self.assertEqual(self.verdict(dps=-5, FireResist=10), 'scored')     # a cost and a benefit: seen
        self.assertEqual(self.verdict(ChaosResist=10), 'read')
        self.assertEqual(self.verdict(), 'blind')

    def test_a_pin_leaves_the_list_only_when_it_is_scored(self):
        got = {1: ('scored', 1, {}), 2: ('read', 0, {}), 3: ('blind', 0, {}), 4: ('blind', 0, {})}
        self.assertEqual(coverage.pins({1, 2, 3, 9}, got), [2, 3])


class GivenUp(unittest.TestCase):
    def test_a_row_shows_what_differs(self):
        fields = (('Life', 'life'), ('ChaosMaximumHitTaken', 'largest chaos hit'), ('ChainMax', 'chains'))
        rs = givenup.rows([{'Life': 1, 'ChaosMaximumHitTaken': 1e6},
                           {'Life': 1441, 'ChaosMaximumHitTaken': 1925}], fields)
        self.assertEqual([r[0] for r in rs], ['life', 'largest chaos hit'])     # nobody has chains
        text = '\n'.join(givenup.table(['guide', 'tree'], [('character', rs), ('Spark', [])]))
        self.assertIn('immune', text)
        self.assertNotIn('Spark', text)

    def test_columns_of_files_with_like_names(self):
        names, legend = givenup.labels(['x/guide.xml', 'x/new_p8_bare_ilpsf.xml', 'x/old_p8_bare_ilpsf.xml'])
        self.assertEqual(len(set(names)), 3)
        self.assertTrue(legend[2].endswith('old_p8_bare_ilpsf.xml'))

    def test_what_counts_as_a_difference(self):
        self.assertFalse(givenup.differs([1.5, 1.5, 1.501]))
        self.assertTrue(givenup.differs([1.5, 1.5, 1.6]))
        self.assertTrue(givenup.differs([2, None]))


class ConfigInputs(unittest.TestCase):
    def test_a_number_is_written_as_one(self):
        xml = '<Config activeConfigSet="1"><ConfigSet id="1"><Input number="2" name="spells"/></ConfigSet></Config>'
        got = buildxml.set_config(xml, {'spells': 4, 'shocked': True, 'chilled': False})
        self.assertEqual(got.count('name="spells"'), 1)
        self.assertIn('<Input number="4" name="spells"/>', got)
        self.assertIn('<Input boolean="true" name="shocked"/>', got)
        self.assertNotIn('chilled', got)

    def test_conditions_the_model_leaves_alone_are_listed(self):
        xml = ('<Config activeConfigSet="2"><ConfigSet id="1"><Input boolean="true" name="other"/></ConfigSet>'
               '<ConfigSet id="2"><Input boolean="true" name="conditionInfusionConsumedRecently"/>'
               '<Input boolean="true" name="conditionEnemyChilled"/><Input boolean="true" name="conditionEnemyShocked"/>'
               '<Input boolean="false" name="off"/><Input number="4" name="n"/></ConfigSet></Config>')
        on = buildxml.ticked(xml)
        self.assertEqual(on, ['conditionEnemyChilled', 'conditionEnemyShocked', 'conditionInfusionConsumedRecently'])
        self.assertEqual(uptime.unmodelled(on, uptime.CONFIG), ['conditionInfusionConsumedRecently'])


try:
    import scipy  # noqa: F401
    HAVE_SCIPY = True
except ImportError:
    HAVE_SCIPY = False


class FakePool:
    """Evaluates a tree as the sum of its nodes' values, the way the worker would answer (differences from the base);
    TotalEHP is 100 plus the nodes' ehp."""
    def __init__(self, base, values, ehp=None):
        self.base, self.values, self.ehp = base, values, ehp or {}

    def map(self, items):
        out = []
        for _, q in items:
            alloc = {i for i in self.base if i not in q['remove']} | {a[0] for a in q['add']}
            out.append({'groups': [{'CombinedDPS': sum(self.values.get(i, 0) for i in alloc),
                                    'TotalEHP': 100 + sum(self.ehp.get(i, 0) for i in alloc)}]})
        return out


class CondPool(FakePool):
    """FakePool where some nodes are worth something only with another node: cond {node: (needs, value)}."""
    def __init__(self, base, values, cond):
        super().__init__(base, values)
        self.cond = cond
        self.calls = 0

    def map(self, items):
        out = super().map(items)
        self.calls += len(items)
        for (_, q), r in zip(items, out):
            alloc = {i for i in self.base if i not in q['remove']} | {a[0] for a in q['add']}
            r['groups'][0]['CombinedDPS'] += sum(v for i, (need, v) in self.cond.items() if i in alloc and need in alloc)
        return out


class SkipZero(unittest.TestCase):
    def setUp(self):
        # S1 - a2 - b3 - c4 / a2 - d5 - e6 - f7; f7 is worth 3 only with c4 (a conditional notable)
        self.t = T.Tree(SEARCH_NODES, 1)
        self.base = {1: 0, 2: 0}
        self.pool = CondPool(self.base, {4: 1, 6: 5}, {7: (4, 3)})
        self.s = search2.Search2(self.pool, self.t, self.base, {}, [], 'sum', 1.0, 10, 3, {'shared': 9},
                                 log=lambda *_: None, restarts=0, skip_zero=True)

    def test_a_key_measured_nothing_is_checked_with_the_others_and_alone_once_it_changes(self):
        s = self.s
        cur = s.evaluate([(self.base, {})])[0]
        s.refresh(self.base, {}, cur, full=True)
        f7 = s.add_key(7, 0)
        self.assertIn(f7, s.zero_keys)                  # nothing without c4
        self.assertIn(s.add_key(3, 0), s.zero_keys)     # travel
        # at the same tree (the other states cached): the zero keys go in one evaluation, and stay nothing
        n = self.pool.calls
        s.refresh(self.base, {}, cur, full=True)
        self.assertEqual(self.pool.calls - n, 1)
        self.assertEqual(s.addv[f7], (0.0, s.zero_vec))
        # with c4 on the tree, f7 is worth 3: its group changes, it is split down to f7 alone, measured there
        a = {1: 0, 2: 0, 3: 0, 4: 0}
        cur = s.evaluate([(a, {})])[0]
        s.refresh(a, {}, cur, full=True)
        self.assertEqual(s.addv[f7][0], 3)
        self.assertNotIn(f7, s.zero_keys)
        self.assertEqual(s.addv[s.add_key(5, 0)][0], 0)


#   S1 - a2 - b3 - c4 (notable, 1)          a2 - d5 - e6 (notable, 5) - f7 (notable, 2)
#   b3 and d5 are the same kind of node (same modKey)
SEARCH_NODES = [
    node(1, 'ClassStart', [2]), node(2, linked=[1, 3, 5], mk='a'), node(3, linked=[2, 4], mk='travel'),
    node(4, 'Notable', [3], mk='c'), node(5, linked=[2, 6], mk='travel'), node(6, 'Notable', [5, 7], mk='e'),
    node(7, 'Notable', [6], mk='f'),
]
SEARCH_VALUES = {4: 1, 6: 5, 7: 2}


class FromStart(unittest.TestCase):
    def test_only_the_pins_and_their_shortest_paths_stay(self):
        t = T.Tree(SEARCH_NODES, 1)
        full = {i: 0 for i in range(1, 8)}
        self.assertEqual(T.from_start(t, full, {}, {7}, 'Intelligence'), ({1: 0, 2: 0, 5: 0, 6: 0, 7: 0}, {}, []))
        self.assertEqual(sorted(T.from_start(t, full, {}, {4, 7}, 'Intelligence')[0]), [1, 2, 3, 4, 5, 6, 7])
        # nothing pinned: the class start alone
        self.assertEqual(T.from_start(t, full, {}, set(), 'Intelligence')[0], {1: 0})

    def test_a_pin_the_search_cannot_add_is_still_joined(self):
        nodes = [dict(n, unknown=True) if n['id'] == 7 else n for n in SEARCH_NODES]
        t = T.Tree(nodes, 1)
        self.assertFalse(t.addable(7))
        self.assertEqual(sorted(T.from_start(t, {i: 0 for i in range(1, 8)}, {}, {7}, 'x')[0]), [1, 2, 5, 6, 7])
        # but a path does not pass through one
        nodes = [dict(n, unknown=True) if n['id'] == 6 else n for n in SEARCH_NODES]
        alloc, _, left = T.from_start(T.Tree(nodes, 1), {i: 0 for i in range(1, 8)}, {}, {7}, 'x')
        self.assertEqual((alloc, left), ({1: 0}, [7]))

    def test_weapon_set_pins(self):
        t = T.Tree(SEARCH_NODES, 1)
        # f7 in weapon set 1: its path is shared, f7 keeps its mode
        self.assertEqual(T.from_start(t, {1: 0, 2: 0, 5: 0, 6: 0, 7: 1}, {}, {7}, 'x')[0],
                         {1: 0, 2: 0, 5: 0, 6: 0, 7: 1})
        # e6 and f7 both pins of weapon set 1: f7 hangs on e6 in that set, no shared node after a set's node
        self.assertEqual(T.from_start(t, {1: 0, 2: 0, 5: 0, 6: 1, 7: 1}, {}, {6, 7}, 'x')[0],
                         {1: 0, 2: 0, 5: 0, 6: 1, 7: 1})
        # a shared pin behind a weapon-set pin: the set's pin is not passed (it would become shared), so f7 is left
        alloc, _, left = T.from_start(t, {1: 0, 2: 0, 5: 0, 6: 1, 7: 0}, {}, {6, 7}, 'x')
        self.assertEqual((alloc, left), ({1: 0, 2: 0, 5: 0, 6: 1}, [7]))

    def test_attribute_nodes_on_a_new_path(self):
        nodes = [dict(n, attr=True) if n['id'] in (2, 5) else n for n in SEARCH_NODES]
        t = T.Tree(nodes, 1)
        _, at, _ = T.from_start(t, {1: 0, 2: 0, 5: 0, 6: 0}, {2: 'Strength'}, {6}, 'Intelligence')
        self.assertEqual(at, {2: 'Strength', 5: 'Intelligence'})


class BareStart(unittest.TestCase):
    def test_the_builds_pins_as_a_keep_file_give_the_zero_start(self):
        t = T.Tree(SEARCH_NODES, 1)
        full = {i: 0 for i in range(1, 8)}
        self.assertEqual(T.bare_start(t, full, {}, {7: 0}, 'x'), T.from_start(t, full, {}, {7}, 'x'))
        self.assertEqual(T.bare_start(t, full, {}, {4: 0, 7: 0}, 'x'), T.from_start(t, full, {}, {4, 7}, 'x'))

    def test_no_other_node_of_the_build_is_read(self):
        t = T.Tree(SEARCH_NODES, 1)
        # f7 is not in the build: it is joined all the same, in the keep file's pool
        self.assertEqual(T.bare_start(t, {1: 0}, {}, {7: 1}, 'x'), ({1: 0, 2: 0, 5: 0, 6: 0, 7: 1}, {}, []))
        self.assertEqual(T.bare_start(t, {i: 0 for i in range(1, 8)}, {}, {}, 'x')[0], {1: 0})
        # attribute nodes on the path take the travel attribute, not the build's
        nodes = [dict(n, attr=True) if n['id'] in (2, 5) else n for n in SEARCH_NODES]
        _, at, _ = T.bare_start(T.Tree(nodes, 1), {1: 0, 2: 0, 5: 0, 6: 0}, {2: 'Strength'}, {6: 0}, 'Intelligence')
        self.assertEqual(at, {2: 'Intelligence', 5: 'Intelligence'})

    def test_a_blocked_keystone_and_a_parse_gap_are_joined(self):
        # the build has neither K6 nor e20 (a parse gap); a search built on it has blocked the keystones it lacks
        t = tr()
        t.blocked = {6}
        alloc, _, left = T.bare_start(t, {1: 0, 2: 0, 3: 0, 10: 0, 11: 0, 12: 0}, {}, {6: 0, 20: 0}, 'x')
        self.assertEqual((sorted(alloc), left), ([1, 2, 3, 4, 5, 6, 10, 11, 12, 20], []))
        self.assertEqual(t.blocked, {6})

    def test_the_ascendancy_comes_from_the_build(self):
        alloc, _, left = T.bare_start(tr(), {1: 0, 2: 0, 5: 0, 10: 0, 11: 0, 12: 0}, {}, {4: 0}, 'x')
        self.assertEqual((alloc, left), ({1: 0, 2: 0, 3: 0, 4: 0, 10: 0, 11: 0, 12: 0}, []))


class AttrSplits(unittest.TestCase):
    #   S1 - t2 - t3 - t4 (attribute nodes; t4 offers strength and dexterity only) - n5
    NODES = [node(1, 'ClassStart', [2]), node(2, linked=[1, 3], attr=True), node(3, linked=[2, 4], attr=True),
             node(4, linked=[3, 5], attr=True, options=['Strength', 'Dexterity']), node(5, 'Notable', [4])]

    def test_every_split_once(self):
        t = T.Tree(self.NODES, 1)
        splits = T.attr_splits(t, {i: 0 for i in range(1, 6)}, {4: 'Dexterity'})
        self.assertEqual([s for s, _ in splits], [(0, 0, 2), (0, 1, 1), (0, 2, 0), (1, 0, 1), (1, 1, 0), (2, 0, 0)])
        # strength first, in id order; t4 keeps its own
        self.assertEqual(dict(splits)[(1, 0, 1)], {2: 'Strength', 3: 'Intelligence', 4: 'Dexterity'})

    def test_the_split_the_search_scores_best(self):
        t = T.Tree(self.NODES, 1)

        def srch(per_int, per_short):
            class Lim:
                @staticmethod
                def violation(vec):
                    return max(0.0, vec['ReqStr'] - vec['Str']) / per_short

                @staticmethod
                def broken(r):
                    g = r['groups'][0]
                    return ['Str'] if g['Str'] < g['ReqStr'] else []

            class Srch:
                tr, limits = t, Lim

                @staticmethod
                def evaluate(states):
                    out = []
                    for _, at in states:
                        xs = [at[i] for i in (2, 3)]
                        out.append({'groups': [{'CombinedDPS': 100 + per_int * xs.count('Intelligence'),
                                                'Str': 5 * xs.count('Strength'), 'ReqStr': 5}]})
                    return out

                @staticmethod
                def value(r):
                    return r['groups'][0]['CombinedDPS']
            return Srch

        alloc = {i: 0 for i in range(1, 6)}
        start = {2: 'Intelligence', 3: 'Intelligence', 4: 'Dexterity'}
        # all intelligence is worth most and is short of strength: one strength node is the best score
        split, at, before, after = suite.pick_split(srch(10, 5), alloc, start, 'sum')
        self.assertEqual((split, at[2], at[3]), ((1, 0, 1), 'Strength', 'Intelligence'))
        self.assertEqual((before, after), (120 - 2 * 120 * 1, 110))
        # a shortfall the score would pay for (160 - 2 * 160 * 5 / 100 > 130): the requirement still comes first
        split, _, before, after = suite.pick_split(srch(30, 100), alloc, start, 'sum')
        self.assertEqual((split, before > after), ((1, 0, 1), True))


class KeepFile(unittest.TestCase):
    def test_reads_back(self):
        t = tr()
        k = K.from_dict({'_note': 'x', 'keep': [{'id': 4, 'name': 'n4'}, {'id': 6, 'pool': 'shared'},
                                                {'id': 8, 'pool': 'ws2'}]}, t)
        self.assertEqual(k, {4: 0, 6: 0, 8: 2})
        self.assertEqual(K.from_dict(json.loads(K.text(K.to_dict(k, t))), t), k)
        self.assertEqual(K.keystones(k, t), {6})

    def test_a_wrong_file_is_refused(self):
        t = tr()
        for d in ({'keep': [{'id': 6, 'pool': 'ws1'}]},               # a keystone is always shared
                  {'keep': [{'id': 7}]},                               # an attribute node
                  {'keep': [{'id': 11}]},                              # ascendancy: the build file gives it
                  {'keep': [{'id': 1}]},                               # the class start
                  {'keep': [{'id': 4}, {'id': 4}]},                    # twice
                  {'keep': [{'id': 4, 'name': 'n5'}]},                 # not its name
                  {'keep': [{'id': 99}]},                              # not on the tree
                  {'keep': [{'id': 4, 'pool': 'ws4'}]},
                  {'keep': [{'id': 4, 'mode': 0}]},                    # a misspelt field
                  {'keep': [], 'pins': []},
                  {}):
            with self.assertRaises(ValueError, msg=d):
                K.from_dict(d, t)

    def test_from_pins(self):
        alloc = {1: 0, 2: 0, 3: 0, 4: 1, 7: 0, 10: 0, 11: 0}
        self.assertEqual(K.from_pins(tr(), alloc, {1, 4, 7, 11, 8}), ({4: 1}, [1, 7, 11]))


class DefaultLimits(unittest.TestCase):
    def test_defaults_without_a_build(self):
        lim = O.Limits.from_dict(json.loads(LF.text(LF.defaults('orb', 3000))), 'orb')
        self.assertEqual((lim.ehp, lim.spirit), (3000, 0))
        self.assertEqual(set(lim.res.values()), {75})
        self.assertEqual(set(lim.short.values()), {0})
        self.assertEqual(set(lim.sustain.values()), {0})

    def test_the_default_command_writes_a_file(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, 'limits.json')
            self.assertEqual(LF.main(['default', '--ehp', '2500', '--objective', 'sum', '--out', out]), 0)
            self.assertEqual(O.Limits.load(out, 'sum').ehp, 2500)


class SuiteSearchArgs(unittest.TestCase):
    def test_pins_reach_the_search(self):
        import argparse
        t = T.Tree(SEARCH_NODES, 1)
        base = {1: 0, 2: 0, 3: 0, 4: 0}
        ctx = {'pool': FakePool(base, SEARCH_VALUES), 'tr': t, 'alloc': base, 'attrs': {}, 'groups': [],
               'objective': 'sum', 'budget': 10, 'pool_limits': {'shared': 3}}
        a = argparse.Namespace(search2_restarts=None, restarts=0)
        _, alloc, _ = suite.run_search2(ctx, None, 1, a)
        self.assertEqual(sorted(alloc), [1, 2, 5, 6])
        # c4 kept: the search cannot give its branch back for the better one
        _, alloc, _ = suite.run_search2(dict(ctx, search_kw={'pins': ({4}, set())}), None, 1, a)
        self.assertEqual(sorted(alloc), [1, 2, 3, 4])

    @unittest.skipUnless(HAVE_SCIPY, 'scipy not installed')
    def test_a_kept_node_outside_the_build_stays(self):
        # g8: a parse gap worth nothing, not in the build: the bare start has it and every method keeps it
        import argparse
        t = T.Tree(SEARCH_NODES + [node(8, 'Notable', [3], unknown=True)], 1)
        base = {1: 0, 2: 0, 3: 0, 4: 0}
        lim = O.Limits({'groups': [{'TotalEHP': 100}]})
        ctx = {'pool': FakePool(base, SEARCH_VALUES), 'tr': t, 'alloc': base, 'attrs': {}, 'groups': [],
               'objective': 'sum', 'budget': 10, 'pool_limits': {'shared': 3},
               'search_kw': {'pins': ({8}, set()), 'keystones': set(), 'limits': lim}}
        start = ({1: 0, 2: 0, 3: 0, 8: 0}, {})
        a = argparse.Namespace(search2_restarts=None, restarts=1, plan_step=2, plan_radius=3, plan_solutions=4,
                               forks=2)
        for m in ('search2', 'ilpsf'):
            s, alloc, _ = suite.METHODS[m](ctx, start, 1, a)
            self.assertIn(8, alloc, m)
            self.assertTrue(8 in s.pinned and s.limits is lim, m)
            self.assertEqual(suite.bare_problems(t, {8: 0}, s, alloc, lim), [], m)

    @unittest.skipUnless(HAVE_SCIPY, 'scipy not installed')
    def test_an_empty_keep_file_pins_nothing_and_takes_no_keystone(self):
        # K8 behind b3: a keystone worth more than anything, in the build but not in the (empty) keep file. A search
        # that took the empty set for "not given" would keep the build's keystones and pin K8.
        import argparse
        t = T.Tree(SEARCH_NODES + [node(8, 'Keystone', [3])], 1)
        base = {1: 0, 2: 0, 3: 0, 8: 0}
        lim = O.Limits({'groups': [{'TotalEHP': 100}]})
        keep = K.from_dict({'keep': []}, t)
        self.assertEqual((keep, K.keystones(keep, t)), ({}, set()))
        ctx = {'pool': FakePool(base, {**SEARCH_VALUES, 8: 100}), 'tr': t, 'alloc': base,
               'attrs': {}, 'groups': [], 'objective': 'sum', 'budget': 10, 'pool_limits': {'shared': 3},
               'search_kw': {'pins': (set(keep), set()), 'keystones': K.keystones(keep, t), 'limits': lim}}
        start = T.bare_start(t, base, {}, keep, 'x')[:2]
        self.assertEqual(start, ({1: 0}, {}))
        a = argparse.Namespace(search2_restarts=None, restarts=1, plan_step=2, plan_radius=3, plan_solutions=4,
                               forks=2)
        for m in ('search2', 'ilpsf'):
            s, alloc, _ = suite.METHODS[m](ctx, start, 1, a)
            self.assertEqual((s.pinned, t.blocked), (set(), {8}), m)
            self.assertNotIn(8, alloc, m)
            self.assertEqual(suite.bare_problems(t, keep, s, alloc, lim), [], m)
        # what a subset test would let through: a pin or a keystone the keep file does not list, other limits
        s.pinned = {4}
        self.assertEqual(len(suite.bare_problems(t, keep, s, {**alloc, 8: 0},
                                             O.Limits({'groups': [{'TotalEHP': 1}]}))), 3)


class Nomination(unittest.TestCase):
    def row(self, i, typ='Notable', main=('Lightning',), value=0.0, gap=False, dist=3):
        return {'id': i, 'name': 'n%d' % i, 'type': typ, 'main': list(main), 'other': [], 'value': value, 'ehp': 0.0,
                'unknown': False, 'extra': gap, 'dist': dist, 'pinned': False}

    def test_order_and_reasons(self):
        rows = [self.row(1), self.row(2, gap=True), self.row(3, 'Keystone', value=5.0), self.row(4, value=3.0),
                self.row(5, main=()), self.row(6, main=('Spell',)), self.row(7, 'Normal')]
        gained = lambda r: r['value'] > 0.05  # noqa: E731
        got = [(r['id'], why) for r, why in mechanics.nominate(rows, gained)]
        # a gain (4), no mechanic (5) and a small node PoB parses in full (7) are not nominated; specific first
        self.assertEqual(got, [(2, 'gap'), (3, 'keystone'), (1, 'zero'), (6, 'zero')])

    def test_parse_gaps_in_reach(self):
        # e20 (a parse gap) hangs on c4: paths_from leaves it out; e8 is behind the keystone, which no path goes through
        t = tr()
        dist = {i: len(p) for i, p in t.paths_from({1: 0}, 0, 10).items()}
        self.assertNotIn(20, dist)
        self.assertEqual(mechanics.gap_reach(t, {1: 0}, dist, 10), {20: 4})
        self.assertEqual(mechanics.gap_reach(t, {1: 0}, dist, 3), {})

    def test_pins_missed(self):
        t = tr()
        rows = {4: self.row(4, value=3.0), 8: self.row(8, main=())}
        missed = mechanics.pins_missed(t, {1, 4, 8, 3, 12, 20}, rows, {20}, {4: 2, 8: 3, 3: 1})
        self.assertEqual([(i, r.split(':')[0].split(' ')[0]) for i, _, _, r in missed],
                         [(3, 'not'), (4, 'PoB'), (8, 'names')])


class Searches(unittest.TestCase):
    def run_search(self, cls, start=None, **kw):
        t = T.Tree(SEARCH_NODES, 1)
        base = {1: 0, 2: 0, 3: 0, 4: 0}
        s = cls(FakePool(base, SEARCH_VALUES), t, base, {}, [], 'sum', 1.0, 10, 4, {'shared': 3},
                log=lambda *_: None, start=start, **kw)
        return s, s.run()

    def test_v1_moves_to_the_better_branch(self):
        _, (alloc, _, _) = self.run_search(search.Search)
        self.assertEqual(sorted(alloc), [1, 2, 5, 6])

    def test_v2_moves_to_the_better_branch(self):
        s, (alloc, _, steps) = self.run_search(search2.Search2)
        self.assertEqual(sorted(alloc), [1, 2, 5, 6])
        # one evaluation per modKey: b3 and d5 share one
        self.assertEqual(len([k for k in s.addv if k[0] == 'travel']), 1)

    def test_start_differs_from_base(self):
        # starting on the better branch with a point spare (f7 is in reach), the edit budget counts from the start
        start = ({1: 0, 2: 0, 5: 0}, {})
        s, (alloc, _, _) = self.run_search(search2.Search2, start=start, budget_from=start)
        self.assertEqual(sorted(alloc), [1, 2, 5, 6])
        self.assertEqual(s.edits(alloc, {}), 0)


#   S1 - a2 - t3 - t4 - p5 (notable of weapon set 1, no value: a pin)
#         \- n6 (notable, value 5, shared only: marked as a socket)
REPOOL_NODES = [node(1, 'ClassStart', [2]), node(2, linked=[1, 3, 6], mk='a'), node(3, linked=[2, 4], mk='t'),
                node(4, linked=[3, 5], mk='t'), node(5, 'Notable', [4], mk='p'),
                node(6, 'Notable', [2], mk='n', socket=True)]


class Repool(unittest.TestCase):
    def run_search(self, **kw):
        # the shared pool is full (a2, t3, t4) and nothing in it can go: t3 and t4 lead to the pin
        t = T.Tree(REPOOL_NODES, 1)
        base = {1: 0, 2: 0, 3: 0, 4: 0, 5: 1}
        s = search2.Search2(FakePool(base, {2: 1, 6: 5}), t, base, {}, [], 'sum', 1.0, 10, 4,
                            {'shared': 3, 'ws1': 3}, log=lambda *_: None, restarts=0, **kw)
        return s, s.run()

    def test_off_by_default(self):
        s, (alloc, _, _) = self.run_search()
        self.assertEqual(alloc, {1: 0, 2: 0, 3: 0, 4: 0, 5: 1})
        self.assertEqual(s.repv, {})

    def test_a_chain_to_a_weapon_set_pays_for_a_shared_path(self):
        s, (alloc, _, steps) = self.run_search(repool=True)
        self.assertEqual(alloc, {1: 0, 2: 0, 3: 0, 4: 1, 5: 1, 6: 0})
        self.assertEqual([st.get('repool') for st in steps], [[4]])


#   S1 - a2 - x3 - x4 - c5 - n6 (notable, value 5, pinned)
#         \- d7 - d8 -/          (d7, d8: value 3 each; x3, x4, c5: none)
BRIDGE_NODES = [node(1, 'ClassStart', [2]), node(2, linked=[1, 3, 7], mk='a'), node(3, linked=[2, 4], mk='x'),
                node(4, linked=[3, 5], mk='x'), node(5, linked=[4, 6, 8], mk='c'), node(6, 'Notable', [5], mk='n'),
                node(7, linked=[2, 8], mk='d'), node(8, linked=[7, 5], mk='d')]


class Bridges(unittest.TestCase):
    def test_bridges(self):
        t = T.Tree(BRIDGE_NODES, 1)
        alloc = {1: 0, 2: 0, 3: 0, 4: 0, 5: 0, 6: 0}
        # each bridge once, from its lower end
        self.assertEqual([(u, tuple(p), w) for u, p, w in t.bridges(alloc, 4)], [(2, (7, 8), 5)])
        self.assertEqual(t.bridges(alloc, 1), [])
        # a node of a weapon set at the far end: not a shared bridge
        self.assertEqual(t.bridges({1: 0, 2: 0, 3: 0, 4: 0, 5: 1, 6: 1}, 4), [])

    def test_runs_on_the_cycle(self):
        t = T.Tree(BRIDGE_NODES, 1)
        alloc = {1: 0, 2: 0, 3: 0, 4: 0, 5: 0, 6: 0}
        self.assertEqual(t.cycle_runs(alloc, 2, 5), [[3, 4]])
        self.assertEqual(t.cycle_runs(alloc, 2, 5, keep={3}), [[4]])
        # a branch on x4: it stays, so x4 does too
        nodes = BRIDGE_NODES + [node(9, linked=[4])]
        nodes[3] = node(4, linked=[3, 5, 9], mk='x')
        self.assertEqual(T.Tree(nodes, 1).cycle_runs({**alloc, 9: 0}, 2, 5), [[3]])

    def run_search(self, **kw):
        # the shared pool is full and nothing can go: x3, x4 and c5 lead to the pinned n6
        t = T.Tree(BRIDGE_NODES, 1)
        base = {1: 0, 2: 0, 3: 0, 4: 0, 5: 0, 6: 0}
        s = search2.Search2(FakePool(base, {2: 1, 6: 5, 7: 3, 8: 3}), t, base, {}, [], 'sum', 1.0, 10, 4,
                            {'shared': 5}, log=lambda *_: None, restarts=0, pins=({6}, set()), **kw)
        return s.run()

    def test_off_by_default(self):
        self.assertEqual(sorted(self.run_search()[0]), [1, 2, 3, 4, 5, 6])

    def test_the_route_changes(self):
        alloc, _, steps = self.run_search(bridge=True)
        self.assertEqual(sorted(alloc), [1, 2, 5, 6, 7, 8])
        self.assertEqual([st.get('bridge') for st in steps], [[3, 4]])


#   S1 - a2 - x3 - x4 - x9 - c5 - n6 (notable, value 5, pinned)
#         |\- d7 - d8 ------/          (d7, d8, x3, x4, x9, c5: no value)
#         \-- e10 (notable, value 4)
KICK_NODES = [node(1, 'ClassStart', [2]), node(2, linked=[1, 3, 7, 10], mk='a'), node(3, linked=[2, 4], mk='x'),
              node(4, linked=[3, 9], mk='x'), node(9, linked=[4, 5], mk='x'), node(5, linked=[9, 6, 8], mk='c'),
              node(6, 'Notable', [5], mk='n'), node(7, linked=[2, 8], mk='d'), node(8, linked=[7, 5], mk='d'),
              node(10, 'Notable', [2], mk='e')]


class Kicks(unittest.TestCase):
    def test_kicks(self):
        t = T.Tree(KICK_NODES, 1)
        alloc = {1: 0, 2: 0, 3: 0, 4: 0, 9: 0, 5: 0, 6: 0}
        # the bridge d7-d8 frees a point: the run x3 x4 x9 goes (both ways of choosing what goes give the same)
        self.assertEqual(t.kicks(alloc, 4, keep={6}), [([7, 8], [3, 4, 9])])
        # a bridge that frees nothing is not a kick
        self.assertEqual(T.Tree(BRIDGE_NODES, 1).kicks({1: 0, 2: 0, 3: 0, 4: 0, 5: 0, 6: 0}, 4, keep={6}), [])
        # x12 between x9 and c5 holds a branch b11: the run stops before it; the second way takes x12 and b11 too
        nodes = [n for n in KICK_NODES if n['id'] not in (9, 5)] + [
            node(9, linked=[4, 12], mk='x'), node(12, linked=[9, 5, 11], mk='x'), node(11, linked=[12], mk='b'),
            node(5, linked=[12, 6, 8], mk='c')]
        t = T.Tree(nodes, 1)
        alloc = {1: 0, 2: 0, 3: 0, 4: 0, 9: 0, 12: 0, 11: 0, 5: 0, 6: 0}
        self.assertEqual(t.kicks(alloc, 4, keep={6}), [([7, 8], [3, 4, 9]), ([7, 8], [3, 4, 9, 11, 12])])
        # b11 kept: the second way can only take the run
        self.assertEqual(t.kicks(alloc, 4, keep={6, 11}), [([7, 8], [3, 4, 9])])

    def run_search(self, nodes=KICK_NODES, values=None, **kw):
        # the shared pool is full; nothing can go but by changing the route, which alone gains nothing (no grow move)
        base = {1: 0, 2: 0, 3: 0, 4: 0, 9: 0, 5: 0, 6: 0}
        s = search2.Search2(FakePool(base, values or {2: 1, 6: 5, 10: 4}), T.Tree(nodes, 1), base, {}, [], 'sum', 1.0,
                            10, 4, {'shared': 6}, log=lambda *_: None, restarts=1, pins=({6}, set()), **kw)
        return s.run()

    def test_off_by_default(self):
        self.assertEqual(sorted(self.run_search()[0]), [1, 2, 3, 4, 5, 6, 9])

    def test_a_restart_kicks_the_route(self):
        alloc, _, steps = self.run_search(bridge=True)
        self.assertEqual(sorted(alloc), [1, 2, 5, 6, 7, 8, 10])
        self.assertEqual([st.get('kick') for st in steps if st['move'] == 'restart'], [1])

    def test_every_kick_is_tried(self):
        # a second way round, f13 alone, frees two points, and g15 (value 3) hangs on it; once the route is d7-d8
        # nothing leads there (the bridge to f13 gains nothing at the time), so only trying both kicks finds it
        nodes = [n for n in KICK_NODES if n['id'] not in (2, 5)] + [
            node(2, linked=[1, 3, 7, 10, 13], mk='a'), node(5, linked=[9, 6, 8, 13], mk='c'),
            node(13, linked=[2, 5, 15], mk='f'), node(15, 'Notable', [13], mk='g')]
        alloc, _, steps = self.run_search(nodes, {2: 1, 6: 5, 10: 4, 15: 3}, bridge=True)
        self.assertEqual(sorted(alloc), [1, 2, 5, 6, 10, 13, 15])
        self.assertEqual([st.get('kick') for st in steps if st['move'] == 'restart'], [2])

    def test_kicks_in_threads_give_the_same_trees(self):
        nodes = [n for n in KICK_NODES if n['id'] not in (2, 5)] + [
            node(2, linked=[1, 3, 7, 10, 13], mk='a'), node(5, linked=[9, 6, 8, 13], mk='c'),
            node(13, linked=[2, 5, 15], mk='f'), node(15, 'Notable', [13], mk='g')]
        base = {1: 0, 2: 0, 3: 0, 4: 0, 9: 0, 5: 0, 6: 0}
        for kw in ({}, {'skip_zero': True}):
            got = []
            for threads in (1, 2):
                s = search2.Search2(FakePool(base, {2: 1, 6: 5, 10: 4, 15: 3}), T.Tree(nodes, 1), base, {}, [], 'sum',
                                    1.0, 10, 4, {'shared': 6}, log=lambda *_: None, restarts=1, pins=({6}, set()),
                                    bridge=True, kick_threads=threads, **kw)
                alloc, attrs, steps = s.run()
                got.append((sorted(alloc.items()), attrs, steps, s.evals if not kw else None))
            with self.subTest(**kw):
                self.assertEqual(got[0], got[1])


class Shakes(unittest.TestCase):
    def run_search(self, **kw):
        s = KickSearch().make(restarts=3, **kw)
        alloc, attrs, steps = s.run()
        return s, (sorted(alloc.items()), attrs, steps, s.evals)

    def test_one_shake_is_the_search_as_it_was(self):
        self.assertEqual(self.run_search()[1], self.run_search(shakes=1, kick_threads=4)[1])

    def test_threads_give_the_same_trees(self):
        for kw in ({}, {'bridge': True, 'strip': True}):
            with self.subTest(**kw):
                self.assertEqual(self.run_search(shakes=4, kick_threads=1, **kw)[1],
                                 self.run_search(shakes=4, kick_threads=4, **kw)[1])

    def test_the_best_one_counts_and_an_allowed_one_first(self):
        s = KickSearch().make(shakes=3)
        start = (dict(s.base_alloc), {}, s.base)
        trees = iter([{1: 0, 2: 0}, dict(s.base_alloc), {1: 0, 2: 0, 3: 0}])
        s.shake = lambda alloc, attrs, k, rng: (next(trees), {})
        s.branch = lambda shared, make=s.branch: self.still(make(shared))
        (alloc, _, _), _ = s.shake_branches(start, [1, 1, 1], 1)
        self.assertEqual(alloc, dict(s.base_alloc))
        s.shake = lambda alloc, attrs, k, rng: None
        self.assertIsNone(s.shake_branches(start, [1, 1, 1], 1))

    @staticmethod
    def still(b):
        b.local = lambda alloc, attrs, cur, steps, tag: (alloc, attrs, cur)
        return b


class Strip(unittest.TestCase):
    def search(self, nodes=SEARCH_NODES, base=None, budget=10, **kw):
        base = base or {i: 0 for i in range(1, 8)}
        return search2.Search2(FakePool(base, SEARCH_VALUES), T.Tree(nodes, 1), base, {}, [], 'sum', 1.0, budget, 4,
                               {'shared': 6}, log=lambda *_: None, pins=({7}, set()), **kw)

    def test_skeleton(self):
        t = T.Tree(SEARCH_NODES, 1)
        full = {i: 0 for i in range(1, 8)}
        self.assertEqual(t.skeleton(full, {}, {7}), ({1: 0, 2: 0, 5: 0, 6: 0, 7: 0}, {}))

    def test_off_by_default(self):
        s = KickSearch().make(bridge=True, restarts=3)
        s.run()
        self.assertNotIn('strip', s.rounds)

    def test_odd_restarts_take_turns(self):
        s = KickSearch().make(bridge=True, strip=True, restarts=3)
        s.run()
        self.assertEqual((s.rounds['kick'], s.rounds['strip']), (1, 1))

    def test_over_the_edit_budget_no_strip(self):
        # the skeleton drops b3 and c4: two edits
        self.assertIsNone(self.search(budget=1, strip=True).strip_line({i: 0 for i in range(1, 8)}, {}, 1))
        self.assertIsNotNone(self.search(budget=2, strip=True).strip_line({i: 0 for i in range(1, 8)}, {}, 1))

    def test_the_line_keeps_its_best(self):
        # the tree grown back from the skeleton is worse (7) than the one after a shake (8): the line returns that one
        s = self.search(strip=True)
        grown = iter([{1: 0, 2: 0, 5: 0, 6: 0, 7: 0}, {i: 0 for i in range(1, 8)}, {1: 0, 2: 0, 3: 0, 5: 0, 6: 0, 7: 0},
                      {1: 0, 2: 0, 5: 0, 6: 0, 7: 0}])
        s.shake = lambda alloc, attrs, k, rng: (alloc, attrs)

        def local(alloc, attrs, cur, steps, tag):
            a = next(grown)
            steps.append({'move': 'grow'})
            return a, {}, s.evaluate([(a, {})])[0]
        s.local = local
        (alloc, _, cur), trail = s.strip_line({i: 0 for i in range(1, 8)}, {}, 1)
        self.assertEqual(sorted(alloc), [1, 2, 3, 4, 5, 6, 7])
        self.assertEqual(len(trail), 2)


class RestartFromABrokenTree(unittest.TestCase):
    """The first tree misses the EHP floor (value 10); the strip line gives an allowed tree of a lower value."""
    def search(self, got):
        s = KickSearch().make(strip=True, restarts=1)
        s.limits.broken = lambda res: res['ok'] is False
        s.value = lambda res: res['v']
        s.strip_line = lambda alloc, attrs, r: (({1: 0}, {}, got), [])
        return s

    def test_an_allowed_tree_takes_over(self):
        broken, allowed = {'ok': False, 'v': 10.0}, {'ok': True, 'v': 8.0}
        best, steps = self.search(allowed).restarts_from(({2: 0}, {}, broken), [], search2.NOT_RUN)
        self.assertIs(best[2], allowed)
        self.assertEqual(len(steps), 1)

    def test_a_broken_one_never_replaces_an_allowed_one(self):
        broken, allowed = {'ok': False, 'v': 10.0}, {'ok': True, 'v': 8.0}
        best, _ = self.search(broken).restarts_from(({2: 0}, {}, allowed), [], search2.NOT_RUN)
        self.assertIs(best[2], allowed)

    def test_of_two_allowed_the_value_decides(self):
        low, high = {'ok': True, 'v': 8.0}, {'ok': True, 'v': 9.0}
        self.assertIs(self.search(high).restarts_from(({2: 0}, {}, low), [], search2.NOT_RUN)[0][2], high)
        self.assertIs(self.search(low).restarts_from(({2: 0}, {}, high), [], search2.NOT_RUN)[0][2], high)


class Forks(unittest.TestCase):
    """forks: the first local search and restart 1's kicks run once, the rest once per seed, the best is kept."""
    def search(self, **kw):
        s = KickSearch().make(bridge=True, strip=True, restarts=4, **kw)
        draws = []
        # every shake records the size it was given and one draw of the generator it was given, and shakes nothing
        s.shake = lambda alloc, attrs, k, rng: draws.append((k, rng.random()))
        return s, s.run(), draws

    def test_off_by_default(self):
        s, _, _ = self.search()
        self.assertIsNone(s.fork_log)
        self.assertEqual(s.rounds['kick'], 1)

    def test_each_branch_is_the_run_with_its_seed(self):
        for kw in ({}, {'skip_zero': True}):
            with self.subTest(**kw):
                self.branches_are_runs(**kw)

    def branches_are_runs(self, **kw):
        alone = {sd: self.search(seed=sd, **kw) for sd in (1, 2, 3)}
        s, (alloc, attrs, steps), draws = self.search(forks=[1, 2, 3], **kw)
        # the generators line up: the branches draw what the runs alone drew after restart 1's kicks
        self.assertEqual(draws, alone[1][2] + alone[2][2] + alone[3][2])
        self.assertEqual([b['seed'] for b in s.fork_log], [1, 2, 3])
        for b in s.fork_log:
            a, (aa, aat, _), _ = alone[b['seed']]
            self.assertEqual(b['final'], a.value(a.evaluate([(aa, aat)])[0]))
            self.assertEqual(b['edits'], a.edits(aa, aat))
        # the first branch starts where a run alone would be after restart 1: same evaluations
        self.assertEqual(s.prefix['evals'] + s.fork_log[0]['evals'], alone[1][0].evals)
        best = max(alone.values(), key=lambda x: x[0].value(x[0].evaluate([x[1][:2]])[0]))
        self.assertEqual(sorted(alloc.items()), sorted(best[1][0].items()))

    def test_the_kicks_run_once(self):
        s, _, _ = self.search(forks=[1, 2, 3])
        # restart 1 kicks (once, before the branches), restart 3 strips (once per branch)
        self.assertEqual((s.rounds['kick'], s.rounds['strip']), (1, 3))

    def test_every_branch_starts_from_the_same_node_values(self):
        s = KickSearch().make(bridge=True, strip=True, restarts=4, forks=[1, 2], skip_zero=True)
        seen, loop = [], s.restarts_from

        def spy(best, steps, first):
            seen.append(tuple(type(d)(d) for d in (s.addv, s.remv, s.repv, s.node_eff, s.zero_keys)))
            got = loop(best, steps, first)
            s.addv[('junk',)] = (1.0, {})       # what a branch leaves must not reach the next one
            s.remv.clear()
            s.zero_keys.add(('junk',))
            return got
        s.restarts_from = spy
        s.run()
        self.assertEqual(len(seen), 2)
        self.assertTrue(seen[0][4])             # skip_zero has keys to carry
        self.assertEqual(seen[0], seen[1])

    def test_branch_seeds(self):
        self.assertEqual(suite.fork_seeds(1, 3), [1, 2, 3])
        self.assertEqual(suite.fork_seeds(2, 3), [4, 5, 6])


class KickSearch:
    def make(self, **kw):
        base = {1: 0, 2: 0, 3: 0, 4: 0, 9: 0, 5: 0, 6: 0}
        return search2.Search2(FakePool(base, {2: 1, 6: 5, 10: 4}), T.Tree(KICK_NODES, 1), base, {}, [], 'sum', 1.0,
                               10, 4, {'shared': 6}, log=lambda *_: None, pins=({6}, set()), **kw)


#   S1 - a2 - b3 (notable)
#         \- K4 (keystone)
KEYSTONE_NODES = [node(1, 'ClassStart', [2]), node(2, linked=[1, 3, 4], mk='a'), node(3, 'Notable', [2], mk='b'),
                  node(4, 'Keystone', [2], mk='k')]


class Keystones(unittest.TestCase):
    def run_search(self, base, values, **kw):
        t = T.Tree(KEYSTONE_NODES, 1)
        s = search2.Search2(FakePool(base, values), t, base, {}, [], 'sum', 1.0, 10, 4, {'shared': 2},
                            log=lambda *_: None, **kw)
        return sorted(s.run()[0])

    def test_not_added_by_default(self):
        self.assertEqual(self.run_search({1: 0, 2: 0, 3: 0}, {3: 1, 4: 5}), [1, 2, 3])
        self.assertEqual(self.run_search({1: 0, 2: 0, 3: 0}, {3: 1, 4: 5}, keystones=True), [1, 2, 4])

    def test_exactly_the_given_set(self):
        # the empty set: the build's keystone may go, and no other may come
        self.assertEqual(self.run_search({1: 0, 2: 0, 4: 0}, {3: 5, 4: 1}, keystones=frozenset()), [1, 2, 3])
        self.assertEqual(self.run_search({1: 0, 2: 0, 3: 0}, {3: 1, 4: 5}, keystones=frozenset()), [1, 2, 3])
        # a set naming a keystone the build lacks lets it come
        self.assertEqual(self.run_search({1: 0, 2: 0, 3: 0}, {3: 1, 4: 5}, keystones=frozenset({4})), [1, 2, 4])

    def test_not_removed_by_default(self):
        self.assertEqual(self.run_search({1: 0, 2: 0, 4: 0}, {3: 5, 4: 1}), [1, 2, 4])
        self.assertEqual(self.run_search({1: 0, 2: 0, 4: 0}, {3: 5, 4: 1}, keystones=True), [1, 2, 3])


#   S1 - a2 - h3, h4, h6 (notables, EHP +10 each), v5 (notable, value 1)
BROKEN_NODES = [node(1, 'ClassStart', [2]), node(2, linked=[1, 3, 4, 5, 6], mk='a'), node(3, 'Notable', [2], mk='h3'),
                node(4, 'Notable', [2], mk='h4'), node(5, 'Notable', [2], mk='v'), node(6, 'Notable', [2], mk='h6')]


class BrokenStart(unittest.TestCase):
    def test_walks_back_within_the_constraints(self):
        # the build holds the three EHP notables (EHP floor 130); the start has none of them and the value notable.
        # Without repairs a move adds one notable, so getting back takes three moves, the first two still short
        t = T.Tree(BROKEN_NODES, 1)
        base = {1: 0, 2: 0, 3: 0, 4: 0, 6: 0}
        s = search2.Search2(FakePool(base, {2: 10, 5: 1}, {3: 10, 4: 10, 6: 10}), t, base, {}, [], 'sum', 1.0, 10, 4,
                            {'shared': 4}, log=lambda *_: None, start=({1: 0, 2: 0, 5: 0}, {}),
                            budget_from=({1: 0, 2: 0, 5: 0}, {}), repairs=0, restarts=0)
        alloc, _, steps = s.run()
        self.assertEqual(sorted(alloc), [1, 2, 3, 4, 6])
        self.assertTrue(any(st.get('closer') for st in steps))


#   S1 - a2 - a3 - n4 (value 1)        the tree: three points, one spare
#      \ a5 - a6 - a7 - n8 (value 10)  four new nodes away: beyond a path length of 2
FAR_NODES = [node(1, 'ClassStart', [2, 5]), node(2, linked=[1, 3], mk='a'), node(3, linked=[2, 4], mk='a'),
             node(4, 'Notable', [3], mk='n4'), node(5, linked=[1, 6], mk='a'), node(6, linked=[5, 7], mk='a'),
             node(7, linked=[6, 8], mk='a'), node(8, 'Notable', [7], mk='n8')]


class TopDownMoves(unittest.TestCase):
    def run_search(self, cls, **kw):
        t = T.Tree(FAR_NODES, 1)
        base = {1: 0, 2: 0, 3: 0, 4: 0}
        s = cls(FakePool(base, {4: 1, 8: 10}), t, base, {}, [], 'sum', 1.0, 10, 2, {'shared': 4},
                log=lambda *_: None, restarts=0, **kw)
        return sorted(s.run()[0])

    def test_local_search_does_not_see_the_far_notable(self):
        self.assertEqual(self.run_search(search2.Search2), [1, 2, 3, 4])

    def test_moves_to_the_far_notable(self):
        # the path costs four points, one spare: the branch to n4 is given back
        self.assertEqual(self.run_search(topdown.TopDown, far=10), [1, 5, 6, 7, 8])


class Curve(unittest.TestCase):
    def test_dominated(self):
        # (value, EHP): (12, 100) beats the build (10, 100); (14, 90) beats (13, 80); the rest trade off
        pts = [(10, 100), (12, 100), (14, 90), (13, 80), (16, 70)]
        self.assertEqual(O.dominated(pts), {0, 3})

    def test_equal_points_do_not_dominate_each_other(self):
        self.assertEqual(O.dominated([(1, 1), (1, 1)]), set())


class Titles(unittest.TestCase):
    def test_markup_in_a_title_is_refused(self):
        # PoB drops most of the tree when a Spec title holds '>'
        with self.assertRaises(ValueError):
            buildxml.write_spec('', 1, {}, {}, title='EHP>=95%')


def bench_run(task, seed, final, evals, seconds=10.0):
    return {'task': task, 'seed': seed, 'algo': 'v2', 'final': final, 'evals': evals, 'seconds': seconds,
            'build_value': 100.0, 'trajectory': [[seconds, evals, final]], 'timing': {'pob': seconds / 2}}


class Identical(unittest.TestCase):
    def doc(self, runs, **head):
        return dict({'build': 'b.xml', 'edits': 10, 'summary': {'improve/v2': {'seconds_mean': 9.0}}}, runs=runs,
                    **head)

    def test_time_alone_is_not_a_difference(self):
        a = self.doc([bench_run('improve', 1, 110.0, 500, 10.0)])
        b = self.doc([bench_run('improve', 1, 110.0, 500, 7.5)])
        b['summary']['improve/v2']['seconds_mean'] = 6.0
        self.assertEqual(identical.differences(a, b), [])

    def test_a_different_value_or_evaluation_count_is(self):
        a = self.doc([bench_run('improve', 1, 110.0, 500)])
        for run in (bench_run('improve', 1, 110.5, 500), bench_run('improve', 1, 110.0, 501)):
            self.assertEqual(len(identical.differences(a, self.doc([run]))), 1)

    def test_a_run_in_one_file_only_counts_both_ways(self):
        a = self.doc([bench_run('improve', 1, 110.0, 500), bench_run('improve', 2, 111.0, 500)])
        b = self.doc([bench_run('improve', 1, 110.0, 500)])
        self.assertEqual(len(identical.differences(a, b)), 1)
        self.assertEqual(len(identical.differences(b, a)), 1)

    def test_other_settings_are_a_difference(self):
        a = self.doc([bench_run('improve', 1, 110.0, 500)])
        b = self.doc([bench_run('improve', 1, 110.0, 500)], restarts=6)
        self.assertEqual(identical.differences(a, b), ['setting restarts: None -> 6'])

    def test_rows_match_by_scenario(self):
        a = {'rows': [{'scenario': 'keep', 'value': 1.0, 'evals': 5, 'seconds': 3.0}], 'search_seconds': 10.0}
        b = {'rows': [{'scenario': 'keep', 'value': 1.0, 'evals': 5, 'seconds': 2.0}], 'search_seconds': 8.0}
        self.assertEqual(identical.differences(a, b), [])
        b['rows'][0]['evals'] = 6
        self.assertEqual(len(identical.differences(a, b)), 1)


class Compare(unittest.TestCase):
    def summary(self, gains, evals):
        return compare.summary([(g, evals) for g in gains])

    def test_unmatched_compute_cannot_conclude(self):
        v = compare.verdict('a', self.summary([10, 11, 12], 5000), 'b', self.summary([1, 2, 3], 3000))
        self.assertTrue(v.startswith('cannot conclude: compute not matched'), v)

    def test_too_few_seeds_cannot_conclude(self):
        v = compare.verdict('a', self.summary([10, 11], 5000), 'b', self.summary([1, 2, 3], 5000))
        self.assertTrue(v.startswith('cannot conclude: fewer than 3 seeds (a)'), v)

    def test_overlapping_ranges_are_no_difference(self):
        v = compare.verdict('a', self.summary([20, 22, 26], 5000), 'b', self.summary([23, 23.5, 24], 4800))
        self.assertTrue(v.startswith('no difference'), v)

    def test_separate_ranges_name_the_better_one(self):
        v = compare.verdict('a', self.summary([1, 2, 3], 5000), 'b', self.summary([5, 6, 7], 5200))
        self.assertEqual(v, 'b is better than a')

    def test_topdown_rows_group_by_method(self):
        doc = {'base': {'value': 100.0}, 'rows': [{'run': 'topdown_s1', 'value': 110.0, 'evals': 9},
                                                  {'run': 'search2_s1', 'value': 105.0, 'evals': 8},
                                                  {'run': 'topdown_s2', 'value': 120.0, 'evals': 9}]}
        g = compare.groups(doc)['']
        self.assertEqual(sorted(g), ['search2', 'topdown'])
        self.assertEqual([round(x) for x, _ in g['topdown']], [10, 20])

    def test_overall_pools_tasks_over_the_runs_every_method_has(self):
        def run(task, algo, seed, gain, evals):
            return {'task': task, 'algo': algo, 'seed': seed, 'final': 100.0 + gain, 'build_value': 100.0,
                    'evals': evals, 'seconds': evals / 10.0}
        a = {'runs': [run('p6/zero', 'slow', 1, 10, 1000), run('p6/zero', 'fast', 1, 12, 300),
                      run('p7/zero', 'slow', 1, 6, 1000), run('p7/zero', 'fast', 1, 4, 300),
                      run('p7/zero', 'slow', 2, 8, 1000)]}
        b = {'runs': [run('p8/zero', 'slow', 1, 20, 2000), run('p8/zero', 'fast', 1, 20, 600)]}
        lines = compare.overall([a, b])
        self.assertEqual(lines[0], 'all tasks: 3 (3 runs each)')
        self.assertEqual(lines[1], '  slow         gain +12.00%  evaluations 1333  seconds 133')
        self.assertEqual(lines[3], '  fast vs slow: mean gain +0.00 points; tasks slow higher 1, fast higher 1, '
                                   'same 1; evaluations 0.30x, seconds 0.30x')
        self.assertEqual(compare.overall([b]), [])
        c = {'runs': [run('p6/zero', 'other', 1, 0, 100)]}
        self.assertEqual(compare.overall([a, b, c]), [])  # other ran one task: nothing left to pool
        self.assertEqual(compare.overall([a, b, c], {'slow', 'fast'})[0], 'all tasks: 3 (3 runs each)')


class Deliver(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.builds = os.path.join(self.tmp.name, 'Builds')
        os.makedirs(self.builds)
        self.src = os.path.join(self.tmp.name, 'out.xml')
        self.write(self.src, '<PathOfBuilding2/>')
        self.log = os.path.join(self.tmp.name, 'delivered.tsv')

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, path, text):
        with open(path, 'w', encoding='utf-8') as f:
            f.write(text)

    def test_a_new_name_is_written_and_logged(self):
        out = deliver.deliver(self.src, 'bc_p7_gems', self.builds, 'gems for page 7', self.log)
        self.assertEqual(os.path.basename(out), 'bc_p7_gems.xml')
        with open(self.log, encoding='utf-8') as f:
            self.assertIn('bc_p7_gems.xml', f.read())

    def test_an_existing_file_is_kept_and_the_copy_gets_the_next_version(self):
        self.write(os.path.join(self.builds, 'bc_p7_gems.xml'), 'old')
        self.write(os.path.join(self.builds, 'bc_p7_gems_v2.xml'), 'old')
        out = deliver.deliver(self.src, 'bc_p7_gems.xml', self.builds, 'n')
        self.assertEqual(os.path.basename(out), 'bc_p7_gems_v3.xml')
        with open(os.path.join(self.builds, 'bc_p7_gems.xml'), encoding='utf-8') as f:
            self.assertEqual(f.read(), 'old')
        self.assertEqual(deliver.free_name(self.builds, 'bc_p7_gems_v2'), 'bc_p7_gems_v4.xml')

    def test_the_users_names_and_non_ascii_are_refused(self):
        with self.assertRaises(deliver.DeliveryError):
            deliver.deliver(self.src, 'My Build', self.builds, 'n')
        self.write(self.src, '<PathOfBuilding2 title="\u706b"/>')
        with self.assertRaises(deliver.DeliveryError):
            deliver.deliver(self.src, 'bc_x', self.builds, 'n')
        self.assertEqual(os.listdir(self.builds), [])


class Linearity(unittest.TestCase):
    def test_ranks_average_ties(self):
        self.assertEqual(linearity.ranks([3, 1, 3, 2]), [3.5, 1.0, 3.5, 2.0])

    def test_spearman(self):
        self.assertAlmostEqual(linearity.spearman([1, 2, 3, 4], [10, 20, 30, 40]), 1.0)
        self.assertAlmostEqual(linearity.spearman([1, 2, 3, 4], [4, 3, 2, 1]), -1.0)
        self.assertIsNone(linearity.spearman([1, 1, 1], [1, 2, 3]))

    def test_top_stats(self):
        est = [10, 9, 8, 7, 6, 5, 4, 3, 2, 1]
        t = linearity.top_stats(est, list(est), 100, frac=0.2)     # PoB's best two: percentiles 1 and 8/9
        self.assertEqual((t['k'], t['hit'], t['overrate']), (2, 1.0, 0.0))
        self.assertAlmostEqual(t['percentile'], (1 + 8 / 9) / 2)
        t = linearity.top_stats(est, [-x for x in est], 100, frac=0.1)
        self.assertEqual((t['percentile'], t['hit']), (0.0, 0.0))
        self.assertAlmostEqual(t['overrate'], 0.2)

    def test_verdict_takes_the_largest_passing_delta(self):
        def line(d, rho, pct):
            e = {'rho': rho, 'top': {'percentile': pct}, 'pass': rho >= 0.9 and pct >= 0.9}
            return {'delta': d, 'abs': e, 'log': dict(e, **{'pass': False})}
        s = [line(2, 0.99, 0.95), line(10, 0.92, 0.91), line(20, 0.95, 0.5)]
        self.assertEqual(linearity.verdict(s), (10, 'abs'))
        self.assertEqual(linearity.verdict([line(2, 0.5, 0.5)]), (None, None))


class Suite(unittest.TestCase):
    def run_(self, task, algo, final, evals, allowed=True):
        return {'task': task, 'algo': algo, 'final': final, 'build_value': 100.0, 'evals': evals, 'seconds': 1.0,
                'allowed': allowed}

    def test_table_rows_and_timing(self):
        doc = {'runs': [self.run_('p7/build', 'search2', 110, 1000), self.run_('p7/build', 'search2', 105, 1000,
                                                                                 allowed=False)],
               'timing': {'before': 2, 'after': 0, 'valid': False}, 'workers': 8}
        text = suite.table(doc)
        self.assertIn('| p7/build | search2 | 100 | +7.50% [+5.00, +10.00] | 110 | 1/2 | 1000 | 1.0 |', text)
        self.assertIn('reference only', text)

    def test_two_methods_get_a_verdict(self):
        runs = [self.run_('p7/build', m, v, 1000) for m, vs in (('a', (110, 111, 112)), ('b', (100, 101, 102)))
                for v in vs]
        text = suite.table({'runs': runs, 'timing': {'valid': True}, 'workers': 8})
        self.assertIn('p7/build, a vs b: a is better than b', text)

    def test_shake_follows_the_budget(self):
        self.assertEqual(suite.shake_for(10), (3, 6))
        self.assertEqual(suite.shake_for(suite.UNLIMITED), (12, 24))


class OptimizeSeeds(unittest.TestCase):
    def test_seeds(self):
        self.assertEqual(optimize.parse_seeds('1'), [1])
        self.assertEqual(optimize.parse_seeds(' 1, 2 ,3'), [1, 2, 3])
        for bad in ('', '1,1', '0', 'x'):
            with self.assertRaises(SystemExit):
                optimize.parse_seeds(bad)

    def test_one_seed_by_default_as_before(self):
        # seed 1, the default, passes no seed: the search's own default, the search as it ran before --seeds
        self.assertEqual(optimize.search_kw('v2', 6, False, [1]),
                         {'restarts': 6, 'keystones': False, 'skip_zero': True})
        self.assertEqual(optimize.search_kw('v1', 6, True, [1]), {'keystones': True})     # v1 has no skip_zero
        self.assertEqual(optimize.search_kw('v2', 6, False, [2]),
                         {'restarts': 6, 'keystones': False, 'skip_zero': True, 'seed': 2})

    def test_several_seeds_fork(self):
        self.assertEqual(optimize.search_kw('v2', 6, False, [1, 2, 3]),
                         {'restarts': 6, 'keystones': False, 'skip_zero': True, 'forks': [1, 2, 3]})
        with self.assertRaises(SystemExit):
            optimize.search_kw('v1', 6, False, [1, 2])          # v1 has no restarts to fork

    def test_the_report_names_the_branch_kept(self):
        s = KickSearch().make(bridge=True, strip=True, restarts=4, forks=[1, 2, 3])
        alloc, attrs, _ = s.run()
        final = s.evaluate([(alloc, attrs)])[0]
        rep = optimize.fork_report(s)
        self.assertEqual([b['seed'] for b in rep['branches']], [1, 2, 3])
        kept = [b for b in rep['branches'] if b['seed'] == rep['chosen']][0]
        self.assertEqual(kept['final'], s.value(final))
        # several equal branches: the first, as search2 keeps it
        self.assertEqual(rep['chosen'], 1)
        self.assertIsNone(optimize.fork_report(KickSearch().make(bridge=True, restarts=1)))


GEM_XML = ('<PathOfBuilding2><Skills activeSkillSet="1"><SkillSet id="1">'
           '<Skill enabled="true" slot="Weapon 1"><Gem nameSpec="Spark" gemId="g/Spark" skillId="SparkPlayer" '
           'level="20" quality="0" enabled="true"/>'
           '<Gem nameSpec="Vilenta&apos;s Propulsion" gemId="g/Vil" variantId="Vil" skillId="SupportVil" level="1" '
           'quality="0" enabled="true" note="x"/><Gem nameSpec="Freeze" gemId="g/Fr" '
           'variantId="Fr" skillId="SupportFr" level="1" quality="0" enabled="true"/></Skill>'
           '<Skill enabled="true"><Gem nameSpec="Orb of Storms" gemId="g/Orb"/><Gem nameSpec="Freeze" gemId="g/Fr"/>'
           '</Skill><Skill enabled="true"/></SkillSet>'
           '<SkillSet id="2"><Skill enabled="true"><Gem nameSpec="Spark" gemId="g/Spark"/>'
           '<Gem nameSpec="Vilenta&apos;s Propulsion" gemId="g/Vil"/><Gem nameSpec="Freeze" gemId="g/Fr"/></Skill>'
           '</SkillSet></Skills></PathOfBuilding2>')
SPARK = ['Spark', "Vilenta's Propulsion", 'Freeze']


class GemRules(unittest.TestCase):
    def test_set_gems_swaps_and_disables_in_the_set_only(self):
        ef = {'name': "Ele'Focus", 'gameId': 'g/EF', 'variantId': 'EF', 'skillId': 'SupportEF', 'level': 1}
        xml = buildxml.set_gems(GEM_XML, 1, [(SPARK, 2, ef), (SPARK, 3, None)])
        self.assertEqual(buildxml.group_gems(xml, 1), [['Spark', "Ele'Focus", 'Freeze'], ['Orb of Storms', 'Freeze'],
                                                       []])
        self.assertIn('nameSpec="Ele&apos;Focus" gemId="g/EF" variantId="EF" skillId="SupportEF" level="1" '
                      'quality="0" enabled="true"/>', xml)
        self.assertNotIn('note="x"', xml)
        self.assertIn('skillId="SupportFr" level="1" quality="0" enabled="false"/>', xml)
        self.assertEqual(buildxml.group_gems(xml, 2), [SPARK])
        self.assertEqual(xml.count('enabled="false"'), 1)

    def test_disable_group_switches_one_group_off(self):
        xml = buildxml.disable_group(GEM_XML, 1, SPARK[0])
        self.assertEqual(xml.count('enabled="false"') - GEM_XML.count('enabled="false"'), 1)
        self.assertEqual(buildxml.group_gems(xml, 1), buildxml.group_gems(GEM_XML, 1))
        with self.assertRaises(ValueError):
            buildxml.disable_group(GEM_XML, 1, 'Comet')

    def test_set_gems_refuses_what_it_cannot_find(self):
        with self.assertRaises(ValueError):
            buildxml.set_gems(GEM_XML, 1, [(['Spark', 'Freeze'], 2, None)])
        with self.assertRaises(ValueError):
            buildxml.set_gems(GEM_XML, 1, [(SPARK, 4, None)])

    def test_normalize_keeps_the_builds_gems_in_their_slots(self):
        orig = {(1, 2): 'A', (1, 3): 'B', (2, 2): 'C'}
        state = {(1, 2): 'D', (1, 3): 'A', (2, 2): 'C'}
        self.assertEqual(gems.normalize(orig, state), {(1, 2): 'A', (1, 3): 'D', (2, 2): 'C'})
        self.assertEqual(gems.group_changes(orig, state), {1: (['B'], ['D'])})
        self.assertEqual(gems.changes(orig, gems.normalize(orig, state)), [[1, 3, 'D']])

    def test_allowed(self):
        group = {'gems': [{'slot': 1, 'key': 'act', 'enabled': True, 'family': None},
                          {'slot': 2, 'key': 'A', 'enabled': True, 'family': ['F']},
                          {'slot': 3, 'key': 'B', 'enabled': True, 'family': None},
                          {'slot': 4, 'key': 'off', 'enabled': False, 'family': ['G']}]}
        meta = {'A': {'key': 'A', 'family': ['F']}, 'A2': {'key': 'A2', 'family': ['F']},
                'C': {'key': 'C', 'family': None}, 'G2': {'key': 'G2', 'family': ['G']},
                'L': {'key': 'L', 'family': None, 'lineage': True}}
        state = {(1, 2): 'A', (1, 3): 'B'}
        self.assertTrue(gems.allowed(state, (1, 3), meta['C'], group, meta))
        self.assertFalse(gems.allowed(state, (1, 3), meta['A2'], group, meta))     # A's family is in slot 2
        self.assertTrue(gems.allowed(state, (1, 2), meta['A2'], group, meta))      # unless it replaces A
        self.assertFalse(gems.allowed(state, (1, 3), meta['A'], group, meta))      # already in the group
        self.assertFalse(gems.allowed(state, (1, 3), meta['L'], group, meta))      # lineage
        self.assertTrue(gems.allowed(state, (1, 3), meta['G2'], group, meta))      # a disabled gem does not count

    def test_tighter(self):
        def res(**g):
            return {'groups': [dict({'TotalEHP': 100, 'Str': 50, 'ReqStr': 40, 'Dex': 0, 'ReqDex': 0, 'Int': 0,
                                     'ReqInt': 0, 'SpiritUnreserved': 0, 'FireResist': 75, 'ColdResist': 75,
                                     'LightningResist': 75, 'ManaRegenRecovery': 10, 'ManaPerSecondCost': 5}, **g)]}
        base = res()
        self.assertEqual(gems.tighter(base, res(ReqStr=30, ManaPerSecondCost=4), 'sum'), [])
        self.assertEqual(gems.tighter(base, res(ReqStr=55, ManaPerSecondCost=6), 'sum'), ['Str', 'Mana'])
        self.assertEqual(gems.tighter(base, res(ReqStr=45), 'sum'), [])     # still no shortfall

    def test_suite_writes_gem_changes(self):
        info = {'groups': [{'index': 1, 'gems': [{'name': 'Spark'}, {'name': 'Freeze'}]}],
                'candidates': {'1': [{'key': 'k/EF', 'name': 'Elemental Focus', 'gameId': 'g/EF', 'variantId': 'EF',
                                      'skillId': 'SupportEF', 'level': 1}]}}
        self.assertEqual(suite.gem_edits(info, [[1, 2, 'k/EF']]), [(['Spark', 'Freeze'], 2, {
            'name': 'Elemental Focus', 'gameId': 'g/EF', 'variantId': 'EF', 'skillId': 'SupportEF', 'level': 1})])

    def test_same_tree_ignores_attributes_of_nodes_not_allocated(self):
        a = ({1: 0, 2: 0}, {2: 'Strength', 9: 'Dexterity'})
        self.assertTrue(alternate.same_tree(a, ({1: 0, 2: 0}, {2: 'Strength'})))
        self.assertFalse(alternate.same_tree(({1: 0, 2: 0}, {2: 'Strength'}), ({1: 0, 2: 0}, {2: 'Dexterity'})))
        self.assertFalse(alternate.same_tree(({1: 0, 2: 0}, {}), ({1: 0, 2: 1}, {})))

    def test_max_rel_diff_compares_shared_fields(self):
        a = {'groups': [{'X': 100, 'Y': 1}, {'X': 50}]}
        b = {'groups': [{'X': 100, 'Y': 1, 'Z': 7}, {'X': 55}]}
        d, f = gems.max_rel_diff(a, b)
        self.assertAlmostEqual(d, 5 / 55)
        self.assertEqual(f, 'X')
        self.assertEqual(gems.max_rel_diff(a, a), (0.0, None))


#   SEARCH_NODES with the start worth 100, so that one node is a small part of the value (as in a build)
PLAN_VALUES = {1: 100, 4: 1, 6: 5, 7: 2}
PLAN_BASE = {'groups': [{'TotalEHP': 100}]}
PLAN_LIMITS = O.Limits(PLAN_BASE)


def plan_model(alloc, values, limit, step, radius=3, pinned=(), modes=(0,), tree=None, attrs=None):
    t = tree or T.Tree(SEARCH_NODES, 1)
    cur = sum(values.get(i, 0) for i in alloc)
    cvec = O.con_vector(PLAN_BASE)
    zero = {f: 0.0 for f in cvec}
    return t, plan.plan_model(t, alloc, attrs or {}, cur, cvec, PLAN_LIMITS, limit, list(modes),
                              set(pinned), lambda i, m, o: (values.get(i, 0), zero),
                              lambda i: (-values.get(i, 0), zero), step, radius)


class PlanModel(unittest.TestCase):
    def test_states_are_the_tree_and_what_is_in_reach(self):
        base = {1: 0, 2: 0, 3: 0, 4: 0}
        _, (m, meta) = plan_model(base, PLAN_VALUES, {'shared': 3}, 2, pinned={2})
        self.assertEqual(sorted((i, md, cur) for i, md, _, cur in meta['states']),
                         [(2, 0, True), (3, 0, True), (4, 0, True), (5, 0, False), (6, 0, False), (7, 0, False)])
        v2 = [v for v, s in enumerate(meta['states']) if s[0] == 2][0]
        self.assertEqual(m.lb[v2], 1.0)        # pinned
        self.assertFalse(meta['soft'])
        # radius 1: e6 and f7 are out of reach, so d5, worth nothing, is a dead end and left out
        _, (_, meta) = plan_model(base, PLAN_VALUES, {'shared': 3}, 2, radius=1)
        self.assertEqual(sorted(i for i, _, _, cur in meta['states'] if not cur), [])

    def test_weapon_set_states(self):
        # d5 in weapon set 2: e6 is in reach for set 2 only (a shared path does not pass a set's node); b3, worth
        # nothing with c4 out of reach, is a dead end
        _, (_, meta) = plan_model({1: 0, 2: 0, 5: 2}, PLAN_VALUES, {'shared': 3, 'ws2': 2}, 2, modes=(0, 2),
                                  radius=1)
        self.assertEqual(sorted((i, md) for i, md, _, cur in meta['states'] if not cur), [(6, 2)])

    def test_a_row_pob_finds_missed_is_raised_by_the_models_error(self):
        t = T.Tree(SEARCH_NODES, 1)
        cvec = O.con_vector(PLAN_BASE)
        zero = {f: 0.0 for f in cvec}
        # every node gives 5 EHP: the EHP row has variables
        m, meta = plan.plan_model(t, {1: 0, 2: 0, 3: 0, 4: 0}, {}, 4, cvec, PLAN_LIMITS, {'shared': 3}, [0], set(),
                                  lambda i, md, o: (PLAN_VALUES.get(i, 0), dict(zero, TotalEHP=5.0)),
                                  lambda i: (-PLAN_VALUES.get(i, 0), dict(zero, TotalEHP=-5.0)), 2, 3)
        k, fields, least, const, _ = next(r for r in meta['con_rows'] if r[1] == [('TotalEHP', 1)])
        lo = m.rows[k][1]
        x = [1.0 if s[3] else 0.0 for s in meta['states']]          # the tree as it is: the model's sum is 100
        # PoB finds this tree 1 short of the floor: the row goes up by the model's error
        self.assertEqual(plan.tighten(m, meta, [(x, dict(cvec, TotalEHP=least - 1))]), 1)
        self.assertAlmostEqual(m.rows[k][1], lo + (cvec['TotalEHP'] - (least - 1)))
        # a row PoB finds kept is left alone
        self.assertEqual(plan.tighten(m, meta, [(x, cvec)]), 0)

    def test_a_floor_is_a_row_of_the_plan(self):
        lim = O.Limits.from_dict(dict(PLAN_LIMITS.as_dict(), floors={'ChaosMaximumHitTaken': 800}))
        cvec = dict(O.con_vector(PLAN_BASE), ChaosMaximumHitTaken=900)
        zero = {f: 0.0 for f in cvec}
        _, meta = plan.plan_model(T.Tree(SEARCH_NODES, 1), {1: 0, 2: 0, 3: 0, 4: 0}, {}, 4, cvec, lim, {'shared': 3},
                                  [0], set(), lambda i, md, o: (PLAN_VALUES.get(i, 0), dict(zero, ChaosMaximumHitTaken=5.0)),
                                  lambda i: (-PLAN_VALUES.get(i, 0), dict(zero, ChaosMaximumHitTaken=-5.0)), 2, 3)
        rows = [r for r in meta['con_rows'] if r[1] == [('ChaosMaximumHitTaken', 1)]]
        self.assertEqual([r[2] for r in rows], [800])

    def test_dead_ends_are_left_out(self):
        t = T.Tree(SEARCH_NODES, 1)
        zero = {f: 0.0 for f in O.con_vector(PLAN_BASE)}
        cand = {i: [(0, None, (0.0, zero))] for i in (5, 6, 7)}
        # d5 - e6 - f7, all worth nothing: the whole branch goes, from its end
        self.assertEqual(plan.prune(t, {1: 0, 2: 0}, cand, 100.0), {5, 6, 7})
        # f7 gives EHP: the path to it stays
        cand[7] = [(0, None, (0.0, dict(zero, TotalEHP=5.0)))]
        self.assertEqual(plan.prune(t, {1: 0, 2: 0}, cand, 100.0), set())

    def test_travel_nodes_no_further_node_needs_are_left_out(self):
        #   S1 - a2 - b3 - c4 (worth 5)
        #         \- d5 - e6 -/
        # c4 hangs on b3, closer to the start; d5 - e6, worth nothing, leads nowhere a plan can use (e6 is as far as
        # c4), though prune keeps it: both its ends touch useful places
        t = T.Tree([node(1, 'ClassStart', [2]), node(2, linked=[1, 3, 5]), node(3, linked=[2, 4]),
                    node(4, 'Notable', [3, 6]), node(5, linked=[2, 6]), node(6, linked=[5, 4])], 1)
        zero = {f: 0.0 for f in O.con_vector(PLAN_BASE)}
        cand = {i: [(0, None, (0.0, zero))] for i in (3, 5, 6)}
        cand[4] = [(0, None, (5.0, zero))]
        self.assertEqual(plan.prune(t, {1: 0, 2: 0}, cand, 100.0), set())
        self.assertEqual(plan.reach_prune(t, {1: 0, 2: 0}, cand, 100.0, [0]), {5, 6})
        self.assertEqual(sorted(cand), [3, 4, 5, 6])          # the states taken off are gone from cand too
        self.assertEqual((cand[5], cand[6]), ([], []))
        # with an edit budget, a node of the build's tree gives an edit back: it stays, and so does the way to it
        cand = {i: [(0, None, (0.0, zero))] for i in (3, 5, 6)}
        cand[4] = [(0, None, (5.0, zero))]
        self.assertEqual(plan.reach_prune(t, {1: 0, 2: 0}, cand, 100.0, [0], ({1: 0, 2: 0, 5: 0, 6: 0}, {}, 4)),
                         set())

    def test_objective_is_the_sum_of_log_ratios(self):
        base = {1: 0, 2: 0, 3: 0, 4: 0}
        _, (m, meta) = plan_model(base, PLAN_VALUES, {'shared': 3}, 2)
        x = [1.0 if s[3] else 0.0 for s in meta['states']] + [0.0] * (len(m.c) - len(meta['states']))
        self.assertAlmostEqual(m.objective(x), 0.0)        # the current tree: no change
        on = {i: 1.0 for i in (2, 5, 6)}
        x = [on.get(s[0], 0.0) if s[1] == 0 else 0.0 for s in meta['states']] + [0.0] * (
            len(m.c) - len(meta['states']))
        import math
        self.assertAlmostEqual(m.objective(x), math.log(100 / 101) + math.log(106 / 101) + 0.0)

    def test_decode_and_changes(self):
        meta = {'states': [(2, 0, None, True), (3, 0, None, True), (5, 0, None, False), (7, 0, 'Dexterity', False)],
                'region': {2, 3, 5, 7}}
        x = [1, 0, 1, 1]
        self.assertEqual(plan.changes(meta, x), [1, 2, 3])
        self.assertEqual(plan.decode(meta, {1: 0, 2: 0, 3: 0, 10: 0}, {3: 'Strength'}, x),
                         ({1: 0, 10: 0, 2: 0, 5: 0, 7: 0}, {7: 'Dexterity'}))

    def test_islands_and_their_cuts(self):
        # e6 and f7 chosen without d5: each has a chosen neighbour, but the two are cut off from the start
        t, (m, meta) = plan_model({1: 0, 2: 0, 3: 0, 4: 0}, PLAN_VALUES, {'shared': 3}, 2)
        on = {2, 6, 7}
        x = [1.0 if s[0] in on else 0.0 for s in meta['states']]
        self.assertEqual(plan.islands(t, meta, x), [(0, {6, 7})])
        rows = plan.connect_cuts(t, meta, 0, {6, 7})
        v = {s[0]: k for k, s in enumerate(meta['states'])}
        # each of e6 and f7 needs d5, the one node around the group
        self.assertEqual(rows, [{v[5]: -1, v[6]: 1}, {v[5]: -1, v[7]: 1}])
        x[v[5]] = 1.0
        self.assertEqual(plan.islands(t, meta, x), [])

    def test_a_row_without_variables_that_cannot_hold(self):
        m = plan.Model()
        m.row({}, hi=1)
        with self.assertRaises(ValueError):
            m.row({}, lo=1)


@unittest.skipUnless(HAVE_SCIPY, 'scipy not installed')
class PlanSolve(unittest.TestCase):
    def best(self, alloc, values, limit, step, **kw):
        t, (m, meta) = plan_model(alloc, values, limit, step, **kw)
        sols = plan.plans(t, m, meta, 3)
        if not sols:
            return t, None
        return t, plan.decode(meta, alloc, {}, sols[0][1])[0]

    def test_moves_to_the_better_branch(self):
        t, a = self.best({1: 0, 2: 0, 3: 0, 4: 0}, PLAN_VALUES, {'shared': 3}, 2)
        self.assertEqual(sorted(a), [1, 2, 5, 6])
        self.assertEqual(t.unreachable(a), [])

    def test_step_limits_the_change(self):
        _, a = self.best({1: 0, 2: 0, 3: 0, 4: 0}, PLAN_VALUES, {'shared': 3}, 1)
        self.assertIsNone(a)       # e6 needs d5 too: two points in, two out

    def test_no_node_without_its_path(self):
        # two points: e6 (5) would need d5 and a2; nothing worth more than now fits
        _, a = self.best({1: 0, 2: 0, 3: 0}, PLAN_VALUES, {'shared': 2}, 2)
        self.assertTrue(a is None or 6 not in a)

    def test_free_points_are_spent(self):
        _, a = self.best({1: 0, 2: 0, 3: 0, 4: 0}, PLAN_VALUES, {'shared': 5}, 2)
        self.assertEqual(sorted(a), [1, 2, 3, 4, 5, 6])

    def test_a_weapon_set_path_goes_through_shared_nodes_only_one_way(self):
        #   S1 - a2 - w3 (weapon set 2) - b4 (5)
        nodes = [node(1, 'ClassStart', [2]), node(2, linked=[1, 3], mk='a'), node(3, linked=[2, 4], mk='w'),
                 node(4, 'Notable', [3], mk='b')]
        t = T.Tree(nodes, 1)
        vals = {1: 100, 4: 5}
        base = {1: 0, 2: 0, 3: 2}
        # b4 shared cannot hang on w3; b4 in set 2 needs a second set-2 point
        _, a = self.best(base, vals, {'shared': 3, 'ws2': 1}, 2, modes=(0, 2), tree=t, radius=1)
        self.assertTrue(a is None or 4 not in a)
        _, a = self.best(base, vals, {'shared': 3, 'ws2': 2}, 2, modes=(0, 2), tree=t, radius=1)
        self.assertEqual(a, {1: 0, 2: 0, 3: 2, 4: 2})

    def test_plan_finds_what_the_local_search_cannot(self):
        # path_len 1: the local search sees d5 alone, worth nothing, and stops; the plan sees d5 and e6 together
        t = T.Tree(SEARCH_NODES, 1)
        base = {1: 0, 2: 0, 3: 0, 4: 0}
        s = plan.Plan(FakePool(base, PLAN_VALUES), t, base, {}, [], 'sum', 1.0, 10, 1, {'shared': 3},
                      log=lambda *_: None, restarts=0, radius=3, step=2)
        alloc, _, _ = s.run()
        self.assertEqual(sorted(alloc), [1, 2, 5, 6])
        self.assertTrue(any(p['best'] for p in s.plan_log))

    def test_lazy_plans_stop_at_the_first_one_pob_allows(self):
        t = T.Tree(SEARCH_NODES, 1)
        base = {1: 0, 2: 0, 3: 0, 4: 0}
        s = plan.Plan(FakePool(base, PLAN_VALUES), t, base, {}, [], 'sum', 1.0, 10, 1, {'shared': 3},
                      log=lambda *_: None, restarts=0, radius=3, step=2, lazy=True, reach=True,
                      skip_zero=True)
        alloc, _, _ = s.run()
        self.assertEqual(sorted(alloc), [1, 2, 5, 6])
        taken = [p for p in s.plan_log if p['best']]
        self.assertTrue(taken)
        self.assertEqual([r['plans'] for r in taken[0]['rounds']], [1])

    def test_at_once_mends_the_plan_that_missed(self):
        # b2 and b3 together cost 10 EHP that neither costs alone: PoB refuses the best plan. h4 gives 20 EHP, so b2
        # with h4 is the plan to find; it keeps b2, which the cut between a round's plans does not allow
        class Together(FakePool):
            def map(self, items):
                out = super().map(items)
                for (_, q), r in zip(items, out):
                    if {2, 3} <= {a[0] for a in q['add']}:
                        r['groups'][0]['TotalEHP'] -= 10
                return out
        nodes = [node(1, 'ClassStart', [2, 3, 4, 5])] + [node(i, 'Notable', [1], mk='n%d' % i) for i in (2, 3, 4, 5)]
        got = []
        for kw in ({}, {'at_once': True}):
            s = plan.Plan(Together({1: 0}, {1: 100, 2: 5, 3: 4, 5: 1}, {4: 20}), T.Tree(nodes, 1), {1: 0}, {}, [],
                          'sum', 1.0, 10, 1, {'shared': 2}, log=lambda *_: None, restarts=0, radius=1, step=2,
                          lazy=True, **kw)
            mv = s.plan_step({1: 0}, {}, s.evaluate([({1: 0}, {})])[0])
            got.append((sorted(mv[1]), [r['plans'] for r in s.plan_log[-1]['rounds']]))
        self.assertNotEqual(got[0][0], [1, 2, 4])
        self.assertEqual(got[1], ([1, 2, 4], [1, 1]))

    def test_memo_answers_a_tree_planned_at_before(self):
        t = T.Tree(SEARCH_NODES, 1)
        base = {1: 0, 2: 0, 3: 0, 4: 0}
        s = plan.Plan(FakePool(base, PLAN_VALUES), t, base, {}, [], 'sum', 1.0, 10, 1, {'shared': 3},
                      log=lambda *_: None, restarts=0, radius=3, step=2, memo=True)
        cur = s.evaluate([(base, {})])[0]
        first = s.plan_step(dict(base), {}, cur)
        self.assertIsNotNone(first)
        values, evals = (dict(s.addv), dict(s.remv)), s.evals
        s.addv, s.remv = {}, {}
        first[3]['start'] = 1                   # what the caller adds to the answer stays out of the memo
        again = s.plan_step(dict(base), {}, cur)
        self.assertEqual(again[:3], first[:3])
        self.assertNotIn('start', again[3])
        self.assertEqual((s.addv, s.remv), values)
        self.assertEqual(s.evals, evals)
        self.assertEqual((s.plan_log[-1]['solves'], s.plan_log[-1]['memo']), (0, True))

    def test_early_takes_a_plan_pob_allows_and_finds_better(self):
        # the solver is scipy's, asked as highs would ask at the end of the root node
        asked, real = [], plan.solve

        def solve(model, seconds=30.0, solver='scipy', early=None):
            x, status = real(model, seconds, 'scipy')
            if early is None or x is None:
                return x, status
            asked.append(early(x))
            return x, 'early' if asked[-1] else status
        t = T.Tree(SEARCH_NODES, 1)
        base = {1: 0, 2: 0, 3: 0, 4: 0}
        plan.solve = solve
        try:
            s = plan.Plan(FakePool(base, PLAN_VALUES), t, base, {}, [], 'sum', 1.0, 10, 1, {'shared': 3},
                          log=lambda *_: None, restarts=0, radius=3, step=2, lazy=True, early=True)
            alloc, _, _ = s.run()
        finally:
            plan.solve = real
        self.assertEqual(sorted(alloc), [1, 2, 5, 6])
        self.assertEqual(asked[0], True)
        self.assertEqual(asked[-1], False)          # at the end nothing better is left
        self.assertEqual([p['early'] for p in s.plan_log], [1, 0])

    def test_equal_attribute_switches_come_in_one_order(self):
        #   S1 - a2 - a3: both attribute nodes on Strength, Intelligence worth 1, one switch allowed (step 1)
        nodes = [node(1, 'ClassStart', [2]),
                 node(2, linked=[1, 3], attr=True, options=['Strength', 'Dexterity', 'Intelligence']),
                 node(3, linked=[2], attr=True, options=['Strength', 'Dexterity', 'Intelligence'])]
        t = T.Tree(nodes, 1)
        cvec = O.con_vector(PLAN_BASE)
        zero = {f: 0.0 for f in cvec}
        alloc, attrs = {1: 0, 2: 0, 3: 0}, {2: 'Strength', 3: 'Strength'}
        for sym in (False, True):
            m, meta = plan.plan_model(t, alloc, attrs, 100.0, cvec, PLAN_LIMITS, {'shared': 3}, [0], set(),
                                      lambda i, md, o: (1.0 if o == 'Intelligence' else 0.0, zero),
                                      lambda i: (0.0, zero), 1, 2, sym=sym)
            self.assertEqual(len(plan.attr_order(t, m, meta['states'], meta['by_node'], meta['vec_coef'], set(),
                                                 None)), 1)
            if sym:
                x = plan.plans(t, m, meta, 1)[0][1]
                self.assertEqual(plan.decode(meta, alloc, attrs, x)[1], {2: 'Intelligence', 3: 'Strength'})

    def test_dedupe_runs_as_without_on_a_small_tree(self):
        t = T.Tree(SEARCH_NODES, 1)
        base = {1: 0, 2: 0, 3: 0, 4: 0}
        got = []
        for dd in (False, True):
            s = plan.Plan(FakePool(base, PLAN_VALUES), t, base, {}, [], 'sum', 1.0, 10, 1, {'shared': 3},
                          log=lambda *_: None, restarts=0, radius=3, step=2, lazy=True, dedupe=dd)
            got.append(sorted(s.run()[0]))
        self.assertEqual(got, [[1, 2, 5, 6]] * 2)


if __name__ == '__main__':
    unittest.main()
