# SPDX-License-Identifier: GPL-3.0-or-later
"""Issue 56. Drive the real unit verdict with local unittest output, no station needed."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

SPEC = importlib.util.spec_from_file_location('_harness_receipts',
                                              Path(__file__).resolve().parents[1]/'tools/harness.py')
harness = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(harness)

TARGET, FILE = 'unit:sample', 'tests/test_sample.py'
KEY = (TARGET, FILE, 'Example.test_missing', 'missing input')
REVIEW = 'Owner approved this one fixture in a test of the parser'


class SkipPolicy(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(mock.patch.object(harness, 'SUMMARY_DIR', directory))

    @classmethod
    def setUpClass(cls):
        result = subprocess.run([sys.executable, '-IB', '-'], text=True, capture_output=True,
                                timeout=10, check=True, input="""
import unittest
class Example(unittest.TestCase):
    def test_present(self): pass
    def test_missing(self):
        '''Test description on the following line.'''
        self.skipTest('missing input')
unittest.main(verbosity=2)
""")
        cls.verbose = result.stderr

    def group(self, text, extra=()):
        files = [FILE, *(path for path, _, _ in extra)]
        self.manifest = {'order': {TARGET: 0}, 'by_id': {TARGET: {'run': files, 'kind': 'unit', 'needs': []}}}
        self.runner = harness.Runner(self.manifest, env={})
        self.runner.unittest_files.add((TARGET, FILE))
        finished = {(TARGET, path): (rc, output, 1, 2) for path, rc, output in [(FILE, 0, text), *extra]}
        with mock.patch.object(self.runner, 'unit_files', return_value=finished):
            return self.runner.run_unit([TARGET])

    def test_incomplete_native_unittest_output_does_not_pass(self):
        for output, expected in (('', harness.NOT_RUN),
                                 ('Ran 1 test in 0.1s\n', harness.HARNESS),
                                 ('Ran 1 test in 0.1s\nFAILED (failures=1)\n', harness.FAIL),
                                 ('Ran 1 test in 0.1s\nOK\n', harness.PASS)):
            with self.subTest(output=output):
                self.assertEqual(self.group(output)[TARGET][0], expected)

    def test_restart_requires_the_rehearsal_binary(self):
        manifest = json.loads((Path(__file__).resolve().parents[1]/'tools/harness_targets.json').read_bytes())
        path = 'tests/test_operator_setup.py'
        self.assertEqual(manifest['file_needs'][path], ['rehearsal:GALE_REHEARSE_CORE:appliance-core'])
        with tempfile.TemporaryDirectory() as tmp:
            runner = harness.Runner(manifest, env={'GALE_REHEARSE_BUILD': tmp})
            self.assertTrue(runner.missing_needs(path))
            self.assertIn('GALE_REHEARSE_CORE', runner.missing_needs(path)[0])

    def test_zero_exit_with_one_skip_blocks_the_group_and_summary(self):
        self.assertEqual(harness.ACCEPTED_UNIT_SKIPS, {})
        results = self.group(self.verbose)
        self.assertEqual(results[TARGET][0], harness.NOT_RUN)
        self.assertIn(FILE, results[TARGET][2])
        with tempfile.TemporaryDirectory() as out:
            rc = harness.write_summary(self.manifest, [TARGET], results, [TARGET], 1, out, skips=self.runner.skips)
            doc = json.loads((Path(out) / 'last.json').read_text())
        self.assertEqual((rc, doc['exit'], doc['targets'][0]['result']), (2, 2, harness.NOT_RUN))
        self.assertEqual(doc['skipped'], {'total': 1, 'reasons': {'missing input': 1}})

    def test_exact_exception_keeps_reason_in_output(self):
        with mock.patch.object(harness, 'ACCEPTED_UNIT_SKIPS', {KEY: REVIEW}):
            results = self.group(self.verbose)
            self.assertEqual(harness.exit_code(results), 0)
            self.assertIn(REVIEW, results[TARGET][2])
            self.assertEqual(self.runner.skips, {'missing input': 1})

    def test_exception_cannot_cross_targets_files_methods_or_reasons(self):
        for index in range(len(KEY)):
            key = list(KEY)
            key[index] += '_other'
            with self.subTest(field=index), mock.patch.object(harness, 'ACCEPTED_UNIT_SKIPS', {tuple(key): REVIEW}):
                self.assertEqual(harness.exit_code(self.group(self.verbose)), 2)
        for empty in ('', '  ', None):
            with self.subTest(rationale=empty), mock.patch.object(harness, 'ACCEPTED_UNIT_SKIPS', {KEY: empty}):
                self.assertEqual(harness.exit_code(self.group(self.verbose)), 2)

    def test_unknown_or_unmatched_evidence_never_uses_exception(self):
        samples = [
            'Ran 2 tests in 1s\nOK (skipped=1)\n',
            "setUpClass (__main__.Example) ... skipped 'missing input'\nRan 1 test in 1s\nOK (skipped=1)\n",
            self.verbose.replace('skipped=1', 'skipped=2'),
            self.verbose.split('OK (')[0],
            self.verbose + self.verbose,
            self.verbose.replace('Ran 2 tests', 'Ran 0 tests'),
            'Ran 0 tests in 1s\nOK\n', 'SKIP: missing program', '***Skipped 0.01 sec', 'NOT RUN',
            'SKIP [2]', '1 skipped', '2 tests did not run', 'skipped=1', 'no tests ran in 0.02s',
        ]
        with mock.patch.object(harness, 'ACCEPTED_UNIT_SKIPS', {KEY: REVIEW}):
            for sample in samples:
                with self.subTest(sample=sample):
                    self.assertEqual(harness.exit_code(self.group(sample)), 2)

    def test_failure_then_timeout_take_precedence_over_skips(self):
        timeout, failure = ('b.py', None, ''), ('c.py', 1, 'failed')
        for extra, code in [([timeout], 5), ([failure], 1), ([timeout, failure], 1)]:
            with self.subTest(extra=extra):
                self.assertEqual(harness.exit_code(self.group(self.verbose, extra)), code)

    def test_skip_is_local_to_its_group(self):
        other = 'unit:other'
        manifest = {'order': {TARGET: 0, other: 1}, 'by_id': {k: {'run': [FILE]} for k in (TARGET, other)}}
        runner = harness.Runner(manifest, env={})
        finished = {(TARGET, FILE): (0, self.verbose, 1, 2), (other, FILE): (0, 'Ran 1 test in 1s\nOK', 1, 2)}
        with mock.patch.object(runner, 'unit_files', return_value=finished):
            results = runner.run_unit([TARGET, other])
        self.assertEqual((results[TARGET][0], results[other][0]), (harness.NOT_RUN, harness.PASS))


if __name__ == '__main__':
    unittest.main()
