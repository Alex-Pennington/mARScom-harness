# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline controls. No signal, station, account, or remote computer needed."""
from copy import deepcopy
import fcntl
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import textwrap
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools/offline'))
import local
import local_extra
import local_worker as worker
import verdict as v


class Verdict(unittest.TestCase):
    def setUp(self):
        self.plan = v.make_plan('development', 'suite-tree', 'core-tree', {'config': 1}, ['a', 'b'])
        self.a, self.b = [v.row(self.plan, k, 'PASS', .01, 'bench.log') for k in self.plan['cases']]

    def result(self, *rows, **kwargs):
        return v.authority.finish_receipts(self.plan, list(rows), **kwargs)

    def test_ordered_coverage(self):
        result = self.result(self.b, self.a)
        self.assertEqual(result['exit'], 0)
        self.assertFalse(result['qualified'])
        self.assertEqual(result['cases'], [self.a, self.b])

    def test_missing_skipped_and_empty(self):
        self.assertEqual(self.result(self.a)['cases'][1]['outcome'], 'NOT RUN')
        for outcome in ('REFUSED', 'NOT RUN'):
            self.assertEqual(self.result(self.a, dict(self.b, outcome=outcome, reason='blocked'))['exit'], 2)
        self.assertEqual(v.authority.finish_receipts(v.make_plan('development', 's', 'c', {}, []), [])['exit'], 2)

    def test_reject_bad_plan(self):
        with self.assertRaises(ValueError):
            v.make_plan('bench', 's', 'c', {}, ['same', 'same'])
        with self.assertRaises(ValueError):
            v.authority.finish_receipts(dict(self.plan, cases=['a']), [self.a])

    def test_ambiguity_never_erases_failure(self):
        fail = dict(self.a, outcome='FAIL', reason='broken')
        self.assertEqual(self.result(self.a, self.b, self.a)['exit'], 5)
        for rows in ([self.a, fail], [fail, self.a]):
            result = self.result(*rows, child_exit=5, cleanup=False)
            self.assertEqual(result['exit'], 1)
            self.assertEqual(result['cases'][0]['outcome'], 'FAIL')

    def test_invalid_receipts(self):
        for field, value in [(k, 'stale') for k in v.BIND] + [
                ('id', 'unregistered'), ('seconds', float('nan')), ('seconds', -1), ('seconds', True),
                ('attempt', 2), ('attempt', True), ('outcome', 'SKIP'), ('outcome', ['PASS']),
                ('evidence', ''), ('outcome', 'FAIL')]:
            with self.subTest(field=field, value=value):
                self.assertEqual(self.result(self.a, dict(self.b, **{field: value}))['exit'], 5)
        self.assertEqual(self.result(self.a, None)['exit'], 5)

    def test_exit_precedence(self):
        for rc, expected in ((1, 1), (2, 2), (5, 5), (130, 5), (-15, 5), (None, 5)):
            self.assertEqual(self.result(self.a, self.b, child_exit=rc)['exit'], expected)
        self.assertEqual(self.result(self.a, self.b, cleanup=False)['exit'], 5)

    def test_case_stream(self):
        output = 'header\nCASE web under test ' + 'd' * 40 + '\nCASE browser pair rc=19 20s\nCASE b rc=0\n'
        self.assertEqual(v.authority.parse_output(output), [('browser pair', 19), ('b', 0)])
        good = 'CASE a rc=0 20s\nCASE b rc=0\n'
        self.assertEqual(v.authority.replay(self.plan, good)['exit'], 0)
        self.assertEqual(v.authority.replay(self.plan, good.replace('rc=0 ', 'rc=1 '))['exit'], 1)
        for bad in (good[:-1], good.splitlines(True)[0], good + 'CASE a rc=0\n', good + 'CASE x rc=\n',
                    good + 'CASE x rc=256\n', good + 'CASE x rc=0 rc=0\n', ''):
            self.assertNotEqual(v.authority.replay(self.plan, bad)['exit'], 0)


class Handoff(unittest.TestCase):
    def setUp(self):
        self.plan = v.make_plan('bench', 'suite', 'core', {}, ['t0', 't1', 't1:station-tables'])
        rows = [v.row(self.plan, name, 'PASS', 1, 'proof.log') for name in self.plan['cases']]
        self.remote = dict(site='Munin', clean=True, complete=True, cleanup=True, core_binary='paired',
                           cases=rows[:2], exit=0)
        self.tables = dict(self.remote, site='local', cases=rows[2:])

    def test_departures_block_even_when_wrapper_passes(self):
        self.assertFalse(v.authority.bench_receipts(self.plan, self.remote, self.tables)['qualified'])
        self.assertEqual(v.authority.bench_receipts(self.plan, self.remote, self.tables)['exit'], 0)
        for field in ('clean', 'complete', 'cleanup', 'site', 'core_binary', 'exit'):
            for site in ('local', 'Munin'):
                reports = [deepcopy(self.remote), deepcopy(self.tables)]
                reports[int(site == 'local')][field] = False
                self.assertNotEqual(v.authority.bench_receipts(self.plan, *reports)['exit'], 0)
        for remote in (None, {}, dict(self.remote, cases=[]), dict(self.remote, cases=self.remote['cases'][::-1])):
            self.assertNotEqual(v.authority.bench_receipts(self.plan, remote, self.tables)['exit'], 0)
        for tier in (0, 1):
            remote = deepcopy(self.remote)
            remote['cases'][tier].update(outcome='FAIL', reason='failed')
            self.assertEqual(v.authority.bench_receipts(self.plan, remote, self.tables)['exit'], 1)

    def test_table_id_must_match(self):
        for field in ('suite', 'run_id', 'core', 'inputs'):
            tables = deepcopy(self.tables)
            tables['cases'][0][field] = 'stale'
            self.assertEqual(v.authority.bench_receipts(self.plan, self.remote, tables)['exit'], 5)


class Observation(unittest.TestCase):
    def test_level_and_nested_skip(self):
        step = dict(case='build', result='pass')
        doc = dict(tier='T0', ended='done', result='pass',
                   phases=[dict(name='phase', result='pass', steps=[step])])
        self.assertEqual(worker.check_walk(doc, ['build'], 'T0')[0], 'PASS')
        self.assertEqual(worker.check_walk(doc, ['build', 'absent'], 'T0')[0], 'HARNESS')
        doc['phases'][0]['steps'].append(dict(case='lint', result='skip'))
        self.assertEqual(worker.check_walk(doc, ['build'], 'T0')[0], 'NOT RUN')
        step['result'] = 'fail'
        self.assertEqual(worker.check_walk(doc, ['build'], 'T0')[0], 'FAIL')
        step['result'] = 'pass'
        doc.update(tier='T1', phases=[dict(name='inputs', result='pass', steps=[step]),
                                      dict(name='build', result='pass', steps=[]),
                                      dict(name='real-core specs', result='pass', steps=[])])
        self.assertEqual(worker.check_walk(doc, ['inputs', 'build', 'real-core specs'], 'T1')[0], 'HARNESS')

        for phase in doc['phases']:
            phase['steps'] = [dict(step)]
        self.assertEqual(worker.check_walk(doc, ['inputs', 'build', 'real-core specs'], 'T1')[0], 'NOT RUN')

    def test_cases_inside_unit(self):
        good = 'Ran 2 tests in 0.020s\nOK\n'
        self.assertEqual(worker.check_unit(good, ['a', 'b'])[0], 'PASS')
        self.assertEqual(worker.check_unit(good, ['a'])[0], 'HARNESS')
        self.assertEqual(worker.check_unit('Ran 1 test in 0.1s\n', [])[0], 'HARNESS')
        for output in ('Ran 0 tests in 0s\nOK\n', 'OK (skipped=1)', '1 skipped', 'FAIL: nested', ''):
            self.assertNotEqual(worker.check_unit(output, [])[0], 'PASS')

    def test_jobs_include_unsupported(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'ci').mkdir()
            (root / 'ci/jobs.json').write_text(json.dumps([
                dict(name='new', cases='unit:a unsupported', limit=20)]))
            extra, targets = local_extra.hosted(root, {'by_id': {'unit:a': {'kind': 'unit'}}})
            self.assertIn('index/new/unsupported', extra['obligations'])
            self.assertEqual(targets, ['unit:a'])
            cwd, cmd, _ = next(local_extra.commands('contracts-gate', root/'station', root, root, {}))
            self.assertEqual(cwd, root)
            self.assertEqual(cmd[1:3], ['-B', root/'mARScom-contracts/check.py'])

    def test_local_history(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            def git(*args):
                local.git(root, *args)
            git('init', '-q')
            for name in ('old', 'deleted', 'dirty'):
                (root / name).write_text(name)
            git('add', '.')
            git('-c', 'user.name=test', '-c', 'user.email=local@localhost', 'commit', '-qm', 'base')
            git('mv', 'old', 'renamed')
            (root / 'deleted').unlink()
            (root / 'dirty').write_text('edited')
            (root / 'new\nname').touch()
            snap = local.fingerprint(root, 'HEAD')
            self.assertEqual(set(snap['changes']), {'old', 'renamed', 'deleted', 'dirty', 'new\nname'})
            with self.assertRaises(subprocess.CalledProcessError):
                local.fingerprint(root, 'absent')


class Supervision(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.log = self.root / 'worker.log'

    def launch(self, code, timeout=3):
        return v.bounded([sys.executable, '-IB', '-c', textwrap.dedent(code)], self.root, self.log,
                         timeout=timeout, cleanup_timeout=3)

    def test_cancel_returns_equipment_and_retains_log(self):
        # The simulated equipment state is a local marker. No API or message service.
        rc, clean, _ = self.launch("""
            import signal, sys, time
            from pathlib import Path
            marker = Path('equipment')
            def release(*_):
                marker.write_text('idle')
                print('released', flush=True)
                sys.exit(0)
            signal.signal(signal.SIGTERM, release)
            marker.write_text('held')
            print('acquired', flush=True)
            time.sleep(45)
        """, timeout=5)
        self.assertEqual((rc, clean), (5, True))
        self.assertEqual((self.root/'equipment').read_text(), 'idle')
        self.assertEqual(self.log.read_text().splitlines(), [
            'acquired', 'released', '', 'stopped: signal=None, timeout=5, cleanup=True'])

    def test_unreturned_equipment_blocks_handoff(self):
        plan = v.make_plan('bench', 'station', 'paired', {}, ['t0', 't1', 't1:station-tables'])
        rows = [v.row(plan, k, 'PASS', 1, 'proof.log') for k in plan['cases']]
        remote = dict(site='Munin', clean=True, complete=True, cleanup=True, core_binary='paired',
                      cases=rows[:2], exit=0)
        controller = dict(remote, site='local', cases=rows[2:])
        for broken in (dict(remote, cleanup=False), dict(remote, complete=False), None):
            result = v.authority.bench_receipts(plan, broken, controller)
            self.assertNotEqual(result['exit'], 0)
            self.assertFalse(result['qualified'])

    def test_dead_child(self):
        rc, clean, _ = self.launch('import os,signal; os.kill(os.getpid(), signal.SIGKILL)')
        self.assertNotEqual(rc, 0)
        self.assertTrue(clean)

    def test_detached_worker_and_stuck_load(self):
        rc, clean, seconds = self.launch("""
            import subprocess, sys, time
            p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(50)'], start_new_session=True)
            print(p.pid, flush=True)
            while True:
                time.sleep(.1)
        """)
        self.assertEqual((rc, clean), (5, True))
        self.assertLess(seconds, 7)
        self.assertFalse(Path('/proc', self.log.read_text().splitlines()[0]).exists())

    def test_held_lock(self):
        with (self.root / 'slot').open('w') as slot:
            fcntl.flock(slot, fcntl.LOCK_EX)
            rc, clean, _ = self.launch("""
                import fcntl
                with open('slot') as f:
                    fcntl.flock(f, fcntl.LOCK_EX)
                    print('acquired')
            """)
            self.assertEqual((rc, clean), (5, True))
            self.assertNotIn('acquired', self.log.read_text())
            with (self.root / 'slot').open() as other:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_interrupt(self):
        rc, clean, _ = self.launch(f"""
            import os, time
            print('ready', flush=True)
            os.kill({os.getpid()}, {int(signal.SIGINT)})
            time.sleep(45)
        """, timeout=10)
        self.assertEqual((rc, clean), (130, True))
        self.assertIn('ready', self.log.read_text())


if __name__ == '__main__':
    unittest.main()
