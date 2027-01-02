# SPDX-License-Identifier: GPL-3.0-or-later
"""Use synthetic reports only, never invoke the cases or the installed runner."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools/offline'))
import activate
import repeat_panel
import verdict


class Repeat(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)

    def make_run(self, name, status='FAIL', digest='a'):
        root = self.base / name
        root.mkdir()
        plan = activate.plan_for(json.loads((HERE / 'activation.json').read_text()))
        rows = [verdict.row(plan, case, status if i == 0 else 'PASS', .1, '000.log', 'synthetic')
                for i, case in enumerate(plan['cases'])]
        result = verdict.authority.finish_receipts(plan, rows)
        for key, doc in [('plan', plan), ('result', result), ('binary', dict(commit=plan['core'], sha256=digest*64)),
                         ('commands', [dict(log='000.log', cleanup=True, seconds=1, argv=['example'])])]:
            (root / (key + '.json')).write_text(json.dumps(doc))
        (root / 'receipts.jsonl').write_text(''.join(json.dumps(row) + '\n' for row in rows))
        (root / '000.log').write_text('synthetic\n')
        return root

    def test_compare_only_reads_completed_decisions(self):
        first, second = self.make_run('a', 'NOT RUN'), self.make_run('b', 'NOT RUN')
        with mock.patch.object(verdict.authority, 'finish_receipts', side_effect=AssertionError('second verdict')):
            report, code = repeat_panel.compare(first, second)
        self.assertEqual(code, 2)
        self.assertEqual(report['second']['totals']['NOT RUN'], 1)

    def test_same_ids_do_not_hide_rewritten_observations(self):
        root = self.make_run('a')
        path = root / 'receipts.jsonl'
        path.write_bytes(path.read_bytes().replace(b'"FAIL"', b'"PASS"', 1))
        with self.assertRaisesRegex(ValueError, 'damaged harness report'):
            repeat_panel.read(root)

    def test_repeat_red_is_red(self):
        report, code = repeat_panel.compare(self.make_run('a'), self.make_run('b'))
        self.assertEqual((code, report['changed_outcomes'], report['qualified']), (1, [], False))

    def test_reusing_one_run_refuses(self):
        root = self.make_run('a')
        with self.assertRaisesRegex(ValueError, 'different fresh'):
            repeat_panel.compare(root, root)

    def test_truncated_stream_refuses(self):
        raw = self.make_run('a') / 'receipts.jsonl'
        raw.write_bytes(raw.read_bytes()[:-1])
        with self.assertRaisesRegex(ValueError, 'truncated'):
            repeat_panel.read(raw.parent)

    def test_missing_command_evidence_refuses(self):
        root = self.make_run('a')
        (root / '000.log').unlink()
        with self.assertRaisesRegex(ValueError, 'command log'):
            repeat_panel.read(root)

    def test_changed_outcome_names_one_case_and_keeps_failure(self):
        report, code = repeat_panel.compare(self.make_run('a'), self.make_run('b', 'PASS'))
        self.assertEqual((code, len(report['changed_outcomes'])), (1, 1))

    def test_two_green_reports_with_different_binaries_cannot_pass_comparison(self):
        report, code = repeat_panel.compare(self.make_run('a', 'PASS'), self.make_run('b', 'PASS', 'b'))
        self.assertEqual((code, report['same_binary']), (5, False))


if __name__ == '__main__':
    unittest.main()
