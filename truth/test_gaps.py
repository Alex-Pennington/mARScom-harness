# SPDX-License-Identifier: GPL-3.0-or-later
import json
import sys
from pathlib import Path
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools/offline'))
import gaps
import verdict


class Gaps(unittest.TestCase):
    def setUp(self):
        self.plan = verdict.make_plan('offline-activation', 's', 'c', {}, ['repo/x::one'])
        self.panel = {'revisions': {'station': 's', 'station-core/P':'c'}, 'cases': {'repo/x':['one']}}
        self.catalog = dict(format='marscom-catalog-1', repos=json.loads((HERE/'sources.json').read_text()),
                            unreadable=[], never_started=['repo/x','mARScom-web/y'],
                            files=[dict(repo='repo', path='x'), dict(repo='mARScom-web', path='y')])
        self.result = verdict.authority.finish_receipts(self.plan, [verdict.row(self.plan, 'repo/x::one', 'FAIL', 1, 'log', 'failure')])

    def check(self):
        return gaps.reconcile(self.catalog, self.panel, self.plan, self.result, {})

    def test_missing_route_never_inherits_pass(self):
        self.assertEqual(self.check()['by_status'], {'FAIL': 1, 'NOT RUN': 1})

    def test_inconsistent_result(self):
        self.result['cases'][0]['outcome'] = 'PASS'
        with self.assertRaises(ValueError):
            self.check()

    def test_wrong_pair(self):
        self.panel['revisions']['station'] = 'newer'
        with self.assertRaises(ValueError):
            self.check()

    def test_no_duplicate_coverage(self):
        self.catalog['never_started'] *= 2
        with self.assertRaises(ValueError):
            self.check()


if __name__ == '__main__':
    unittest.main()
