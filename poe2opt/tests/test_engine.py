"""Tests that need the PoB2 engine and the test builds. Skipped when engine.load_config() finds no engine or no
fixtures folder.

usage: python -m unittest discover -s poe2opt/tests

Fixtures (single-loadout files made with poe2opt/fixtures.py from the guide's build code):
  g1217_p1.xml ... g1217_p8.xml   every page of the guide (12-17 version)
  g1217_p7_asc8.xml               page 7 with the ascendancy completed to 8 points
  g1217_p7_asc8_cfg.xml           the same with "Shocked / Chilled an enemy Recently" turned on in Config
  current_set2.xml                (optional) a character with its utility skills ticked for weapon set II only
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import buildxml  # noqa: E402
import engine as E  # noqa: E402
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


if __name__ == '__main__':
    unittest.main()
