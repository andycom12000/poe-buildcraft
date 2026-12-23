"""Tests that need the PoB2 engine and the test builds. Skipped when engine.load_config() finds no engine or no
fixtures folder.

usage: python -m unittest discover -s poe2opt/tests

Fixtures (single-loadout files made with poe2opt/fixtures.py from the guide's build code):
  g1217_p1.xml ... g1217_p8.xml   every page of the guide (12-17 version)
  g1217_p7_asc8.xml               page 7 with the ascendancy completed to 8 points
  g1217_p7_asc8_cfg.xml           the same with "Shocked / Chilled an enemy Recently" turned on in Config
  g1217_p7_asc8_cfg3.xml          (optional) the same with the Config of the guide's character; the gem tests use it
                                  when it is there, else g1217_p7.xml
  current_set2.xml                (optional) a character with its utility skills ticked for weapon set II only
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import buildxml  # noqa: E402
import engine as E  # noqa: E402
import gems as G  # noqa: E402
import lint as L  # noqa: E402
import tree as T  # noqa: E402

try:
    CFG = E.load_config()
except SystemExit:
    CFG = None
FX = CFG and CFG.get('fixtures')
READY = bool(FX and os.path.isfile(os.path.join(FX, 'g1217_p7.xml')))
PAGES = ['g1217_p%d.xml' % p for p in range(1, 9)] + ['g1217_p7_asc8.xml', 'g1217_p7_asc8_cfg.xml', 'current_set2.xml']


@unittest.skipUnless(READY, 'no engine or fixtures configured')
class EngineLint(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.w = E.Worker(CFG, log_name='test_engine.log')
        cls.base_path = os.path.join(FX, 'g1217_p7.xml')
        s = cls.w.load(cls.base_path)
        cls.tr = T.Tree(cls.w.call('tree')['nodes'], s['startNode'], s['ascendStartNode'])
        cls.xml = buildxml.load(cls.base_path)
        st = buildxml.read_spec(cls.xml, 7)
        cls.alloc, cls.attrs = st['alloc'], st['attrs']
        os.makedirs(CFG['work'], exist_ok=True)

    @classmethod
    def tearDownClass(cls):
        cls.w.close()

    def lint(self, alloc, attrs=None, name='case', limits=None):
        path = os.path.join(CFG['work'], 'lint_%s.xml' % name)
        buildxml.save(path, buildxml.write_spec(self.xml, 7, alloc, attrs or self.attrs))
        found, _ = L.lint_file(self.w, self.tr, path, self.base_path, limits=limits)
        return {c for lv, c, _, _ in found if lv == L.ERROR}, {c for _, c, _, _ in found}

    def test_every_page_is_clean(self):
        for f in PAGES:
            p = os.path.join(FX, f)
            if not os.path.isfile(p):
                continue
            found, _ = L.lint_file(self.w, self.tr, p)
            errors = [x for x in found if x[0] == L.ERROR]
            self.assertEqual(errors, [], f)

    def test_written_tree_reloads_unchanged(self):
        errors, _ = self.lint(dict(self.alloc), name='same')
        self.assertEqual(errors, set())

    def test_gap_is_caught_by_both(self):
        for v in sorted(self.alloc):
            if self.tr.is_start(v) or self.tr.is_asc(v):
                continue
            rest = {i: m for i, m in self.alloc.items() if i != v}
            if self.tr.unreachable(rest):
                break
        errors, codes = self.lint(rest, name='gap')
        self.assertIn('UNREACHABLE', errors)
        self.assertIn('POB_DROPPED', errors)        # PoB drops what it cannot path while loading
        self.assertNotIn('RULES_DISAGREE', codes)

    def test_shared_behind_weapon_set_is_caught_by_both(self):
        for v in sorted(self.alloc):
            if self.alloc[v] != 0 or self.tr.is_start(v) or self.tr.is_asc(v) or self.tr.is_global(v):
                continue
            moved = dict(self.alloc)
            moved[v] = 2
            if self.tr.unreachable(moved):
                break
        errors, codes = self.lint(moved, name='behind_ws')
        self.assertIn('UNREACHABLE', errors)
        self.assertIn('POB_DROPPED', errors)
        self.assertNotIn('RULES_DISAGREE', codes)

    def test_keystone_in_weapon_set(self):
        ks = [i for i in self.alloc if self.tr.nodes[i].get('type') == 'Keystone']
        self.assertTrue(ks)
        moved = dict(self.alloc)
        moved[ks[0]] = 1
        errors, _ = self.lint(moved, name='keystone_ws')
        self.assertIn('WS_GLOBAL', errors)

    def test_removable_matches_brute_force(self):
        import random
        from fidelity import random_candidate
        rng = random.Random(5)
        self.assertEqual(sorted(self.tr.removable(self.alloc)), sorted(self.tr.removable_slow(self.alloc)))
        for k in range(1, 16):
            alloc, _ = random_candidate(self.tr, self.alloc, self.attrs, k, rng)
            self.assertEqual(sorted(self.tr.removable(alloc)), sorted(self.tr.removable_slow(alloc)))

    def test_extra_point(self):
        f = sorted(i for i in self.tr.frontier(self.alloc, 0)
                   if not self.tr.nodes[i].get('attr') and self.tr.addable(i))[0]
        more = dict(self.alloc)
        more[f] = 0
        errors, _ = self.lint(more, name='extra_point')
        self.assertIn('POINTS', errors)
        # the same tree with one more shared point allowed
        lim = L.limits_of(self.tr, self.alloc)
        lim['shared'] += 1
        errors, _ = self.lint(more, name='extra_point_allowed', limits=lim)
        self.assertNotIn('POINTS', errors)

    def test_new_parse_gap(self):
        gaps = [i for i in self.tr.nodes if not self.tr.is_asc(i) and (self.tr.nodes[i].get('unknown')
                or self.tr.nodes[i].get('extra')) and i not in self.alloc
                and any(o in self.alloc and self.alloc[o] == 0 for o in self.tr.adj[i])]
        if not gaps:
            self.skipTest('no parse-gap node next to the tree')
        more = dict(self.alloc)
        more[gaps[0]] = 0
        errors, _ = self.lint(more, name='parse_gap')
        self.assertIn('PARSE_GAP_NEW', errors)

    def test_attribute_without_choice(self):
        f = sorted(i for i in self.tr.frontier(self.alloc, 0) if self.tr.nodes[i].get('attr'))
        if not f:
            self.skipTest('no attribute node next to the tree')
        more = dict(self.alloc)
        more[f[0]] = 0
        _, codes = self.lint(more, name='attr_unset')
        self.assertIn('ATTR_UNSET', codes)



@unittest.skipUnless(READY, 'no engine or fixtures configured')
class EngineGems(unittest.TestCase):
    """Support gem swaps in eval (gems.py): they leave no trace, and they give what PoB gives the written file."""

    @classmethod
    def setUpClass(cls):
        from fidelity import dps_groups
        cls.w = E.Worker(CFG, log_name='test_engine_gems.log')
        name = 'g1217_p7_asc8_cfg3.xml'
        if not os.path.isfile(os.path.join(FX, name)):
            name = 'g1217_p7.xml'
        cls.path = os.path.join(FX, name)
        cls.groups = dps_groups(cls.w.load(cls.path), ['Spark', 'Orb of Storms'])
        cls.info = cls.w.call('gems', groups=cls.groups)
        cls.gi = {g['index']: g for g in cls.info['groups']}
        cls.cands = {int(k): v for k, v in cls.info['candidates'].items()}
        cls.meta = {c['key']: c for v in cls.cands.values() for c in v}
        cls.orig = {(g, x['slot']): x['key'] for g in cls.groups for x in cls.gi[g]['gems']
                    if x['support'] and x['enabled']}

    @classmethod
    def tearDownClass(cls):
        cls.w.close()

    def ev(self, changes=()):
        r = self.w.call('eval', add=[], remove=[], gems=[list(c) for c in changes], groups=self.groups, ehp=True)
        r.pop('ms', None)
        return r

    def swaps(self, n):
        """n single swaps, each the first allowed candidate (by key) of another colour than the gem it replaces
        where there is one: the attribute requirements change with the colours."""
        out = []
        for i, sl in enumerate(sorted(self.orig)):
            ok = [c for c in self.cands[sl[0]] if G.allowed(self.orig, sl, c, self.gi[sl[0]], self.meta)]
            other = [c for c in ok if c['color'] != (self.meta.get(self.orig[sl]) or {}).get('color')]
            out.append((sl[0], sl[1], (other or ok)[i % len(other or ok)]))
        return out[:n]

    def test_candidates(self):
        self.assertEqual(sorted(self.cands), sorted(self.groups))
        for g, v in self.cands.items():
            self.assertGreater(len(v), 50)
            self.assertIn(self.orig[(g, 2)], self.meta)        # the build's own supports are candidates too

    def test_gem_swaps_leave_no_trace(self):
        base = self.ev()
        for g, sl, c in self.swaps(6):
            self.ev([(g, sl, c['key'])])
            self.ev([(g, sl, None)])
        self.assertEqual(self.ev(), base)

    def test_fast_swap_matches_the_written_file(self):
        xml = buildxml.load(self.path)
        skill_set = buildxml.active(xml, 'Skills', 'activeSkillSet') or 1
        for g, sl, c in self.swaps(4):
            fast = self.ev([(g, sl, c['key'])])
            names = [x['name'] for x in self.gi[g]['gems']]
            out = os.path.join(CFG['work'], 'test_gems.xml')
            buildxml.save(out, buildxml.set_gems(xml, skill_set, [(names, sl, {
                'name': c['name'], 'gameId': c['gameId'], 'variantId': c['variantId'], 'skillId': c['skillId'],
                'level': c['level']})]))
            full = self.w.call('reload', path=out.replace('\\', '/'), groups=self.groups)
            self.w.load(self.path)
            self.assertEqual(G.max_rel_diff(fast, full), (0.0, None), c['name'])


@unittest.skipUnless(READY, 'no engine or fixtures configured')
class EngineUptime(EngineGems):
    """An eval asked with an uptime model (uptime.py): it leaves no trace, and a curse switched off is PoB's own."""
    test_candidates = test_gem_swaps_leave_no_trace = test_fast_swap_matches_the_written_file = None

    def setUp(self):
        import uptime
        s = self.w.load(self.path)
        model = uptime.Model({'skills': {'Spark': 1, 'Orb of Storms': 1, 'Firestorm': 0.25}, 'upkeep': {
            'Elemental Weakness': {'curse': True}, 'Firestorm': {}, 'Mana Tempest': {'storm': 2}}}, self.groups,
            {g['index']: g['name'] for g in s['groups'] if g['enabled']})
        self.curse = model.upkeep[0]
        self.ask = model.request()
        self.ask['upkeep'] = [dict(u, always=True) for u in self.ask['upkeep']]

    def asked(self, **more):
        r = self.w.call('eval', add=[], remove=[], groups=self.groups, ehp=True, **dict(self.ask, **more))
        r.pop('ms', None)
        return r

    def test_it_leaves_no_trace(self):
        plain, first = self.ev(), self.asked()
        self.assertEqual(self.ev(), plain)
        self.assertEqual(self.asked(), first)
        with self.assertRaises(Exception):          # stops half way: after the config and the curse were changed
            self.asked(upkeep=self.ask['upkeep'][:1] * 2)
        self.assertEqual(self.ev(), plain)
        self.assertEqual(self.asked(), first)

    def test_without_the_curse_is_the_file_without_it(self):
        r = self.asked()
        self.assertLess(r['without']['groups'][0]['CombinedDPS'], r['groups'][0]['CombinedDPS'])
        xml = buildxml.load(self.path)
        out = os.path.join(CFG['work'], 'test_uptime.xml')
        off = buildxml.disable_group(xml, buildxml.active(xml, 'Skills', 'activeSkillSet') or 1, self.curse['name'])
        buildxml.save(out, buildxml.set_config(off, self.ask['config']))
        full = self.w.call('reload', path=out.replace('\\', '/'), groups=self.groups)
        self.assertEqual(G.max_rel_diff(r['without'], full), (0.0, None))


if __name__ == '__main__':
    unittest.main()
