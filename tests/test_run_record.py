#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""tools/run_record.py: the record of a run, its place in the results repository, and what is never in it."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import run_record as rr  # noqa: E402

LOG = """== step x
== steps (name: exit code, or - when not run: outcome)
old: 1: exit 1

== steps
--fresh one (deploy, T2 on one): exit 0
T3 round trip: exit 1
Stage 5 EMCON revokes every grant, both stations (SETTINGS e): refused (exit 2): no answer from 192.0.2.1
Live windows: not run: the row does not apply
T0 and T1, before any station is touched (rule 9): t0 exit 0, t1 exit 1
WWV blocks held off: no hold attempted
== stations installed by scripts/install.sh
one: installed, no tables for QQ9QQQ
Call QQ9QQQ now: exit 1
Payload modes both directions, decoded: exit 5
"""


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.bare = self.tmp / 'mARScom-results.git'
        subprocess.run(['git', 'init', '-q', '--bare', self.bare], check=True)
        self.env = {'MARSCOM_RESULTS': str(self.bare)}
        self.lines = []

    def run_(self, spool='spool', kind='harness', env=None):
        return rr.Run(kind, ('one', 'two'), self.tmp / spool, env or {})

    def send(self, spool='spool', env=None):
        return rr.send(self.lines.append, self.tmp / spool, self.env if env is None else env)

    def files(self):
        out = subprocess.run(['git', '--git-dir', self.bare, 'ls-tree', '-r', '--name-only', 'main'],
                             capture_output=True, text=True)
        return out.stdout.split()

    def docs(self):
        return [json.loads(subprocess.check_output(['git', '--git-dir', self.bare, 'show', 'main:' + f]))
                for f in self.files()]


class Record(Case):
    def test_a_run_arrives_with_its_steps_and_leaves_the_spool(self):
        run = self.run_()
        run.step('st:fresh-one', 'HARNESS', 2)
        run.step('st:fresh-one', 'PASS', 3.5)
        run.step('st:t3', 'FAIL', 9)
        run.end(1)
        self.assertTrue(self.send(), self.lines)
        doc, = self.docs()
        self.assertEqual((doc['run'], doc['exit'], doc['result']), (run.id, 1, 'FAIL'))
        self.assertEqual([(s['id'], s['result']) for s in doc['steps']], [('st:fresh-a', 'PASS'), ('st:t3', 'FAIL')])
        self.assertEqual(rr.waiting(self.tmp / 'spool'), {})

    def test_every_exit_code_keeps_its_meaning(self):
        for code, want in ((0, 'PASS'), (1, 'FAIL'), (2, 'REFUSED'), (3, 'UNKNOWN'), (4, 'NOT APPLICABLE'),
                           (5, 'HARNESS'), (130, 'STOPPED'), (-15, 'STOPPED'), (77, 'HARNESS')):
            run = self.run_()
            run.end(code)
            self.assertEqual(run.doc['result'], want)

    def test_a_run_that_died_is_unknown_and_keeps_its_steps(self):
        code = ('import os, sys; sys.path.insert(0, sys.argv[1]); import run_record as rr\n'
                'r = rr.Run("harness", (), sys.argv[2], {}); r.step("unit:ale", "PASS", 1); os.kill(os.getpid(), 9)')
        subprocess.run([sys.executable, '-I', '-c', code, str(ROOT / 'tools'), str(self.tmp / 'spool')])
        self.assertTrue(self.send(), self.lines)
        doc, = self.docs()
        self.assertEqual((doc['result'], doc['exit'], doc['ended']), ('UNKNOWN', 3, None))
        self.assertEqual(doc['steps'][0]['id'], 'unit:ale')

    def test_a_run_is_seen_from_its_start_and_its_result_replaces_that(self):
        run = self.run_(env={'MARSCOM_AGENT': 'Agent 2 one'})
        self.assertTrue(self.send())        # the end of another run does not send this one
        self.assertEqual(self.files(), [])
        self.assertTrue(rr.send(self.lines.append, self.tmp / 'spool', self.env, running=True))
        doc, = self.docs()
        self.assertEqual((doc['result'], doc['ended'], doc['exit'], doc['agent']), ('RUNNING', None, None, 'agent-2-a'))
        self.assertTrue(run.path.exists())
        self.assertEqual(self.lines, [])
        run.end(0)
        self.assertTrue(self.send())
        self.assertEqual([d['result'] for d in self.docs()], ['PASS'])

    def test_an_agent_name_with_the_form_of_a_call_is_withheld(self):
        self.assertEqual(self.run_(env={'MARSCOM_AGENT': 'QQ9QQQ'}).doc['agent'], 'withheld')
        self.assertIsNone(self.run_().doc['agent'])

    def test_an_unknown_field_or_a_free_text_is_refused(self):
        doc = self.run_().doc
        for change in ({'note': 'x'}, {'kind': 'Has Text'}, {'exit': '1'}, {'exit': True}, {'suite': 'main'},
                       {'result': 'pass'}, {'steps': [{'id': 'a'}]}, {'started': 'today'},
                       {'steps': [dict(id='a', result='PASS', exit=0, seconds=0, reason='x')]}):
            with self.subTest(change=change), self.assertRaises((ValueError, TypeError)):
                rr.validate({**doc, **change})
        rr.validate(doc)
        rr.validate({**doc, 'pinned': 'abc1234'})


class Send(Case):
    def test_an_outage_keeps_the_record_for_the_next_run(self):
        self.run_().end(0)
        gone = self.bare.rename(self.tmp / 'gone')
        self.assertFalse(self.send())
        self.assertIn('kept', self.lines[-1])
        gone.rename(self.bare)
        self.run_().end(1)
        self.assertTrue(self.send())
        self.assertEqual(len(self.docs()), 2)

    def test_computers_that_send_together_lose_nothing(self):
        for i in range(5):
            self.run_(f's{i}').end(0)
        self.run_('first').end(0)
        self.assertTrue(self.send('first'))
        done = []
        threads = [threading.Thread(target=lambda i=i: done.append(self.send(f's{i}'))) for i in range(5)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(done, [True] * 5, self.lines)
        self.assertEqual(len(self.docs()), 6)

    def test_a_record_that_arrived_before_is_not_sent_twice(self):
        run = self.run_()
        run.end(0)
        kept = run.path.read_text()
        self.assertTrue(self.send())
        run.path.write_text(kept)       # the answer of the first send was lost
        self.assertTrue(self.send())
        self.assertEqual(len(self.docs()), 1)

    def test_a_repository_that_does_not_answer_ends_in_time(self):
        self.run_().end(0)
        slow = self.tmp / 'ssh'
        slow.write_text('#!/bin/sh\nsleep 60\n')
        slow.chmod(0o755)
        begun = time.monotonic()
        with mock.patch.object(rr, 'SEND_S', 1), mock.patch.dict(os.environ, GIT_SSH_COMMAND=str(slow)):
            self.assertFalse(self.send(env={'MARSCOM_RESULTS': 'ssh://nowhere.invalid/x.git'}))
        self.assertLess(time.monotonic() - begun, 5)

    def test_a_broken_file_does_not_hold_up_the_others(self):
        run = self.run_()
        run.end(0)
        (run.path.parent / 'broken.json').write_text('{')
        self.assertTrue(self.send())
        self.assertEqual(len(self.docs()), 1)
        self.assertTrue((run.path.parent / 'broken.bad').exists())

    def test_a_run_inside_a_run_leaves_the_send_to_its_parent(self):
        outer = self.run_()
        env = {**self.env, rr.PARENT: outer.id}
        inner = self.run_(kind='menu:steps', env=env)
        inner.end(0)
        self.send(env=env)
        self.assertEqual(self.files(), [])
        outer.end(0)
        self.assertTrue(self.send())
        self.assertEqual({d['run']: d['parent'] for d in self.docs()}, {outer.id: None, inner.id: outer.id})

    def test_the_address(self):
        self.assertIsNone(rr.address({'MARSCOM_BARE_REPOS': str(self.tmp / 'none')}))
        self.assertEqual(rr.address({'MARSCOM_BARE_REPOS': str(self.tmp)}), str(self.bare))
        self.assertIsNone(rr.address({'MARSCOM_BARE_REPOS': str(self.tmp), 'MARSCOM_RESULTS': 'off'}))
        self.assertEqual(rr.address({'MARSCOM_RESULTS': 'host:x.git'}), 'host:x.git')

    def test_show_gives_the_newest_run_and_what_did_not_pass(self):
        with mock.patch.dict(os.environ, self.env):
            self.assertEqual(rr.show(5, out=self.lines.append), 0)
            self.assertIn('no such run', self.lines[-1])
            run = self.run_()
            run.step('st:t3', 'FAIL', 1)
            run.end(1)
            self.send()
            self.assertEqual(rr.show(5, out=self.lines.append), 0)
        self.assertRegex(self.lines[-1], 'FAIL .*0/1 steps passed: st:t3 FAIL')

    def cli(self, *args):
        return subprocess.run([sys.executable, '-I', str(ROOT / 'tools/run_record.py'), 'show', *args],
                              env={**os.environ, **self.env}, capture_output=True, text=True)

    def test_show_json_is_for_a_program(self):
        self.assertEqual(json.loads(self.cli('--json').stdout), [])
        ended, live = self.run_(), self.run_()
        ended.end(0)
        rr.send(self.lines.append, self.tmp / 'spool', self.env, running=True)
        self.assertEqual({d['run'] for d in json.loads(self.cli('--json').stdout)}, {ended.id, live.id})
        self.assertEqual([d['run'] for d in json.loads(self.cli('--json', '--running').stdout)], [live.id])
        suite = live.doc['suite']
        self.assertEqual(len(json.loads(self.cli('--json', '--suite', suite[:9]).stdout)), 2)
        self.assertEqual(json.loads(self.cli('--json', '--suite', '0' * 40).stdout), [])
        self.assertEqual(len(json.loads(self.cli('1', '--json').stdout)), 1)

    def test_show_json_stays_json_with_a_fault(self):
        run = self.run_()
        run.end(0)
        self.send()
        tree = self.tmp / 'tree'
        subprocess.run(['git', 'clone', '-q', '-b', 'main', self.bare, tree], check=True)
        (tree / 'runs/2026/12').mkdir(parents=True, exist_ok=True)
        (tree / 'runs/2026/12/bad.json').write_text('{')
        for args in (['add', '-A'], ['-c', 'user.name=t', '-c', 'user.email=t@t', '-c', 'commit.gpgsign=false', 'commit',
                                     '-qm', 'x'], ['push', '-q', 'origin', 'main']):
            subprocess.run(['git', '-C', tree, *args], check=True)
        result = self.cli('--json')
        self.assertEqual((result.returncode, len(json.loads(result.stdout))), (3, 1))
        self.assertIn('bad.json', result.stderr)
        subprocess.run(['rm', '-rf', self.bare])
        result = self.cli('--json')
        self.assertEqual((result.returncode, result.stdout), (3, ''))


class MenuLog(Case):
    def test_the_last_steps_list_gives_names_and_codes_only(self):
        rows = {n: (r, c) for n, r, c, _ in rr.menu_steps(LOG)}
        self.assertEqual(rows, {
            'fresh one': ('PASS', 0), 'T3 round trip': ('FAIL', 1),
            'Stage 5 EMCON revokes every grant': ('REFUSED', 2), 'Live windows': ('NOT RUN', None),
            'T0 and T1': ('FAIL', 1), 'WWV blocks held off': ('NOT RUN', None), 'withheld': ('FAIL', 1),
            'Payload modes both directions': ('HARNESS', 5)})
        self.assertIsNone(rr.menu_steps('refused: no list'))

    def test_the_list_of_named_steps(self):
        rows = rr.menu_steps('== steps (x)\nsoak t3: 0: exit 0\nale: 4: not run: an address\nrlsu: -: not run\n'
                             'voice: 2: refused (exit 2): busy\n')
        self.assertEqual([r[:3] for r in rows], [('t3', 'PASS', 0), ('ale', 'NOT RUN', None), ('rlsu', 'NOT RUN', None),
                                                 ('voice', 'REFUSED', 2)])

    def menu(self, logs, code=0):
        with mock.patch.multiple(rr, REPO=self.tmp, SPOOL=self.tmp / 'spool', enabled=True), \
                mock.patch.dict(os.environ, self.env):
            os.environ.pop(rr.PARENT, None)
            (self.tmp / 'local/test-menu').mkdir(parents=True, exist_ok=True)
            (self.tmp / 'local/test-menu/before.log').write_text('== steps\nold: exit 1\n')
            menu = rr.Menu(['bash', '/x/test-menu.sh', '6'], ('one', 'two'), self.lines.append)
            self.assertEqual(self.docs()[0]['result'], 'RUNNING')
            for i, text in enumerate(logs):
                (self.tmp / f'local/test-menu/{i}.log').write_text(text)
            self.assertEqual(menu.end(code), code)
        return self.docs()[0]

    def test_a_menu_run_is_recorded_from_its_own_log(self):
        doc = self.menu([LOG], 1)
        self.assertEqual((doc['kind'], doc['exit'], len(doc['steps'])), ('menu:6', 1, 8))
        text = json.dumps(doc).lower()
        for secret in ('qq9qqq', '192.0.2.1', 'fresh-one', 'no answer'):
            self.assertNotIn(secret, text)

    def test_two_new_logs_are_not_guessed(self):
        self.assertIsNone(self.menu([LOG, LOG])['steps'])

    def test_a_menu_that_never_made_a_log(self):
        doc = self.menu([], 2)
        self.assertEqual((doc['result'], doc['steps']), ('REFUSED', None))


class Runners(Case):
    def test_a_fault_of_the_record_never_reaches_the_run(self):
        with mock.patch.object(rr, 'enabled', True), mock.patch.object(rr, 'SPOOL', Path('/dev/null/x')):
            self.assertIsNone(rr.start('harness', out=self.lines.append))
            menu = rr.Menu(['bash', 'test-menu.sh', '9'], out=self.lines.append)
            self.assertEqual(menu.end(0), 0)
        self.assertIn('does not change', self.lines[0])

    def test_an_imported_runner_records_nothing(self):
        self.assertFalse(rr.enabled)
        self.assertIsNone(rr.start('harness'))


if __name__ == '__main__':
    unittest.main()
