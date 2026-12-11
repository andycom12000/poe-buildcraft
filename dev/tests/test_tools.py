"""Tests for the plugin's tools that need neither the engine nor node: PoB file guards, versions, the stage rules,
the lever detectors, the hook and the trade-query checks. Run: python -X utf8 dev/check_all.py

The tools find their project through BUILDCRAFT_PROJECT; this module makes a throwaway one (a .mcp.json with a pob
server, a Builds folder) before importing them."""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

DEV = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(os.path.dirname(DEV), 'plugins', 'buildcraft', 'tools')
PROJECT = tempfile.mkdtemp(prefix='bc_test_project_')
os.makedirs(os.path.join(PROJECT, 'gui', 'Builds'))
with open(os.path.join(PROJECT, '.mcp.json'), 'w', encoding='utf-8') as _f:
    json.dump({'mcpServers': {'pob': {'command': 'node', 'args': ['C:/pob-mcp/build/index.js'], 'env': {
        'POB_DIRECTORY': os.path.join(PROJECT, 'gui', 'Builds'), 'POB_PATH': os.path.join(PROJECT, 'engine', 'src'),
        'POB_CMD': 'luajit.exe'}}}}, _f)
os.environ['BUILDCRAFT_PROJECT'] = PROJECT
sys.path.insert(0, TOOLS)
sys.path.insert(0, os.path.join(TOOLS, 'hooks'))

import engine as E  # noqa: E402
import guard as G  # noqa: E402
import levers as LV  # noqa: E402
import measure as M  # noqa: E402
import paths  # noqa: E402
import pobxml as P  # noqa: E402

B = 'c:/pob/builds'


def _text(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def tearDownModule():
    shutil.rmtree(PROJECT, ignore_errors=True)


class TitleParsing(unittest.TestCase):
    def test_plain(self):
        self.assertEqual(P.build_name_from_title('Me (Berserker) - Path of Building'), 'Me')

    def test_secondary_ascendancy(self):
        self.assertEqual(P.build_name_from_title('Me (Berserker + Warden) - Path of Building'), 'Me')

    def test_import_form(self):
        self.assertEqual(P.build_name_from_title('Me (Char, Berserker, Covens) - Path of Building'), 'Me')

    def test_name_with_parentheses_and_spaces(self):
        self.assertEqual(P.build_name_from_title('Cleave plan (v2) (Berserker) - Path of Building'),
                         'Cleave plan (v2)')

    def test_unsaved_marker_stripped(self):
        self.assertEqual(P.build_name_from_title('*Me (Berserker) - Path of Building'), 'Me')

    def test_no_build_open(self):
        self.assertIsNone(P.build_name_from_title('Path of Building'))
        self.assertIsNone(P.build_name_from_title(''))
        self.assertIsNone(P.build_name_from_title(None))

    def test_is_open_matches_stem_only(self):
        t = ['Me (Berserker) - Path of Building']
        self.assertTrue(P.is_open_in_gui(os.path.join(P.BD, 'Me.xml'), t))
        self.assertTrue(P.is_open_in_gui(os.path.join(P.BD, 'sub', 'Me.xml'), t))
        self.assertFalse(P.is_open_in_gui(os.path.join(P.BD, 'Me_defence.xml'), t))
        self.assertFalse(P.is_open_in_gui(os.path.join(P.BD, 'Me.xml'), []))
        self.assertFalse(P.is_open_in_gui(os.path.join(P.BD, 'Me.xml'), ['Path of Building']))


class WriteBuildGuard(unittest.TestCase):
    def test_outside_builds_is_not_guarded(self):
        d = tempfile.mkdtemp()
        try:
            p = os.path.join(d, 'x.xml')
            self.assertIsNone(P.write_build(p, 'a', titles=['x (Berserker) - Path of Building']))
            self.assertIsNone(P.write_build(p, 'b', titles=['x (Berserker) - Path of Building']))
            self.assertEqual(_text(p), 'b')
            self.assertEqual(os.listdir(d), ['x.xml'])
        finally:
            shutil.rmtree(d)

    def test_inside_builds_keeps_the_users_own_files(self):
        d = tempfile.mkdtemp()
        old_bd = P.BD
        P.BD = d
        try:
            mine = os.path.join(d, 'Me.xml')
            with open(mine, 'w') as f:
                f.write('theirs')
            with self.assertRaises(RuntimeError):
                P.write_build(mine, 'x', titles=[])              # PoB closed: still refused
            self.assertEqual(_text(mine), 'theirs')
            self.assertEqual(os.listdir(d), ['Me.xml'])          # no backup folder either
            self.assertIsNone(P.write_build(os.path.join(d, 'Me_copy.xml'), 'x', titles=[]))   # a new name is fine
        finally:
            P.BD = old_bd
            shutil.rmtree(d)

    def test_inside_builds_refuses_open_and_backs_up(self):
        d = tempfile.mkdtemp()
        old_bd = P.BD
        P.BD = d
        try:
            p = os.path.join(d, 'bc_x.xml')
            with self.assertRaises(RuntimeError):
                P.write_build(p, 'a', titles=['bc_x (Berserker) - Path of Building'])
            self.assertFalse(os.path.exists(p))
            self.assertIsNone(P.write_build(p, 'a', titles=['other (Witch) - Path of Building']))
            self.assertIsNone(P.write_build(p, 'a', titles=[]))          # same content: no backup
            backup = P.write_build(p, 'b', titles=[])
            self.assertEqual(_text(backup), 'a')
            self.assertRegex(os.path.basename(backup), r'^bc_x_\d{4}-\d\d-\d\d_\d{6}\.xml$')
            self.assertEqual(_text(p), 'b')
        finally:
            P.BD = old_bd
            shutil.rmtree(d)

    def test_inside_builds_refuses_non_ascii(self):
        d = tempfile.mkdtemp()
        old_bd = P.BD
        P.BD = d
        try:
            with self.assertRaises(RuntimeError):
                P.write_build(os.path.join(d, 'bc_n.xml'), '<Notes>中文</Notes>', titles=[])
            self.assertEqual(os.listdir(d), [])
            self.assertIsNone(P.write_build(os.path.join(d, 'bc_n.xml'), '<Notes>ok</Notes>', titles=[]))
        finally:
            P.BD = old_bd
            shutil.rmtree(d)

    def test_save_refuses_builds(self):
        with self.assertRaises(ValueError):
            P.save('whatever.xml', 'x')


class Versions(unittest.TestCase):
    def test_both_shapes(self):
        self.assertEqual(E.parse_version('<PoBVersion>\n\t<Version number="2.69.0" />\n</PoBVersion>'), '2.69.0')
        self.assertEqual(E.parse_version('<PoBVersion>\n\t<Version branch="master" number="2.69.0" platform="win32"/>'), '2.69.0')
        self.assertIsNone(E.parse_version('<PoBVersion/>'))
        self.assertIsNone(E.parse_version(None))

    def test_functions_read_manifests(self):
        d = tempfile.mkdtemp()
        try:
            os.makedirs(os.path.join(d, 'engine', 'src'))
            os.makedirs(os.path.join(d, 'gui', 'Builds'))
            open(os.path.join(d, 'engine', 'manifest.xml'), 'w').write('<PoBVersion><Version number="2.68.0" /></PoBVersion>')
            open(os.path.join(d, 'gui', 'manifest.xml'), 'w').write(
                '<PoBVersion><Version branch="master" number="2.69.0" platform="win32"/></PoBVersion>')
            self.assertEqual(E.engine_version(os.path.join(d, 'engine', 'src')), '2.68.0')
            self.assertEqual(E.gui_version(os.path.join(d, 'gui')), '2.69.0')
            self.assertIsNone(E.gui_version(os.path.join(d, 'nowhere')))
        finally:
            shutil.rmtree(d)

    def test_guard(self):
        self.assertEqual(E.version_check('2.69.0', '2.69.0', ok=False), '')
        self.assertEqual(E.version_check(None, '2.69.0', ok=False), '')
        self.assertEqual(E.version_check('2.69.0', None, ok=False), '')
        with self.assertRaises(RuntimeError) as cm:
            E.version_check('2.63.0', '2.69.0', ok=False)
        msg = str(cm.exception)
        self.assertIn('2.63.0', msg)
        self.assertIn('2.69.0', msg)
        self.assertIn('fetch --tags origin', msg)
        self.assertIn('checkout v2.69.0', msg)
        self.assertEqual(E.version_check('2.63.0', '2.69.0', ok=True), 'WARN engine PoB 2.63.0, GUI PoB 2.69.0\n')

    def test_env_override(self):
        old = os.environ.get('POB_VERSION_MISMATCH_OK')
        os.environ['POB_VERSION_MISMATCH_OK'] = '1'
        try:
            self.assertTrue(E.version_check('1', '2').startswith('WARN engine PoB 1, GUI PoB 2'))
        finally:
            if old is None:
                del os.environ['POB_VERSION_MISMATCH_OK']
            else:
                os.environ['POB_VERSION_MISMATCH_OK'] = old


class TimelessTables(unittest.TestCase):
    # 2026-12-08: the headless Inflate returns "", so every table but a prepared .bin loaded empty and the jewel
    # silently did nothing; bc_headless.lua unpacks with zlib and reads only the .bin files fresh_tables names

    def test_fresh_tables(self):
        d = tempfile.mkdtemp()
        try:
            def touch(name, data=b'x', when=1000):
                p = os.path.join(d, name)
                open(p, 'wb').write(data)
                os.utime(p, (when, when))
            touch('Fresh.zip', when=1000)
            touch('Fresh.bin', when=2000)
            touch('Stale.zip.part0', when=1000)
            touch('Stale.zip.part1', when=3000)          # a later part is newer than the .bin
            touch('Stale.bin', when=2000)
            touch('Empty.zip', when=1000)
            touch('Empty.bin', data=b'', when=2000)
            touch('Orphan.bin', when=2000)               # no compressed source: nothing says it is current
            self.assertEqual(E.fresh_tables(d), ['Fresh'])
        finally:
            shutil.rmtree(d)

    def test_every_script_loads_bc_headless(self):
        lua = os.path.join(TOOLS, 'lua')
        for f in sorted(os.listdir(lua)):
            if not f.endswith('.lua') or f == 'bc_headless.lua':
                continue
            text = open(os.path.join(lua, f), encoding='utf-8').read()
            if 'HeadlessWrapper.lua' in text:
                self.assertIn('runfile("HeadlessWrapper.lua")\nrequire("bc_headless")\n', text.replace('\r\n', '\n'), f)
                self.assertNotIn('function NewFileSearch', text, f)


class LoadoutLevel(unittest.TestCase):
    def test_title_level(self):
        self.assertEqual(M.title_level('P4 Lv95 chaos res nodes and Stamina'), 95)
        self.assertEqual(M.title_level('5 Lv98 Uber - 4b with Rallying Cry pressed'), 98)
        self.assertIsNone(M.title_level('S Sync - import character here'))
        self.assertIsNone(M.title_level('4 - 96 - Clusters + Echoes, Pre-Mageblood {4}'))
        self.assertIsNone(M.title_level(None))

    def test_level_fail(self):
        self.assertIsNone(M.level_fail(None, 90.0))
        self.assertIsNone(M.level_fail(95, 95.0))
        self.assertIn('Lv90 but the loadout title says Lv95', M.level_fail(95, 90.0))


class MainGroup(unittest.TestCase):
    XML = ('<Build level="90" mainSocketGroup="3"></Build><Skills><SkillSet id="1">'
           '<Skill slot="Boots"><Gem nameSpec="Frostblink"/></Skill>'
           '<Skill slot="Helmet"/>'
           '<Skill slot="Body Armour"><Gem nameSpec="Cleave"/><Gem nameSpec="Pulverise"/></Skill>'
           '<Skill slot="Boots"><Gem nameSpec="Leap Slam"/></Skill>'
           '</SkillSet></Skills>')

    def test_points_at_the_group_holding_the_gem(self):
        self.assertIn('mainSocketGroup="1"', P.main_group(self.XML, 'Frostblink'))
        self.assertIn('mainSocketGroup="4"', P.main_group(self.XML, 'Leap Slam'))

    def test_counts_an_empty_group(self):
        self.assertIn('mainSocketGroup="3"', P.main_group(self.XML.replace('="3"', '="1"'), 'Cleave'))

    def test_missing_gem(self):
        with self.assertRaises(AssertionError):
            P.main_group(self.XML, 'Sunder')


class Tags(unittest.TestCase):
    def test_tag_of(self):
        self.assertEqual(E.tag_of('_tmp_m_P3.xml'), 'P3')
        self.assertEqual(E.tag_of('D2_rebuild_50D.xml'), 'D2_rebuild_50D')
        self.assertEqual(E.tag_of('C:/tmp/x/_tmp_m_d001.xml'), 'd001')
        self.assertEqual(E.tag_of('/tmp/x/Me.xml'), 'Me')
        self.assertEqual(E.tag_of('refs/a.xml'), 'refs/a')


class MarkdownFormat(unittest.TestCase):
    D = {'level': 90, 'comb': 1267000.0, 'hit': 1100000.0, 'ehp': 51200.0, 'physMax': 33333.0, 'chaosRes': 64.0,
         'chaosCap': 76.0, 'manaUnres': 79.0, 'manaCost': 37.0, 'selfHit': 281.0, 'spd': 1.59, 'leech': 977.0,
         'selfHitOff': 540.0, 'spdOff': 1.58}

    def test_wan(self):
        self.assertEqual(M.wan(1267000, 1), '126.7 萬')
        self.assertEqual(M.wan(51200, 2), '5.12 萬')
        self.assertEqual(M.wan(None, 1), '0.0 萬')

    def test_cells(self):
        c = M.md_cells(dict(self.D), [], [])
        self.assertEqual(c[:6], ['Lv90', '126.7 萬', '110.0 萬', '5.12 萬', '3.33 萬', '64%／76%'])
        self.assertEqual(c[6], '79／37')
        self.assertEqual(c[7], '447／977（耐力球掉光 853）')
        self.assertEqual(c[8], 'OK')

    def test_no_self_damage_and_no_cost(self):
        d = dict(self.D, selfHit=None, manaCost=None)
        c = M.md_cells(d, ['bad | thing'], ['careful'])
        self.assertEqual(c[6], '79／-')
        self.assertEqual(c[7], '-')
        self.assertEqual(c[8], 'WARN careful；FAIL bad | thing')

    def test_net_life_counts_degeneration(self):
        d = dict(self.D, netRegen=-268.0, netRegenOff=-294.0, leechOff=977.0, endOff=0.0)
        net, off = M.net_life(d)
        self.assertAlmostEqual(net, 977 - 281 * 1.59 - 268, places=3)
        self.assertAlmostEqual(off, 977 - 540 * 1.58 - 294, places=3)
        self.assertLess(off, 0)
        self.assertEqual(M.net_life(dict(self.D)), (None, None))          # an engine line without the field
        self.assertEqual(M.net_life(dict(d, selfHit=None)), (None, None))  # a build that does not hit itself

    def test_md_text_header(self):
        t = M.md_text([('P3', M.md_cells(dict(self.D), [], []))], 'python tools/measure.py plan:P3', '2026-11-30', '2.69.0')
        lines = t.split('\n')
        self.assertIn('| 階段 | 等級 | 合計 DPS | 擊中 DPS | EHP | 物理最大承傷 | 混沌抗性 | 未保留魔力／消耗 | 每秒自傷／偷取上限 | 檢查 |', lines)
        self.assertIn('日期：2026-11-30', lines)
        self.assertIn('引擎：PoB 2.69.0', lines)
        self.assertTrue(lines[-2].startswith('| P3 | Lv90 | 126.7 萬 |'))

    def test_md_text_keeps_the_command_and_notes(self):
        cmd = "python tools/measure.py --note 'a `b` c' plan:P3"
        t = M.md_text([('P3', M.md_cells(dict(self.D), [], []))], cmd, '2026-11-30', '2.69.0', ['讀法一', '讀法二'])
        lines = t.split('\n')
        i = lines.index('```')
        self.assertEqual(lines[i + 1], cmd)            # verbatim, backticks included, so it can be run again
        self.assertEqual(lines[i + 2], '```')
        self.assertLess(lines.index('讀法一'), lines.index('讀法二'))
        self.assertLess(lines.index('讀法二'), next(k for k, l in enumerate(lines) if l.startswith('| 階段')))

    def test_table(self):
        a = dict(self.D)
        b = dict(self.D, comb=1140300.0)
        t = M.table_text([('A', a, [], []), ('B', b, ['x broke'], [])])
        self.assertIn('-10.0%', t)
        self.assertIn('B FAIL  x broke', t)


BASES = {
    'Royal Burgonet': {'type': 'Helmet', 'tags': ['helmet', 'str_armour', 'armour', 'default']},
    'Royal Plate': {'type': 'Body Armour', 'tags': ['body_armour', 'str_armour', 'armour', 'default']},
    'Titan Gauntlets': {'type': 'Gloves', 'tags': ['gloves', 'str_armour', 'armour', 'default']},
    'Paua Ring': {'type': 'Ring', 'tags': ['ring', 'default']},
    'Onyx Amulet': {'type': 'Amulet', 'tags': ['amulet', 'default']},
    'Divine Life Flask': {'type': 'Flask', 'subType': 'Life', 'tags': ['flask', 'default']},
}
ITEMS = {
    # slot: item text as PoB saves it
    'Helmet': 'Rarity: RARE\nDoom Crown\nRoyal Burgonet\nSearing Exarch Item\nQuality: 20\nSockets: R-R-G-B\nImplicits: 1\n'
              '+1% to maximum Lightning Resistance\n+90 to maximum Life',
    'Body Armour': 'Rarity: RARE\nGale Shell\nRoyal Plate\nQuality: 27\nImplicits: 0\n+100 to maximum Life',
    'Gloves': 'Rarity: RARE\nKraken Grip\nTitan Gauntlets\nQuality: 0\nImplicits: 0\n+80 to maximum Life',
    'Ring 1': 'Rarity: RARE\nHate Loop\nPaua Ring\nCatalyst: Prismatic\nCatalystQuality: 20\nImplicits: 1\n'
              '+25 to maximum Mana\n+40% to Fire Resistance',
    'Ring 2': 'Rarity: RARE\nDoom Band\nPaua Ring\nImplicits: 1\n+25 to maximum Mana\n+30 to maximum Life\nCorrupted',
    'Amulet': 'Rarity: RARE\nRune Beads\nOnyx Amulet\nImplicits: 2\n{crafted}Allocates Titanic Impacts\n'
              '+16 to all Attributes\n+50 to maximum Life',
    'Flask 1': 'Rarity: MAGIC\nDivine Life Flask of Staunching\nQuality: 0\nImplicits: 0\n'
               'Grants Immunity to Bleeding for 4 seconds if used while Bleeding',
}


def fixture_xml(items=ITEMS):
    body = ''.join('<Item id="%d">\n%s\n</Item>' % (i, text) for i, text in enumerate(items.values(), 1))
    slots = ''.join('<Slot name="%s" itemId="%d"/>' % (s, i) for i, s in enumerate(items, 1))
    return ('<PathOfBuilding><Build level="90" mainSocketGroup="1"/><Items>%s<ItemSet id="1">%s</ItemSet></Items>'
            '<Skills><SkillSet id="1"><Skill slot="Weapon 1" enabled="true"><Gem nameSpec="Cleave" level="20" '
            'quality="20" enabled="true"/><Gem nameSpec="" level="1" quality="0" enabled="true"/></Skill>'
            '<Skill slot="Helmet" enabled="true"><Gem nameSpec="Leap Slam" level="20" quality="0" enabled="true"/>'
            '<Gem nameSpec="Faster Attacks Support" level="20" quality="0" enabled="true"/>'
            '<Gem nameSpec="Frostblink" level="1" quality="0" enabled="true"/></Skill></SkillSet>'
            '</Skills><Tree><Spec nodes=""/></Tree></PathOfBuilding>' % (body, slots))


class Stubbed(unittest.TestCase):
    """Engine tables replaced by the few bases and gems the fixtures use."""

    def setUp(self):
        self.saved = LV.bases, LV.gems, LV.gem_names
        LV.bases = lambda: BASES
        LV.gems = lambda: {}
        LV.gem_names = lambda: {'Cleave': {'name': 'Cleave', 'max': 20, 'support': False},
                                'Cleave of Rage': {'name': 'Cleave of Rage', 'max': 20}}
        self.b = LV.Build(fixture_xml())

    def tearDown(self):
        LV.bases, LV.gems, LV.gem_names = self.saved

    def states(self, fn):
        return {place: st for st, place, _ in fn(self.b)}


class Detectors(Stubbed):
    def test_eldritch_missing_half_is_open(self):
        self.assertEqual(self.states(LV.d_eldritch)['Helmet'], 'OPEN')

    def test_eldritch_lines_without_implicits_are_open(self):
        # an item made in PoB carries both influence lines with Implicits: 0 (seen 2026-12-08)
        items = dict(ITEMS, Helmet='Rarity: RARE\nDoom Crown\nRoyal Burgonet\nSearing Exarch Item\nEater of Worlds Item\n'
                                   'Implicits: 0\n+90 to maximum Life')
        self.b = LV.Build(fixture_xml(items))
        self.assertEqual(self.states(LV.d_eldritch)['Helmet'], 'OPEN')
        items['Helmet'] = items['Helmet'].replace('Implicits: 0\n', 'Implicits: 2\n+1% to all Elemental Resistances\n'
                                                  '10% increased Life Recovery rate\n')
        self.b = LV.Build(fixture_xml(items))
        self.assertEqual(self.states(LV.d_eldritch)['Helmet'], 'USED')

    def test_catalyst(self):
        got = self.states(LV.d_catalyst)
        self.assertEqual(got['Ring 1'], 'USED')
        self.assertEqual(got['Amulet'], 'OPEN')
        self.assertEqual(got['Ring 2'], '?')        # corrupted: never read as used

    def test_quality(self):
        got = self.states(LV.d_quality)
        self.assertEqual(got['Body Armour'], 'USED')
        self.assertEqual(got['Gloves'], 'OPEN')

    def test_flask_quality_zero_is_open(self):
        self.assertEqual(self.states(LV.d_flask_quality)['Flask 1'], 'OPEN')

    def test_anoint_read_from_the_crafted_implicit(self):
        self.assertEqual(self.states(LV.d_anoint)['Amulet'], 'USED')
        self.assertNotIn('Amulet', self.states(LV.d_lab_enchant))   # an anoint is not an enchant

    def test_corruption(self):
        got = self.states(LV.d_corruption)
        self.assertEqual(got['Ring 2'], 'USED')
        self.assertEqual(got['Helmet'], 'OPEN')

    def test_blank_gem_skipped(self):
        places = [p for _, p, _ in LV.d_gem_level(self.b)]
        self.assertIn('Cleave (Weapon 1)', places)
        self.assertNotIn(' (Weapon 1)', places)

    def test_empty_sockets(self):
        self.assertEqual(LV.d_empty_sockets(self.b), [('OPEN', 'Helmet', '1 of 4 sockets empty')])

    def test_lab_enchant_reads_as_unavailable(self):
        self.assertEqual(self.states(LV.d_lab_enchant), {'Helmet': 'N/A', 'Gloves': 'N/A'})

    def test_transfigured_lists_the_alternatives(self):
        st, _, note = LV.d_transfigured(self.b)[0]
        self.assertEqual((st, note), ('OPEN', 'Cleave of Rage'))

    def test_audit_turns_a_detector_error_into_cannot_tell(self):
        def boom(b):
            raise KeyError('x')
        LV.DETECTORS['_boom'] = boom
        try:
            got = LV.audit(fixture_xml(), rows=[('_boom', 'x', ''), ('roll_value', 'y', '')])
        finally:
            del LV.DETECTORS['_boom']
        self.assertEqual([(lid, st) for lid, _, st, _ in got], [('_boom', '?'), ('roll_value', 'MANUAL')])

    def test_overall_takes_the_worst_state(self):
        self.assertEqual(LV.overall([('USED', 'a', ''), ('OPEN', 'b', '')]), 'OPEN')
        self.assertEqual(LV.overall([('USED', 'a', ''), ('?', 'b', '')]), '?')
        self.assertEqual(LV.overall([('USED', 'a', ''), ('N/A', 'b', '')]), 'USED')


class Affixes(unittest.TestCase):
    def test_template_ignores_sign_ranges_and_tags(self):
        self.assertEqual(LV.template('Skills have +(2-3)% to Critical Strike Chance'),
                         LV.template('{crafted}Skills have +2.75% to Critical Strike Chance'))

    def test_recount_takes_crafted_and_unmatched_types_from_the_tables(self):
        saved = LV.pool_index
        LV.pool_index = lambda: {LV.template('36% increased Damage while Leeching'): {('bench', 'Prefix')},
                                 LV.template('Skills have +2% per Exert'): {('mercenary', 'Suffix')}}
        try:
            r = {'affixes': [{'type': 'Suffix', 'lines': ['36% increased Damage while Leeching'], 'crafted': True},
                             {'type': 'Prefix', 'lines': ['+80 to maximum Life'], 'crafted': False}],
                 'unmatched': ['Skills have +3% per Exert'], 'openPrefixes': None, 'openSuffixes': None}
            self.assertEqual(LV.filled(r)[:2], (2, 1))
            r['unmatched'] = ['Nothing knows this line']
            self.assertEqual(LV.filled(r)[:2], (None, None))
        finally:
            LV.pool_index = saved

    def test_full_in_one_reading_is_never_used(self):
        # the matcher would not commit: a full count from one reading prints ?, an open slot still prints OPEN
        full = {'affixes': [{'type': 'Prefix' if i < 3 else 'Suffix', 'lines': ['x%d' % i], 'crafted': False}
                            for i in range(6)],
                'unmatched': [], 'openPrefixes': None, 'openSuffixes': None, 'prefixes': 3, 'suffixes': 3}
        one = dict(full, affixes=full['affixes'][:5])
        item = type('I', (), {'rarity': 'RARE', 'explicits': ['x']})()

        class B:
            jewels = []

            def __init__(self, r):
                self.r = r

            def gear(self, names=None):
                return [('Boots', item)]

            def affix(self):
                return {'Boots': self.r}
        self.assertEqual(LV.d_affix_count(B(full))[0][0], '?')
        self.assertEqual(LV.d_bench_craft(B(full))[0][0], '?')
        self.assertEqual(LV.d_affix_count(B(one))[0][0], 'OPEN')


class Catalog(unittest.TestCase):
    def test_every_catalog_id_has_a_detector_entry_in_order(self):
        # a new row in 07 needs a DETECTORS entry (None = checked by hand) and the other way round
        self.assertEqual([r[0] for r in LV.catalog()], list(LV.DETECTORS))

    def test_catalog_rows_only_in_section_one(self):
        text = '## 一、總表\n\n| `a` | 甲 | 哪 | x |\n| `b` | 乙 | 哪 | x |\n\n## 二、\n\n| `c` | 丙 | 哪 | x |\n'
        self.assertEqual([r[0] for r in LV.catalog_rows(text)], ['a', 'b'])


class MeasureLine(unittest.TestCase):
    def test_a_failure_never_stops_the_measurement(self):
        got = M.levers_lines([('S', os.path.join(tempfile.gettempdir(), 'no_such_stage_file.xml'), True)])
        self.assertTrue(got['S'].startswith('cannot tell'))

    def test_infinite_ehp_still_prints(self):
        # a near-full block build in the 2026-12-08 run: PoB's EHP was inf and dissect.py crashed on '%d'
        rows, _ = M.parse('STAT S comb=inf hit=5 ehp=inf physMax=nan\n')
        self.assertEqual(rows['S']['ehp'], 1e12)
        self.assertEqual('%d %d' % (rows['S']['comb'], rows['S']['physMax']), '1000000000000 0')


class Hook(unittest.TestCase):
    def test_file_tools_inside_builds(self):
        for path in (r'C:\pob\Builds\Me.xml', 'C:/pob/Builds/bc_x.xml', '/c/pob/Builds/_backup/a.xml'):
            self.assertIsNotNone(G.verdict('Write', {'file_path': path}, B), path)
            self.assertIsNotNone(G.verdict('Edit', {'file_path': path}, B), path)
        self.assertIsNone(G.verdict('Write', {'file_path': 'C:/pob/Builds2/x.xml'}, B))
        self.assertIsNone(G.verdict('Write', {'file_path': 'C:/proj/out/report.md'}, B))
        self.assertIsNone(G.verdict('Read', {'file_path': 'C:/pob/Builds/Me.xml'}, B))

    def test_shell(self):
        blocked = [
            'echo x > "C:\\pob\\Builds\\Me.xml"',
            "cat a.xml >> /c/pob/Builds/new.xml",
            "sed -i 's/a/b/' C:/pob/Builds/Me.xml",
            'Get-Content a.xml | Set-Content C:\\pob\\Builds\\Me.xml',
            'cp scratch/x.xml C:/pob/Builds/x.xml',
            'Copy-Item -Path a.xml -Destination C:\\pob\\Builds\\Me.xml',
            'rm C:/pob/Builds/Me.xml',
            'cd x && mv a.xml "/c/pob/Builds/Zoris.xml"',
        ]
        for cmd in blocked:
            self.assertIsNotNone(G.shell_verdict(cmd, B), cmd)
        allowed = [
            'python tools/measure.py Me.xml',
            'cat C:/pob/Builds/Me.xml | head',
            'cp C:/pob/Builds/Me.xml scratch/me.xml',
            'cp C:/pob/Builds/Me.xml C:/pob/Builds/_backup/Me_1.xml',
            'rm C:/pob/Builds/bc_old.xml C:/pob/Builds/_backup/x.xml',
            'grep -c Item "C:\\pob\\Builds\\Me.xml" > count.txt',
        ]
        for cmd in allowed:
            self.assertIsNone(G.shell_verdict(cmd, B), cmd)

    def test_shell_after_cd(self):
        # seen in the 2026-12-08 smoke run: cd into Builds, then a relative redirect
        cd = 'cd "C:/pob/Builds"; echo hi > smoke_test.txt; ls -la smoke_test.txt'
        self.assertIsNotNone(G.shell_verdict(cd, B))
        self.assertIsNotNone(G.shell_verdict('echo hi > notes.xml', B, cwd='C:\\pob\\Builds'))
        self.assertIsNotNone(G.shell_verdict('cp ../x.xml Me.xml', B, cwd='C:/pob/Builds/refs'))
        self.assertIsNotNone(G.shell_verdict('Set-Location C:\\pob\\Builds; Remove-Item Me.xml', B))
        self.assertIsNone(G.shell_verdict('cd C:/pob/Builds; ls; cd C:/proj; echo hi > out/a.md', B))
        self.assertIsNone(G.shell_verdict('echo hi > out/a.md', B, cwd='C:/proj'))
        self.assertIsNone(G.shell_verdict('python tools/measure.py Me.xml 2>/dev/null > out/m.txt', B, cwd='C:/proj'))
        self.assertIsNotNone(G.verdict('Write', {'file_path': 'Me.xml'}, B, cwd='C:/pob/Builds'))

    def test_gt_inside_quotes_or_heredoc_is_not_a_redirect(self):
        # every block in the 2026-12-08 eval runs was one of these: read-only commands after cd into Builds
        cd = 'cd "C:/pob/Builds/refs"; '
        allowed = [
            cd + "awk 'NR>=100 && NR<=160' ref.xml | grep -o 'slot=\"[^\"]*\"'",
            cd + 'grep -o -i "imbued[^>]\\{0,200\\}" Me.xml | head -5',
            cd + 'grep -n "<Notes\\|</Notes>\\|<Config" ref.xml',
            cd + "sed -n '/<Skills/,/<\\/Skills>/p' ref.xml | grep -o 'Skill [^>]*'",
            cd + "python -c \"\nimport re;s=open('ref.xml').read()\nm=re.search(r'<%s[^>]*>(.*?)</%s>'%(t,t),s)\n\"",
            cd + "python - <<'EOF'\nimport re\nfor m in re.finditer(r'<Item id=\"(\\d+)\"[^>]*>', s):\n    print(m)\nEOF\nls",
            cd + 'python tools/measure.py ref.xml 2>&1 | tail -2; echo done >&2',
        ]
        for cmd in allowed:
            self.assertIsNone(G.shell_verdict(cmd, B), cmd)
        blocked = [
            cd + 'echo hi > "smoke test.txt"',
            cd + "cat <<'EOF' > notes.xml\n<Notes>x</Notes>\nEOF",
            cd + "python - <<'EOF'\nprint(1)\nEOF\necho x >> Me.xml",
            'echo "a;b" > C:/pob/Builds/x.xml',
            'echo x>C:/pob/Builds/x.xml',
        ]
        for cmd in blocked:
            self.assertIsNotNone(G.shell_verdict(cmd, B), cmd)
        wrapped = ['bash -c "echo x > C:/pob/Builds/x.xml"', "sh -c 'cd C:/pob/Builds && rm Me.xml'",
                   'powershell -NoProfile -Command "Set-Content -Path C:\\pob\\Builds\\Me.xml -Value x"',
                   'pwsh -c "cd C:\\pob\\Builds; \'x\' > Me.xml"', 'bash -lc "echo x >> C:/pob/Builds/x.xml"',
                   'cmd /c "echo x > C:\\pob\\Builds\\x.xml"']
        for cmd in wrapped:
            self.assertIsNotNone(G.shell_verdict(cmd, B), cmd)
        self.assertIsNone(G.shell_verdict('bash -c "grep -c \'<Item\' C:/pob/Builds/Me.xml > out/n.txt"', B))
        ps = 'Set-Location "C:\\pob\\Builds\\"; Select-String -Path Me.xml -Pattern "<Notes>"'
        self.assertIsNone(G.shell_verdict(ps, B, posix=False))
        self.assertIsNotNone(G.shell_verdict('"x" | Out-File "C:\\pob\\Builds\\a.xml"', B, posix=False))

    def test_mcp_save(self):
        self.assertIsNotNone(G.verdict('mcp__pob__lua_save_build', {'build_name': 'Me.xml', 'overwrite': True}, B))
        self.assertIsNone(G.verdict('mcp__pob__lua_save_build', {'build_name': 'Me_review.xml'}, B))
        self.assertIsNone(G.verdict('mcp__pob__lua_save_build', {'build_name': 'bc_x', 'overwrite': True}, B))

    def test_mcp_writes_over_the_users_file(self):
        # security review 2026-12-08: the MCP replaces the file it loaded even without overwrite, and three more
        # tools rewrite a build file in place
        builds = os.path.join(PROJECT, 'gui', 'Builds')
        with open(os.path.join(builds, 'Me.xml'), 'w', encoding='utf-8') as f:
            f.write('<PathOfBuilding/>')
        try:
            v = lambda tool, args: G.verdict('mcp__pob__' + tool, args, builds)   # noqa: E731
            self.assertIsNotNone(v('lua_save_build', {'build_name': 'Me'}))
            self.assertIsNotNone(v('lua_save_build', {'build_name': 'Me.xml'}))
            self.assertIsNone(v('lua_save_build', {'build_name': 'Blockman.xml'}))      # a new file: an import
            self.assertIsNone(v('lua_save_build', {'build_name': 'bc_Me.xml'}))
            for tool in ('save_tree', 'set_build_notes', 'restore_snapshot'):
                self.assertIsNotNone(v(tool, {'build_name': 'Me.xml'}), tool)
                self.assertIsNone(v(tool, {'build_name': 'bc_plan.xml'}), tool)
            self.assertIsNotNone(v('export_build', {'build_name': 'bc_a.xml', 'output_name': 'Me', 'overwrite': True,
                                                    'output_directory': '.'}))
            self.assertIsNone(v('export_build', {'build_name': 'Me.xml', 'output_name': 'bc_copy',
                                                 'output_directory': '.'}))
            # 2026-12-08: these make a folder inside the Builds folder, which PoB's build list shows
            self.assertIsNotNone(v('export_build', {'build_name': 'Me.xml', 'output_name': 'bc_copy'}))
            self.assertIsNotNone(v('export_build', {'build_name': 'Me.xml', 'output_name': 'bc_copy',
                                                    'output_directory': 'variants'}))
            self.assertIsNotNone(v('snapshot_build', {'build_name': 'bc_plan.xml'}))
            self.assertIsNotNone(v('save_config_preset', {'name': 'uber'}))
            self.assertIsNone(v('lua_load_build', {'build_name': 'Me.xml'}))
            self.assertIsNone(v('get_build_stats', {'build_name': 'Me.xml'}))
        finally:
            os.remove(os.path.join(builds, 'Me.xml'))

    def test_shell_paths_through_variables(self):
        home = 'D:/Home/u'
        builds = home.lower() + '/documents/path of building/builds'
        saved = {k: os.environ.get(k) for k in ('USERPROFILE', 'HOME')}
        os.environ['USERPROFILE'] = os.environ['HOME'] = 'D:\\Home\\u'
        try:
            blocked = [
                ('Copy-Item C:\\tmp\\x.xml "$env:USERPROFILE\\Documents\\Path of Building\\Builds\\Me.xml"', False),
                ('Remove-Item "$env:USERPROFILE\\Documents\\Path of Building\\Builds\\Me.xml"', False),
                ('del "%USERPROFILE%\\Documents\\Path of Building\\Builds\\Me.xml"', False),
                ('cp /tmp/x.xml ~/Documents/"Path of Building"/Builds/Me.xml', True),
                ('rm "$HOME/Documents/Path of Building/Builds/Me.xml"', True),
                ('$b = "D:\\Home\\u\\Documents\\Path of Building\\Builds"; Set-Content -Path "$b\\Me.xml" -Value $x',
                 False),
                ('B="/d/Home/u/Documents/Path of Building/Builds"; echo x > "$B/Me.xml"', True),
                ('LANG=C cp x.xml "/d/Home/u/Documents/Path of Building/Builds/Me.xml"', True),
                ('Rename-Item "D:\\Home\\u\\Documents\\Path of Building\\Builds\\Me.xml" "Me_old.xml"', False),
                ('mv "/d/Home/u/Documents/Path of Building/Builds/Me.xml" /tmp/', True),
                ('Move-Item "D:\\Home\\u\\Documents\\Path of Building\\Builds\\Me.xml" '
                 '"D:\\Home\\u\\Documents\\Path of Building\\Builds\\_backup\\"', False),
                ('perl -pi -e "s/a/b/" "/d/Home/u/Documents/Path of Building/Builds/Me.xml"', True),
                ('sed --in-place "s/a/b/" "/d/Home/u/Documents/Path of Building/Builds/Me.xml"', True),
                ('New-Item -Path "D:\\Home\\u\\Documents\\Path of Building\\Builds\\x.xml" -Value "<a/>"', False),
            ]
            for cmd, posix in blocked:
                self.assertIsNotNone(G.shell_verdict(cmd, builds, cwd='C:/proj', posix=posix), cmd)
            allowed = [
                ('Get-Content "$env:USERPROFILE\\Documents\\Path of Building\\Builds\\Me.xml" | Select-Object -First 3',
                 False),
                ('mv "/d/Home/u/Documents/Path of Building/Builds/bc_old.xml" /tmp/', True),
                ('New-Item -ItemType Directory "$env:USERPROFILE\\Documents\\Path of Building\\Builds\\refs"', False),
                ('PYTHONIOENCODING=utf8 python tools/measure.py Me.xml > out/m.txt', True),
                ('$n = 3; Write-Output $n > out\\n.txt', False),
                ('cp ~/Documents/"Path of Building"/Builds/Me.xml scratch/', True),
            ]
            for cmd, posix in allowed:
                self.assertIsNone(G.shell_verdict(cmd, builds, cwd='C:/proj', posix=posix), cmd)
        finally:
            for k, val in saved.items():
                if val is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = val

    def test_grep_glob_on_settings(self):
        self.assertIsNotNone(G.verdict('Grep', {'pattern': '.', 'path': 'C:/pob', 'glob': 'Settings.xml'}, B))
        self.assertIsNone(G.verdict('Grep', {'pattern': 'Item', 'path': 'C:/pob/Builds', 'glob': '*.xml'}, B))

    def test_no_builds_dir_means_no_opinion(self):
        self.assertIsNone(G.verdict('Write', {'file_path': 'C:/pob/Builds/Me.xml'}, None))

    def test_builds_dir_reads_mcp_json(self):
        self.assertTrue(G.builds_dir(PROJECT).endswith('/builds'))

    def test_pre_hook_exit_codes(self):
        import json
        builds = G.builds_dir(PROJECT)
        event = {'tool_name': 'Write', 'tool_input': {'file_path': builds + '/Me.xml'}, 'cwd': PROJECT}
        p = subprocess.run([sys.executable, os.path.join(TOOLS, 'hooks', 'guard.py'), 'pre'],
                           input=json.dumps(event).encode('utf-8'), capture_output=True)
        self.assertEqual(p.returncode, 2)
        self.assertIn(b'write_build', p.stderr)
        event['tool_input']['file_path'] = os.path.join(PROJECT, 'out', 'x.md')
        p = subprocess.run([sys.executable, os.path.join(TOOLS, 'hooks', 'guard.py'), 'pre'],
                           input=json.dumps(event).encode('utf-8'), capture_output=True)
        self.assertEqual(p.returncode, 0)


class TreeVersion(unittest.TestCase):
    """treeVersion comes from other people's build files: only a tree folder name may pick the file."""

    @staticmethod
    def tree(folder, node):
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, 'tree.lua'), 'w', encoding='utf-8') as f:
            f.write('\n\t\t[%d] = {\n\t\t\t["isJewelSocket"] = true,\n\t\t},\n' % node)

    def setUp(self):
        data = os.path.join(LV.ENGINE_SRC, 'TreeData')
        self.tree(os.path.join(data, '3_9'), 9)
        self.tree(os.path.join(data, '3_26'), 26)
        self.tree(os.path.join(data, '3_26_ruthless'), 260)
        self.outside = tempfile.mkdtemp(prefix='bc_test_tree_')
        self.tree(self.outside, 666)
        LV.tree_nodes.cache_clear()

    def tearDown(self):
        shutil.rmtree(self.outside, ignore_errors=True)
        LV.tree_nodes.cache_clear()

    def test_folder_name(self):
        self.assertEqual(list(LV.tree_nodes('3_26_ruthless')), [260])

    def test_bloodline_points(self):
        # a selected bloodline with no point in it is still open; bloodline points count toward the 8
        folder = os.path.join(LV.ENGINE_SRC, 'TreeData', '3_26')    # setUp writes it again for the next test
        os.makedirs(folder, exist_ok=True)
        rows = ['\n\t\t[%d] = {\n\t\t\t["ascendancyName"] = "Berserker",\n\t\t},\n' % n for n in range(1, 9)]
        rows.append('\n\t\t[20] = {\n\t\t\t["ascendancyName"] = "Oshabi",\n\t\t\t["isAscendancyStart"] = true,\n'
                    '\t\t\t["isBloodline"] = true,\n\t\t},\n')
        rows += ['\n\t\t[%d] = {\n\t\t\t["ascendancyName"] = "Oshabi",\n\t\t\t["isBloodline"] = true,\n\t\t},\n' % n
                 for n in (21, 22)]
        with open(os.path.join(folder, 'tree.lua'), 'w', encoding='utf-8') as f:
            f.write(''.join(rows))
        LV.tree_nodes.cache_clear()

        class B:
            def __init__(self, nodes, cid):
                self.nodes = set(nodes)
                self.sattr = {'treeVersion': '3_26', 'secondaryAscendClassId': cid}
        none = B(range(1, 9), '13')
        self.assertEqual(LV.d_bloodline(none)[0][0], 'OPEN')
        self.assertEqual(LV.d_ascendancy(none)[0][0], 'USED')
        six_two = B([1, 2, 3, 4, 5, 6, 20, 21, 22], '5')
        self.assertEqual(LV.d_bloodline(six_two), [('USED', 'tree', 'Oshabi 2 point(s)')])
        self.assertEqual(LV.d_ascendancy(six_two), [('USED', 'ascendancy', '8 of 8 points, 2 of them in a bloodline')])

    def test_path_is_not_followed(self):
        for evil in (self.outside, self.outside.replace('\\', '/'), '../../../' + os.path.basename(self.outside),
                     '//attacker.example/share'):
            self.assertEqual(list(LV.tree_nodes(evil)), [26], evil)

    def test_latest_is_numeric(self):
        self.assertEqual(list(LV.tree_nodes(None)), [26])

    def test_older_tree_format(self):
        # 3.29 and older: 8 spaces, no space before '=' (the 2026-12-08 run read 0 nodes and called the
        # ascendancy empty)
        folder = os.path.join(LV.ENGINE_SRC, 'TreeData', '3_25')
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, 'tree.lua'), 'w', encoding='utf-8') as f:
            f.write('\n        [5]= {\n            ["name"]= "Small Jewel Socket",\n            ["isJewelSocket"]= true,\n'
                    '            ["out"]= {\n                "1"\n            },\n        },\n'
                    '        [6]= {\n            ["ascendancyName"]= "Gladiator",\n        },\n')
        self.assertEqual(LV.tree_nodes('3_25'), {
            5: {'socket': True, 'charm': False, 'asc': None, 'start': False, 'bloodline': False},
            6: {'socket': False, 'charm': False, 'asc': 'Gladiator', 'start': False, 'bloodline': False}})


class TradeBaseType(unittest.TestCase):
    """tradeq.py stops before the request when a query's base type is not on the trade site's item list."""

    def setUp(self):
        import json
        import tradeq
        self.T = tradeq
        self.dir = tempfile.mkdtemp()
        self.items = os.path.join(self.dir, 'items.json')
        json.dump({'result': [{'id': 'gem', 'entries': [{'type': 'Brutality Support'}]},
                              {'id': 'accessory', 'entries': [{'type': 'Rustic Sash'},
                                                               {'name': 'Mageblood', 'type': 'Heavy Belt'}]}]},
                  open(self.items, 'w', encoding='utf-8'))

    def tearDown(self):
        shutil.rmtree(self.dir)

    def test_names_that_got_http_400(self):
        for t in ('Brutality', "Greater Gladiator's Heart", 'Coin of Power'):
            self.assertIn('not a base type', self.T.unknown_type({'type': t}, self.items), t)
        self.assertIn('Brutality Support', self.T.unknown_type({'type': 'Brutality'}, self.items))

    def test_listed_or_absent_type_passes(self):
        for q in ({'type': 'Brutality Support'}, {'type': 'Heavy Belt'}, {'type': {'option': 'Rustic Sash'}}, {}):
            self.assertIsNone(self.T.unknown_type(q, self.items), q)

    def test_missing_list_stops(self):
        self.assertIn('--fetch-stats', self.T.unknown_type({'type': 'Rustic Sash'}, os.path.join(self.dir, 'none.json')))


class Project(unittest.TestCase):
    def test_found_from_a_subfolder(self):
        sub = os.path.join(PROJECT, 'a', 'b')
        os.makedirs(sub, exist_ok=True)
        old = os.environ.pop('BUILDCRAFT_PROJECT')
        try:
            self.assertEqual(os.path.normcase(paths.find_project(sub)), os.path.normcase(PROJECT))
            self.assertIsNone(paths.find_project(tempfile.gettempdir() + os.sep + 'no_project_here_x'))
        finally:
            os.environ['BUILDCRAFT_PROJECT'] = old

    def test_defaults_without_buildcraft_json(self):
        self.assertIsNone(paths.PLAN)
        self.assertEqual(paths.OWN_PREFIXES, ('bc_',))
        self.assertEqual(paths.CHAOS_FLOOR, 60)
        with self.assertRaises(SystemExit):
            paths.plan_path()

    def test_hook_reads_the_projects_prefixes(self):
        d = tempfile.mkdtemp()
        try:
            with open(os.path.join(d, 'buildcraft.json'), 'w', encoding='utf-8') as f:
                json.dump({'own_prefixes': ['Mine_', 'bc_']}, f)
            self.assertEqual(G.own_prefixes(d), ('bc_', 'Mine_'))
            self.assertEqual(G.own_prefixes(os.path.join(d, 'none')), ('bc_',))
        finally:
            shutil.rmtree(d)


class SettingsXml(unittest.TestCase):
    def test_whole_reads_are_blocked(self):
        for tool, args in (('Read', {'file_path': 'C:/pob/Settings.xml'}), ('Grep', {'pattern': 'x', 'path': r'C:\pob\Settings.xml'})):
            self.assertIn('token', G.verdict(tool, args, B), tool)
        for cmd in ('cat C:/pob/Settings.xml', 'Get-Content "C:\\pob\\Settings.xml"', 'type C:\\pob\\Settings.xml',
                    'cd C:/pob && grep -i session Settings.xml'):
            self.assertIn('Settings.xml', G.shell_verdict(cmd, B, posix=False) or '', cmd)
        self.assertIsNone(G.verdict('Read', {'file_path': 'C:/pob/manifest.xml'}, B))
        self.assertIsNone(G.verdict('Read', {'file_path': 'C:/pob/Builds/x.xml'}, B))

    def test_blocked_before_a_project_exists(self):
        """During /buildcraft:setup there is no .mcp.json yet: Settings.xml is still guarded, nothing else is."""
        self.assertIn('token', G.verdict('Read', {'file_path': 'D:/Games/Documents/Path of Building/Settings.xml'}, None))
        self.assertIn('Settings.xml', G.verdict('Bash', {'command': 'cat "C:/pob/Settings.xml"'}, None))
        self.assertIsNone(G.verdict('Write', {'file_path': 'C:/pob/Builds/Me.xml'}, None))
        self.assertIsNone(G.verdict('Bash', {'command': 'echo x > C:/pob/Builds/a.xml; rm C:/pob/Builds/Me.xml'}, None))

    def test_hook_without_a_project(self):
        import json
        empty = tempfile.mkdtemp()
        env = {k: v for k, v in os.environ.items() if k not in ('BUILDCRAFT_PROJECT', 'CLAUDE_PROJECT_DIR')}
        try:
            for path, code in (('C:/pob/Builds/Me.xml', 0), ('C:/pob/Settings.xml', 2)):
                tool = 'Write' if code == 0 else 'Read'
                event = {'tool_name': tool, 'tool_input': {'file_path': path}, 'cwd': empty}
                p = subprocess.run([sys.executable, os.path.join(TOOLS, 'hooks', 'guard.py'), 'pre'], cwd=empty, env=env,
                                   input=json.dumps(event).encode('utf-8'), capture_output=True)
                self.assertEqual(p.returncode, code, (path, p.stderr))
        finally:
            shutil.rmtree(empty)


class TradeQueries(unittest.TestCase):
    def test_project_file_adds_queries(self):
        import tradeq
        d = tempfile.mkdtemp()
        try:
            p = os.path.join(d, 'q.py')
            with open(p, 'w', encoding='utf-8') as f:
                f.write('Q["belt"] = query([s(LIFE, 100)], cat="accessory.belt", misc=BM, count=OPEN_SUF)\n')
            got = tradeq.load_queries(p)
            self.assertIn('belt', got)
            self.assertEqual(tradeq.named('belt')['status']['option'], 'securable')
            self.assertEqual(tradeq.named('belt', True)['status']['option'], 'available')
            with self.assertRaises(SystemExit):
                tradeq.named('no_such_query')
        finally:
            shutil.rmtree(d)


if __name__ == '__main__':
    unittest.main()
