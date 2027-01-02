# SPDX-License-Identifier: GPL-3.0-or-later
"""Reproducible offline checks. Supply --suite PATH for the actual planner and picker."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import fcntl
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import shadow as s
import shadow_cache as c


class Cache(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.files = {'tools/a.py': b'import b\n', 'tools/b.py': b'x = 1\n', 'tests/c.py': b'import a\n'}
        self.closure = dict(source={k: c.digest(v) for k, v in self.files.items()},
                            tests='manifest', fixtures='inputs', core='core', architecture='native',
                            flags=['strict'], toolchain='compiler', dependencies='deps', environment='env',
                            parameters='one', seed='seed', policy='v1')
        self.clean = True

    def work(self, task='imports', **kwargs):
        return c.request(self.root, task, lambda: (self.files, self.closure, self.clean), **kwargs)

    def test_two_consumers_one_build(self):
        barrier = threading.Barrier(2, timeout=5)

        def consume(_):
            barrier.wait()
            return self.work()
        with ThreadPoolExecutor(2) as pool:
            (a, one), (b, two) = pool.map(consume, range(2))
        self.assertEqual({one['mode'], two['mode']}, {'reused', 'built'})
        self.assertEqual(one['producer'], two['producer'])
        self.assertNotEqual(one['consumer'], two['consumer'])
        self.assertEqual(len(list(self.root.glob('*.receipt'))), 2)
        self.assertEqual(a, b)
        self.assertEqual(s.transitive(a)['tools/b.py'], ['tests/c.py', 'tools/a.py'])
        a.clear()
        self.assertEqual(self.work()[0], b)

    def test_mutate_each_input_and_unrelated_file(self):
        for task in ('imports', 'syntax'):
            before = self.work(task)[1]['key']
            for field in self.closure:
                with self.subTest(task=task, field=field):
                    with patch.dict(self.closure), patch.dict(self.files):
                        if field == 'source':
                            self.files['tools/a.py'] += b'\n'
                            self.closure['source'] = {p: c.digest(v) for p, v in self.files.items()}
                        else:
                            self.closure[field] = 'changed'
                        after = self.work(task)[1]
                        self.assertNotEqual(before, after['key'])
                        self.assertEqual(after['mode'], 'built')
            (self.root / 'independent').touch()
            self.assertEqual(self.work(task)[1]['mode'], 'reused')

    def test_dirty_fresh_repeated_and_incomplete(self):
        self.work('syntax')
        for scope in ('qualification', 'soak', 'reproducibility', 'live', 'performance',
                      'time-sensitive', 'clean-install', 'unknown'):
            self.assertEqual(self.work('syntax', scope=scope)[1]['mode'], 'fresh')
        for kwargs in ({'reuse': False}, {'repetition': 2}):
            self.assertEqual(self.work('syntax', **kwargs)[1]['mode'], 'fresh')
        self.clean = False
        self.assertEqual(self.work('syntax')[1]['mode'], 'fresh')
        del self.closure['seed']
        with self.assertRaises(ValueError):
            self.work()

    def test_abort_corrupt_duplicate_expired_wrong_key(self):
        with patch.object(c, 'compute', side_effect=KeyboardInterrupt()):
            with self.assertRaises(KeyboardInterrupt):
                self.work()
        self.assertFalse(list(self.root.glob('*.json')))
        path = self.root / (self.work()[1]['key'] + '.json')
        for reason in ('truncated', 'duplicate', 'expired', 'incompatible', 'incomplete'):
            with self.subTest(reason=reason):
                record = json.loads(path.read_bytes())
                record.pop('digest')
                if reason == 'expired':
                    record['created'] -= 3601
                if reason == 'incompatible':
                    record['key'] = 'wrong'
                if reason == 'incomplete':
                    record['output'] = {}
                path.unlink()
                c.atomic(path, dict(record, digest=c.digest(c.encoded(record))))
                if reason in ('truncated', 'duplicate'):
                    data = path.read_bytes()
                    path.unlink()
                    path.write_bytes(data[:6] if reason == 'truncated' else b'{"key":null,' + data[1:])
                    path.chmod(0o400)
                self.assertEqual(self.work()[1]['mode'], 'built')

    def test_locked_cache_refuses_then_recovers(self):
        self.work()
        with next(self.root.glob('*.lock')).open() as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with self.assertRaises(TimeoutError):
                self.work(wait=0.01)
        self.assertEqual(self.work()[1]['mode'], 'reused')

    def test_failed_compile_never_published(self):
        self.files['tools/a.py'] = b'bad =\n'
        self.closure['source']['tools/a.py'] = c.digest(self.files['tools/a.py'])
        with self.assertRaises(SyntaxError):
            self.work('syntax')
        self.assertEqual(list(self.root.iterdir()), [next(self.root.glob('*.lock'))])

    def test_changed_during_production(self):
        closure = (self.files, self.closure, True)
        changed = (self.files, dict(self.closure, core='other'), True)
        stream = iter([closure, changed])
        with self.assertRaisesRegex(ValueError, 'inputs changed'):
            c.request(self.root, 'syntax', lambda: next(stream))
        self.assertFalse(list(self.root.glob('*.json')))

    def test_untrusted_and_disallowed(self):
        self.root.chmod(0o755)
        with self.assertRaisesRegex(ValueError, 'private'):
            self.work()
        with self.assertRaisesRegex(ValueError, 'only imports'):
            self.work('station')


def integration(station):
    sys.path.insert(0, str(station / 'tools'))
    import harness as h
    import mode_table as mt

    class Planner(unittest.TestCase):
        def test_against_real_gate_plan(self):
            m = h.load()
            audit = s.audit(h, station, {})
            self.assertEqual([r['pattern'] for r in audit['rules']], m['run_everything'])
            self.assertEqual(len(audit['plans']), 2 * len(s.SCENARIOS))
            for plan in audit['plans']:
                with self.subTest(name=plan['name'], stations=plan['stations_preview']):
                    output = []
                    args = ['plan'] + (['--stations'] if plan['stations_preview'] else [])
                    self.assertEqual(h.main(args + ['--paths', *plan['paths']], out=output.append), 0)
                    self.assertEqual(plan['baseline'], [x for x in output if x in m['by_id']])
                    it = iter(plan['proposed'])
                    self.assertTrue(all(x in it for x in plan['baseline']))
                    full = plan['additional_full'] or plan['proposed']
                    self.assertNotIn('st:first-send-live', full)
                    if plan['reasons'] or plan['name'] in ('ignore', 'harness', 'fixture'):
                        self.assertTrue(set(m['systems']['units']) <= set(full))
                        self.assertLess(full.index('t0'), full.index('t1'))
                        if plan['stations_preview']:
                            self.assertEqual([x for x in full if h.is_station(m, x)], m['systems']['choice6'])
                    if not plan['stations_preview']:
                        self.assertFalse(any(h.is_station(m, x) for x in full))

        def setUp(self):
            matrix, steps, local = mt.runners()
            self.mode = next(mode for mode in matrix if (mode, 'A>B') not in local)
            self.step = next(iter(steps))
            self.rows = {(mode, way): dict(result='PASS') for mode in (self.mode, self.step) for way in mt.WAYS}
            self.deferred = {'results': [], 'mode_patterns': []}

        def plan(self, group='matrix', rounds=None, required=0):
            return s.queue(mt, self.rows, self.deferred, group, rounds, required, {'commit': 'a' * 40})

        def test_empty_with_passes_no_implicit_soak(self):
            for group in ('matrix', 'steps'):
                plan = self.plan(group)
                self.assertEqual((plan['status'], plan['rows'], plan['setup']), ('NO WORK', [], False))
                self.assertEqual(len(plan['legacy_soak']), 2)
                self.assertEqual(self.plan(group, required=1)['status'], 'NOT RUN')
                self.assertEqual(self.plan(group, 1, 2)['status'], 'REFUSED')
                self.assertEqual(self.plan(group, 1, 1)['rows'], plan['legacy_soak'])
                self.assertFalse(plan['qualified'])

        def test_pending_and_later_and_deferral(self):
            self.rows[self.mode, 'A>B']['result'] = 'FAIL'
            self.rows['codec2-1200', 'A>B'] = dict(result='NOT RUN')
            self.assertEqual(self.plan('steps')['status'], 'NOT RUN')
            self.assertEqual(self.plan()['rows'], [(self.mode, 'A>B')])
            self.assertEqual(self.plan()['later'], [('codec2-1200', 'A>B')])
            self.assertEqual(self.plan(rounds=2)['status'], 'REFUSED')
            self.deferred['mode_patterns'] = ['codec2-*', self.mode]
            self.assertEqual(self.plan(rounds=1)['status'], 'REFUSED')
            self.assertEqual(len(self.plan('steps', 1)['rows']), 2)

        def test_receipt_binding_directions_bound_cleanup_and_changes(self):
            for n in (0, -1, float('inf')):
                with self.assertRaises(ValueError):
                    self.plan(rounds=n)
            plan = self.plan(rounds=2)
            d = tempfile.TemporaryDirectory()
            self.addCleanup(d.cleanup)
            root = Path(d.name)
            order = [list(key) for key in plan['rows']]
            receipt = dict(plan=c.digest(c.encoded(plan)), rounds=[])

            def summary(i, rows, result='PASS', code=0, commit='a' * 40):
                run = f'{i:032x}'
                when = f'2026-12-01T12:00:0{i}Z'
                events = [dict(mode=k[0], direction=k[1], result=result, greybeard_ale=commit) for k in rows]
                data = mt.run_summary(run, 'soak', when, when, events)
                data.update(log=f'local/test-menu/{run}-mode-matrix.log', exit_code=code,
                            changed=[] if result == 'PASS' else rows)
                path = root / (run + '.json')
                path.unlink(missing_ok=True)
                mt.write_summary(path, data)
                return run

            for i in (1, 2):
                receipt['rounds'].append(dict(round=i, run=summary(i, order), preflight=True,
                                               cleanup=True, order=order))
            self.assertEqual(s.replay(mt, plan, receipt, root), [])
            for mutate in (lambda r: r.update(plan='old'), lambda r: r['rounds'].pop(),
                           lambda r: r['rounds'].append(r['rounds'][-1]),
                           lambda r: r['rounds'][1].update(run=r['rounds'][0]['run']),
                           lambda r: r['rounds'][1].update(cleanup=False),
                           lambda r: r['rounds'][1].update(preflight=False),
                           lambda r: r['rounds'][0]['order'].reverse()):
                broken = deepcopy(receipt)
                mutate(broken)
                with self.assertRaises(ValueError):
                    s.replay(mt, plan, broken, root)
            for rows in (order[:1], order * 2):
                summary(2, rows)
                with self.assertRaises(ValueError):
                    s.replay(mt, plan, receipt, root)
            summary(2, order, commit='b' * 40)
            with self.assertRaises(ValueError):
                s.replay(mt, plan, receipt, root)
            summary(2, order, code=5)
            self.assertEqual(s.replay(mt, plan, receipt, root)[0]['exit_code'], 5)
            summary(2, order, result='FAIL')
            self.assertEqual(s.replay(mt, plan, receipt, root)[0]['changed'], order)

    return Planner


if __name__ == '__main__':
    if '--suite' in sys.argv:
        index = sys.argv.index('--suite')
        Planner = integration(Path(sys.argv[index + 1]).resolve())
        del sys.argv[index:index+2]
    else:
        print('Cache unit scope only. Assembled planner and picker NOT RUN. Supply --suite PATH.', file=sys.stderr)
    unittest.main()
