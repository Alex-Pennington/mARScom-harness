#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""tools/run_record.py: the record of a run, its place in the results repository, and what is never in it."""
import builtins
import hashlib
import io
import json
import os
from pathlib import Path
import signal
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
import harness  # noqa: E402
import leg_stop  # noqa: E402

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


class Release(Case):
    """A run of an assembled pair: which release it tested, and its evidence."""

    def git(self, root, *args):
        env = {**os.environ, **{f'GIT_{w}_{k}': 't' for w in ('AUTHOR', 'COMMITTER') for k in ('NAME', 'EMAIL')}}
        return subprocess.check_output(['git', '-c', 'commit.gpgsign=false', '-C', root, *args], text=True, env=env).strip()

    def setUp(self):
        super().setUp()
        self.station = self.tmp / 'suite/station'
        receipt = {'format': 'marscom-pair-1'}
        for root, prefix in ((self.station, ''), (self.tmp / 'suite/station-core/P', 'core_')):
            root.mkdir(parents=True)
            self.git(root, 'init', '-q')
            (root / '.gitignore').write_text('/local/\n')
            for text in ('base', 'release'):
                (root / 'file').write_text(text)
                self.git(root, 'add', '-A')
                self.git(root, 'commit', '-qm', text)
            receipt.update({prefix + 'commit': self.git(root, 'rev-parse', 'HEAD'),
                            prefix + 'tree': self.git(root, 'rev-parse', 'HEAD^{tree}'),
                            prefix + 'base': self.git(root, 'rev-parse', 'HEAD^')})
        self.pins = self.tmp / 'suite/station-pins.txt'
        self.pins.write_text(f'mARScom-station {"1" * 40}\nmARScom-harness {"2" * 40}\n')
        receipt['station-pins.txt'] = hashlib.sha256(self.pins.read_bytes()).hexdigest()
        self.receipt = receipt
        (self.tmp / 'suite/station-candidate.json').write_text(json.dumps(receipt))
        self.results = self.station / 'local/test-results'
        self.spool = self.results / 'runs'

    def begin(self, env=None):
        return rr.Run('harness', (), self.spool, env or {}, self.station)

    def log(self, name, text='log'):
        path = self.results / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def verify(self, run):
        self.lines.clear()
        with mock.patch.dict(os.environ, self.env):
            return rr.verify(run.id, self.spool, self.station, self.lines.append)

    def test_a_run_names_its_release_its_pins_and_its_evidence(self):
        old = self.log('T0/runs/old/x.log')
        os.utime(old, (1, 1))
        run = self.begin()
        self.log('T0/runs/new/x.log')
        self.log('harness/last.json', 'mine')
        run.end(0)
        self.assertTrue(rr.send(self.lines.append, self.spool, self.env))
        doc, = self.docs()
        self.assertIs(doc['tied'], True)
        self.assertEqual({k: doc['receipt'][k] for k in rr.RELEASE}, {k: self.receipt[k] for k in rr.RELEASE})
        self.assertEqual(doc['receipt']['pins_sha256'], self.receipt['station-pins.txt'])
        self.assertEqual(doc['pins'], {'mARScom-station': '1' * 40, 'mARScom-harness': '2' * 40})
        self.assertEqual(doc['evidence']['files'], 2)
        self.log('harness/last.json', 'of the next run')
        self.assertEqual(self.verify(run), 0, self.lines)
        self.assertEqual((self.spool / run.id / 'test-results/harness/last.json').read_text(), 'mine')

    def test_a_recording_is_listed_and_never_opened(self):
        run = self.begin()
        self.log('harness/last.json')
        names = ['T1/a.wav', 'T1/b.flac', 'T1/c.iq', 'T1/d.unknown', 'T1/no-suffix', 'T1/last.wav']
        files = [self.log(name, 'dummy') for name in names]
        for path in files:
            path.chmod(0)
        real = io.open

        def guarded(file, *args, **kwargs):
            if isinstance(file, (str, os.PathLike)) and Path(file) in files:
                raise AssertionError(f'opened {Path(file).name}')
            return real(file, *args, **kwargs)
        with mock.patch.object(io, 'open', guarded), mock.patch.object(builtins, 'open', guarded):
            run.end(0)
            self.assertTrue(rr.send(self.lines.append, self.spool, self.env))
            self.assertEqual(self.verify(run), 0, self.lines)
        self.assertEqual(run.doc['evidence']['files'], 7)
        listed = (self.spool / run.id / 'evidence.sha256').read_text().splitlines()
        self.assertEqual(sum(line.startswith('stat:5:') for line in listed), 6)
        self.assertFalse((self.spool / run.id / 'test-results/T1/last.wav').exists())
        files[0].chmod(0o600)
        files[0].write_text('longer dummy')
        self.assertEqual(self.verify(run), 1)
        self.assertIn('missing or changed: local/test-results/T1/a.wav', self.lines)

    def test_the_folders_of_the_t6_steps_are_evidence(self):
        local = self.station / 'local'
        old = self.log('../fresh/before.log')
        os.utime(old, (1, 1))
        run = self.begin()
        folders = ['ale-leg', 'rlsu-leg', 'emcon-leg', 'voice-leg', 'fresh', 'prekey', 'test-menu', 'test-results']
        for folder in folders:
            self.log(f'../{folder}/new/x.log')
        self.log('../scan/x.log')       # not a folder of a T6 step
        run.end(0)
        listed = [line.split('  ')[1] for line in (self.spool / run.id / 'evidence.sha256').read_text().splitlines()]
        self.assertEqual(sorted(listed), sorted(f'local/{folder}/new/x.log' for folder in folders))
        self.assertTrue((local / 'fresh/before.log').exists())

    def test_a_checkout_behind_a_link_gives_the_same_evidence(self):
        link = self.tmp / 'link'
        link.symlink_to(self.tmp / 'suite')
        self.station, self.spool = link / 'station', link / 'station/local/test-results/runs'
        self.results = self.station / 'local/test-results'
        for _ in range(2):
            run = self.begin()
            self.log('harness/last.json')
            run.end(0)
            self.assertTrue(rr.send(self.lines.append, self.spool, self.env))
            self.assertEqual((run.doc['tied'], run.doc['evidence']['files']), (True, 1))
            self.assertEqual(self.verify(run), 0, self.lines)

    def t2(self, text):
        """A T2 as tools/agent_walk.py writes its summary: the one before is kept as prev.json."""
        for stem, before in (('last', 'prev.json'), ('preflight', 'preflight.prev.json')):
            path = self.results / f'../prekey/one-t2/{stem}.json'
            if path.exists():
                os.replace(path, path.parent / before)
            self.log(f'../prekey/one-t2/{stem}.json', text)

    def test_a_later_run_does_not_change_the_evidence_of_a_run(self):
        first = self.begin()
        self.t2('one')
        self.t2('two')      # the run has now a prev.json of its own
        first.end(0)
        later = self.begin()
        self.t2('three')
        later.end(0)
        rr.send(self.lines.append, self.spool, self.env)
        self.assertEqual(self.verify(first), 0, self.lines)
        self.assertIn('PASS  4 of 4 evidence files', self.lines)
        kept = self.spool / first.id / 'prekey/one-t2'
        self.assertEqual((kept / 'prev.json').read_text(), 'one')
        (kept / 'prev.json').write_text('other')
        (kept / 'preflight.json').unlink()
        self.assertEqual(self.verify(first), 1)
        self.assertIn('FAIL  2 of 4 evidence files', self.lines)

    def test_verify_finds_evidence_that_changed_or_is_gone(self):
        run = self.begin()
        one, two = self.log('T0/runs/new/x.log'), self.log('T0/runs/new/y.log')
        run.end(0)
        rr.send(self.lines.append, self.spool, self.env)
        one.write_text('other')
        two.unlink()
        self.assertEqual(self.verify(run), 1)
        self.assertIn('FAIL  0 of 2 evidence files', self.lines)
        manifest = self.spool / run.id / 'evidence.sha256'
        manifest.write_text(''.join(f'{hashlib.sha256(b"other").hexdigest()}  {os.path.relpath(one, self.station)}\n'))
        self.assertEqual(self.verify(run), 1)
        self.assertIn('FAIL  list of the evidence', self.lines)

    def shared(self, *rows, name='modes/rows.jsonl'):
        return self.log(name, ''.join(json.dumps({'mode': row}) + '\n' for row in rows))

    def test_rows_that_a_later_run_adds_to_the_shared_table_keep_the_evidence(self):
        first = self.begin()
        self.log('T1/runs/new/x.log')
        self.shared('a', 'b')
        first.end(0)
        later = self.begin()
        self.shared('a', 'b', 'c', 'd', 'e')
        later.end(0)
        rr.send(self.lines.append, self.spool, self.env)
        self.assertEqual(self.verify(first), 0, self.lines)
        self.assertIn('PASS  2 of 2 evidence files', self.lines)
        self.assertIn('3 rows added after this run, its own rows not changed: local/test-results/modes/rows.jsonl',
                      self.lines)
        self.assertEqual(self.verify(later), 0, self.lines)
        self.assertFalse([line for line in self.lines if 'added' in line])

    def test_a_row_of_the_run_that_changed_moved_or_is_gone_is_found_also_with_later_rows(self):
        run = self.begin()
        self.shared('a', 'b', 'c')
        run.end(0)
        rr.send(self.lines.append, self.spool, self.env)
        for rows in (['x', 'b', 'c', 'd'], ['a', 'x', 'c', 'd'], ['a', 'b', 'x', 'd'], ['b', 'c', 'd'], ['a', 'c', 'd'],
                     ['a', 'b', 'd'], ['b', 'a', 'c', 'd'], ['x', 'a', 'b', 'c'], ['a', 'x', 'b', 'c'], ['a', 'b'], []):
            with self.subTest(rows=rows):
                self.shared(*rows)
                self.assertEqual(self.verify(run), 1)
                self.assertIn('FAIL  0 of 1 evidence files', self.lines)
                self.assertIn('missing or changed: local/test-results/modes/rows.jsonl', self.lines)
        path = self.shared('a', 'b', 'c')
        self.assertEqual(self.verify(run), 0, self.lines)
        with open(path, 'r+b') as f:        # the last row of the run is made longer: not a row that was added
            f.seek(-1, os.SEEK_END)
            f.write(b' \n')
        self.assertEqual(self.verify(run), 1)
        path.unlink()
        self.assertEqual(self.verify(run), 1)

    def test_only_the_shared_table_can_have_later_rows(self):
        run = self.begin()
        names = ['T1/rows.jsonl', 'modes/other.jsonl', 'T1/x.log']
        for name in names:
            self.shared('a', name=name)
        run.end(0)
        rr.send(self.lines.append, self.spool, self.env)
        for name in names:
            self.shared('a', 'b', name=name)
        self.assertEqual(self.verify(run), 1)
        self.assertIn('FAIL  0 of 3 evidence files', self.lines)

    def test_verify_finds_a_record_that_is_not_the_sent_one(self):
        run = self.begin()
        self.log('harness/last.json')
        run.end(1)
        rr.send(self.lines.append, self.spool, self.env)
        kept = self.spool / run.id / 'run.json'
        kept.write_text(json.dumps({**json.loads(kept.read_text()), 'exit': 0, 'result': 'PASS'}))
        self.assertEqual(self.verify(run), 1)
        self.assertIn('FAIL  record in the results repository', self.lines)

    def test_a_checkout_that_is_not_the_release_is_not_tied(self):
        core = self.tmp / 'suite/station-core/P'
        for change, undo in (
                (lambda: (self.station / 'file').write_text('edit'), lambda: (self.station / 'file').write_text('release')),
                (lambda: (core / 'new').write_text(''), (core / 'new').unlink),
                (lambda: self.git(core, 'checkout', '-q', '--detach', 'HEAD^'), lambda: self.git(core, 'checkout', '-q', '-')),
                (lambda: self.pins.write_text('mARScom-station ' + '3' * 40), None)):
            during = self.begin()
            change()
            during.end(0)
            from_start = self.begin()
            if undo:
                undo()
            from_start.end(0)
            self.assertIs(during.doc['tied'], False)
            self.assertIs(from_start.doc['tied'], False)

    def test_without_a_receipt_nothing_is_claimed(self):
        self.pins.unlink()
        run = self.begin()
        self.log('harness/last.json')
        run.end(0)
        self.assertEqual((run.doc['receipt'], run.doc['pins'], run.doc['tied']), (None, None, None))
        self.assertEqual(self.verify(run), 1)

    def test_runs_that_overlap_do_not_share_evidence(self):
        long, short = self.begin(), self.begin()
        self.log('harness/last.json')
        short.end(0)
        rr.send(self.lines.append, self.spool, self.env)
        long.end(0)
        self.assertEqual((short.doc['evidence'], long.doc['evidence']), (None, None))
        after = self.begin()
        self.log('harness/last.json')
        after.end(0)
        self.assertEqual(after.doc['evidence']['files'], 1)     # one after the other is not an overlap

    def test_a_run_and_the_runs_that_it_starts_are_one_test(self):
        menu = self.begin()
        child = self.begin({rr.PARENT: menu.id})
        grandchild = self.begin({rr.PARENT: child.id})
        self.log('harness/last.json')
        for run in (grandchild, child, menu):
            run.end(0)
            self.assertEqual(run.doc['evidence']['files'], 1)

    def test_a_started_record_of_a_dead_computer_claims_and_reserves_nothing(self):
        stale = rr.Run('harness', (), self.tmp / 'other', self.env)
        rr.send(self.lines.append, self.tmp / 'other', self.env, running=True)
        said = rr.line_of(self.docs()[0])
        self.assertIn('does not say that it runs now', said)
        self.assertNotIn('RUNNING', json.dumps(self.docs()) + said)
        run = self.begin()
        run.end(0)
        self.assertTrue(rr.send(self.lines.append, self.spool, self.env))
        self.assertEqual({d['run']: d['result'] for d in self.docs()}, {stale.id: 'STARTED', run.id: 'PASS'})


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
        self.assertEqual((doc['result'], doc['ended'], doc['exit'], doc['agent']), ('STARTED', None, None, 'agent-2-a'))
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

    def test_the_run_id_is_printed_when_the_record_is_sent_and_when_it_is_kept(self):
        # Issue 57: a unit run kept its record with no id on the screen, so a candidate text could not cite it.
        run = self.run_()
        run.end(0)
        self.assertFalse(self.send(env={'MARSCOM_BARE_REPOS': str(self.tmp / 'none')}))
        self.assertTrue(any('no results repository' in line for line in self.lines))
        self.assertTrue(any(f'id {run.id} ' in line and 'not in the results repository' in line for line in self.lines))
        self.lines.clear()
        self.assertTrue(self.send())
        self.assertTrue(any(f'id {run.id} ' in line and line.endswith('is in the results repository') for line in self.lines))
        self.assertEqual([d['run'] for d in self.docs()], [run.id])

    def test_a_record_is_kept_without_the_results_address_and_sent_with_it(self):
        # Issue 57: T0's command names MARSCOM_RESULTS, the unit command did not. The same send keeps or sends by it alone.
        self.run_().end(0)
        self.run_().end(0)
        self.assertIsNone(rr.address({'MARSCOM_BARE_REPOS': str(self.tmp / 'none')}))
        self.assertEqual(rr.address(self.env), str(self.bare))
        self.assertFalse(self.send(env={'MARSCOM_BARE_REPOS': str(self.tmp / 'none')}))
        self.assertEqual(self.files(), [])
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

    def test_an_unreachable_repository_costs_10_seconds_at_most(self):
        slow = self.tmp / 'ssh'
        slow.write_text('#!/bin/sh\nsleep 60\n')
        slow.chmod(0o755)
        env = {'MARSCOM_RESULTS': 'ssh://nowhere.invalid/x.git'}
        run = self.run_()
        with mock.patch.dict(os.environ, GIT_SSH_COMMAND=str(slow)):
            begun = time.monotonic()
            self.assertFalse(rr.send(self.lines.append, self.tmp / 'spool', env, running=True))
            run.end(0)
            self.assertFalse(rr.send(self.lines.append, self.tmp / 'spool', env))
        self.assertLessEqual(time.monotonic() - begun, 10)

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
        self.assertEqual([d['run'] for d in json.loads(self.cli('--json', '--open').stdout)], [live.id])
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


class Corrections(Case):
    def test_the_send_makes_its_tree_under_the_spool(self):
        self.run_().end(0)
        trees, real = [], rr.git

        def git(*args, **kwargs):
            if args[0] == 'init':
                trees.append(Path(args[-1]))
            return real(*args, **kwargs)
        with mock.patch.dict(os.environ), mock.patch.object(tempfile, 'tempdir', None), mock.patch.object(rr, 'git', git):
            os.environ.pop('TMPDIR', None)
            self.assertTrue(self.send(), self.lines)
            rr.read(str(self.bare), self.lines.append, self.tmp / 'spool')
        self.assertEqual([tree.parent for tree in trees], [(self.tmp / 'spool').resolve()] * 2)

    def test_list_and_select_print_no_record_line(self):
        waiting = rr.Run('harness', (), rr.SPOOL, {})
        waiting.end(0)
        self.addCleanup(subprocess.run, ['rm', '-rf', waiting.path, waiting.path.with_suffix('')])
        for args in (['list'], ['select', '--paths', 'tools/run_record.py']):
            done = subprocess.run([sys.executable, '-I', str(ROOT / 'tools/harness.py'), *args], capture_output=True,
                                  text=True, env={**os.environ, 'MARSCOM_RESULTS': 'off'})
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertNotIn('run record', done.stdout + done.stderr)
        self.assertTrue(waiting.path.exists())

    def harness_run(self, plan, results=None):
        """harness.do_run with a plan that does nothing: (what it returned or raised, its record, its stdout)."""
        out = []
        env = {'MARSCOM_RESULTS': results or str(self.tmp / 'none.git')}
        with mock.patch.multiple(rr, SPOOL=self.tmp / 'spool', enabled=True, started=False), \
                mock.patch.object(harness, 'run_plan', plan), mock.patch.dict(os.environ, env):
            os.environ.pop(rr.PARENT, None)
            try:
                got = harness.do_run(harness.load(), [], [], 'worker', out.append)
            except BaseException as exc:
                got = exc
            self.assertTrue(rr.started)
        docs = [json.loads(p.read_text()) for p in (self.tmp / 'spool').glob('*.json')]
        for path in (self.tmp / 'spool').glob('*.json'):
            path.unlink()
        return got, docs[-1], out

    def test_a_record_line_of_a_run_is_not_on_stdout(self):
        with mock.patch('sys.stderr', new_callable=io.StringIO) as err:
            got, _, out = self.harness_run(lambda *a: 0)
        self.assertEqual((got, out), (0, []))
        self.assertIn('run record:', err.getvalue())

    def test_a_record_says_what_the_exit_code_says(self):
        def raises(exc):
            def plan(*a):
                raise exc
            return plan
        for exc, code, result in ((harness.preflight.Refusal('harness', 'x', 'y'), 2, 'REFUSED'),
                                  (harness.UsageError('x'), 2, 'REFUSED'), (RuntimeError('x'), 1, 'FAIL'),
                                  (SystemExit(3), 3, 'UNKNOWN'), (KeyboardInterrupt(15), 143, 'STOPPED')):
            with self.subTest(exc=exc), mock.patch('sys.stderr', new_callable=io.StringIO):
                got, doc, _ = self.harness_run(raises(exc))
                self.assertIs(got, exc)
                self.assertEqual((doc['exit'], doc['result']), (code, result))

    def test_two_withheld_steps_stay_two_rows(self):
        rows = rr.menu_steps('== steps\nCall QQ9QQQ now: exit 1\nCall QQ8QQQ now: exit 0\nale: exit 1\nale: exit 0\n')
        self.assertEqual([r[:2] for r in rows], [('withheld', 'FAIL'), ('withheld 2', 'PASS'), ('ale', 'FAIL'),
                                                 ('ale 2', 'PASS')])
        run = self.run_()
        run.end(1, rows)
        self.assertEqual([(s['id'], s['result']) for s in run.doc['steps']][:2],
                         [('withheld', 'FAIL'), ('withheld-2', 'PASS')])

    def test_frequencies_and_addresses_are_withheld_and_the_run_goes_on(self):
        values = ['99.999', '9999000', '9999 khz', '99999kHz', '9999-MHz', '192.0.2.1', '2001:db8::1',
                  'agent@host.example.org', 'host.example.org', 'QQ9QQQ', 'on 198.51.100.7 now']
        for value in values:
            with self.subTest(value=value):
                run = self.run_(env={'MARSCOM_AGENT': value})
                self.assertEqual(run.doc['agent'], 'withheld')
                run.end(0)
                self.assertEqual(run.doc['result'], 'PASS')
        for value in ('99.999', '9999000', '9999 khz', '192.0.2.1', '2001:db8::1'):
            with self.subTest(label=value):
                self.assertEqual(rr.menu_steps(f'== steps\nSend on {value} now: exit 0\n')[0][0], 'withheld')
        for value in ('agent-2', 'T3 round trip', 'T0 and T1', 'Stage 5 EMCON revokes every grant', 'fresh-gangleri'):
            with self.subTest(kept=value):
                self.assertNotEqual(self.run_(env={'MARSCOM_AGENT': value}).doc['agent'], 'withheld')


class CtrlC(Case):
    def handlers(self):
        return [signal.getsignal(s) for s in leg_stop.SIGNALS]

    def press(self, *a, **k):
        os.kill(os.getpid(), signal.SIGINT)
        time.sleep(5)
        self.fail('the signal did not arrive')

    def test_the_menu_supervisor_puts_the_signal_handlers_back(self):
        before = self.handlers()

        def menu(command, extra):
            for sig in leg_stop.SIGNALS:
                signal.signal(sig, lambda *a: None)
            return 7
        with mock.patch.object(leg_stop, 'supervise_menu', menu), mock.patch.object(rr, 'enabled', False):
            self.assertEqual(leg_stop.supervise(['bash', 'test-menu.sh', '6']), 7)
        self.assertEqual(self.handlers(), before)

    def test_a_ctrl_c_in_the_record_of_a_menu_keeps_the_exit_code(self):
        before = self.handlers()
        for name in ('keep', 'push'):
            target = rr.Run if name == 'keep' else rr
            with self.subTest(during=name), mock.patch.multiple(rr, REPO=self.tmp, SPOOL=self.tmp / name, enabled=True), \
                    mock.patch.dict(os.environ, self.env):
                os.environ.pop(rr.PARENT, None)
                menu = rr.Menu(['bash', 'test-menu.sh', '6'], out=self.lines.append)
                with mock.patch.object(target, name, self.press):
                    self.assertEqual(menu.end(4), 4)
                self.assertEqual(menu.run.doc['exit'], 4)
        self.assertEqual(self.handlers(), before)

    def test_a_ctrl_c_in_the_record_of_a_harness_run_keeps_the_exit_code(self):
        with mock.patch.multiple(rr, SPOOL=self.tmp / 'spool', enabled=True), mock.patch.object(rr.Run, 'keep', self.press), \
                mock.patch.object(harness, 'run_plan', lambda *a: 0), mock.patch.object(rr, 'send', lambda *a, **k: True), \
                mock.patch.dict(os.environ, self.env):
            os.environ.pop(rr.PARENT, None)
            self.assertEqual(harness.do_run(harness.load(), [], [], 'worker', self.lines.append), 0)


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
            self.assertEqual(self.docs()[0]['result'], 'STARTED')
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
