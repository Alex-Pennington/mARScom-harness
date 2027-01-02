# SPDX-License-Identifier: GPL-3.0-or-later
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import catalog
import inventory


class Catalog(unittest.TestCase):
    def test_only_resend_fields_are_compared(self):
        source = '''void write_resend_rows() {
            w.begin_object().field("request", r).field("state", s).end_object();
            w.begin_object().field("service", s).end_object();
        \n}'''
        fields = catalog.producer_fields(source)
        cases, guards, doubles = catalog.python_data('''
class RealTests:
    @unittest.skipUnless(os.environ.get("PNA_CORE_BIN"), "missing")
    def test_real(self):
        pass
''', fields)
        self.assertEqual(cases, ['RealTests.test_real'])
        self.assertEqual(guards[0][2], ['PNA_CORE_BIN'])
        self.assertEqual(doubles, [])
        self.assertEqual(fields, {'request', 'state'})

    def test_browser_requires_registered_target(self):
        rows = {'case:apps/gale-web/e2e-real/foo.spec.ts::one': {}}
        inventory.add_runs(rows, [], {})
        row = next(iter(rows.values()))
        self.assertEqual(row['runs'], [])
        inventory.add_runs(rows, [{'id':'t1:real-core'}], {})
        self.assertEqual(row['runs'], ['t1:real-core'])
        self.assertIn('opaque', row)

    def test_service_helper_is_code(self):
        rows = inventory.python_rows('tools/test_service.py', 'def test_table(name): pass')
        self.assertEqual(list(rows), ['code:tools/test_service.py::test_table'])

    def test_unsupported_producer_refuses(self):
        with self.assertRaises(ValueError):
            catalog.producer_fields('no such producer')


if __name__ == '__main__':
    unittest.main()
