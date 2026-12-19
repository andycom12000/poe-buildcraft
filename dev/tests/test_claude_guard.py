"""dev/hooks/claude_guard.py, with made-up paths: a fake Builds folder and a Settings.xml that does not exist."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'hooks'))

import claude_guard as G  # noqa: E402


def main_checkout(path):
    return os.path.basename(os.path.normpath(path)) == 'main'


class Builds(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.builds = os.path.join(self.tmp.name, 'PoB2', 'Builds')
        os.makedirs(self.builds)

    def tearDown(self):
        self.tmp.cleanup()

    def test_writing_into_builds_is_blocked_and_points_at_deliver(self):
        why = G.verdict('Write', {'file_path': os.path.join(self.builds, 'bc_x.xml')}, self.tmp.name, [self.builds])
        self.assertIn('poe2opt/deliver.py', why)

    def test_copying_into_builds_is_blocked(self):
        cmd = 'cp out.xml "%s/bc_x.xml"' % self.builds.replace('\\', '/')
        self.assertTrue(G.verdict('Bash', {'command': cmd}, self.tmp.name, [self.builds]))

    def test_writing_elsewhere_and_running_deliver_pass(self):
        self.assertIsNone(G.verdict('Write', {'file_path': os.path.join(self.tmp.name, 'w.xml')}, self.tmp.name,
                                    [self.builds]))
        self.assertIsNone(G.verdict('Bash', {'command': 'python -X utf8 poe2opt/deliver.py o.xml bc_x --note n'},
                                    self.tmp.name, [self.builds]))

    def test_reading_settings_xml_is_blocked_with_or_without_builds(self):
        path = os.path.join(self.tmp.name, 'PoB2', 'Settings.xml')
        for builds in ([self.builds], []):
            self.assertTrue(G.verdict('Read', {'file_path': path}, self.tmp.name, builds))
            self.assertTrue(G.verdict('Bash', {'command': 'cat "%s"' % path.replace('\\', '/')}, self.tmp.name,
                                      builds))


class Characters(unittest.TestCase):
    """A made-up PoB folder: Builds/Mine.xml is the user's character, api.json the response saved next to Builds."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.pob = os.path.join(self.tmp.name, 'PoB2').replace('\\', '/')
        self.mine = self.pob + '/Builds/Mine.xml'
        self.files = [G.guard.norm(self.mine), G.guard.norm(self.pob + '/api.json')]

    def tearDown(self):
        self.tmp.cleanup()

    def v(self, tool, args, cwd=None):
        return G.verdict(tool, args, cwd or self.tmp.name, [], self.files, 'the character project')

    def test_reading_a_character_file_is_blocked_and_points_at_its_project(self):
        why = self.v('Read', {'file_path': self.mine})
        self.assertIn('mine.xml', why)
        self.assertIn('the character project', why)
        self.assertTrue(self.v('Grep', {'pattern': 'level', 'path': self.pob + '/Builds'}))
        self.assertTrue(self.v('Read', {'file_path': self.pob.replace('/', '\\') + '\\api.json'}))

    def test_shell_commands_naming_it_are_blocked(self):
        drive = self.mine[0].lower()
        bash_path = '/%s%s' % (drive, self.mine[2:])           # Git Bash spelling of the same path
        for tool, cmd in (('Bash', 'cp "%s" /tmp/x.xml' % self.mine),
                          ('Bash', 'luajit bc_calc.lua %s' % bash_path),
                          ('Bash', 'cd "%s/Builds" && cat Mine.xml' % self.pob),
                          ('PowerShell', 'Get-Content "%s"' % self.mine.replace('/', '\\')),
                          ('Bash', 'python -c "open(r\'%s\').read()"' % self.mine)):
            self.assertTrue(self.v(tool, {'command': cmd}), cmd)

    def test_other_files_and_text_about_the_name_pass(self):
        for tool, args in (('Read', {'file_path': self.pob + '/Builds/bc_other.xml'}),
                           ('Grep', {'pattern': 'Mine.xml', 'path': self.tmp.name}),
                           ('Bash', {'command': 'ls "%s/Builds"' % self.pob}),
                           ('Bash', {'command': "grep -n 'Mine.xml' notes.md"}),
                           ('Bash', {'command': "git commit -F - <<'EOF'\ncat %s\nEOF" % self.mine})):
            self.assertIsNone(self.v(tool, args), args)

    def test_no_character_files_configured_means_no_opinion(self):
        self.assertIsNone(G.verdict('Read', {'file_path': self.mine}, self.tmp.name, []))

    def test_config_is_read_and_a_broken_one_means_none(self):
        path = os.path.join(self.tmp.name, 'local.json')
        with open(path, 'w', encoding='utf-8') as f:
            f.write('{"character_files": ["C:\\\\X\\\\Mine.xml", 3], "character_project": "P"}')
        self.assertEqual(G.characters(path), (['c:/x/mine.xml'], 'P'))
        with open(path, 'w', encoding='utf-8') as f:
            f.write('{not json')
        self.assertEqual(G.characters(path), ([], ''))


class Git(unittest.TestCase):
    def v(self, cmd, cwd='main', posix=True):
        return G.git_verdict(cmd, cwd, posix=posix, main_checkout=main_checkout)

    def test_bare_stash_and_pop_are_blocked_anywhere(self):
        for cmd in ('git stash', 'git stash pop', 'git stash push -u', 'git stash save'):
            self.assertTrue(self.v(cmd, cwd='wt'), cmd)

    def test_tagged_stash_and_apply_pass(self):
        for cmd in ('git stash push -u -m wip-tag', 'git stash apply abc123', 'git stash list',
                    'git stash push --message=x'):
            self.assertIsNone(self.v(cmd, cwd='wt'), cmd)

    def test_add_all_and_commit_all_are_blocked_in_the_main_checkout_only(self):
        for cmd in ('git add -A', 'git add .', 'git add --all', 'git add -u', 'git commit -am "x"',
                    'git commit --all -m x', 'cd ../main && git add -A', 'git -C ../main add -A'):
            cwd = 'wt' if '../main' in cmd else 'main'
            self.assertTrue(self.v(cmd, cwd=cwd), cmd)
            if '../main' not in cmd:
                self.assertIsNone(self.v(cmd, cwd='wt'), cmd)

    def test_adding_by_path_and_plain_commits_pass(self):
        for cmd in ('git add CLAUDE.md poe2opt/x.py', 'git commit -m "add -A to the docs"', 'git commit --amend',
                    'git status && git log -1'):
            self.assertIsNone(self.v(cmd), cmd)

    def test_git_bash_and_windows_paths_are_resolved(self):
        self.assertTrue(self.v('cd /c/work/main && git add -A', cwd='wt'))
        self.assertTrue(self.v('git -C C:/work/main commit -am x', cwd='wt'))
        self.assertIsNone(self.v('cd /c/work/wt && git add -A', cwd='main'))

    def test_here_document_bodies_are_not_commands(self):
        self.assertIsNone(self.v("git commit -F - <<'EOF'\ngit add -A\ngit stash\nEOF"))

    def test_powershell_commands_are_read_too(self):
        self.assertTrue(self.v('Set-Location ..\\main; git add -A', cwd='wt', posix=False))


class Config(unittest.TestCase):
    def test_a_broken_or_missing_config_means_no_builds_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'local.json')
            self.assertEqual(G.builds_dirs(path), [])
            with open(path, 'w', encoding='utf-8') as f:
                f.write('{not json')
            self.assertEqual(G.builds_dirs(path), [])
            with open(path, 'w', encoding='utf-8') as f:
                f.write('["a list"]')
            self.assertEqual(G.builds_dirs(path), [])
        self.assertTrue(G.verdict('Bash', {'command': 'cat D:/x/Settings.xml'}, tmp, []))


class Checkouts(unittest.TestCase):
    def test_this_worktree_or_clone_is_recognised(self):
        root = G.checkout_of(os.path.join(G.ROOT, 'dev', 'hooks'))
        self.assertEqual(os.path.normcase(root), os.path.normcase(G.ROOT))
        self.assertEqual(G.is_main_checkout(G.ROOT), os.path.isdir(os.path.join(G.ROOT, '.git')))


if __name__ == '__main__':
    unittest.main()
