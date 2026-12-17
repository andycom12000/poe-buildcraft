"""Rules of poe2opt/CLAUDE.md that the code enforces; no engine needed (dev/check_all.py runs this file on its own,
apart from dev/tests, whose `engine` is the plugin's).

usage: python -X utf8 -m unittest discover -s poe2opt/tests -p test_rules.py
"""
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import engine as E  # noqa: E402
from search import Search  # noqa: E402


class WorkerCap(unittest.TestCase):
    def setUp(self):
        E._live = 0

    def tearDown(self):
        E._live = 0

    def test_pool_over_the_cap_is_refused_before_any_worker_starts(self):
        with mock.patch.dict(os.environ, {}, clear=False), mock.patch.object(E, 'Worker') as worker:
            os.environ.pop('POE2OPT_MAX_WORKERS', None)
            with self.assertRaises(E.WorkerLimit):
                E.Pool('any.xml', E.MAX_WORKERS + 1, cfg={})
            worker.assert_not_called()

    def test_live_workers_are_counted_across_pools_and_checks(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('POE2OPT_MAX_WORKERS', None)
            for _ in range(E.MAX_WORKERS):
                E._reserve()
            with self.assertRaises(E.WorkerLimit):
                E._reserve()
            E._release()
            E._reserve()

    def test_an_experiment_raises_the_cap_explicitly(self):
        with mock.patch.dict(os.environ, {'POE2OPT_MAX_WORKERS': '12'}):
            for _ in range(12):
                E._reserve()
            with self.assertRaises(E.WorkerLimit):
                E._reserve()

    def test_a_worker_that_fails_to_start_frees_its_place(self):
        with mock.patch.object(E.Worker, '_start', side_effect=OSError('no luajit')):
            with self.assertRaises(OSError):
                E.Worker({})
        self.assertEqual(E._live, 0)


class BudgetFrom(unittest.TestCase):
    def test_a_start_without_budget_from_is_refused(self):
        tree = ({1: 1}, {})
        with self.assertRaises(ValueError):
            Search(None, None, {}, {}, [], 'orb', 1.0, 10, 7, {}, start=tree)


if __name__ == '__main__':
    unittest.main()
