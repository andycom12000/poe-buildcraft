"""poe2opt pieces that need no PoB: tree rules (tree.py), the lint's structural layer, build file rewriting."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, 'poe2opt'))

import buildxml  # noqa: E402
import lint  # noqa: E402
import objective as O  # noqa: E402
import tree as T  # noqa: E402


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

    def test_paths_never_pass_a_keystone(self):
        self.assertNotIn(8, tr().paths_from({1: 0, 2: 0, 5: 0}, 0, 3))

    def test_paths_skip_parse_gaps(self):
        self.assertNotIn(20, tr().paths_from({1: 0, 2: 0, 3: 0, 4: 0}, 0, 3))

    def test_removable(self):
        self.assertEqual(sorted(tr().removable({1: 0, 2: 0, 3: 0, 4: 0, 5: 0})), [4, 5])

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


if __name__ == '__main__':
    unittest.main()
