# SPDX-License-Identifier: GPL-3.0-or-later
"""Check the handoff from the installed runner to the milestone 5 readers."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools/offline'))
import gaps
from verdict import authority as harness

TARGET = 'unit:standing'
FILE = 'tests/test_standing_leg.py'
PATH = f'{TARGET}/{FILE}'
CASE = PATH + '::Example.test_optional'
KEY = (TARGET, FILE, 'Example.test_optional', 'fixture absent')
FIXTURE = """import unittest
class Example(unittest.TestCase):
    def test_present(self):
        self.assertEqual(2 + 2, 4)
    def test_optional(self):
        '''A multi-line verbose skip.'''
        self.skipTest('fixture absent')
unittest.main()
"""


class ExpectedUnits(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(temp)
        self.script = self.root / FILE
        self.script.parent.mkdir()
        self.script.write_text(FIXTURE.replace("self.skipTest('fixture absent')", "pass"))
        self.manifest = {'order': {TARGET: 0}, 'by_id': {TARGET: {'kind': 'unit', 'run': [FILE], 'needs': []}}}
        self.runner = harness.Runner(self.manifest, env={'GALE_UNIT_LOGS': str(self.root / 'logs')})
        self.runner.unit_root = self.root
        self.runner.unit_summary = self.root / 'out'
        self.text = subprocess.run([sys.executable, '-IB', str(self.script), '-v'], text=True, timeout=10,
                                   capture_output=True, check=True).stderr

    def result(self, text, extra=None):
        completed = {} if text is None else {(TARGET, FILE): (0, text, 0, 1)}
        completed.update(extra or {})
        with mock.patch.object(self.runner, 'unit_files', return_value=completed):
            return self.runner.run_unit([TARGET])[TARGET][0]

    def test_inventory_precedes_the_first_child_and_includes_blocked_files(self):
        blocked = 'tests/second.py'
        (self.root / blocked).write_text(self.script.read_text())
        self.manifest['by_id'][TARGET]['run'].append(blocked)
        self.manifest['file_needs'] = {blocked: ['env:ABSENT_INPUT']}

        def collect(files):
            self.assertEqual(files, [(TARGET, FILE)])
            doc = json.loads((self.runner.unit_summary / 'expected.json').read_text())
            self.assertEqual(doc, json.loads((self.root / 'logs' / 'expected.json').read_text()))
            self.assertEqual(doc['authority'], harness.AUTHORITY)
            self.assertEqual([f['path'] for f in doc['files']], [FILE, blocked])
            for path in (FILE, blocked):
                case = f'{TARGET}/{path}'
                self.assertIn(case, doc['cases'])
                for name in ('test_present', 'test_optional'):
                    self.assertIn(case + '::Example.' + name, doc['cases'])
            return {(TARGET, FILE): (0, self.text, 1, 2)}

        with mock.patch.object(self.runner, 'unit_files', side_effect=collect):
            self.assertEqual(self.runner.run_unit([TARGET])[TARGET][0], harness.NOT_RUN)

    def test_missing_duplicate_unknown_and_reasonless_events_never_pass(self):
        start = self.text.index('test_present (')
        first, rest = self.text[:start], self.text[start:]
        self.assertEqual(self.result(self.text), harness.PASS)
        for name, output in {
                'missing file': None, 'missing method': rest, 'no report': '',
                'successful subset': rest.replace('Ran 2 tests', 'Ran 1 test'),
                'duplicate': first + self.text,
                'unfinished duplicate': first.splitlines()[0] + '\n' + self.text,
                'duplicate instead of expected': self.text.replace('test_present', 'test_optional'),
                'unknown extra': first.replace('test_optional', 'test_other') + '\n' + self.text,
                'unknown instead of expected': self.text.replace('test_present', 'test_other'),
                'reasonless': self.text.replace('... ok', '... skipped', 1),
                'empty reason': self.text.replace('... ok', "... skipped ''", 1),
                'masked failure': self.text.replace('... ok', '... FAIL', 1),
                'wrong runner': '100% tests passed, 0 tests failed out of 2\n',
                'no completion': self.text.rsplit('OK', 1)[0]}.items():
            with self.subTest(case=name):
                self.assertNotEqual(self.result(output), harness.PASS)
        self.assertEqual(self.result(self.text, {(TARGET, 'other.py'): (0, self.text, 0, 1)}), harness.HARNESS)

    def test_selection_and_inheritance_use_static_source_only(self):
        import local_worker
        self.script.write_text("""raise AssertionError('the planner imported a unit')
import unittest
class Base(unittest.IsolatedAsyncioTestCase):
    async def test_base(self): pass
class Selected(Base):
    def test_extra(self): pass
class Other(unittest.TestCase):
    def test_else(self): pass
unittest.main()
""")
        selected = self.manifest['by_id'][TARGET]
        selected['classes'] = ['Selected']
        expected = ['Selected.test_base', 'Selected.test_extra']
        item = harness.plan_units(self.runner, [TARGET])[TARGET, FILE]
        self.assertEqual(item['methods'], expected)
        self.assertEqual(item['classes'], ['Selected'])
        self.assertEqual(local_worker.methods(self.script, selected['classes']), expected)
        self.assertEqual(local_worker.methods(self.script, ['Selected.test_extra']), expected[1:])
        self.assertEqual(list(local_worker.children(self.manifest, TARGET, self.root)),
                         [PATH, *(PATH + '::' + case for case in expected)])
        self.assertNotEqual(self.result(self.text), harness.PASS)

    def test_split_loaders_and_custom_verbose_runner(self):
        self.script.write_text("""import unittest
class First(unittest.TestCase):
    def test_here(self): pass
class Second(unittest.TestCase):
    def test_there(self): pass
TEST_PARTS = {'second': ('Second',)}
def load_tests(loader, suite, pattern):
    return suite
unittest.main()
""")
        wrapper = self.script.with_name('wrapper.py')
        wrapper.write_text("""import unittest, test_standing_leg
def load_tests(loader, suite, pattern):
    return test_standing_leg.load_part(loader, 'second')
unittest.main()
""")
        self.assertEqual(harness.unit_inventory(self.script), (True, ['First.test_here']))
        self.assertEqual(harness.unit_inventory(wrapper), (True, ['Second.test_there']))
        wrapper.write_text(FIXTURE.replace('unittest.main()', 'unittest.TextTestRunner(verbosity=2)'))
        self.assertEqual(harness.unit_inventory(wrapper), (True, ['Example.test_present', 'Example.test_optional']))

    def test_interleaved_warning_does_not_hide_a_failure(self):
        warning = ('file.py:7: ResourceWarning: unclosed file handle\n'
                   '  read()\nResourceWarning: Enable tracemalloc to get the object allocation traceback\n')
        text = self.text.replace('... ok', '... ' + warning + 'ok', 1)
        self.assertEqual(self.result(text), harness.PASS)
        self.assertNotEqual(self.result(text.replace(warning + 'ok', warning + 'ERROR')), harness.PASS)


class Authority(unittest.TestCase):
    def test_exit_two_keeps_the_stated_reason(self):
        plan = harness.make_plan('development', 'suite', 'core', {}, ['a', 'b'])
        for first, second, expected in [('NOT RUN', 'PASS', 'NOT RUN'), ('NOT RUN', 'REFUSED', 'REFUSED'),
                                        ('PASS', 'PASS', 'REFUSED'), ('NOT RUN', 'FAIL', 'FAIL')]:
            rows = [harness.row(plan, name, status, 0, 'log', 'example')
                    for name, status in zip(plan['cases'], (first, second))]
            result = harness.finish_receipts(plan, rows, child_exit=2)
            self.assertEqual(result['outcome'], expected)
            self.assertEqual(result['exit'], harness.CODES[expected])

    def test_group_inherits_skipped_and_missing_cases(self):
        plan = harness.make_plan('development', 'suite', 'core', {}, [TARGET, PATH, CASE])
        rows = [harness.row(plan, key, 'PASS', 1, 'log') for key in [TARGET, PATH]]
        for extra in ([], [harness.row(plan, CASE, 'NOT RUN', 0, 'log', 'skipped')]):
            result = harness.finish_receipts(plan, rows + extra)
            self.assertEqual(result['exit'], 2)
            self.assertEqual(result['groups'], {TARGET: 'NOT RUN', PATH: 'NOT RUN'})
            self.assertEqual([r['outcome'] for r in result['cases']], ['NOT RUN'] * 3)

    def test_approved_example_remains_visible_and_exact(self):
        text = subprocess.run([sys.executable, '-IB', '-', '-v'], input=FIXTURE, capture_output=True,
                              text=True, timeout=10, check=True).stderr
        plan = harness.make_plan('development', 'suite', 'core', {}, [TARGET, PATH, CASE])
        rows = [harness.row(plan, key, 'PASS', 1, 'log') for key in [TARGET, PATH]]
        with mock.patch.dict(harness.ACCEPTED_UNIT_SKIPS, {KEY: 'example approval'}):
            skips = harness.unit_skips(text, TARGET, FILE)
            status, _, events = harness.unit_observations(
                TARGET, FILE, 0, text, ['Example.test_present', 'Example.test_optional'], skips)
            self.assertEqual(status, 'PASS')
            event, = [e for e in events if e[0] == KEY[2]]
            item = harness.row(plan, CASE, event[1], 0, 'log', event[2])
            result = harness.finish_receipts(plan, rows + [item])
            self.assertEqual((result['exit'], result['cases'][-1]['outcome']), (0, 'ACCEPTED SKIP'))
            self.assertEqual(item['skip_reason'], KEY[-1])
            self.assertNotEqual(harness.finish_receipts(plan, rows + [dict(item, skip_reason='other')])['exit'], 0)
        self.assertNotEqual(harness.finish_receipts(plan, rows + [item])['exit'], 0)

    def test_reader_refuses_edits_and_other_authorities(self):
        plan = harness.make_plan('development', 'suite', 'core', {}, ['a'])
        raw = [harness.row(plan, 'a', 'NOT RUN', 1, 'log', 'skipped')]
        result = harness.finish_receipts(plan, raw)
        for bad in [dict(result, exit=0), dict(result, outcome='PASS'), dict(result, cases=[])]:
            with self.assertRaises(ValueError):
                harness.read_receipts(plan, bad, raw)
        with self.assertRaises(ValueError):
            harness.read_receipts(plan, result, [])
        with mock.patch.object(harness, 'AUTHORITY', 'different'):
            with self.assertRaises(ValueError):
                harness.read_receipts(plan, result, raw)

    def test_gap_reader_retains_failure_outside_its_file_list_without_rejudging(self):
        plan = harness.make_plan('offline-activation', 'suite', 'core', {}, ['repo/x::one', 'outside'])
        rows = [harness.row(plan, 'repo/x::one', 'PASS', 1, 'log'),
                harness.row(plan, 'outside', 'FAIL', 1, 'log', 'failed')]
        result = harness.finish_receipts(plan, rows)
        catalog = dict(format='marscom-catalog-1', repos=json.loads((HERE/'sources.json').read_text()),
                       unreadable=[], never_started=['repo/x'], files=[dict(repo='repo', path='x')])
        panel = dict(revisions={'station': 'suite', 'station-core/P': 'core'}, cases={'repo/x': ['one']})
        with mock.patch.object(harness, 'finish_receipts', side_effect=AssertionError('second verdict')):
            doc = gaps.reconcile(catalog, panel, plan, result, {})
        self.assertEqual((doc['by_status'], doc['panel_exit'], doc['exit']), ({'PASS': 1}, 1, 1))

    def test_skipped_single_case_is_no_historical_proof(self):
        text = 'Ran 1 test in 0.1s\nOK (skipped=1)\n'
        self.assertEqual(harness.challenge_observation(0, text, 'Sample.test_a'), 'UNPROVEN')

    def test_legacy_remote_success_with_skips_blocks_units(self):
        # Local summary fixture. No remote process or connection.
        doc = dict(skipped={'total': 1, 'reasons': {'input missing': 1}}, exit=0,
                   targets=[dict(target=TARGET, result='PASS', seconds=1, note='')])
        runner = harness.RemoteT1.__new__(harness.RemoteT1)
        runner.env, runner.slot_kind, runner.name, runner.out = {}, 'worker', 'fixture', lambda _: None

        def fixture(action, *args, **kwargs):
            if action == 'run':
                return subprocess.CompletedProcess([], 0)
            self.assertEqual(action, 'pull')
            (Path(args[-1])/'last.json').write_text(json.dumps(doc))

        with mock.patch.object(runner, 'compute', side_effect=fixture):
            got = runner.bench([TARGET])
        self.assertEqual((got[TARGET][0], harness.exit_code(got)), ('NOT RUN', 2))

    def test_previous_skip_summary_cannot_supply_a_pass(self):
        doc = dict(skipped={'total': 1, 'reasons': {'missing worker': 1}})
        self.assertTrue(harness.unverified_skips(doc))
        self.assertTrue(harness.unverified_skips(dict(doc, skip_policy='legacy')))
        self.assertFalse(harness.unverified_skips(dict(doc, skip_policy=harness.AUTHORITY)))


def integrated(assembly):
    class Installed(unittest.TestCase):
        def test_unreviewed_assembly_cannot_launch(self):
            import local
            root = assembly/'station'
            altered = json.loads((assembly/'station-candidate.json').read_bytes())
            altered['station-files.txt'] = '0'*64
            original = Path.read_text
            def read(path, *args, **kwargs):
                if path == assembly/'station-candidate.json':
                    return json.dumps(altered)
                return original(path, *args, **kwargs)
            with mock.patch.object(Path, 'read_text', read), self.assertRaisesRegex(ValueError, 'unreviewed'):
                local.sources(root, 'HEAD')

        def test_zero_exit_skip_native_and_review_agree(self):
            # No existing test or release tree is modified. Create a disposable
            # clone and inject one two-test file into its single-file target.
            env = dict(PATH=os.environ['PATH'], LANG='C.UTF-8', GIT_ALLOW_PROTOCOL='file',
                       GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1', MARSCOM_RESULTS='off')
            with tempfile.TemporaryDirectory(dir=assembly.parent) as directory:
                root = Path(directory)
                station = root/'station'
                env['HOME'] = str(root)
                def run(*args, expected=0):
                    proc = subprocess.run(['unshare', '-rn', *args], cwd=root, env=env,
                                          capture_output=True, text=True, timeout=150)
                    self.assertEqual(proc.returncode, expected, proc.stdout + proc.stderr)
                    return proc

                run('git', 'clone', '-q', '--no-hardlinks', assembly/'station', station)
                shutil.copyfile(assembly/'station-candidate.json', root/'station-candidate.json')
                (root/'station-core').symlink_to(assembly/'station-core', target_is_directory=True)
                script = station/FILE
                self.assertFalse(script.is_symlink())
                script.write_text(FIXTURE)
                cmd = [sys.executable, '-IB', HERE.parent/'tools/harness.py', 'change', '--root', station, '--base', 'HEAD',
                       '--timeout', '90', '--output', root/'runs']
                preview = run(*cmd, '--preview')
                self.assertIn('Launch: ' + TARGET + '\n', preview.stdout)
                run(*cmd, expected=2)
                result_path, = (root/'runs').glob('*/result.json')
                out = result_path.parent
                summary = json.loads((out/'harness/last.json').read_bytes())
                result = harness.read_receipts(json.loads((out/'plan.json').read_bytes()),
                                               json.loads(result_path.read_bytes()))
                self.assertEqual((summary['exit'], result['child_exit'], result['exit']), (2, 2, 2))
                self.assertEqual(summary['targets'][0]['result'], 'NOT RUN')
                self.assertEqual(result['outcome'], 'NOT RUN')
                self.assertEqual(summary['skipped']['total'], 1)
                observed = {r['id']: r['outcome'] for r in result['cases']}
                self.assertEqual(observed, {TARGET: 'NOT RUN', PATH: 'NOT RUN', CASE: 'NOT RUN',
                                            PATH + '::Example.test_present': 'PASS'})
                self.assertIn('OK (skipped=1)', (out/'unit-1.log').read_text())
                self.assertTrue(result['cleanup'])

                # Compare the actual candidate CLI with the review command.
                # Only the throwaway clone receives the candidate overlay.
                cli = station/'tools/harness.py'
                self.assertFalse(cli.is_symlink())
                shutil.copyfile(HERE.parent/'tools/harness.py', cli)
                run(sys.executable, '-IB', cli, 'run', '--no-reuse', '--no-table', TARGET, expected=2)
                native = json.loads((station/'local/test-results/harness/last.json').read_bytes())
                self.assertEqual(native['exit'], result['exit'])
                self.assertEqual(native['targets'][0]['result'], observed[TARGET])
                self.assertEqual(native['skipped'], summary['skipped'])
    return Installed


if __name__ == '__main__':
    if '--assembly' in sys.argv:
        i = sys.argv.index('--assembly')
        sys.argv.pop(i)
        Installed = integrated(Path(sys.argv.pop(i)).resolve())
    unittest.main()
