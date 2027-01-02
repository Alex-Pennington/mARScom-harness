"""tools/harness.py and its manifest, tools/harness_targets.json (docs/harness.md).

  python3 -I tests/test_harness.py

The manifest against what it names: every T0 check is a target, every tests/test_*.py is run by T0 or by exactly
one unit target per class, every T1 flag is one agent_walk takes, the station targets are scripts/test-menu.sh's steps in
choice 6's order, no target needs one that does not exist or needs itself. Then the runner with every command faked:
alone and chained plans, the path map, PASS/FAIL/HARNESS/REFUSED/NOT RUN, bench retries and independent
steps after a failure, the exit code, and the test slot held once for the whole run. No station, no build, no test is run.
"""
import contextlib
import contextlib
import glob
import io
import json
import os
from pathlib import Path
import re
import shutil
import signal
import socket
import stat
import signal
import subprocess
import sys
import threading
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, 'tools'))
sys.path.insert(0, HERE)

import agent_walk  # noqa: E402
import fresh_station  # noqa: E402
import harness  # noqa: E402
import m110_modem  # noqa: E402
import prekey_check  # noqa: E402
import station_fixture  # noqa: E402

# No unit test reaches a real station: from some computers Gangleri and Har answer ssh. A stand-in ssh and scp are
# first on PATH for this whole file, and a test that reaches one with no stand-in of its own fails, on each computer.
NO_STATION = tempfile.TemporaryDirectory(prefix="no-station-", dir=os.environ.get("TMPDIR") or None)
for _tool in ("ssh", "scp"):
    with open(os.path.join(NO_STATION.name, _tool), "w") as _fh:
        _fh.write('#!/bin/sh\nprintf "%.120s\\n" "$*" >>"${0%/*}/calls"\nexit 255\n')
    os.chmod(os.path.join(NO_STATION.name, _tool), 0o755)
os.environ["PATH"] = NO_STATION.name + os.pathsep + os.environ.get("PATH", "")
_run_test = unittest.TestCase.run

# `gate` refuses without the owner line and the layer check (issue 58). The tests of what a gate does after them
# give it real ones: a pull request text, and an assembly whose contracts' check_harness.py accepts and whose tree
# has the harness files on top. ChangeChecks tests the real assembly() on pinned git checkouts.
GATE_INPUTS = tempfile.TemporaryDirectory(prefix="gate-inputs-", dir=os.environ.get("TMPDIR") or None)
_gate = Path(GATE_INPUTS.name)
(_gate / "pr.txt").write_text("A change.\n")
REAL_LAID_FILES = harness.laid_files
REAL_ASSEMBLY = harness.assembly
LAID = ["tools/harness.py", "docs/harness.md"]   # a small stand-in for `git ls-files tools tests scripts docs apps`
mock.patch.object(harness, "laid_files", return_value=LAID).start()


def lay_tree(tree):
    """A folder with the laid files of this repository: the harness checkout, or a station tree with them on top."""
    for name in LAID:
        (tree / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(Path(harness.REPO) / name, tree / name)
    return tree


def commit_all(folder):
    """A git checkout of folder with one commit; its HEAD."""
    git = ["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", "init", "-q", str(folder)], check=True)
    subprocess.run([*git, "add", "-f", "-A"], check=True)
    subprocess.run([*git, "commit", "-qm", "x"], check=True)
    return subprocess.run([*git, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()


def make_assembly(root, checker="print('layers ok')\n", modules=None):
    """An assembly root as idx/prepare-suite.sh leaves it: station/ (the tree with the harness files on top), the
    pinned checkouts of mARScom-contracts and mARScom-harness, and station-pins.txt naming their HEADs."""
    contracts = root / "mARScom-contracts"
    (contracts / "v1").mkdir(parents=True)
    (contracts / "v1" / "H.layers.json").write_text(json.dumps({"modules": modules or {}}))
    (contracts / "check_harness.py").write_text(checker)
    lay_tree(root / "station")
    pins = {"mARScom-contracts": commit_all(contracts), "mARScom-harness": commit_all(lay_tree(root / "mARScom-harness"))}
    write_pins(root, pins)
    return pins


def write_pins(root, pins):
    (root / harness.PINS).write_text("".join(f"{name} {sha}\n" for name, sha in pins.items()))


make_assembly(_gate / "root")
ASSEMBLY = (_gate / "root" / "station", _gate / "root" / "mARScom-contracts", _gate / "root" / "mARScom-harness")
mock.patch.object(harness, "assembly", return_value=ASSEMBLY).start()
GATE_LINES = ["PASS: owner line", "layer check: layers ok", "PASS: layer check"]   # what a gate prints first
GATE_CHECKS = ["--pr-text", str(_gate / "pr.txt")]


def _no_station(test):
    calls = os.path.join(NO_STATION.name, "calls")
    if os.path.exists(calls):
        with open(calls) as fh:
            got = fh.read()
        os.remove(calls)
        test.fail("this test called ssh or scp with no stand-in of its own:\n" + got)


def _run_guarded(test, result=None):
    test.addCleanup(_no_station, test)  # registered first, so it runs after the test's own cleanups
    return _run_test(test, result)


unittest.TestCase.run = _run_guarded


class NoStationGuard(unittest.TestCase):
    def test_ssh_and_scp_are_the_stand_ins(self):
        for tool in ("ssh", "scp"):
            self.assertEqual(shutil.which(tool), os.path.join(NO_STATION.name, tool))

    def test_a_call_fails_the_test_that_made_it(self):
        subprocess.run(["ssh", "gangleri", "true"])
        with self.assertRaisesRegex(AssertionError, "gangleri"):
            _no_station(self)

MENU = os.path.join(ROOT, 'scripts', 'test-menu.sh')


def menu_list(name):
    text = open(MENU).read()
    mt = re.search(name + r'="([^"]*)"', text)
    return mt.group(1).split()


class Manifest(unittest.TestCase):
    def setUp(self):
        self.m = harness.load()

    def test_targets_are_well_formed(self):
        kinds = {'local', 'unit', 't0', 't1', 'station', 'tier'}
        ids = [t['id'] for t in self.m['targets']]
        self.assertEqual(len(ids), len(set(ids)), 'a target id twice')
        for t in self.m['targets']:
            self.assertIn(t['kind'], kinds, t['id'])
            for n in t['needs']:
                self.assertIn(n, self.m['by_id'], f'{t["id"]} needs {n}, no such target')
            harness.expand(self.m, [t['id']], chain=True)       # raises on a needs loop

    def test_names_are_one_namespace_and_resolve(self):
        names = harness.names(self.m)
        self.assertEqual(len(names), len(set(names)), 'a component or system shares a target\'s name')
        for group in ('components', 'systems'):
            for name, members in self.m[group].items():
                self.assertTrue(members, name)
                for x in members:
                    harness.leaves_of(self.m, x)

    def test_every_t0_check_is_a_target(self):
        t0 = {t['run'] for t in self.m['targets'] if t['kind'] == 't0'}
        self.assertEqual(t0, set(agent_walk.t0_ids()))

    def test_restart_chain_runs_only_in_unit_keying_chain(self):
        # Step list change, owner decides: unit:keying has no chain environment, so the chain classes of
        # test_setup_never_keys.py run only in the chain units, and unit:keying-setup runs the others by name.
        by_id, f = self.m['by_id'], 'tests/test_setup_never_keys.py'
        self.assertNotIn(f, by_id['unit:keying']['run'])
        self.assertEqual((by_id['unit:keying-chain']['run'], by_id['unit:keying-chain']['classes']), ([f], ['RestartChain']))
        self.assertIn('unit:keying-chain', harness.preflight.CHAIN_UNITS)
        setup = by_id['unit:keying-setup']
        self.assertEqual(setup['run'], [f])
        self.assertFalse({'StationChain', 'RestartChain', 'CutChain'} & set(setup['classes']), setup['classes'])
        self.assertNotIn('unit:keying-setup', harness.preflight.CHAIN_UNITS)
        self.assertEqual(setup['paths'], by_id['unit:keying']['paths'])   # a change that ran the file still runs it
        self.assertEqual(self.m['components']['keying'][:2], ['unit:keying', 'unit:keying-setup'])

    def test_every_test_file_runs_once(self):
        in_t0 = set()
        for _, cmd, _ in agent_walk.T0_CHECKS:
            in_t0 |= {a for a in cmd if re.fullmatch(r'tests/test_\w+\.py', a)}
        in_t0 |= {a for a in agent_walk.UI_AUDIT_TESTS if a.startswith('tests/')}
        unit = [f for t in self.m['targets'] if t['kind'] == 'unit' for f in t['run']]
        in_t0 |= {f for t in self.m['targets'] if t['kind'] == 't1' for f in t.get('files', [])}   # T1's own cases
        for f in unit:
            self.assertTrue(os.path.isfile(os.path.join(ROOT, f)), f'{f} is in the manifest, not on disk')
        # unit:keying-chain and unit:key-cut are each one class of unit:keying's file, which skips there for want of
        # its programs.
        chain = [self.m['by_id'][i] for i in ('unit:keying-chain', 'unit:key-cut')]
        self.assertEqual([(t['run'], t['classes']) for t in chain],
                         [(['tests/test_setup_never_keys.py'], [c]) for c in ('RestartChain', 'CutChain')])
        unit = [f for t in self.m['targets'] if t['kind'] == 'unit' and t not in chain for f in t['run']]
        for f in set(unit):
            targets = [t for t in self.m['targets'] if t['kind'] == 'unit' and f in t['run'] and t not in chain]
            if not any('classes' in t for t in targets):
                self.assertEqual(unit.count(f), 1, f)
                continue
            for t in targets:
                self.assertEqual(t['run'], [f])
                self.assertTrue(t.get('classes'), t['id'])
            # Use unittest's own discovery so inherited cases count too.
            with mock.patch.object(sys, 'path', sys.path.copy()):
                suite = unittest.TestLoader().discover(HERE, pattern=Path(f).name)
            classes = {type(case).__name__ for module in suite for group in module for case in group}
            named = targets + [t for t in chain if f in t['run']]   # the chain classes too, each once
            self.assertCountEqual([c for t in named for c in t['classes']], classes, f)
        on_disk = {os.path.relpath(f, ROOT) for f in glob.glob(os.path.join(ROOT, 'tests', 'test_*.py'))}
        # T0 runs only part of these two; the unit targets run them whole.
        partial = {'tests/test_gale_key.py', 'tests/test_gale_rx.py'}
        self.assertEqual(sorted(on_disk - in_t0 - set(unit)), [], 'test files no target runs')
        self.assertEqual(sorted((in_t0 - partial) & set(unit)), [], 'test files T0 and a unit target both run')

    def test_t1_flags_are_agent_walks(self):
        src = open(os.path.join(ROOT, 'tools', 'agent_walk.py')).read()
        for t in self.m['targets']:
            if t['kind'] == 't1':
                self.assertIn(f"a == '{t['run']}' and tier == 't1'", src, t['id'])

    def test_station_targets_are_the_menus_steps_in_choice6_order(self):
        steps = menu_list('STEP_NAMES')
        station = [t['run'] for t in self.m['targets'] if t['kind'] == 'station']
        self.assertEqual(station, steps + menu_list('STEP_MANUAL'))
        self.assertEqual(self.m['systems']['choice6'], ['st:' + s for s in steps])
        for s in menu_list('STEP_SETUP'):
            self.assertIn('st:' + s, self.m['by_id'])

    def test_every_target_is_in_a_component_or_is_a_tier(self):
        grouped = {x for v in self.m['components'].values() for x in v}
        for t in self.m['targets']:
            if t['kind'] != 'tier':
                self.assertIn(t['id'], grouped, t['id'])


class BarePlans(unittest.TestCase):
    def setUp(self):
        self.m = harness.load()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tree = Path(tmp.name)
        self.bare = self.tree / 'bare files'
        self.files = ['channels/amateur.json', 'services/nested/extra.json']
        for rel in self.files:
            path = self.tree / 'plans' / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'master')
        for patch in (mock.patch.object(harness, 'REPO', str(self.tree)),
                      mock.patch.object(fresh_station, 'DEFAULT_BARE', str(self.bare))):
            patch.start()
            self.addCleanup(patch.stop)

    def check_result(self, expected):
        out = []
        results = harness.Runner(self.m, out=out.append).run(['bare-plans'])
        self.assertEqual(results['bare-plans'][0], expected, out)
        return out[0]

    def test_selection(self):
        for rel in self.files:
            path = 'plans/' + rel
            self.assertEqual(harness.select(self.m, [path]), (['bare-plans'], []))
            for other in ('tools/harness.py', 'unmapped.xyz'):
                self.assertIn('bare-plans', harness.select(self.m, [path, other])[0])
        self.assertEqual(harness.reusable_targets(self.m, ['bare-plans']), [])

    def test_missing_set(self):
        self.assertIn(str(self.bare), self.check_result(harness.NOT_RUN))
        self.assertFalse(self.bare.exists())

    def test_equal_and_differing(self):
        for station in fresh_station.STATIONS:
            for rel in self.files:
                path = self.bare / station / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b'master')
        self.check_result(harness.PASS)
        stale = self.bare / 'gangleri' / self.files[0]
        missing = self.bare / 'har' / self.files[1]
        stale.write_bytes(b'master\n')
        missing.unlink()
        report = self.check_result(harness.FAIL)
        self.assertIn('gangleri: channels/amateur.json differs', report)
        self.assertIn('har: services/nested/extra.json is missing', report)
        self.assertEqual(stale.read_bytes(), b'master\n')
        self.assertFalse(missing.exists())
        command = report.split('From the checkout run: ')[1]
        subprocess.run(command, shell=True, check=True, cwd=self.tree)
        self.check_result(harness.PASS)


class Plans(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.dict(os.environ))
        os.environ.pop('GALE_UNIT_WORKERS', None)
        self.m = harness.load()

    def test_alone_runs_only_the_name(self):
        self.assertEqual(harness.expand(self.m, ['st:ale']), ['st:ale'])

    def test_chain_puts_needs_first_once(self):
        plan = harness.expand(self.m, ['st:word-label', 'st:lqa-service'], chain=True)
        self.assertEqual(plan, ['st:prekey', 'st:scan-cleanup', 'st:fresh-gangleri', 'st:fresh-har', 'st:t2-both', 'st:frontend',
                                'st:ale', 'st:word-label', 'st:lqa-service'])

    def test_component_and_system(self):
        self.assertIn('unit:ale', harness.expand(self.m, ['ale']))
        self.assertEqual(harness.expand(self.m, ['roundtrip']), ['t0:build', 't1:pair', 't1:stand'])

    def test_unknown_name(self):
        with self.assertRaises(harness.UsageError):
            harness.expand(self.m, ['nothing'])

    def test_pinned_commit_excluded_from_landing_and_daily(self):
        with mock.patch.dict(os.environ, GALE_DEPLOY_COMMIT='abcd1234'):
            for args in (['run', 'daily'], ['run', 'choice6', '--stations'], ['gate', *GATE_CHECKS, '--paths', 'README.md'],
                         ['run', 'st:ale', '--stations', '--slot', 'gate']):
                lines = []
                self.assertEqual(harness.main(args, out=lines.append), 2)
                self.assertIn('REFUSED: harness: GALE_DEPLOY_COMMIT', lines[0])

    def test_first_send_never_queued(self):
        with mock.patch.object(harness, 'do_run', return_value=0) as runner, \
                mock.patch.dict(os.environ, GALE_FIRST_SEND_STATION='gangleri'):
            for names in (['first-send'], ['st:first-send-live', '--chain'], ['daily', 'first-send']):
                lines = []
                self.assertEqual(harness.main(['run', *names, '--stations'], out=lines.append), 2)
                self.assertIn('disk passphrase', ' '.join(lines))
            runner.assert_not_called()
            for name in ('daily', 'choice6'):
                lines = []
                self.assertEqual(harness.main(['run', name, '--stations'], out=lines.append), 0)
                self.assertIn('SKIP: first-send-live', ' '.join(runner.call_args.kwargs['notices']))
                self.assertNotIn('st:first-send-live', runner.call_args.args[1])

    def test_station_targets_need_stations(self):
        out = []
        self.assertEqual(harness.main(['run', 'st:ale'], out=out.append), 2)
        self.assertIn('--stations', out[-1])
        self.assertEqual(harness.main(['run', 'choice6'], out=out.append), 2)
        out = []
        self.assertEqual(harness.main(['plan', 'emcon'], out=out.append), 0)
        self.assertEqual(out, ['station targets left for the stations (--stations): st:emcon',
                               'unit batch (up to 3 processes)', 'unit:emcon', 't1:emcon'])

    def test_gate_plan_shows_local_order_and_remote_overlap(self):
        # --unit-workers sets the local pool; a remote host keeps its own default (docs/harness.md).
        for flags, before, workers, after in [
                ([], ['t0'], 2, ['t1']),
                (['--remote'], ['remote (alongside local)', 't0'], harness.UNIT_WORKERS,
                 ['t1', 'local in order', 't1:station-tables'])]:
            out = []
            self.assertEqual(harness.main(['plan', *flags, '--unit-workers', '2', '--paths', 'tools/harness.py'], out.append), 0)
            self.assertEqual(out[1:], [*before, f'unit batch (up to {workers} processes)', *all_units(), *after])

    def test_batches_join_t0_parts_and_station_steps(self):
        b = harness.batches(self.m, ['t0:types', 't0:build', 'unit:ale', 't1:pair', 't1:stand', 'st:ale',
                                     'st:standing'])
        self.assertEqual(b, [('t0', ['t0:types', 't0:build']), ('unit', ['unit:ale']), ('t1', ['t1:pair']),
                             ('t1', ['t1:stand']), ('station', ['st:ale', 'st:standing'])])


def all_units():
    return [t['id'] for t in harness.load()['targets'] if t['kind'] == 'unit']


class PathMap(unittest.TestCase):
    def setUp(self):
        self.m = harness.load()

    def test_a_module_maps_to_its_tests(self):
        picked, unmapped = harness.select(self.m, ['tools/gale_key.py'])
        self.assertEqual(unmapped, [])
        self.assertIn('unit:keying', picked)
        self.assertNotIn('t0', picked)

    def test_station_inputs_select_the_resolver_tests(self):
        for path in ('tools/station_files.py', 'tests/test_station_files.py', 'examples/deploy/stations/alpha.map'):
            with self.subTest(path=path):
                picked, unmapped = harness.select(self.m, [path])
                self.assertEqual(unmapped, [])
                if path == "tools/station_files.py":
                    self.assertIn("t1", picked)
                self.assertIn('unit:harness', picked)
                if not path.startswith('tests/'):
                    self.assertIn('t0:deploy-station-tests', picked)

    def test_a_test_file_maps_to_its_target(self):
        picked, _ = harness.select(self.m, ['tests/test_s5066_arq.py'])
        self.assertEqual(picked, ['unit:5066'])

    def test_modem_tree_selects_ctest_and_existing_t1_targets(self):
        groups = [f'unit:m110-modem-{name}' for name in m110_modem.GROUPS]
        self.assertEqual(harness.expand(self.m, ['unit:m110-modem']), groups)
        self.assertEqual(harness.batches(self.m, groups), [('unit', groups)])
        self.assertTrue(set(groups) <= set(harness.expand(self.m, ['modem'])))
        picked, unmapped = harness.select(self.m, ['tools/m110_modem.py'])
        self.assertEqual(unmapped, [])
        self.assertEqual([t for t in picked if t.startswith('unit:')], groups)
        for name in ('api/modem_rx.cpp', 'src/m110a/m75_rx.h', 'test/test_m75.cpp', 'CMakeLists.txt', 'README.md'):
            picked, unmapped = harness.select(self.m, ['third_party/m110-modem/' + name])
            self.assertEqual(unmapped, [])
            self.assertEqual(picked, [*groups, 't1:appa-tx', 't1:wid0-poor', 't1:payload-modes'], name)

    def test_receiver_changes_require_channel_gate(self):
        for path in ('appd_rx.h', 'nested/new.cpp'):
            picked, gaps = harness.select(self.m, ['third_party/m110-modem/src/m110d/' + path])
            self.assertFalse(gaps)
            self.assertIn('t1:110d-channel', picked)
            self.assertNotIn('t1:110d-full', picked)

    def test_channel_worker_cap(self):
        with mock.patch.object(sys, 'path', sys.path.copy()):
            import m110d_channel as bench
        for full, workers in ((True, 4), (False, 2)):
            with mock.patch.object(bench, 'cells', return_value=[]), \
                    mock.patch.object(bench, 'ThreadPoolExecutor') as pool, \
                    contextlib.redirect_stdout(io.StringIO()):
                bench.measure(None, full)
                pool.assert_called_once_with(max_workers=workers)

    def test_channel_coverage_and_ber(self):
        with mock.patch.object(sys, 'path', sys.path.copy()):
            import m110d_channel as bench
        gate = list(bench.cells(False))
        self.assertEqual([(c.wid, int(c.snr)) for c in gate],
                         [(7, 13), (8, 16), (9, 19), (10, 21), (12, 30), (3, 7)])
        self.assertIn('poor', gate[-1].args)
        full = list(bench.cells(True))
        self.assertEqual(len(full), 29)
        for name, wids, seconds in [('AWGN', range(14), 3600), ('Poor', [*range(11), 13], 18000),
                                    ('D.6.5', [10], 3600)]:
            self.assertEqual({c.wid: c.seconds * len(c.seeds) for c in full if c.name == name},
                             dict.fromkeys(wids, seconds))
        for c in full[-3:-1]:
            self.assertEqual(c.seconds, 300)
            self.assertTrue(bench.passed(c, True, 2, 100000))
            self.assertFalse(bench.passed(c, False, 0, 100000))
        for c in gate + [full[-1]]:
            self.assertTrue(bench.passed(c, True, 1, 100000))
            self.assertFalse(bench.passed(c, True, 1, 99999))
            self.assertFalse(bench.passed(c, False, 0, 100000))

    def test_modem_cases_are_disjoint(self):
        cases = [case for _, names in m110_modem.GROUPS.values() for case in names]
        self.assertEqual(len(cases), 45)
        self.assertEqual(len(set(cases)), 45)
        self.assertIn('test_m75', m110_modem.GROUPS['m75'][1])

    def test_vendored_cpp_tests_need_unit_coverage_even_with_t1(self):
        tracked = b'third_party/demo/src/lib.cpp\0third_party/demo/tests/check.cpp\0'
        self.m['by_id']['t1:appa-tx']['paths'].append('third_party/demo/**')
        unit = self.m['by_id']['unit:modem']['paths']
        unit.append('third_party/demo/tests/**')
        with mock.patch.object(harness.subprocess, 'check_output', return_value=tracked):
            out = []
            self.assertEqual(harness.check_path_map(self.m, out.append), 1)
            self.assertEqual(out, ['unmapped in unit: third_party/demo/src/lib.cpp'])
            unit.append('third_party/demo/**')
            self.assertEqual(harness.check_path_map(self.m), 0)

    def test_unmapped_runs_the_whole_offline_suite(self):
        full = ['t0', *all_units(), 't1']
        picked, unmapped = harness.select(self.m, ['tools/new_unmapped.py'])
        self.assertEqual((picked, unmapped), (full, ['tools/new_unmapped.py']))
        picked, unmapped = harness.select(self.m, ['tools/gale_key.py', 'tools/new_unmapped.py'])
        self.assertEqual((picked, unmapped), (full, ['tools/new_unmapped.py']))
        picked, _ = harness.select(self.m, ['tools/new_unmapped.py'], stations=True)
        self.assertEqual(picked, full + self.m['systems']['choice6'])

    def test_changed_paths_lists_both_names_of_a_rename(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(harness, 'REPO', tmp):
            def git(*args):
                return subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid',
                                       '-c', 'commit.gpgsign=false', *args], cwd=tmp, check=True,
                                      capture_output=True, text=True).stdout.strip()
            os.makedirs(os.path.join(tmp, 'tools'))
            for name in ('gale_key.py', 'old_unmapped.py'):
                Path(tmp, 'tools', name).write_text(name * 20 + '\n')
            git('init', '-q')
            git('config', 'diff.renames', 'true')  # the default; a global diff.renames=false would hide the fault
            git('add', 'tools')
            git('commit', '-q', '-m', 'base')
            base = git('rev-parse', 'HEAD')
            git('rm', '-q', 'tools/gale_key.py')
            git('mv', 'tools/old_unmapped.py', 'tools/renamed_unmapped.py')
            git('commit', '-q', '-m', 'change')
            changed = harness.changed_paths(base, 'HEAD')
            self.assertEqual(sorted(changed), ['tools/gale_key.py', 'tools/old_unmapped.py',
                                               'tools/renamed_unmapped.py'])

    def test_the_runners_run_everything_on_purpose(self):
        for path in ('tools/harness.py', 'tools/harness_preflight.py', 'tools/agent_walk.py', 'tools/t1_inputs.py',
                     'tools/test_slot.py', 'scripts/test-menu.sh'):
            self.assertEqual(harness.select(self.m, [path]), (['t0', *all_units(), 't1'], []), path)
        out = []
        self.assertEqual(harness.main(['select', '--paths', 'tools/test_slot.py'], out=out.append), 0)
        self.assertEqual(out, ['run_everything: tools/test_slot.py (runs everything)', 't0', *all_units(), 't1'])

    def test_run_everything_glob_wins_over_a_target(self):
        self.m['run_everything'] = ['tools/gale_*.py']
        self.assertEqual(harness.select(self.m, ['tools/gale_key.py']), (['t0', *all_units(), 't1'], []))
        picked, unmapped = harness.select(self.m, ['tools/gale_key.py', 'tools/new_unmapped.py'], stations=True)
        self.assertEqual(picked, ['t0', *all_units(), 't1'] + self.m['systems']['choice6'])
        self.assertEqual(unmapped, ['tools/new_unmapped.py'])

    def test_gate_plans_all_units_for_run_everything_and_a_mapped_path_only_its_unit(self):
        for path, expected in [('tools/harness.py', ['t0', *all_units(), 't1']),
                               ('tests/test_s5066_arq.py', ['unit:5066'])]:
            with self.subTest(path=path), mock.patch.object(harness, 'do_run', return_value=0) as run:
                self.assertEqual(harness.main(['gate', *GATE_CHECKS, '--paths', path], out=lambda line: None), 0)
                self.assertEqual(run.call_args.args[1], expected)

    def test_path_map_check_accepts_covered_tracked_paths(self):
        tracked = b'tools/gale_key.py\0tests/test_harness.py\0README.md\0tools/test_slot.py\0'
        out = []
        with mock.patch.object(harness.subprocess, 'check_output', return_value=tracked) as git:
            self.assertEqual(harness.main(['check-path-map'], out=out.append), 0)
        git.assert_called_once_with(['git', 'ls-files', '-z'], cwd=harness.REPO)
        self.assertEqual(out, [])

    def test_path_map_check_lists_every_gap_including_broad_only_paths(self):
        tracked = b'tools/new_unmapped.py\0new file.cpp\0tools/gale_key.py\0'
        out = []
        with mock.patch.object(harness.subprocess, 'check_output', return_value=tracked):
            self.assertEqual(harness.main(['check-path-map'], out=out.append), 1)
        self.assertEqual(out, ['unmapped: tools/new_unmapped.py', 'unmapped: new file.cpp'])

    def test_stand_program_and_import_need_t1_even_with_unit_coverage(self):
        files = {
            'tests/rt_stand.py': 'units.start("fake", [sys.executable, "-I", os.path.join(TOOLS, "fake.py")])',
            'tools/fake.py': 'from helper import thing',
            'tools/helper.py': 'import fake',
        }
        self.m['by_id']['unit:5066']['paths'].extend(['tools/fake.py', 'tools/helper.py'])
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(harness, 'REPO', tmp), \
                mock.patch.object(harness.subprocess, 'check_output', return_value='\0'.join(files).encode()):
            for name, source in files.items():
                path = Path(tmp, name)
                path.parent.mkdir(exist_ok=True)
                path.write_text(source)
            out = []
            self.assertEqual(harness.check_path_map(self.m, out.append), 1)
            self.assertEqual(out, ['unmapped in t1: tools/fake.py', 'unmapped in t1: tools/helper.py'])
            self.m['by_id']['t1:stand']['paths'].append('tools/fake.py')
            self.m['run_everything'].append('tools/helper.py')
            self.assertEqual(harness.check_path_map(self.m), 0)

    def test_t1_follows_walk_helpers_without_t0_commands(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(harness, 'REPO', tmp):
            Path(tmp, 'tools').mkdir()
            Path(tmp, 'tools/agent_walk.py').write_text(
                'T0_CHECKS = ["tools/other.py"]\n'
                'def run_t1(): phase()\n'
                'def phase():\n'
                '    import helper as h\n'
                '    subprocess.run(["python3", "tools/case.py"])\n'
                'def run_t2(): import other\n')
            for name in ('helper', 'case', 'other'):
                Path(tmp, 'tools', name + '.py').touch()
            tracked = {'tools/agent_walk.py', 'tools/helper.py', 'tools/case.py', 'tools/other.py'}
            self.assertEqual(harness.t1_sources(tracked), tracked - {'tools/other.py'})

    def test_arq_stand_and_whole_t1_selection(self):
        picked, gaps = harness.select(self.m, ['tools/arq_ctl.py'])
        self.assertFalse(gaps)
        self.assertIn('unit:5066', picked)
        self.assertIn('t0:path-map', picked)
        self.assertIn('t0:path-map', harness.select(self.m, ['tests/rt_stand.py'])[0])
        self.assertEqual([t for t in picked if t.startswith('t1')], ['t1:appa-tx', 't1:stand'])
        picked, gaps = harness.select(self.m, ['tools/arq_ctl.py', 'tools/ale_leg.py'])
        self.assertFalse(gaps)
        self.assertEqual([t for t in picked if t.startswith('t1')], ['t1'])

    def test_rlsu_step_selects_its_ale_precondition_tests(self):
        picked, gaps = harness.select(self.m, ['tools/rlsu_leg.py'])
        self.assertFalse(gaps)
        self.assertIn('unit:ale', picked)
        self.assertIn('tests/test_rlsu_leg.py', self.m['by_id']['unit:ale']['run'])

    def test_no_tests_paths_run_nothing(self):
        self.assertEqual(harness.select(self.m, ['PROGRESS.md', 'plans/x.md']), ([], []))
        # The SimpleCase review cites ROADMAP lines, so a ROADMAP change runs its checks (2026-12-11).
        self.assertIn('t0:ui-audit-tools-ui-audit-simplecase-py-check', harness.select(self.m, ['ROADMAP.md'])[0])
        # docs/: only the STE check (broad) reads them.
        self.assertEqual(harness.select(self.m, ['docs/briefs/x.md']), (['t0:ste-check-warnings-only'], []))

    def test_mapped_wins_over_no_tests(self):
        picked, _ = harness.select(self.m, ['docs/ui-review/keymap.md'])
        self.assertIn('t0:ui-audit-tests', picked)

    def test_globs(self):
        self.assertTrue(harness.glob_re('apps/gale-web/**').match('apps/gale-web/src/a/b.ts'))
        self.assertTrue(harness.glob_re('src/s5066_*').match('src/s5066_arq.h'))
        self.assertFalse(harness.glob_re('tools/*.py').match('tools/ui_audit/x.py'))

    def test_select_leaves_station_targets_out(self):
        out = []
        self.assertEqual(harness.main(['select', '--paths', 'tools/gale_key.py'], out=out.append), 0)
        self.assertIn('st:key-order', ' '.join(x for x in out if x.startswith('station targets left')))
        self.assertNotIn('st:key-order', [x for x in out if not x.startswith('station')])


class FakeRunner(harness.Runner):
    """Every command answered from a script: a list of (rc, text) per command kind, in call order."""

    def __init__(self, m, script, t0_steps=None, summary=None):
        super().__init__(m, 'worker', out=lambda *_: None, env={})
        self.script, self.calls, self.t0_steps, self.summary = script, [], t0_steps or {}, summary

    def call(self, cmd, timeout=None, cwd=harness.REPO):
        self.calls.append(cmd)
        if cmd[0] == 'bash':
            key = 'station'
        elif 'agent_walk.py' in cmd[2]:
            key = cmd[3] + (' ' + cmd[6] if len(cmd) > 6 else '')
        else:
            key = cmd[2]
        if key.startswith('t0 --only') or key == 't0 --only':
            ids = cmd[7].split(',')
            steps = [{'label': lbl, 'result': self.t0_steps.get(i, 'pass'), 'seconds': 1, 'evidence': ['log: x']}
                     for i, lbl in self.labels(ids)]
            with open(self.summary, 'w') as f:
                json.dump({'phases': [{'steps': steps}]}, f)
            return (1 if 'fail' in [s['result'] for s in steps] else 0), '', 1.0
        queue = self.script.get(key) or self.script.get('*') or [(0, '')]
        rc, text = queue.pop(0) if len(queue) > 1 else queue[0]
        return rc, text, 1.0

    def unit_files(self, files):
        completed = {}
        for tid, f in files:
            rc, text, secs = self.call([sys.executable, '-I', f], timeout=harness.UNIT_TIMEOUT)
            if rc == 0 and not text.strip():   # a passing unit child prints what unittest prints
                text = 'Ran 1 test in 0.001s\n\nOK\n'
            completed[tid, f] = (rc, text, 0, secs)
        return completed

    @staticmethod
    def labels(ids):
        labels = [lbl for lbl, _, _ in agent_walk.T0_CHECKS] + [agent_walk.T0_E2E]
        by = {agent_walk.t0_check_id(lbl): lbl for lbl in labels}
        return [(i, by[i]) for i in ids]


class FailFast(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.enterContext(mock.patch.dict(os.environ, GALE_CORE_BIN='', GALE_CORE_SERVICES='',
                                          S5066_BUILD=scratch.name, XDG_STATE_HOME=scratch.name))
        self.enterContext(mock.patch.object(harness.test_slot, 'clean_commit', return_value=None))
        self.slot = self.enterContext(mock.patch.object(harness.test_slot, 'acquire'))
        self.local = self.enterContext(mock.patch.object(harness, 'run_local'))
        self.remote = self.enterContext(mock.patch.object(harness.RemoteT1, 'execute'))

    def refused(self, rc, lines, reason, gate=False):
        self.assertEqual(rc, 2)
        if gate:   # a gate: its checks passed and printed first; a gate that skipped them fails here
            self.assertEqual(lines[:len(GATE_LINES)], GATE_LINES)
            lines = lines[len(GATE_LINES):]
        self.assertTrue(lines[0].startswith('REFUSED: '), lines)
        self.assertEqual(lines[0], lines[-1])
        self.assertIn(reason, lines[0])
        self.slot.assert_not_called()
        self.local.assert_not_called()
        self.remote.assert_not_called()

    def walk(self, args, reason):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output), \
                mock.patch.object(agent_walk, 'run_t0') as t0, mock.patch.object(agent_walk, 'run_t1') as t1, \
                mock.patch.object(agent_walk, '_check') as command, mock.patch.object(agent_walk, '_learn_all') as read:
            rc = agent_walk.main(args)
        self.refused(rc, output.getvalue().splitlines(), reason)
        for work in (t0, t1, command, read):
            work.assert_not_called()

    def test_core_ref_before_walk_slot_gate_notices_and_remote_launch(self):
        ci = harness.preflight.inputs.Ops()._ci()
        with mock.patch.object(ci, 'CORE_REPO', str(self.root)):
            for tier in ('t0', 't1'):
                self.walk([tier], ci.DEFAULT_CORE_REF)
            for args in (['run', 'daily'], ['gate', *GATE_CHECKS, '--paths', 'tools/harness.py']):
                output = []
                self.refused(harness.main([args[0], '--remote', *args[1:]], output.append), output,
                             ci.DEFAULT_CORE_REF, gate=args[0] == 'gate')

    def test_direct_bench_calls_do_not_install_or_build(self):
        ci = harness.preflight.inputs.Ops()._ci()
        with mock.patch.object(ci, 'CORE_REPO', str(self.root)), \
                mock.patch.object(agent_walk, 't0_checks') as checks, \
                mock.patch.object(agent_walk, '_check') as command, \
                mock.patch.object(harness.preflight.inputs, 'resolve') as resolve:
            for run in (agent_walk.run_t0, agent_walk.run_t1):
                output = []
                self.refused(run(out=output.append), output, ci.DEFAULT_CORE_REF)
            checks.assert_not_called()
            command.assert_not_called()
            resolve.assert_not_called()

    def test_missing_station_lock_parent_before_bench(self):
        with mock.patch.object(harness.station_read, 'deploy_check', return_value=0), \
                mock.patch.object(harness.test_slot, 'station_path', return_value=self.root / 'absent/lock'):
            output = []
            self.refused(harness.main(['run', '--stations', 't0', 'st:voice'], output.append),
                         output, 'station lock')

    def test_ui_checkout_before_npm(self):
        from ui_audit import coreref
        with mock.patch.object(harness.preflight, 'local_core'), mock.patch.object(coreref, 'DEFAULT_REPO', str(self.root)):
            self.walk(['t0', '--only', 'ui-audit-tests'], 'phoenix_nest_mars')

    def test_missing_explicit_input_before_t1(self):
        self.walk(['t1', '--core', str(self.root / 'absent')], 'appliance-core')

    def test_unusable_slot_refuses_before_remote_or_local_work(self):
        with mock.patch.object(harness.test_slot, 'slot_path', return_value=self.root):
            self.walk(['t1', '--power'], 'test slot')
            output = []
            self.refused(harness.main(['run', 't1:power'], output.append), output, 'test slot')

    def test_remote_sis_cannot_skip(self):
        output = []
        self.refused(harness.main(['run', 'unit:5066'], output.append), output, 's5066-node')

    def test_deploy_before_t2_and_t3_station_access(self):
        with mock.patch.object(agent_walk, 'under_unit', return_value=True), \
                mock.patch.object(agent_walk, 'installed_stations', return_value={}, create=True), \
                mock.patch.object(harness.station_read, 'record_state', return_value=False), \
                mock.patch.object(harness.station_read, 'checkout', return_value=('0' * 40, [])):
            for tier in ('t2', 't3'):
                self.walk([tier, '--summary-dir', str(self.root), '--set', 'GANGLERI_ADDR=A',
                           '--set', 'HAR_ADDR=B'], 'run --fresh first')

    def test_remote_preflight_blocks_both_workers(self):
        with mock.patch.object(harness.preflight, 't1'), \
                mock.patch('deploy_station.station_config', return_value={'core_archive': 'example.invalid'}), \
                mock.patch.object(harness.RemoteT1, 'compute') as compute, \
                mock.patch.object(harness.subprocess, 'run') as git:
            for reason in ('core_archive', 'do-compute unreachable', 'no free ondemand host'):
                output = []
                git.side_effect = OSError() if reason == 'core_archive' else None
                compute.side_effect = subprocess.TimeoutExpired('list', 6) if 'unreachable' in reason else None
                compute.return_value = subprocess.CompletedProcess([], 0, ''.join(
                    f'ondemand-{i} busy\n' for i in range(1, 9)))
                self.refused(harness.main(['run', 't1', '--remote'], output.append), output, reason)
                self.assertTrue(all(call.args[0] in ('list', 'report') for call in compute.call_args_list))
                self.assertTrue(all(call.args[0][1] == 'ls-remote' for call in git.call_args_list))


class UnitBuild(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.output = []
        self.enterContext(mock.patch.object(harness.preflight, 'ROOT', self.root))
        self.enterContext(mock.patch.object(harness, 'SUMMARY_DIR', scratch.name))
        self.enterContext(mock.patch.object(harness.test_slot, 'clean_commit', return_value=None))
        self.load = self.enterContext(mock.patch.object(os, 'getloadavg', return_value=(0, 0, 0)))
        self.host = self.enterContext(mock.patch.object(socket, 'gethostname', return_value='saga'))
        self.enterContext(mock.patch.object(harness.test_slot, 'slot_path', return_value=self.root / 'slot.lock'))
        self.enterContext(mock.patch.object(harness.test_slot, 'stop_dead_rt_units'))
        self.core = self.enterContext(mock.patch.object(harness.preflight, 'local_core'))
        self.units = self.enterContext(mock.patch.object(harness.Runner, 'run_unit'))
        self.enterContext(mock.patch.dict(os.environ, clear=True, PATH=scratch.name + ':' + os.environ['PATH'],
                                          GALE_REHEARSE_BUILD=str(self.root / 'rehearse')))
        (self.root / 'tests').symlink_to(HERE)
        (self.root / 'scripts').mkdir()
        self.builder('cmake', """
[ "$1" = --build ] || exit 0
dest=$2
case "$dest" in */obj) dest=$dest/bin ;; esac
shift 3
for target do
    case "$target" in -j*|"$OMIT") continue ;; esac
    install -D /bin/true "$dest/$target"
done
""")
        self.builder('scripts/rehearse_sis.sh', """
[ "$1" = "--build-only=${1#*=}" ] && [ "$3" != "" ] && [ "$5" = marscom-release ] || exit 1
install -D /bin/true "$GALE_REHEARSE_BUILD/${1#*=}"
""")

    def builder(self, path, body):
        script = self.root / path
        script.write_text('#!/bin/sh\nset -e\necho "$0 $*" >> calls\n' + body)
        script.chmod(0o755)

    def status(self):
        with contextlib.redirect_stdout(io.StringIO()) as output:
            harness.test_slot.status()
        return output.getvalue().strip()

    def test_build_waits_then_caps_jobs_without_taking_slot(self):
        programs = [('unit:ale', self.root / 'ale-link', 'repo')]
        self.load.side_effect = [(5, 0, 0), (6, 0, 0), (2.2, 0, 0)]
        events = []

        def run(args, **kwargs):
            events.append(args[1])
            self.assertEqual(self.status(), f'Free; building: {self.root} ale-link')
            if args[1] == '--build':
                self.assertEqual(args[-1], '-j2')

        with mock.patch.object(time, 'sleep', side_effect=events.append), \
                mock.patch.object(subprocess, 'run', side_effect=run):
            self.assertIsNone(harness.build_units(programs, {'GALE_LOAD_LIMIT': '5'}, self.output.append))
        self.assertEqual(events, [1, 1, '-S', '--build'])
        self.assertEqual(self.output, ['waiting: load 5.00 >= 5'])
        self.assertFalse(list((self.root / 'slot.queue').glob('*.build')))
        self.assertEqual(self.status(), 'Free')

    def test_rehearsal_resamples_for_each_target(self):
        programs = [('unit:5066', self.root / name, 'rehearsal') for name in ('appliance-core', 'm110a_tx_file')]
        self.load.side_effect = [(0.1, 0, 0), (3.4, 0, 0)]
        with mock.patch.object(subprocess, 'run') as run:
            self.assertIsNone(harness.build_units(programs, {'GALE_LOAD_LIMIT': '3.5', 'GALE_JOBS': '8'}))
        self.assertEqual([(c.args[0][1], c.kwargs['env']['GALE_JOBS']) for c in run.call_args_list],
                         [('--build-only=appliance-core', '3'), ('--build-only=m110a_tx_file', '1')])

    def test_choice6_core_build_outside_slot(self):
        inputs = harness.preflight.inputs
        ops = inputs.Ops(self.output.append, guard_core=True)
        self.load.return_value = (4.8, 0, 0)

        def build(logdir, jobs, env, **kwargs):
            self.assertEqual(jobs, 1)
            self.assertEqual(self.status(), f'Free; building: {inputs.REPO} appliance-core')
            return {'fail': False}, str(self.root)

        with mock.patch.dict(os.environ, GALE_LOAD_LIMIT='5'), mock.patch.object(ops, '_ci') as ci:
            ci.return_value.core_build.side_effect = build
            ops.core_build('src', 'build', str(self.root))
            ci.return_value.core_build.assert_called_once()
        self.assertEqual(self.status(), 'Free')

    def test_remote_build_keeps_default_jobs(self):
        self.host.return_value = 'ondemand-1'
        with mock.patch.object(subprocess, 'run') as run:
            self.assertIsNone(harness.build_units([('unit:ale', self.root / 'ale-link', 'repo')], {}))
        self.load.assert_not_called()
        self.assertEqual(run.call_args.args[0][-1], '-j8')

    def test_controller_layers_needs_fixtures_without_a_native_build(self):
        target = 'unit:controller-layers'
        self.assertEqual(harness.plan_preflight(harness.load(), [target], None), [])
        with mock.patch.object(Path, 'is_file', lambda path: path.name != 'rt_stand.py'):
            with self.assertRaisesRegex(harness.preflight.Refusal, 'rt_stand.py missing'):
                harness.plan_preflight(harness.load(), [target], None)

    def test_fresh_selected_build_before_pool(self):
        targets = ['unit:ale', 'unit:5066', 'unit:core-services']

        def pool(tids):
            self.assertEqual(set(tids), set(targets))
            for directory, expected in [
                ('build', 'ale-link ale-scan ale_stage1_test ale-engine ale-rx s5066-node s5066-channel appc_rx appc_tx'),
                ('local/modem-build/bin', 'm110a_rx m110_lan'),
                ('rehearse', 'appliance-core m110a_tx_file'),
            ]:
                self.assertEqual({p.name for p in (self.root / directory).iterdir()}, set(expected.split()))
            return {t: ('PASS', 1, '') for t in tids}

        self.units.side_effect = pool
        self.assertEqual(harness.main(['preflight', *targets], self.output.append), 0)
        self.assertFalse((self.root / 'calls').exists())
        self.assertEqual(harness.main(['run', *targets], self.output.append), 0, self.output)
        self.units.assert_called_once()
        calls = (self.root / 'calls').read_text()
        self.assertEqual(calls.count('--build-only=appliance-core'), 1)
        self.assertEqual(calls.count('--build-only=m110a_tx_file'), 1)
        self.assertEqual(calls.count('--target'), 2)

    def test_explicit_program_is_not_a_build_target(self):
        os.environ['ALE_LINK'] = '/bin/true'
        self.units.return_value = {'unit:ale': ('PASS', 1, '')}
        self.assertEqual(harness.main(['run', 'unit:ale'], self.output.append), 0)
        # ALE_LINK names ale-link's program; unit:ale still builds its other targets (ale_stage1_test: #251)
        self.assertEqual(sorted(p.name for p in (self.root / 'build').iterdir()), ['ale-scan', 'ale_stage1_test'])
        self.core.assert_not_called()

    def test_missing_ref_precedes_build(self):
        self.core.side_effect = harness.preflight.Refusal('unit:5066', 'missing ref', 'fetch it')
        self.assertEqual(harness.main(['run', 'unit:ale', 'unit:5066'], self.output.append), 2)
        self.assertFalse((self.root / 'calls').exists())
        self.units.assert_not_called()

    def test_failed_gate_build(self):
        self.enterContext(mock.patch.object(harness.preflight, 't0'))
        self.builder('cmake', 'echo first; echo middle; echo last >&2; exit 7')
        rc = harness.main(['gate', *GATE_CHECKS, '--paths', 'tests/test_ale_link.py'], self.output.append)
        self.assertEqual(rc, 1, self.output)
        self.assertEqual(self.output[:len(GATE_LINES)], GATE_LINES)
        del self.output[:len(GATE_LINES)]
        self.assertEqual(self.status(), 'Free')
        log, = self.root.glob('unit-build-*.log')
        self.assertEqual(log.read_text().splitlines(), ['first', 'middle', 'last'])
        for line in (self.output[0], self.output[-1], (self.root / 'last.txt').read_text()):
            for part in ('FAIL', str(log), 'first', 'last'):
                self.assertIn(part, line)
        self.core.assert_not_called()
        self.units.assert_not_called()

    def test_successful_builder_cannot_hide_missing_binary(self):
        for target, name in [('unit:ale', 'ale-link'), ('unit:5066', 'm110_lan')]:
            os.environ['OMIT'] = name
            self.assertEqual(harness.main(['run', target], self.output.append), 2, self.output)
            self.assertIn(f'REFUSED: {target}: {name}', self.output[-1])
            self.units.assert_not_called()


class Running(unittest.TestCase):
    def setUp(self):
        self.m = harness.load()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        station_fixture.isolate_station_files(self, self.tmp.name)
        self.summary = os.path.join(self.tmp.name, 't0-only.json')
        patches = [mock.patch.dict(os.environ, XDG_STATE_HOME=self.tmp.name),
                   # the stations of these tests are deployed the older way; no test asks a real one how it was
                   mock.patch.object(harness.station_read, 'record_state', return_value=False),
                   mock.patch.object(harness, 'T0_ONLY_SUMMARY', self.summary),
                   mock.patch.object(harness, 'SUMMARY_DIR', os.path.join(self.tmp.name, 'harness'))]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def go(self, plan, script=None, t0_steps=None):
        r = FakeRunner(self.m, script or {}, t0_steps, self.summary)
        held = []

        @contextlib.contextmanager
        def acquire(kind, label, out=print, **kwargs):
            held.append((kind, label))
            yield 99
        with mock.patch.object(harness.test_slot, 'acquire', acquire), mock.patch.object(
                harness.station_read, 'ready', return_value=0), mock.patch.object(harness, 'plan_preflight'):
            rc = harness.do_run(self.m, plan, plan, 'worker', out=lambda *_: None, runner=r)
        with open(os.path.join(harness.SUMMARY_DIR, 'last.json')) as f:
            res = {x['target']: x['result'] for x in json.load(f)['targets']}
        return rc, res, r, held

    def test_full_channel_runs_locally_at_idle_priority(self):
        args = ['run', 't1:110d-full', '--no-reuse']
        with mock.patch.object(harness.test_slot, 'acquire'), \
                mock.patch.object(harness.preflight, 't1'), \
                mock.patch.object(harness.Runner, 'call', return_value=(0, '', 1)) as call, \
                mock.patch.object(harness, 'RemoteT1') as remote:
            self.assertEqual(harness.main(args, out=lambda _: None), 0)
            cmd, = call.call_args.args
            self.assertEqual(cmd[:5], ['nice', '-n', '19', 'ionice', '-c3'])
            self.assertIn('--channel-full', cmd)
            self.assertEqual(harness.main([*args, '--remote'], out=lambda _: None), 2)
            call.assert_called_once()
            remote.assert_not_called()

    def test_gate_passes_local_mode_policy_to_child(self):
        with mock.patch.object(harness, 'select', return_value=(['t1:appa-tx'], [])), \
                mock.patch.object(harness.test_slot, 'acquire'), \
                mock.patch.object(harness.preflight, 't1'), \
                mock.patch.object(harness.Runner, 'call', autospec=True, return_value=(0, '', 1)) as call, \
                mock.patch.dict(os.environ, GALE_NO_TABLE='0'):
            self.assertEqual(harness.main(['gate', *GATE_CHECKS, '--paths', 'tools/appa_tx.py'], out=lambda _: None), 0)
            self.assertEqual(call.call_args.args[0].env['GALE_NO_TABLE'], '1')
            self.assertEqual(os.environ['GALE_NO_TABLE'], '0')

    def test_gate_child_uses_local_scratch(self):
        probe = ("import os, sys, tempfile\n"
                 "assert all(os.environ[k] == sys.argv[1] for k in ('TMPDIR', 'TMP', 'TEMP'))\n"
                 "assert tempfile.gettempdir() == sys.argv[1]\n")
        for job in ('', os.path.join(self.tmp.name, 'job')):
            expected = (Path(job or ROOT + '/.t') / 'tmp').resolve()
            child = [sys.executable, '-I', '-c', probe, str(expected)]
            with mock.patch.dict(os.environ, CLAUDE_JOB_DIR=job, TMPDIR='/tmp'), \
                    mock.patch.object(harness, 'select', return_value=(['t1:appa-tx'], [])), \
                    mock.patch.object(harness, 'needs_slot', return_value=False), \
                    mock.patch.object(harness.preflight, 't1'), \
                    mock.patch.object(harness.Runner, 'walk', return_value=child) as walk:
                output = []
                self.assertEqual(harness.main(['gate', *GATE_CHECKS, '--no-reuse', '--paths', 'tools/appa_tx.py'], out=output.append),
                                 0, output)
                walk.assert_called_once()
                self.assertTrue(expected.is_dir())

    def test_preflight_refuses_resolved_system_scratch(self):
        job = Path(self.tmp.name) / 'job'
        job.mkdir()
        (job / 'tmp').symlink_to('/tmp')
        with mock.patch.dict(os.environ, CLAUDE_JOB_DIR=str(job)):
            output = []
            self.assertEqual(harness.main(['preflight', 'unit:harness'], out=output.append), 2)
            self.assertIn('unsafe TMPDIR /tmp', output[0])

    def test_t0_parts_run_as_one_call_and_report_each(self):
        rc, res, r, held = self.go(['t0:types', 't0:build'], t0_steps={'build': 'fail'})
        self.assertEqual(rc, 1)
        self.assertEqual(res, {'t0:types': 'PASS', 't0:build': 'FAIL'})
        self.assertEqual(len(r.calls), 1)
        self.assertEqual(r.calls[0][3:8], ['t0', '--slot', 'worker', '--only', 'types,build'])
        self.assertEqual(len(held), 1)
        self.assertEqual(r.env[harness.test_slot.SLOT_FD], '99')
        self.assertEqual(r.fds, (99,))

    def test_docs_only_deployment(self):
        repo = Path(self.tmp.name)

        def git(*args):
            return subprocess.check_output(['git', '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
                                            *args], cwd=repo, text=True).strip()

        def check(deployed, edits, expected, message):
            lines = []
            with mock.patch.object(harness.station_read, 'REPO', str(repo)), \
                    mock.patch.object(harness.station_read, 'checkout', return_value=(deployed, edits)), \
                    mock.patch.object(agent_walk.StationIO, 'manifest', return_value=(0, '')) as manifest:
                rc = harness.station_read.deploy_check(['voice'], lines.append, stations=['fake'])
            self.assertEqual(rc, expected, lines)
            self.assertIn(message, ' '.join(lines))
            self.assertEqual(manifest.called, expected == 0)

        git('init', '-q')
        maps = repo / 'deploy/stations'
        maps.mkdir(parents=True)
        for station in ('gangleri', 'har'):
            name = station + '.map'
            (maps / name).write_bytes((Path(station_fixture.example_tree()) / 'deploy/stations' / name).read_bytes())
        with (maps / 'har.map').open('a') as f:
            f.write('\nrun greybeard-ale:docs/har-only.json\n')
        (repo / 'station_private').mkdir()
        (repo / 'station_private/config.json').write_text(json.dumps(station_fixture.CONFIG))
        git('add', 'deploy/stations')
        git('commit', '-qm', 'base')
        base = git('rev-parse', 'HEAD')
        (repo / 'docs/runs').mkdir(parents=True)
        (repo / 'docs/runs/123.json').write_text('{}')
        for ext in ('md', 'jsonl'):
            (repo / 'docs' / f'mode-table.{ext}').write_text('table')
        git('add', 'docs')
        git('commit', '-qm', 'tables')
        check(base, [], 0, 'docs-only difference')
        check(base, ['docs/mode-table.md'], 2, 'checkout differs')
        with mock.patch.dict(os.environ, GALE_DEPLOY_COMMIT=git('rev-parse', 'HEAD')):
            check(base, [], 2, 'checkout differs')
        sibling = git('commit-tree', f'{base}^{{tree}}', '-p', base, '-m', 'diverged')
        check(sibling, [], 2, 'checkout differs')

        for path, expected in [('docs/analysis/report.md', 0), ('PROGRESS.md', 0),
                               ('docs/har-only.json', 2), ('docs/references/cisa/AUXFOG-1.1.pdf', 2),
                               ('docs/station-build-voror/store/setup.sh', 2),
                               ('tools/gale_rx.py', 2)]:
            with self.subTest(path=path):
                before = git('rev-parse', 'HEAD')
                (repo / path).parent.mkdir(parents=True, exist_ok=True)
                (repo / path).write_text('changed')
                git('add', path)
                git('commit', '-qm', path)
                check(before, [], expected, 'checkout differs' if expected else 'docs-only difference')

    def test_stale_deploy_refuses_before_slot_or_any_tier(self):
        head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
        old = 'c' * 40
        line = f'REFUSED: stations: gangleri: checkout differs (deployed {old[:12]}, checkout {head[:12]}): run --fresh first'
        # A gate for the full choice6 plan would refresh both stations before use.
        for args in (['run', 't0', 't1', 'st:voice'], ['gate', *GATE_CHECKS, '--paths', 'tools/prekey_check.py']):
            output = []
            with mock.patch.object(harness.station_read, 'checkout', return_value=(old, [])), \
                    mock.patch.object(harness.station_read, 'only', side_effect=AssertionError), \
                    mock.patch.object(harness.test_slot, 'acquire') as slot, \
                    mock.patch.object(harness.Runner, 'run_batch') as batch, \
                    mock.patch.object(harness.RemoteT1, 'execute') as cloud:
                rc = harness.main([args[0], '--remote', '--stations', *args[1:]], out=output.append)
            self.assertEqual(rc, 2)
            self.assertEqual(output, ([line] if args[0] == 'run' else [*GATE_LINES, line]))
            slot.assert_not_called()
            batch.assert_not_called()
            cloud.assert_not_called()

    def test_leading_fresh_skips_both_station_reads(self):
        with mock.patch.object(harness.station_read, 'only', return_value=0), mock.patch.object(harness.station_read, 'checkout') as read, \
                mock.patch.object(harness.Runner, 'run_batch', return_value={
                    'st:fresh-gangleri': ('PASS', 1, ''), 'st:fresh-har': ('PASS', 1, '')}):
            self.assertEqual(harness.main(['run', '--stations', 'st:fresh-gangleri', 'st:fresh-har'],
                                          out=lambda line: None), 0)
        read.assert_not_called()

    def test_fresh_must_precede_the_first_deploy_dependent_step(self):
        for steps, refused in (
            (['scan-cleanup', 'fresh-gangleri', 'fresh-har', 'voice'], None),
            (['prekey', 'fresh-har', 'scan-cleanup', 'fresh-gangleri'], None),
            (['scan-cleanup', '--fresh', 'voice'], None),
            (['voice', '--fresh'], 'gangleri'),
            (['scan-cleanup', 'voice', 'fresh-gangleri', 'fresh-har'], 'gangleri'),
            (['unknown', 'fresh-gangleri', 'fresh-har'], 'gangleri'),
            (['fresh-gangleri', 'frontend', 'fresh-har'], 'har'),
            (['fresh-gangleri'], 'har'),
            (['scan-cleanup'], 'gangleri'),
        ):
            with self.subTest(steps=steps), mock.patch.object(
                    harness.station_read, 'checkout', return_value=('c' * 40, [])) as read:
                output = []
                rc = harness.station_read.deploy_check(steps, output.append)
                if refused:
                    self.assertEqual(rc, 2)
                    self.assertIn(f'{refused}: checkout differs', output[0])
                    if refused == 'har':
                        read.assert_called_once_with('har', timeout=6)
                else:
                    self.assertEqual(rc, 0, output)
                    read.assert_not_called()

    def test_deploy_cli_preserves_fresh_position(self):
        with mock.patch.object(harness.station_read, 'checkout', return_value=('c' * 40, [])) as read, \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(harness.station_read.main(['--deploy', 'scan-cleanup', '--fresh', 'voice']), 0)
            read.assert_not_called()
            self.assertEqual(harness.station_read.main(['--deploy', 'voice', '--fresh']), 2)

    def test_station_targets_take_no_slot(self):
        """Alex, 2026-12-11: station legs take only the station lock (test-menu.sh steps), never the test slot."""
        rc, res, r, held = self.go(['st:voice'])
        self.assertEqual(held, [])

    def test_unit_targets_take_no_slot(self):
        rc, res, r, held = self.go(['unit:emcon'])
        self.assertEqual((rc, res, held), (0, {'unit:emcon': 'PASS'}, []))

    def test_unit_log_keeps_last_40_lines_per_failure(self):
        first, second, passed = self.m['by_id']['unit:rx']['run'][:3]
        detail = 'AssertionError: ' + 'x' * 150
        lines = [str(i) for i in range(38)] + [detail, 'FAILED (failures=1)']
        rc, _, _, _ = self.go(['unit:rx'], {
            first: [(1, 'discard me\n' + '\n'.join(lines) + '\n')],
            second: [(2, 'second assertion\nFAILED\n')],
            passed: [(0, 'quiet success')],
        })
        self.assertEqual(rc, 1)
        log = (Path(harness.SUMMARY_DIR) / 'last.txt').read_text()
        self.assertIn(first + ' exit 1: ' + '\n'.join(lines), log)
        self.assertIn(second + ' exit 2: second assertion\nFAILED', log)
        self.assertNotIn('discard me', log)
        self.assertNotIn('quiet success', log)

    def test_t1_exit_codes(self):
        for code, want, rc_want in ((0, 'PASS', 0), (1, 'FAIL', 1), (2, 'REFUSED', 2)):
            rc, res, _, _ = self.go(['t1:pair'], {'t1 --pair': [(code, 'x')]})
            self.assertEqual((rc, res['t1:pair']), (rc_want, want))

    def test_harness_fault_runs_once_more(self):
        rc, res, r, _ = self.go(['t1:pair', 't1:stand'], {'t1 --pair': [(3, 'driver'), (0, '')]})
        self.assertEqual((rc, res), (0, {'t1:pair': 'PASS', 't1:stand': 'PASS'}))
        self.assertEqual(len(r.calls), 3)

    def test_second_harness_fault_allows_independent_targets(self):
        rc, res, r, _ = self.go(['t1:pair', 't1:stand'], {'t1 --pair': [(3, 'driver')]})
        self.assertEqual((rc, res), (5, {'t1:pair': 'HARNESS', 't1:stand': 'PASS'}))
        self.assertEqual(len(r.calls), 3)

    def test_choice6_voice_failure_keeps_independent_steps_and_exit_one(self):
        plan = self.m['systems']['choice6']
        codes = {'st:voice': 1, 'st:scan-services': 5}
        text = '== steps\n' + ''.join(f'{t[3:]}: {codes.get(t, 0)}: exit {codes.get(t, 0)}\n' for t in plan)
        rc, res, runner, _ = self.go(plan, {'station': [(1, text)]})
        self.assertEqual(rc, 1)
        self.assertEqual(res, {t: {1: 'FAIL', 5: 'HARNESS'}.get(codes.get(t), 'PASS') for t in plan})
        self.assertEqual(len(runner.calls), 1)
        self.assertEqual(runner.calls[0][3:], [t[3:] for t in plan])
        self.assertIn('st:voice', (Path(harness.SUMMARY_DIR) / 'last.txt').read_text())

    def test_t2_stops_keyed_targets_in_later_station_batches(self):
        for gate in ('fresh-gangleri', 'fresh-har', 't2-both', 'frontend'):
            for code, verdict in ((1, 'FAIL'), (2, 'REFUSED')):
                with self.subTest(gate=gate, verdict=verdict):
                    text = f'== steps\n{gate}: {code}: exit {code}\n'
                    runner = FakeRunner(self.m, {'station': [(code, text)]})
                    got = runner.run([f'st:{gate}', 'unit:emcon', 'st:t3', 'st:voice'])
                    self.assertEqual(got[f'st:{gate}'][0], verdict)
                    self.assertEqual(got['unit:emcon'][0], 'PASS')
                    for target in ('st:t3', 'st:voice'):
                        self.assertEqual(got[target][0], 'NOT RUN')
                        self.assertIn(verdict, got[target][2])
                    self.assertEqual([c[3:] for c in runner.calls if c[0] == 'bash'], [[gate]])

    def test_failed_deploy_blocks_pair_but_not_other_deploy(self):
        plan = ['st:fresh-gangleri', 'unit:emcon', 'st:fresh-har', 'st:t2-both']
        rc, res, runner, _ = self.go(plan, {'station': [
            (1, '== steps\nfresh-gangleri: 1: exit 1\n'), (0, '== steps\nfresh-har: 0: exit 0\n')]})
        self.assertEqual(rc, 1)
        self.assertEqual(res, {'st:fresh-gangleri': 'FAIL', 'unit:emcon': 'PASS',
                               'st:fresh-har': 'PASS', 'st:t2-both': 'NOT RUN'})
        self.assertEqual(runner.calls[-1][3:], ['fresh-har'])

    def test_a_failed_need_holds_its_dependents(self):
        text = '== steps (name: exit code, or - when not run: outcome)\nprekey: 0: exit 0\nscan-cleanup: 1: FAIL x\n'
        plan = harness.expand(self.m, ['st:fresh-gangleri'], chain=True)
        rc, res, _, _ = self.go(plan, {'station': [(1, text)]})
        self.assertEqual(rc, 1)
        self.assertEqual(res, {'st:prekey': 'PASS', 'st:scan-cleanup': 'FAIL', 'st:fresh-gangleri': 'NOT RUN'})
        # A station that fails the pre-key check (#228) stops the run before scan cleanup or any setup.
        text = '== steps (name: exit code, or - when not run: outcome)\nprekey: 1: exit 1\n'
        rc, res, _, _ = self.go(plan, {'station': [(1, text)]})
        self.assertEqual(rc, 1)
        self.assertEqual(res, {'st:prekey': 'FAIL', 'st:scan-cleanup': 'NOT RUN', 'st:fresh-gangleri': 'NOT RUN'})
        # Apart, as two runs would be: the need's failure holds the next one without calling the stations.
        r = FakeRunner(self.m, {'station': [(1, text)]}, summary=self.summary)
        got = r.run(['st:scan-cleanup', 'unit:emcon', 'st:fresh-gangleri'])
        self.assertEqual(got['st:fresh-gangleri'][0], 'NOT RUN')
        self.assertEqual(sum(1 for c in r.calls if c[0] == 'bash'), 1)

    def test_station_steps_parse(self):
        text = ('== step ale\n...\n== harness faults (x)\nnone\n== steps (name: exit code, or - when not run: '
                'outcome)\nale: 0: PASS ale\nword-label: 0: not run: it reads this run\'s ALE call\nstanding: 5: '
                'HARNESS\nemcon: -: not run\nEMCON off on both stations: yes\n')
        got = harness.parse_steps(text)
        self.assertEqual(sorted(got), ['ale', 'emcon', 'standing', 'word-label'])
        rc, res, _, _ = self.go(['st:ale', 'st:word-label'], {'station': [(0, text)]})
        self.assertEqual(res, {'st:ale': 'PASS', 'st:word-label': 'NOT RUN'})
        self.assertEqual(rc, 2)

    def test_station_steps_parse_past_a_steps_own_result_lines(self):
        # A real choice 6 run: payload-modes prints one result line per mode inside the list, and the teardown follows it.
        text = ''.join((
        '== steps (name: exit code, or - when not run: outcome)\n'
        'prekey: 0: exit 0\n'
        'scan-cleanup: 0: exit 0\n'
        'fresh-gangleri: 0: exit 0\n'
        'fresh-har: 0: exit 0\n'
        't2-both: 0: exit 0\n'
        'frontend: 0: exit 0\n'
        't3: 0: exit 0\n'
        'ale: 0: exit 0\n'
        'standing: 0: exit 0\n'
        'emcon: 0: exit 0\n'
        'rlsu: 0: exit 0\n'
        'follow-on: 0: exit 0\n'
        'voice: 0: exit 0\n'
        'scan-services: 0: exit 0\n'
        'word-label: 0: exit 0\n'
        'payload-modes: 0: exit 0\n'
        'Payload 600S gangleri to har: PASS\n'
        'Payload 75S gangleri to har: PASS\n'
        'Payload 75L gangleri to har: PASS\n'
        'Payload 1200S gangleri to har: PASS\n'
        'Payload 600S har to gangleri: PASS\n'
        'Payload 75S har to gangleri: PASS\n'
        'Payload 75L har to gangleri: PASS\n'
        'Payload 1200S har to gangleri: PASS\n'
        'tx-read: 0: exit 0\n'
        'collective: 0: exit 0\n'
        'key-order: 0: exit 0\n'
        'air-steps: 0: exit 0\n'
        'lqa-poll: 0: exit 0\n'
        'lqa-service: 0: exit 0\n'
        'EMCON off on both stations: exit 0\n'
        'ALE answers off on both stations: exit 0\n'
        'Standing grants off on both stations: exit 0\n'
        ))
        got = harness.parse_steps(text)
        for name in ('tx-read', 'collective', 'key-order', 'air-steps', 'lqa-poll', 'lqa-service'):
            self.assertEqual(got[name], ('0', 'exit 0'), name)
        self.assertEqual(len(got), 22)
        self.assertFalse([k for k in got if k.startswith(('Payload', 'EMCON', 'ALE', 'Standing'))])
        self.assertEqual(harness.parse_steps(text + '\nlater: 0: not part of the list\n'), got)

    def test_payload_poll_refusal_is_a_refused_station_step(self):
        text = ('== steps (name: exit code, or - when not run: outcome)\n'
                'payload-modes: 2: refused (exit 2): LQA poll found no usable channel\n')
        rc, res, _, _ = self.go(['st:payload-modes'], {'station': [(2, text)]})
        self.assertEqual((rc, res), (2, {'st:payload-modes': 'REFUSED'}))

    def test_refused_station_run(self):
        rc, res, _, _ = self.go(['st:ale'], {'station': [(2, 'refused: Gangleri busy; nothing was changed')]})
        self.assertEqual((rc, res), (2, {'st:ale': 'REFUSED'}))


class GateReuse(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        self.results = self.repo / 'local/test-results'
        self.git('init', '-q')
        self.base = self.commit('README.md')
        self.tested = self.commit('tools/test_slot.py')
        self.tree = self.git('rev-parse', 'HEAD^{tree}')
        for patch in (mock.patch.dict(os.environ, XDG_STATE_HOME=tmp.name),
                      mock.patch.object(harness, 'REPO', str(self.repo)),
                      mock.patch.object(harness, 'plan_preflight'),
                      mock.patch.object(harness, 'SUMMARY_DIR', str(self.results / 'harness')),
                      mock.patch.object(harness.test_slot, 'acquire'),
                      mock.patch.object(harness.RemoteT1, 'execute', side_effect=AssertionError('cloud run'))):
            patch.start()
            self.addCleanup(patch.stop)

    def git(self, *args):
        return subprocess.check_output(['git', '-c', 'user.name=Fixture', '-c', 'user.email=test@example.org',
                                        *args], cwd=self.repo, text=True).strip()

    def commit(self, name):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(name)
        self.git('add', '--', name)
        self.git('commit', '-qm', name)
        return self.git('rev-parse', 'HEAD')

    def record(self, directory='T1', **fields):
        path = self.results / directory
        path.mkdir(parents=True, exist_ok=True)
        doc = dict(tier='T1', result='pass', tested_commit=self.tested, run_id='original', ended='20261212T010203Z')
        doc.update(fields)
        (path / 'last.json').write_text(json.dumps(doc))

    def gate(self, *args, expected=0, fail_t0=False):
        calls, output = [], []

        def batch(kind, tids):
            calls.extend(tids)
            return {t: ('FAIL' if fail_t0 and t == 't0' else 'PASS', 1, '') for t in tids}

        with mock.patch.object(harness.Runner, 'run_batch', side_effect=batch):
            self.assertEqual(harness.main(['gate', *GATE_CHECKS, '--base', self.base, *args], out=output.append), expected)
        self.output = output
        return calls

    def test_gate_shares_only_passing_tiers_and_preserves_original_commit(self):
        self.gate(fail_t0=True, expected=1)
        shared = harness.test_slot.shared_pass
        self.assertIsNone(shared('t0', self.tree))
        source = shared('t1', self.tree)[1]
        self.assertEqual(source['checkout'], str(self.repo))
        (self.results / 'harness/last.json').unlink()
        self.commit('docs/ui-review/fix.md')
        tree = self.git('rev-parse', 'HEAD^{tree}')
        self.assertEqual(self.gate(), ['t0', *all_units(), 't1'])
        self.assertEqual(shared('t1', tree)[1]['tested_commit'], self.git('rev-parse', 'HEAD'))
        self.assertEqual(shared('t1', self.tree)[1], source)

    def test_station_run_reuses_gate_across_worktrees_only_on_same_tree(self):
        self.gate()
        harness.test_slot.acquire.reset_mock()
        sibling = self.git('commit-tree', self.tree, '-p', self.tested, '-m', 'landing')
        other = self.repo / 'other'
        self.git('worktree', 'add', '-q', '--detach', str(other), sibling)
        args = ['run', '--stations', 't0', 't1', 'unit:harness', 'st:voice']
        calls, output = [], []

        def batch(kind, tids):
            calls.extend(tids)
            return {t: ('PASS', 1, '') for t in tids}

        with mock.patch.object(harness, 'REPO', str(other)), \
                mock.patch.object(harness, 'SUMMARY_DIR', str(other / 'local/test-results/harness')), \
                mock.patch.object(harness.station_read, 'ready', return_value=0), \
                mock.patch.object(harness.Runner, 'run_batch', side_effect=batch):
            self.assertEqual(harness.main([*args, '--remote'], out=output.append), 0)
            self.assertEqual(calls, ['st:voice'])
            harness.test_slot.acquire.assert_not_called()
            self.assertEqual(sum(f'reused gate pass from {self.tested} (' in l for l in output), 3)
            calls.clear()
            self.assertEqual(harness.main([*args, '--no-reuse'], out=output.append), 0)
            self.assertCountEqual(calls, args[2:])
            calls.clear()
            self.git('-C', str(other), 'checkout', '-q', '--detach', self.base)
            self.assertEqual(harness.main(args, out=output.append), 0)
            self.assertCountEqual(calls, args[2:])

    def test_single_case_environment_does_not_publish_whole_t1(self):
        with mock.patch.dict(os.environ, GALE_T1_RLSU='1'):
            self.gate()
        self.assertIsNone(harness.test_slot.shared_pass('t1', self.tree))
        self.assertEqual(self.gate(), ['t1'])

    def test_walk_publishes_only_whole_clean_passes(self):
        slot = harness.test_slot
        with mock.patch.object(agent_walk, 'REPO', str(self.repo)):
            for extra in ({'only': ['build']}, {'skip_station_tables': True}, {'partial': True},
                          {'tested_commit': self.base}, {'tested_commit': None}):
                summary = agent_walk._tier_summary('T1', 'fixture')
                summary['tested_commit'] = self.tested
                summary.update(extra)
                agent_walk._tier_end(summary, str(self.results), time.time(), lambda line: None)
                self.assertIsNone(slot.shared_pass('t1', self.tree))
            summary = agent_walk._tier_summary('T1', 'fixture')
            summary['tested_commit'] = self.tested
            agent_walk._tier_end(summary, str(self.results), time.time(), lambda line: None)
            self.assertEqual(slot.shared_pass('t1', self.tree)[1]['run_id'], summary['run_id'])
            (self.repo / 'README.md').write_text('dirty')
            self.assertIsNone(slot.reusable_result(self.repo, 'T1', None))

    def test_ui_fix_invalidates_local_passes_even_for_unaffected_tier(self):
        self.record()
        self.record('T0', tier='T0')
        self.commit('docs/ui-review/fix.md')
        self.assertEqual(self.gate(), ['t0', *all_units(), 't1'])
        self.assertEqual(self.gate('--no-reuse'), ['t0', *all_units(), 't1'])

    def test_clean_head_can_reuse_both_without_a_slot(self):
        self.record('T0', tier='T0')
        self.record()
        self.assertEqual(self.gate(), all_units())
        harness.test_slot.acquire.assert_not_called()
        self.assertEqual(sum('reused gate pass from' in line for line in self.output), 2)

    def test_dirty_tracked_file_forces_fresh_gate(self):
        self.record()
        (self.repo / 'README.md').write_text('uncommitted')
        self.assertEqual(self.gate(), ['t0', *all_units(), 't1'])
        self.assertIsNone(harness.test_slot.shared_pass('t0', self.tree))
        self.assertIsNone(harness.test_slot.shared_pass('t1', self.tree))

    def test_failed_gate_cannot_supply_passes_across_fixes(self):
        self.gate(fail_t0=True, expected=1)
        for name in ('one', 'two'):
            self.commit(f'docs/ui-review/{name}.md')
            self.assertEqual(self.gate('--head', 'HEAD'), ['t0', *all_units(), 't1'])
            self.assertFalse(any(f'reused gate pass from {self.tested}' in line for line in self.output))

    def test_t1_target_invalidates_pass(self):
        self.record()
        self.commit('tools/station_tables.py')
        self.assertEqual(self.gate(), ['t0', *all_units(), 't1'])

    def test_unit_change_invalidates_all_ancestor_passes(self):
        self.gate()
        (self.results / 'harness/last.json').unlink()
        self.commit('tests/test_s5066_arq.py')
        self.assertEqual(self.gate(), ['t0', *all_units(), 't1'])
        self.assertEqual(self.gate(), [])

    def test_unit_only_gate_publishes_and_reuses(self):
        self.base = self.tested
        self.commit('tests/test_s5066_arq.py')
        self.assertEqual(self.gate(), ['unit:5066'])
        (self.results / 'harness/last.json').unlink()
        self.assertEqual(self.gate(), [])

    def test_run_everything_invalidates_tiers_and_units(self):
        self.gate()
        self.commit('tools/harness.py')
        self.assertEqual(self.gate(), ['t0', *all_units(), 't1'])

    def test_sibling_with_identical_tree_is_not_an_ancestor(self):
        sibling = self.git('commit-tree', 'HEAD^{tree}', '-p', self.base, '-m', 'sibling')
        self.record(tested_commit=sibling)
        self.assertEqual(self.gate(), ['t0', *all_units(), 't1'])

    def test_shared_pass_reuses_identical_sibling_tree_only_while_clean(self):
        self.gate()
        (self.results / 'harness/last.json').unlink()
        sibling = self.git('commit-tree', self.tree, '-p', self.base, '-m', 'sibling')
        self.git('checkout', '-q', '--detach', sibling)
        self.assertEqual(self.gate(), [])
        self.assertIn(f'reused gate pass from {self.tested}', ' '.join(self.output))
        (self.repo / 'README.md').write_text('dirty')
        self.assertEqual(self.gate(), ['t0', *all_units(), 't1'])

    def test_pass_before_merge_base_is_ineligible(self):
        self.base = self.commit('docs/ui-review/later.md')
        self.commit('docs/ui-review/fix.md')
        self.record()
        self.assertFalse(harness.reusable_tiers(harness.load(), ['t1'], self.git('rev-parse', 'HEAD')))

    def test_non_pass_and_partial_results(self):
        for fields in ({'result': 'fail'}, {'result': 'harness'}, {'result': 'passed'}, {'partial': True},
                       {'skip_station_tables': True}, {'tested_commit': None}):
            with self.subTest(fields=fields):
                self.record('harness/remote/t1', **fields)
                self.assertEqual(self.gate(), ['t0', *all_units(), 't1'])
                (self.results / 'harness/last.json').unlink()
                for tier in ('t0', *all_units(), 't1'):
                    (harness.test_slot.pass_dir(tier) / (self.tree + '.json')).unlink()

    def test_combined_remote_summary(self):
        rows = [{'target': 't1', 'result': 'PASS'}, {'target': 't1:station-tables', 'result': 'PASS'}]
        self.record('harness/remote', targets=rows)
        passed = {t: ('PASS', 1, '') for t in ['t0', *all_units()]}
        with mock.patch.object(harness.RemoteT1, 'execute', return_value=passed) as execute:
            self.assertEqual(self.gate('--remote'), [])
            execute.assert_called_once_with(['t0', *all_units()])


class Remote(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.calls, self.output = [], []
        self.rc = 0
        self.live = {}
        self.mode_rows = []
        self.report_rc = 0
        self.omit_summary = False
        self.on_run = lambda: None
        self.local_call = mock.Mock(return_value=(0, '', 1))
        Path(tmp.name, 'harness').mkdir()
        self.archive_remote = 'example.invalid:/example/core'
        self.enterContext(mock.patch.object(fresh_station, 'DEFAULT_BARE', tmp.name))
        for patch in (mock.patch.dict(os.environ, XDG_STATE_HOME=tmp.name),
                      mock.patch('deploy_station.station_config', return_value={'core_archive': self.archive_remote}),
                      mock.patch.object(harness, 'SUMMARY_DIR', str(Path(tmp.name, 'harness'))),
                      mock.patch.object(harness.RemoteT1, 'core_pack'),
                      mock.patch.object(harness.preflight, 't0'),
                      mock.patch.object(harness.preflight, 't1'),
                      mock.patch.object(harness.preflight, 'unit'),
                      mock.patch.object(harness.Runner, 'call', self.local_call),
                      mock.patch.object(harness.RemoteT1, 'compute', self.compute),
                      mock.patch.object(harness.test_slot, 'clean_commit', return_value='a' * 40),
                      mock.patch.object(harness.test_slot, 'commit_tree', return_value='b' * 40),
                      mock.patch.object(harness, 'subprocess', run=self.archive,
                                        SubprocessError=subprocess.SubprocessError,
                                        TimeoutExpired=subprocess.TimeoutExpired,
                                        CalledProcessError=subprocess.CalledProcessError),
                      mock.patch.object(harness.test_slot, 'acquire')):
            patch.start()
            self.addCleanup(patch.stop)

    def archive(self, cmd, **kwargs):
        if cmd[-2:-1] == [str(ASSEMBLY[1] / 'check_harness.py')]:   # the layer check of a gate is real
            return subprocess.run(cmd, **kwargs)
        if cmd[:2] == ['git', '-C'] and cmd[3:5] == ['status', '--porcelain']:   # require_committed: the pinned checkout is clean
            return subprocess.CompletedProcess(cmd, 0, stdout='', stderr='')
        if cmd[:2] == ['git', 'ls-remote']:
            self.assertEqual(cmd[3:], [self.archive_remote, 'refs/heads/feat/appliance-core'])
            return
        self.assertEqual(cmd[:3], ['git', 'bundle', 'create'])
        self.calls.append(cmd)

    def compute(self, verb, *args, check=True, probe=False):
        self.calls.append([verb, *args])
        job = harness.RemoteT1.job.replace(' ', '_')
        text, rc = '', 0
        if verb == 'list':
            text = ''.join(f'{name} 123 c-8\n' for name in self.live)
        elif verb == 'report':
            rc = self.report_rc
            if rc and check:
                raise subprocess.CalledProcessError(rc, ['do-compute', 'report'])
            text = f'ondemand-1 c-8 munin old {job} 0.1 $0.25 stopped\n'
            for name, tag in self.live.items():
                state = 'starting' if tag == 'not_recorded' else 'running'
                text += f'{name} c-8 munin worker {tag} 0.1 $0.25 {state}\n'
        elif verb == 'up':
            self.assertNotIn(args[0], self.live)
            self.assertEqual(args[args.index('--job') + 1], harness.RemoteT1.job)
            self.assertEqual(args[args.index('--size') + 1], 'c-8')
            self.assertEqual(args[args.index('--ttl') + 1], '3h')
            self.live[args[0]] = job
        elif verb == 'down':
            self.assertIn(self.live.pop(args[0]), (job, 'not_recorded'))
        elif verb == 'run' and 'tools/harness.py' in args[1]:
            self.on_run()
            rc = self.rc
            targets = harness.load()['by_id']
            self.bench_targets = [t for t in args[1].split() if t in targets]
            if rc == 2:
                text = 'REFUSED: fixture'
        elif verb == 'run' and 'agent_walk.py' in args[1]:
            self.on_run()
            rc = self.rc
        elif verb == 'pull' and args[1] == '/scratch/results/':
            self.assertIn(args[0], self.live)
            for path in ('bench/T0/runs/check.log', 'units/case.stderr.log', 't1/last.txt',
                         't1/runs/walk.log', 'stands/rs.fixture/core.log'):
                log = Path(args[2], path)
                log.parent.mkdir(parents=True, exist_ok=True)
                log.write_text('partial output')
        elif verb == 'pull' and not self.omit_summary:
            with open(os.path.join(args[2], os.path.basename(args[1])), 'w') as f:
                if args[1].endswith('/harness/last.json'):
                    rows = [dict(target=t, result=harness.rc_result(self.rc), seconds=1.5, note='fixture')
                            for t in self.bench_targets]
                    json.dump(dict(exit=self.rc, targets=rows), f)
                elif '/test-results/T0' in args[1]:
                    json.dump(dict(tier='T0', result='fail' if self.rc else 'pass'), f)
                else:
                    doc = {'result': 'fail' if self.rc else 'pass', 'mode_rows': self.mode_rows}
                    if 't1-110d-channel' in args[1]:
                        doc['channel_report'] = 'measurement'
                    json.dump(doc, f)
        return subprocess.CompletedProcess(args, rc, text, '')

    def remote(self, *args):
        return harness.main([*(args or ('run', 't1:appa-tx')), '--remote'], out=self.output.append)

    def test_short_channel_report_survives_failure(self):
        self.rc = 1
        self.assertEqual(self.remote('run', '--no-reuse', 't1:110d-channel'), 1)
        self.assertTrue(any('--channel-gate' in c[-1] for c in self.calls))
        report = Path(harness.SUMMARY_DIR, 'remote/t1:110d-channel/result.md')
        self.assertEqual(report.read_text(), 'measurement')

    def test_mode_rows_stay_local_for_gate_and_no_table(self):
        import mode_table as mt

        directory = Path(harness.SUMMARY_DIR) / 'modes'
        table = Path(harness.SUMMARY_DIR) / 'mode-table.jsonl'
        mt.update([], table, sync=True)
        paths = (table, table.with_suffix('.md'))
        before = [path.read_bytes() for path in paths]
        self.mode_rows = [dict(mt.blank(('75S', 'self')), result='PASS', utc=mt.utc(),
                               greybeard_ale='a' * 40, radio_pair='modem loopback')]
        recording = mt.recording

        def record(mask, **kwargs):
            return recording(mask, table=table, directory=directory, **kwargs)

        with mock.patch.dict(os.environ, GALE_NO_TABLE='0'), \
                mock.patch.object(mt, 'recording', record), \
                mock.patch.object(harness, 'select', return_value=(['t1:appa-tx'], [])):
            self.assertEqual(self.remote('gate', *GATE_CHECKS, '--paths', 'tools/appa_tx.py'), 0)
            self.assertEqual(self.remote('run', '--no-table', '--no-reuse', 't1:appa-tx'), 0)
            self.assertEqual([path.read_bytes() for path in paths], before)
            local = directory / 'rows.jsonl'
            events = local.read_bytes()
            self.assertEqual([json.loads(line)['mode'] for line in events.splitlines()], ['75S', '75S'])
            self.assertEqual(self.remote(), 0)
            self.assertEqual(local.read_bytes(), events)
            self.assertEqual(mt.read(table)['75S', 'self']['result'], 'PASS')
            self.assertNotEqual(paths[1].read_bytes(), before[1])
            self.mode_rows[0].update(result='FAIL', utc=mt.utc(), cause='failed on channel private')
            self.assertEqual(self.remote(), 0)
            failure = mt.read(table)['75S', 'self']['wip']
            self.assertEqual(failure['cause'], 'cause withheld, see log')

    def test_remote_split_keeps_station_work_and_bare_plans(self):
        local = ['bare-plans', 'st:ale', 't1:station-tables']
        distant = ['t0', 't0:mode-table', 'unit:ale', 't1:pair', 't1']
        self.assertEqual(harness.split_plan(harness.load(), local + distant, True), (local, distant))

    def test_remote_bench_exit_and_summary(self):
        for self.rc in (0, 1, 2, 5):
            with self.subTest(rc=self.rc):
                self.assertEqual(self.remote('run', 't0:mode-table', 'unit:harness', '--no-reuse'), self.rc)
                root = Path(harness.SUMMARY_DIR)
                doc = json.loads((root / 'last.json').read_text())
                self.assertEqual(doc['exit'], self.rc)
                self.assertEqual([r['target'] for r in doc['targets']], ['t0:mode-table', 'unit:harness'])
                self.assertEqual([r['result'] for r in doc['targets']], [harness.rc_result(self.rc)] * 2)
                if self.rc in (0, 1):
                    self.assertIn('unit:harness (1.5 s): fixture', (root / 'last.txt').read_text())
                    for ext in ('txt', 'json'):
                        self.assertTrue((root.parent / 'T0-only' / ('last.' + ext)).is_file())
                self.assertFalse(self.live)
        self.local_call.assert_not_called()
        harness.test_slot.acquire.assert_not_called()

    def test_unit_only_missing_or_invalid_summary_is_harness_fault(self):
        for self.rc, self.omit_summary in [(0, True), (99, False)]:
            self.assertEqual(self.remote('run', 'unit:ale'), 5)
            self.assertFalse(self.live)

    def test_missing_summary_is_a_harness_fault(self):
        self.omit_summary = True
        self.assertEqual(self.remote(), 5)
        self.assert_collected()
        self.assertEqual(self.live, {})

    def test_cases_share_one_host_and_no_slot(self):
        self.assertEqual(self.remote('run', 't1:appa-tx', 't1:pair'), 0)
        harness.test_slot.acquire.assert_not_called()
        self.assertEqual(self.live, {})
        self.assertTrue(any(c[:3] == ['git', 'bundle', 'create'] for c in self.calls))
        self.assertEqual([c[0] for c in self.calls].count('up'), 1)
        self.assertEqual([c[0] for c in self.calls].count('pull'), 5)
        self.assertTrue(any('--appa-tx' in c[-1] for c in self.calls))
        self.assertEqual(self.calls[-1], ['down', 'ondemand-1'])

    def assert_collected(self):
        stage, pull, down = self.calls[-3:]
        self.assertEqual(stage[:2], ['run', down[1]])
        self.assertIn("rsync -a --exclude='groundzero/' --exclude='profile/' walks/ results/", stage[2])
        self.assertIn('ale/local/test-results', stage[2])
        self.assertIn('ale/.t/tmp/rs.*/logs', stage[2])
        self.assertEqual(pull[:3], ['pull', down[1], '/scratch/results/'])
        self.assertEqual(down[0], 'down')
        self.assertTrue(Path(pull[3]).is_relative_to(Path(harness.SUMMARY_DIR) / 'remote'))
        for path in ('bench/T0/runs/check.log', 'units/case.stderr.log', 't1/last.txt',
                     't1/runs/walk.log', 'stands/rs.fixture/core.log'):
            self.assertEqual(Path(pull[3], path).read_text(), 'partial output')

    def test_failed_bench_collects_before_delete(self):
        self.rc = 1
        self.assertEqual(self.remote('run', 'unit:rx', 't0'), 1)
        self.assertTrue(any('/scratch/as-bench env GALE_UNIT_LOGS=/scratch/results/units' in c[-1]
                            for c in self.calls if c[0] == 'run'))
        self.assert_collected()

    def test_failure_and_leftover(self):
        self.live = {'ondemand-1': 'someone_else', 'ondemand-3': harness.RemoteT1.job.replace(' ', '_')}
        self.rc = 1
        self.assertEqual(self.remote(), 1)
        self.assert_collected()
        self.assertEqual([c for c in self.calls if c[0] == 'down'],
                         [['down', 'ondemand-3'], ['down', 'ondemand-2']])
        self.assertTrue(any('leftover' in line for line in self.output))
        self.assertEqual(self.live, {'ondemand-1': 'someone_else'})

    def test_interrupts(self):
        for sig in (signal.SIGINT, signal.SIGTERM):
            self.on_run = lambda: signal.raise_signal(sig)
            self.assertEqual(self.remote(), 128 + sig)
            self.assert_collected()
            self.assertEqual(self.output[-1], 'harness: interrupted')
            self.assertEqual(self.calls[-1], ['down', 'ondemand-1'])
            self.assertEqual(self.live, {})

    def test_interrupt_prevents_local_harness_retry(self):
        for target in ('t1:station-tables', 'bare-plans'):
            started, released = threading.Event(), threading.Event()

            def fault(*args):
                started.set()
                self.assertTrue(released.wait(5))
                return {target: (harness.HARNESS, 1, 'interrupted')}

            def interrupt():
                self.assertTrue(started.wait(5))
                try:
                    signal.raise_signal(signal.SIGTERM)
                finally:
                    released.set()

            self.on_run = interrupt
            with mock.patch.object(harness.Runner, 'run_batch', side_effect=fault) as batch:
                rc = self.remote('run', target, 't1:pair')
                batch.assert_called_once()
            self.assertEqual(rc, 143)
            self.assertFalse(any('running once more' in line for line in self.output))
            self.assertEqual(self.live, {})

    def test_host_harness_owns_t0_retries(self):
        self.rc = 5
        self.assertEqual(self.remote('run', 't0'), 5)
        self.assertEqual(sum('tools/harness.py' in c[-1] for c in self.calls), 1)
        self.local_call.assert_not_called()

    def test_failed_report_keeps_listed_numbers_busy(self):
        self.report_rc = 141
        self.live = {'ondemand-1': harness.RemoteT1.job.replace(' ', '_'), 'ondemand-2': 'other'}
        self.assertEqual(self.remote(), 0)
        self.assertEqual([c[1] for c in self.calls if c[0] in ('up', 'down')],
                         ['ondemand-3', 'ondemand-3'])

    def test_cleanup_preserves_reassigned_host(self):
        self.on_run = lambda: self.live.update({'ondemand-1': 'other'})
        self.assertEqual(self.remote(), 0)
        self.assertEqual(self.live, {'ondemand-1': 'other'})

    def test_signals_wait_for_up(self):
        for sig in (signal.SIGINT, signal.SIGTERM):
            def delayed(verb, *args, **kwargs):
                if verb == 'up':
                    signal.raise_signal(sig)
                return self.compute(verb, *args, **kwargs)

            with mock.patch.object(harness.RemoteT1, 'compute', side_effect=delayed):
                self.assertEqual(self.remote(), 128 + sig)
            self.assertEqual(self.calls[-1], ['down', 'ondemand-1'])
            self.assertEqual(self.live, {})

    def test_interrupted_up_only_deletes_our_host(self):
        for tag in (harness.RemoteT1.job.replace(' ', '_'), 'not_recorded', 'other'):
            def interrupted(verb, *args, **kwargs):
                if verb == 'up':
                    self.live[args[0]] = tag
                    raise KeyboardInterrupt
                return self.compute(verb, *args, **kwargs)

            with mock.patch.object(harness.RemoteT1, 'compute', side_effect=interrupted):
                self.assertEqual(self.remote(), 130)
            self.assertEqual(self.live, {'ondemand-1': 'other'} if tag == 'other' else {})

    def test_setup_exception(self):
        with mock.patch.object(harness.RemoteT1, 'prepare', side_effect=OSError('push failed')):
            self.assertEqual(self.remote(), 5)
        self.assertEqual(self.calls[-1], ['down', 'ondemand-1'])

    def test_harness_retries_each_independent_target(self):
        self.rc = 5
        self.assertEqual(self.remote('run', 't1:pair', 't1:appa-tx'), 5)
        self.assertEqual(sum('--pair' in c[-1] for c in self.calls), 2)
        self.assertEqual(sum('--appa-tx' in c[-1] for c in self.calls), 2)
        self.assertEqual(self.live, {})

    def test_station_tables_alone_never_starts_a_host(self):
        self.assertEqual(self.remote('run', 't1:station-tables'), 0)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.local_call.call_args.args[0][-1], '--station-tables')

    def test_choice6_remote_t1_never_takes_local_slot(self):
        self.assertEqual(self.remote('run', 't1', '--slot', 'choice6'), 0)
        cmd = self.local_call.call_args.args[0]
        self.assertEqual(cmd[-1], '--station-tables')
        with mock.patch.object(agent_walk, 'run_t1', return_value=0) as run:
            self.assertEqual(agent_walk.main_tier('t1', cmd[cmd.index('t1') + 1:]), 0)
            self.assertTrue(run.call_args.kwargs['station_tables'])
        harness.test_slot.acquire.assert_not_called()

    def test_whole_t1_requires_both_parts(self):
        for local_rc, remote_rc, expected, status in (
                (0, 0, 0, 'PASS'), (1, 0, 1, 'FAIL'), (0, 1, 1, 'FAIL'),
                (5, 0, 5, 'HARNESS'), (0, 5, 5, 'HARNESS'), (1, 5, 1, 'FAIL')):
            with self.subTest(local=local_rc, remote=remote_rc):
                self.rc = remote_rc
                self.output.clear()
                self.local_call.return_value = (local_rc, 'local diagnostics', 1)
                record = harness.test_slot.pass_dir('t1') / ('b' * 40 + '.json')
                record.unlink(missing_ok=True)
                self.assertEqual(self.remote('run', 't1', '--no-reuse'), expected)
                self.assertEqual(record.exists(), status == 'PASS')
                with open(os.path.join(harness.SUMMARY_DIR, 'last.json')) as f:
                    rows = json.load(f)['targets']
                self.assertEqual({r['target']: r['result'] for r in rows},
                                 {'t1': status, 't1:station-tables': harness.rc_result(local_rc)})
                self.assertEqual([line.split()[0] for line in self.output if ' t1 (' in line], [status])

    def test_whole_t1_remote_not_run_keeps_local_seconds(self):
        remote = {'t1': ('NOT RUN', None, 'host failed to start')}
        with mock.patch.object(harness.RemoteT1, 'execute', return_value=remote):
            self.assertEqual(self.remote('run', 't1'), 2)
        with open(os.path.join(harness.SUMMARY_DIR, 'last.json')) as f:
            rows = json.load(f)['targets']
        self.assertEqual({r['target']: (r['result'], r['seconds']) for r in rows},
                         {'t1': ('NOT RUN', 1), 't1:station-tables': ('PASS', 1)})

    def test_station_tables_overlap_remote_t1(self):
        local, remote = threading.Event(), threading.Event()

        def tables(cmd):
            self.assertEqual(cmd[-1], '--station-tables')
            local.set()
            self.assertTrue(remote.wait(5))
            return 0, '', 1

        def cloud():
            remote.set()
            self.assertTrue(local.wait(5))

        self.local_call.side_effect = tables
        self.on_run = cloud
        self.assertEqual(self.remote('run', 't1'), 0)
        commands = [c[-1] for c in self.calls if c[0] == 'run' and 'agent_walk.py' in c[-1]]
        self.assertEqual(len(commands), 1)
        self.assertIn('--skip-station-tables', commands[0].split())
        self.assertNotIn('--station-tables', commands[0].split())

    def test_gate_runs_whole_bench_on_one_host(self):
        self.assertEqual(self.remote('gate', *GATE_CHECKS, '--paths', 'tools/test_slot.py'), 0)
        self.assertEqual(self.bench_targets, ['t0', *all_units()])
        self.assertTrue((Path(harness.SUMMARY_DIR).parent / 'T0/last.json').exists())
        self.assertEqual(sum(c[0] == 'up' for c in self.calls), 1)
        self.assertTrue(any('--skip-station-tables' in c[-1] for c in self.calls))
        self.local_call.assert_called_once()
        self.assertEqual(self.local_call.call_args.args[0][-1], '--station-tables')
        harness.test_slot.acquire.assert_called_once()
        self.assertEqual(self.live, {})


class PreKeyRefusal(unittest.TestCase):
    def test_progress_before_each_walk(self):
        progress = io.StringIO()
        seen = []

        def walk(log, env, tdir, station, *args, **kwargs):
            seen.append((station, progress.getvalue().splitlines()[-1]))
            return 0

        with mock.patch.object(prekey_check, 'fs') as fs, contextlib.redirect_stderr(progress), \
                mock.patch.object(prekey_check, 'quick', return_value=([], '')):
            fs.run_t2.side_effect = walk
            self.assertEqual(prekey_check.main(['--progress'], out=mock.Mock()), 0)
        self.assertEqual(seen, [('gangleri', 'STEP gangleri t2'), ('har', 'STEP har t2')])

    def test_defer_only_the_refreshing_station_walk(self):
        with mock.patch.object(prekey_check, 'fs') as fs, \
                mock.patch.object(prekey_check, 'quick', return_value=([], '')) as quick:
            fs.run_t2.return_value = 0
            self.assertEqual(prekey_check.main(['--defer-t2=gangleri'], out=mock.Mock()), 0)
            self.assertCountEqual([c.args[0] for c in quick.call_args_list], ['gangleri', 'har'])
            self.assertEqual(prekey_check.main(['--station', 'gangleri'], out=mock.Mock()), 0)
            self.assertEqual([c.args[3] for c in fs.run_t2.call_args_list], ['har', 'gangleri'])

    def test_timeout(self):
        bound = harness.station_read.PREKEY_TIMEOUT_S
        for rc, progress, suffix in ((124, '', ''), (137, 'STEP quick checks\nSTEP har t2\n', ' during har t2')):
            result = subprocess.CompletedProcess([], rc, 'FAIL gangleri line-api: stopped' if progress else '', progress)
            lines = []
            with self.subTest(rc=rc), mock.patch.object(subprocess, 'run', return_value=result) as run:
                self.assertEqual(harness.station_read.prekey('mode-matrix', lines.append), 2)
                self.assertEqual(run.call_args.args[0][:4], ['timeout', '-k', '1', str(bound)])
                self.assertIn('--progress', run.call_args.args[0])
                self.assertGreater(run.call_args.kwargs['timeout'], bound + 1)
                self.assertEqual(lines, [f'REFUSED: mode-matrix: pre-key check took over {bound} s{suffix}'])

    def test_normal_failure(self):
        result = subprocess.CompletedProcess([], 1, 'PASS gangleri line-api: ok\nFAIL har t2: stopped\n', '')
        lines = []
        with mock.patch.object(subprocess, 'run', return_value=result):
            self.assertEqual(harness.station_read.prekey('mode-matrix', lines.append), 2)
        self.assertEqual(lines, ['REFUSED: mode-matrix: FAIL har t2: stopped: '
                                 'run the read-only T2 check and correct station state'])


class Completeness(unittest.TestCase):
    """The unit group as a named run: what did not run is said, and a skip is counted with its reason."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR') or None)
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.good = self.script('good.py', """import unittest
class T(unittest.TestCase):
    def test_passes(self): pass
    def test_skips(self):
        \'\'\'A test with a description.\'\'\'
        self.skipTest('no vectors here')
class C(unittest.TestCase):
    @classmethod
    def setUpClass(cls): raise unittest.SkipTest("no core's binary")
    def test_x(self): pass
unittest.main()
""")
        self.needy = self.script('needy.py', 'raise SystemExit(1)\n')
        self.m = {'by_id': {'unit:x': {'run': [self.good, self.needy]}}, 'order': {'unit:x': 0},
                  'file_needs': {self.needy: ['env:FAKE_CHECKOUT']}}

    def script(self, name, text):
        path = self.tmp / name
        path.write_text(text)
        return str(path)

    def run_unit(self, **env):
        runner = harness.Runner(self.m, out=lambda *_: None, env=dict(PATH=os.environ['PATH'], **env))
        return runner, runner.run_unit(['unit:x'])

    def test_a_file_without_its_input_is_not_run_and_is_named(self):
        for env in ({}, {'FAKE_CHECKOUT': str(self.tmp / 'gone')}):
            runner, results = self.run_unit(**env)
            result, _, note = results['unit:x']
            self.assertEqual((result, harness.exit_code(results)), (harness.NOT_RUN, 2))
            self.assertIn(f'{self.needy}: NOT RUN, needs FAKE_CHECKOUT', note)
            self.assertEqual(runner.not_run, [(self.needy, 'FAKE_CHECKOUT')])
        runner, results = self.run_unit(FAKE_CHECKOUT=str(self.tmp))
        self.assertEqual((results['unit:x'][0], runner.not_run), (harness.FAIL, []))

    def test_the_summary_gives_the_skips_and_what_did_not_run(self):
        runner, results = self.run_unit()
        self.assertEqual(dict(runner.skips), {'no vectors here': 1, "no core's binary": 1})
        m = dict(self.m, by_id={'unit:x': dict(self.m['by_id']['unit:x'], kind='unit', needs=[])})
        out = self.tmp / 'out'
        with mock.patch.object(harness.test_slot, 'publish_pass'):
            harness.write_summary(m, ['unit:x'], results, ['units'], 1, str(out), not_run=runner.not_run,
                                  skips=runner.skips)
        text = (out / 'last.txt').read_text()
        for line in ('skipped tests: 2', "1 x no core's binary", 'NOT COMPLETE: these files did not run',
                     f'{self.needy}: needs FAKE_CHECKOUT'):
            self.assertIn(line, text)
        doc = json.loads((out / 'last.json').read_text())
        self.assertEqual((doc['skipped']['total'], doc['not_run']),
                         (2, [{'file': self.needy, 'needs': 'FAKE_CHECKOUT'}]))

    def test_a_skip_whose_reason_is_not_read_is_still_counted(self):
        runner = harness.Runner(self.m, out=lambda *_: None, env={})
        runner.count_skips('Ran 3 tests in 1s\n\nOK (skipped=3)\n')
        self.assertEqual(dict(runner.skips), {'reason not read': 3})

    def test_the_rehearsal_needs_its_two_programs_and_a_user_manager(self):
        m = harness.load()
        needs = m['file_needs']['tests/test_rehearse_sis.py']
        runner = harness.Runner(m, env={'GALE_REHEARSE_BUILD': str(self.tmp)})
        with mock.patch.object(harness.subprocess, 'run', return_value=mock.Mock(returncode=1)):
            self.assertEqual(len(runner.missing_needs('tests/test_rehearse_sis.py')), len(needs))
        for name in ('appliance-core', 'm110a_tx_file'):
            os.chmod(self.script(name, ''), 0o755)
        with mock.patch.object(harness.subprocess, 'run', return_value=mock.Mock(returncode=0)):
            self.assertEqual(runner.missing_needs('tests/test_rehearse_sis.py'), [])

    def test_units_is_every_unit_target_and_each_need_is_of_a_unit_file(self):
        m = harness.load()
        self.assertEqual(harness.expand(m, ['units']), [t['id'] for t in m['targets'] if t['kind'] == 'unit'])
        ran = {f for t in m['targets'] if t['kind'] == 'unit' for f in t['run']}
        self.assertEqual(set(m['file_needs']) - ran, set())


class SkipPolicy(unittest.TestCase):
    """Issue 56. A skipped test makes its unit group NOT RUN unless an exact, owner-approved entry names it."""
    TARGET, FILE = 'unit:sample', 'tests/test_sample.py'
    KEY = ('unit:sample', 'tests/test_sample.py', 'Example.test_missing', 'missing input')
    REVIEW = 'Owner approved this one fixture in a test of the parser'
    VERBOSE = (
        'test_missing (__main__.Example.test_missing)\n'
        'Test description on the following line. ... skipped \'missing input\'\n'
        'test_present (__main__.Example.test_present) ... ok\n\n'
        '----------------------------------------------------------------------\n'
        'Ran 2 tests in 0.001s\n\nOK (skipped=1)\n')

    def group(self, text, extra=()):
        files = [self.FILE, *(path for path, _, _ in extra)]
        self.manifest = {'order': {self.TARGET: 0}, 'by_id': {self.TARGET: {'run': files, 'kind': 'unit', 'needs': []}}}
        self.runner = harness.Runner(self.manifest, env={}, out=lambda *_: None)
        finished = {(self.TARGET, path): (rc, output, 1, 2) for path, rc, output in [(self.FILE, 0, text), *extra]}
        with mock.patch.object(self.runner, 'unit_files', return_value=finished):
            return self.runner.run_unit([self.TARGET])

    def test_the_list_is_empty_until_the_owner_approves_it(self):
        self.assertEqual(harness.ACCEPTED_UNIT_SKIPS, {})

    def test_zero_exit_with_one_skip_is_not_run_in_the_group_and_the_summary(self):
        results = self.group(self.VERBOSE)
        self.assertEqual(results[self.TARGET][0], harness.NOT_RUN)
        self.assertIn(self.FILE, results[self.TARGET][2])
        with tempfile.TemporaryDirectory() as out:
            rc = harness.write_summary(self.manifest, [self.TARGET], results, [self.TARGET], 1, out,
                                       skips=self.runner.skips, skip_names=self.runner.skip_names)
            doc = json.loads((Path(out) / 'last.json').read_text())
        self.assertEqual((rc, doc['exit'], doc['targets'][0]['result']), (2, 2, harness.NOT_RUN))
        self.assertEqual(doc['skipped'], {'total': 1, 'reasons': {'missing input': 1}, 'tests': [
            {'target': self.TARGET, 'file': self.FILE, 'test': 'Example.test_missing', 'reason': 'missing input'}]})
        self.assertEqual(doc['skip_policy'], harness.AUTHORITY)

    def test_the_summary_names_every_skipped_test_with_its_reason(self):
        two = self.VERBOSE.replace('OK (skipped=1)', 'OK (skipped=2)').replace(
            'test_present (__main__.Example.test_present) ... ok\n',
            "test_other (__main__.Other.test_other) ... skipped 'no core'\n")
        results = self.group(two)
        self.assertTrue(hasattr(self.runner, 'skip_names'))
        with tempfile.TemporaryDirectory() as out:
            harness.write_summary(self.manifest, [self.TARGET], results, [self.TARGET], 1, out,
                                  skips=self.runner.skips, skip_names=self.runner.skip_names)
            doc = json.loads((Path(out) / 'last.json').read_text())
        self.assertEqual(doc['skipped'].get('tests'), [
            {'target': self.TARGET, 'file': self.FILE, 'test': 'Example.test_missing', 'reason': 'missing input'},
            {'target': self.TARGET, 'file': self.FILE, 'test': 'Other.test_other', 'reason': 'no core'}])
        self.assertEqual((doc['skipped']['total'], doc['skipped']['reasons']), (2, {'missing input': 1, 'no core': 1}))

    def test_a_file_without_unit_output_is_not_run(self):
        self.group('')
        with mock.patch.object(self.runner, 'unit_files', return_value={}):
            result, _, note = self.runner.run_unit([self.TARGET])[self.TARGET]
        self.assertEqual(result, harness.NOT_RUN)
        self.assertIn('missing unit output', note)

    def test_an_exact_entry_passes_and_keeps_the_reason_in_the_output(self):
        with mock.patch.object(harness, 'ACCEPTED_UNIT_SKIPS', {self.KEY: self.REVIEW}):
            results = self.group(self.VERBOSE)
            self.assertEqual(harness.exit_code(results), 0)
            self.assertIn(self.REVIEW, results[self.TARGET][2])
            self.assertEqual(self.runner.skips, {'missing input': 1})

    def test_an_entry_matches_every_form_unittest_prints_for_the_test(self):
        # A script path prints __main__; a module run prints the dotted module; older Pythons omit the method.
        for printed in ('__main__.Example.test_missing', 'tests.test_sample.Example.test_missing',
                        'test_sample.Example.test_missing', 'Example.test_missing', '__main__.Example',
                        'tests.test_sample.Example'):
            text = self.VERBOSE.replace('__main__.Example.test_missing', printed)
            for same_line in (False, True):
                if same_line:
                    text = text.replace('\nTest description on the following line. ...', ' ...')
                with self.subTest(printed=printed, same_line=same_line), \
                        mock.patch.object(harness, 'ACCEPTED_UNIT_SKIPS', {self.KEY: self.REVIEW}):
                    results = self.group(text)
                    self.assertEqual((results[self.TARGET][0], harness.exit_code(results)), (harness.PASS, 0))
                    self.assertIn(self.REVIEW, results[self.TARGET][2])

    def test_a_near_miss_class_name_is_still_not_run(self):
        for printed in ('__main__.XExample.test_missing', 'tests.test_sample.ExampleX.test_missing',
                        'tests.Example_.test_missing', '__main__.test_missing', 'test_missing'):
            text = self.VERBOSE.replace('__main__.Example.test_missing', printed)
            with self.subTest(printed=printed), mock.patch.object(harness, 'ACCEPTED_UNIT_SKIPS', {self.KEY: self.REVIEW}):
                self.assertEqual(self.group(text)[self.TARGET][0], harness.NOT_RUN)

    def test_an_entry_cannot_cross_targets_files_methods_or_reasons(self):
        for index in range(len(self.KEY)):
            key = list(self.KEY)
            key[index] += '_other'
            with self.subTest(field=index), mock.patch.object(harness, 'ACCEPTED_UNIT_SKIPS', {tuple(key): self.REVIEW}):
                self.assertEqual(harness.exit_code(self.group(self.VERBOSE)), 2)

    def test_a_missing_or_blank_approval_reason_is_not_accepted(self):
        for empty in ('', '  ', None):
            with self.subTest(rationale=empty), mock.patch.object(harness, 'ACCEPTED_UNIT_SKIPS', {self.KEY: empty}):
                self.assertEqual(harness.exit_code(self.group(self.VERBOSE)), 2)

    def test_a_blank_skip_reason_is_not_read_and_never_accepted(self):
        text = self.VERBOSE.replace("'missing input'", "''")
        with mock.patch.object(harness, 'ACCEPTED_UNIT_SKIPS', {self.KEY[:3] + ('',): self.REVIEW}):
            self.assertEqual(harness.exit_code(self.group(text)), 2)
        self.assertEqual(dict(self.runner.skips), {'reason not read': 1})

    def test_unknown_or_unmatched_evidence_never_uses_an_entry(self):
        samples = [
            'Ran 2 tests in 1s\nOK (skipped=1)\n',
            "setUpClass (__main__.Example) ... skipped 'missing input'\nRan 1 test in 1s\nOK (skipped=1)\n",
            self.VERBOSE.replace('skipped=1', 'skipped=2'),
            self.VERBOSE.split('OK (')[0],
            self.VERBOSE + self.VERBOSE,
            'Ran 0 tests in 1s\nOK\n', 'SKIP: missing program', '***Skipped 0.01 sec', 'NOT RUN',
            '1 skipped', '2 tests did not run', 'skipped=1', 'no tests ran in 0.02s',
        ]
        with mock.patch.object(harness, 'ACCEPTED_UNIT_SKIPS', {self.KEY: self.REVIEW}):
            for sample in samples:
                with self.subTest(sample=sample):
                    self.assertEqual(harness.exit_code(self.group(sample)), 2)

    def test_a_timeout_and_a_failure_take_precedence_over_a_skip(self):
        timeout, failure = ('b.py', None, ''), ('c.py', 1, 'failed')
        for extra, code in [([timeout], 5), ([failure], 1), ([timeout, failure], 1)]:
            with self.subTest(extra=extra):
                self.assertEqual(harness.exit_code(self.group(self.VERBOSE, extra)), code)

    def test_a_skip_stays_in_its_own_group(self):
        other = 'unit:other'
        manifest = {'order': {self.TARGET: 0, other: 1}, 'by_id': {k: {'run': [self.FILE]} for k in (self.TARGET, other)}}
        runner = harness.Runner(manifest, env={}, out=lambda *_: None)
        finished = {(self.TARGET, self.FILE): (0, self.VERBOSE, 1, 2), (other, self.FILE): (0, 'Ran 1 test in 1s\nOK', 1, 2)}
        with mock.patch.object(runner, 'unit_files', return_value=finished):
            results = runner.run_unit([self.TARGET, other])
        self.assertEqual((results[self.TARGET][0], results[other][0]), (harness.NOT_RUN, harness.PASS))

    def test_a_summary_with_skips_but_not_this_policy_is_not_reused_as_a_pass(self):
        self.assertTrue(harness.unverified_skips({'skipped': {'total': 1}}))
        self.assertTrue(harness.unverified_skips({'skipped': {'total': 1}, 'skip_policy': 'old'}))
        self.assertFalse(harness.unverified_skips({'skipped': {'total': 1}, 'skip_policy': harness.AUTHORITY}))
        self.assertFalse(harness.unverified_skips({'targets': []}))
        doc = {'targets': [{'target': self.TARGET, 'result': 'PASS'}], 'skipped': {'total': 1}, 'tested_commit': 'a' * 40,
               'run_id': 'r1', 'ended': '2027-01-02T00:00:00+00:00'}
        for policy, found in (('old', 0), (harness.AUTHORITY, 1)):
            with tempfile.TemporaryDirectory() as tmp, mock.patch.object(harness, 'SUMMARY_DIR', tmp):
                (Path(tmp) / 'last.json').write_text(json.dumps(dict(doc, skip_policy=policy)))
                with self.subTest(policy=policy):
                    self.assertEqual(len(list(harness.target_passes(self.TARGET))), found)


class SkipInputs(unittest.TestCase):
    """Issue 56. An input a unit file's tests skip without is given to the run, or its preflight names it."""
    UNIT = 'unit:sample'

    def env_of(self, path, env=None):
        launch = mock.Mock(return_value=mock.Mock(**{'poll.return_value': 0}))
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(harness, 'local_scratch', return_value=tmp), \
                mock.patch.object(harness.test_slot, 'start_command', launch), \
                mock.patch.object(harness.test_slot, 'stop_command'), mock.patch.dict(os.environ):
            for name in ('DRAWS_PI_BIN', 'GALE_C2DEC', 'GALE_CODEC2_ROOT', 'GALE_M110A_TX_FILE', 'GALE_M110A_RX',
                         'GALE_REHEARSE_CORE', 'GALE_TEST_BUILD', 'M110D_BIN', 'APPC_BIN', 'GALE_APPC_TX', 'GALE_APPC_RX',
                         'GALE_ALE_SCAN', 'LIVE_110A_MODEM', 'LIVE_110A_TXWAV'):
                os.environ.pop(name, None)
            harness.Runner({'by_id': {self.UNIT: {}}}, env=dict(env or {}, GALE_REHEARSE_BUILD=tmp)).unit_files(
                [(self.UNIT, path)])
            return launch.call_args.kwargs['env'], tmp

    def test_a_child_that_exits_0_with_one_unaccepted_skip_is_not_run(self):
        # The child is a real Python process running a real unittest file. Before issue 56 the group was PASS.
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp, 'test_skips_one.py')
            script.write_text('import unittest\n\n\nclass Sample(unittest.TestCase):\n'
                              '    @unittest.skip("missing input")\n    def test_needs_it(self):\n        pass\n\n'
                              '    def test_runs(self):\n        pass\n\n\nif __name__ == "__main__":\n    unittest.main()\n')
            done = subprocess.run([sys.executable, '-I', str(script), '-v'], capture_output=True, text=True, cwd=tmp)
        self.assertEqual(done.returncode, 0)
        manifest = {'order': {self.UNIT: 0}, 'by_id': {self.UNIT: {'run': ['tests/test_skips_one.py'], 'kind': 'unit',
                                                                    'needs': []}}}
        runner = harness.Runner(manifest, env={}, out=lambda *_: None)
        finished = {(self.UNIT, 'tests/test_skips_one.py'): (done.returncode, done.stderr + done.stdout, 1, 2)}
        with mock.patch.object(runner, 'unit_files', return_value=finished):
            results = runner.run_unit([self.UNIT])
        self.assertEqual(results[self.UNIT][0], harness.NOT_RUN)
        self.assertEqual(harness.exit_code(results), 2)

    def test_a_child_that_exits_0_with_no_output_is_not_run(self):
        # A real Python child that exits 0 and prints nothing: it ran no test, so the group cannot pass.
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp, 'test_silent.py')
            script.write_text('raise SystemExit(0)\n')
            for shown in ('', ' \n\t\n'):
                done = subprocess.run([sys.executable, '-I', str(script), '-v'], capture_output=True, text=True, cwd=tmp)
                self.assertEqual((done.returncode, done.stdout + done.stderr), (0, ''))
                manifest = {'order': {self.UNIT: 0}, 'by_id': {self.UNIT: {'run': ['tests/test_silent.py'],
                                                                            'kind': 'unit', 'needs': []}}}
                runner = harness.Runner(manifest, env={}, out=lambda *_: None)
                finished = {(self.UNIT, 'tests/test_silent.py'): (0, shown, 1, 2)}
                with self.subTest(output=shown), mock.patch.object(runner, 'unit_files', return_value=finished):
                    results = runner.run_unit([self.UNIT])
                    self.assertEqual(results[self.UNIT][0], harness.NOT_RUN)
                    self.assertIn('NOT RUN, no output', results[self.UNIT][2])
                    self.assertEqual(harness.exit_code(results), 2)

    def test_the_pi_programs_are_given_and_named_for_the_cut_test(self):
        env, _ = self.env_of('tests/test_unit_cut.py')
        self.assertEqual(env.get('DRAWS_PI_BIN'), str(Path(harness.preflight.ROOT).parent / 'station-core/P/stations/draws-pi/bin'))
        self.assertEqual(self.env_of('tests/test_unit_cut.py', {'DRAWS_PI_BIN': '/other'})[0].get('DRAWS_PI_BIN'), '/other')
        with tempfile.TemporaryDirectory() as pi, mock.patch.dict(os.environ, DRAWS_PI_BIN=pi):
            with self.assertRaisesRegex(harness.preflight.Refusal, 'draws-send'):
                harness.preflight.unit('unit:radio', ['tests/test_unit_cut.py'])
            for name in ('draws-send', 'draws-txwav', 'draws-ptt'):
                Path(pi, name).write_text('')
                Path(pi, name).chmod(0o755)
            wanted = {p.name for _, p, _ in harness.preflight.unit('unit:radio', ['tests/test_unit_cut.py'])}
            self.assertLessEqual({'draws-send', 'draws-txwav', 'draws-ptt'}, wanted)

    def test_the_operator_setup_file_gets_the_rehearsal_core(self):
        env, tmp = self.env_of('tests/test_operator_setup.py')
        self.assertEqual(env.get('GALE_REHEARSE_CORE'), str(Path(tmp, 'appliance-core')))
        with mock.patch.object(harness.preflight, 'binary'):
            programs = harness.preflight.unit('unit:core-services', ['tests/test_operator_setup.py'])
        self.assertTrue(any(exe.name == 'appliance-core' for _, exe, _ in programs))

    def test_the_voice_file_gets_the_modem_backend_and_decoder(self):
        env, tmp = self.env_of('tests/test_gale_voice.py')
        self.assertEqual(env.get('GALE_M110A_TX_FILE'), str(Path(tmp, 'm110a_tx_file')))
        self.assertEqual(env.get('GALE_M110A_RX'), os.path.join(harness.REPO, 'local', 'modem-build', 'bin', 'm110a_rx'))

    def named(self, tier, path, **missing):
        """The program names that the preflight of path names. numpy and scipy are present unless named by missing=."""
        real = harness.preflight.importlib.util.find_spec
        with mock.patch.object(harness.preflight, 'binary'), \
                mock.patch.object(harness.preflight, 'codec2_program', return_value='/codec2'), \
                mock.patch.object(harness.preflight.importlib.util, 'find_spec',
                                  lambda name, *a: None if name in missing.values() else
                                  mock.sentinel.spec if name in ('numpy', 'scipy') else real(name, *a)):
            return {exe.name for _, exe, _ in harness.preflight.unit(tier, [path])}

    def test_the_voice_file_preflight_names_the_modem_programs_numpy_and_scipy(self):
        self.assertLessEqual({'m110a_rx', 'm110a_tx_file'}, self.named('unit:voice', 'tests/test_gale_voice.py'))
        for module in ('numpy', 'scipy'):
            with self.subTest(module=module), \
                    self.assertRaisesRegex(harness.preflight.Refusal, f'{module} missing'):
                self.named('unit:voice', 'tests/test_gale_voice.py', missing=module)

    def test_the_content_serial_file_gets_both_program_folders(self):
        bins = os.path.join(harness.REPO, 'local', 'modem-build', 'bin')
        env, _ = self.env_of('tests/test_content_serial.py')
        self.assertEqual((env.get('M110D_BIN'), env.get('APPC_BIN')), (bins, os.path.join(harness.REPO, 'build')))
        env, _ = self.env_of('tests/test_content_serial.py', {'GALE_TEST_BUILD': '/test-build'})
        self.assertEqual((env.get('M110D_BIN'), env.get('APPC_BIN')), (bins, '/test-build'))
        self.assertLessEqual({'appc_rx', 'appc_tx', 'm110d_rx', 'm110d_tx'},
                             self.named('unit:rx-offline', 'tests/test_content_serial.py'))

    def test_the_gale_tx_file_gets_the_appendix_c_pair(self):
        env, _ = self.env_of('tests/test_gale_tx.py', {'GALE_TEST_BUILD': '/test-build'})
        self.assertEqual((env.get('GALE_APPC_TX'), env.get('GALE_APPC_RX')), ('/test-build/appc_tx', '/test-build/appc_rx'))
        self.assertLessEqual({'appc_rx', 'appc_tx'}, self.named('unit:keying', 'tests/test_gale_tx.py'))

    def test_the_scanner_lag_file_gets_ale_scan(self):
        env, _ = self.env_of('tests/test_scanner_lag.py')
        self.assertEqual(env.get('GALE_ALE_SCAN'), os.path.join(harness.REPO, 'build', 'ale-scan'))
        self.assertIn('ale-scan', self.named('unit:rx', 'tests/test_scanner_lag.py'))

    def test_the_live_110a_file_gets_the_modem_and_the_wave_maker(self):
        bins = os.path.join(harness.REPO, 'local', 'modem-build', 'bin')
        env, _ = self.env_of('tests/test_live_110a.py')
        self.assertEqual((env.get('LIVE_110A_MODEM'), env.get('LIVE_110A_TXWAV')),
                         (os.path.join(bins, 'm110_lan'), os.path.join(bins, 'modem_tx_wav')))
        self.assertLessEqual({'m110_lan', 'modem_tx_wav'}, self.named('unit:modem', 'tests/test_live_110a.py'))

    def test_codec2_is_given_when_it_is_there_and_named_when_it_is_not(self):
        with tempfile.TemporaryDirectory() as bindir:
            for name in ('c2enc', 'c2dec'):
                Path(bindir, name).write_text('')
                Path(bindir, name).chmod(0o755)
            with mock.patch.dict(os.environ, GALE_C2ENC=str(Path(bindir, 'c2enc')), GALE_C2DEC=str(Path(bindir, 'c2dec'))):
                harness.preflight.unit('unit:rx', ['tests/test_gale_rx.py'])
            with mock.patch.dict(os.environ, PATH=bindir):
                os.environ.pop('GALE_CODEC2_ROOT', None)
                env, _ = self.env_of('tests/test_gale_rx.py', {'PATH': bindir})
            self.assertEqual(env.get('GALE_C2DEC'), str(Path(bindir, 'c2dec')))
        with tempfile.TemporaryDirectory() as empty, mock.patch.dict(os.environ, PATH=empty):
            for name in ('GALE_C2ENC', 'GALE_C2DEC', 'GALE_CODEC2_ROOT'):
                os.environ.pop(name, None)
            for path in ('tests/test_gale_rx.py', 'tests/test_gale_voice.py'):
                with self.assertRaisesRegex(harness.preflight.Refusal, 'c2enc not found'):
                    harness.preflight.unit('unit:rx', [path])

    def test_host_programs_of_the_skipped_tests_are_named(self):
        with tempfile.TemporaryDirectory() as empty, mock.patch.dict(os.environ, PATH=empty):
            for path, name in (('tests/test_frames_tap.py', 'node'), ('tests/test_frames_record.py', 'node'),
                               ('tests/test_gps_pps_firmware.py', 'arduino-cli')):
                with self.subTest(path=path), self.assertRaisesRegex(harness.preflight.Refusal, name):
                    harness.preflight.unit('unit:sample', [path])


class ChangeChecks(unittest.TestCase):
    """Issue 58. The owner line check and the layer check run here, with the text of the pull request, because GitHub
    Actions are off. The layer program of these tests is a small real script that refuses a tree holding a file named
    VIOLATION: it tests what this command does with the answer of mARScom-contracts' check_harness.py. The run against
    the real check_harness.py is in the report of the issue, not in this suite."""
    CHECKER = ("import sys\nfrom pathlib import Path\n"
               "bad = sorted(str(p) for p in Path(sys.argv[1]).rglob('VIOLATION'))\n"
               "print('layer violation: ' + bad[0] if bad else 'layers ok')\nsys.exit(1 if bad else 0)\n")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.root = self.tmp / 'root'
        self.pins = make_assembly(self.root, self.CHECKER, {
            'tools/a_step.py': 'STEP', 'tools/a_menu.sh': 'MENU', 'tools/a_page.py': 'PAGE'})
        self.tree, self.source = self.root / 'station', self.root / 'mARScom-harness'
        self.contracts = self.root / 'mARScom-contracts'
        self.lines = []

    def text(self, body):
        path = self.tmp / 'pr.txt'
        path.write_text(body)
        return str(path)

    def check(self, paths, body, command='check-change', drop=False):
        argv = [command] + ([] if drop else ['--pr-text', self.text(body)]) + ['--paths', *paths]
        with mock.patch.object(harness, 'local_scratch', return_value=str(self.tmp)), \
                mock.patch.object(harness, 'assembly', lambda: REAL_ASSEMBLY(str(self.tree))):
            return harness.main(argv, self.lines.append)

    def refuses(self, why, paths=('tools/a_page.py',), body='A change.\n'):
        self.lines.clear()
        self.assertEqual(self.check(list(paths), body), 2)
        self.assertTrue(any(why in line for line in self.lines), self.lines)
        self.assertNotIn('PASS: layer check', self.lines)

    def test_a_step_file_without_the_owner_line_is_refused(self):
        for path in ('tools/a_step.py', 'tools/a_menu.sh'):
            for body in ('A change.\n', 'Owner: agreed by someone\n', 'owner: agreed\n', ''):
                with self.subTest(path=path, body=body):
                    self.lines.clear()
                    self.assertEqual(self.check([path], body), 2)
                    self.assertTrue(any(line.startswith('REFUSED: owner line') for line in self.lines), self.lines)

    def test_a_step_file_with_the_owner_line_passes(self):
        for body in ('Text\nOwner: agreed\nmore\n', 'Owner: agreed\r\n'):
            self.lines.clear()
            self.assertEqual(self.check(['tools/a_step.py'], body), 0, self.lines)
            self.assertIn('PASS: owner line', self.lines)

    def test_a_change_of_other_files_needs_no_owner_line(self):
        self.assertEqual(self.check(['tools/a_page.py', 'tools/other.py'], 'A change.\n'), 0, self.lines)

    def test_a_layer_violation_is_refused_even_with_the_owner_line(self):
        (self.tree / 'VIOLATION').write_text('')
        self.assertEqual(self.check(['tools/a_step.py'], 'Owner: agreed\n'), 2)
        self.assertTrue(any(line.startswith('REFUSED: layer check') for line in self.lines), self.lines)

    def test_a_correct_change_passes_both(self):
        self.assertEqual(self.check(['tools/a_page.py'], 'A change.\n'), 0, self.lines)
        self.assertIn('PASS: owner line', self.lines)
        self.assertIn('PASS: layer check', self.lines)

    def test_gate_stops_before_any_plan_when_a_check_refuses(self):
        with mock.patch.object(harness, 'do_run', return_value=0) as run, \
                mock.patch.object(harness, 'select', return_value=([], [])) as select:
            self.assertEqual(self.check(['tools/a_step.py'], 'A change.\n', command='gate'), 2)
            run.assert_not_called()
            select.assert_not_called()
        self.assertTrue(any(line.startswith('REFUSED: owner line') for line in self.lines), self.lines)

    def test_missing_inputs_refuse_and_never_pass(self):
        (self.contracts / 'check_harness.py').unlink()
        self.refuses('check_harness.py is not there')

    def test_gate_without_the_pr_text_refuses_before_any_plan(self):
        for command in ('check-change', 'gate'):
            with self.subTest(command=command), mock.patch.object(harness, 'do_run', return_value=0) as run, \
                    mock.patch.object(harness, 'select', return_value=([], [])) as select:
                self.lines.clear()
                self.assertEqual(self.check(['tools/a_page.py'], 'A change.\n', command=command, drop=True), 2)
                run.assert_not_called()
                select.assert_not_called()
                self.assertTrue(any('--pr-text FILE required' in line for line in self.lines), self.lines)

    def test_a_tree_missing_one_laid_file_is_refused(self):
        (self.tree / LAID[-1]).unlink()
        self.refuses(f'differ, first {LAID[-1]}')

    def test_a_tree_with_one_changed_laid_file_is_refused(self):
        with open(self.tree / LAID[-1], 'a') as changed:
            changed.write('a line the station tree has and the harness checkout does not\n')
        self.refuses(f'differ, first {LAID[-1]}')

    def test_the_tree_is_compared_with_the_pinned_harness_checkout_not_with_itself(self):
        # The gate runs from the tree, so this harness.py's own place is the tree: a harness file of the pinned
        # checkout that the tree does not carry must still be found.
        with open(self.source / LAID[0], 'a') as changed:
            changed.write('# a line of the pinned harness that the tree does not carry\n')
        write_pins(self.root, {**self.pins, 'mARScom-harness': commit_all(self.source)})
        self.refuses(f'differ, first {LAID[0]}')

    def test_a_dirty_pinned_harness_checkout_is_refused(self):
        # HEAD is the pin, but an edit not committed would be the reference: refused, tracked or untracked.
        for dirty in ('edit', 'new'):
            with self.subTest(dirty=dirty):
                if dirty == 'edit':
                    with open(self.source / LAID[0], 'a') as changed:
                        changed.write('# not committed\n')
                    with open(self.tree / LAID[0], 'a') as changed:   # the tree equals the edited file
                        changed.write('# not committed\n')
                else:
                    subprocess.run(['git', '-C', str(self.source), 'checkout', '-q', '--', LAID[0]], check=True)
                    shutil.copyfile(Path(harness.REPO) / LAID[0], self.tree / LAID[0])
                    (self.source / 'tools' / 'new_file.py').write_text('x')
                self.refuses('uncommitted changes')
                self.assertTrue(any(str(self.source) in line for line in self.lines), self.lines)

    def test_a_dirty_contracts_checkout_is_refused(self):
        for name in ('check_harness.py', 'v1/H.layers.json'):
            with self.subTest(name=name):
                with open(self.contracts / name, 'a') as changed:
                    changed.write(' ')
                self.refuses('uncommitted changes')
                self.assertTrue(any(str(self.contracts) in line for line in self.lines), self.lines)
                subprocess.run(['git', '-C', str(self.contracts), 'checkout', '-q', '--', name], check=True)
        self.assertEqual(self.check(['tools/a_page.py'], 'A change.\n'), 0, self.lines)

    def test_a_harness_checkout_that_is_the_tree_itself_is_refused(self):
        shutil.rmtree(self.source)
        self.source.symlink_to(self.tree, target_is_directory=True)
        write_pins(self.root, {'mARScom-contracts': self.pins['mARScom-contracts'],
                               'mARScom-harness': commit_all(self.tree)})
        self.refuses('cannot be compared with itself')

    def test_a_folder_that_is_not_an_assembly_is_refused(self):
        elsewhere = lay_tree(self.tmp / 'elsewhere')
        with self.assertRaises(harness.UsageError) as got:
            REAL_ASSEMBLY(str(elsewhere))
        self.assertIn('is not ROOT/station of an assembly', str(got.exception))
        (self.root / harness.PINS).unlink()
        self.refuses('is not ROOT/station of an assembly')

    def test_a_checkout_off_its_pin_is_refused(self):
        for name in ('mARScom-contracts', 'mARScom-harness'):
            with self.subTest(name=name):
                write_pins(self.root, {**self.pins, name: '0' * 40})
                self.refuses(f'is not the checkout of {name} that {harness.PINS} pins')
                write_pins(self.root, {key: sha for key, sha in self.pins.items() if key != name})
                self.refuses(f'is not the checkout of {name} that {harness.PINS} pins (no pin)')
                write_pins(self.root, self.pins)

    def test_the_assembly_is_found_from_this_harness_py(self):
        with mock.patch.object(harness, 'REPO', str(self.tree)):
            self.assertEqual(REAL_ASSEMBLY(), (self.tree.resolve(), self.contracts.resolve(), self.source.resolve()))

    def test_the_laid_files_are_what_git_lists_of_the_five_folders(self):
        repo = self.tmp / 'checkout'
        for name in ('tools/a.py', 'docs/b.md', 'src/not_laid.c', 'README.md'):
            (repo / name).parent.mkdir(parents=True, exist_ok=True)
            (repo / name).write_text('x')
        subprocess.run(['git', 'init', '-q', str(repo)], check=True)
        subprocess.run(['git', '-C', str(repo), 'add', '-f', '--', 'tools', 'docs', 'src', 'README.md'], check=True)
        self.assertEqual(REAL_LAID_FILES(repo), ['docs/b.md', 'tools/a.py'])
        subprocess.run(['git', '-C', str(repo), 'rm', '-q', '--cached', 'tools/a.py', 'docs/b.md'], check=True)
        with self.assertRaises(harness.UsageError):
            REAL_LAID_FILES(repo)

    def test_the_layer_check_reads_the_tree_not_the_harness_checkout(self):
        (self.source / 'VIOLATION').write_text('')   # not a laid file: only in the harness checkout
        self.assertEqual(self.check(['tools/a_page.py'], 'A change.\n'), 0, self.lines)
        self.assertIn('PASS: layer check', self.lines)

    def test_a_layer_check_that_does_not_finish_is_refused_without_a_traceback(self):
        real_run, timeout = subprocess.run, subprocess.TimeoutExpired('check_harness.py', 1)

        def run(argv, *args, **kwargs):   # git of assembly() runs; the layer check does not finish
            if str(argv[-1]) == str(self.tree.resolve()):
                raise timeout
            return real_run(argv, *args, **kwargs)
        with mock.patch.object(harness.subprocess, 'run', run):
            self.assertEqual(self.check(['tools/a_page.py'], 'A change.\n'), 2)
        self.assertTrue(any(line.startswith('REFUSED: layer check: check_harness.py did not finish')
                            for line in self.lines), self.lines)
        self.assertNotIn('PASS: layer check', self.lines)


class ParallelUnits(unittest.TestCase):
    def setUp(self):
        self.load = self.enterContext(mock.patch.object(harness.os, 'getloadavg', return_value=(0, 0, 0)))
        self.enterContext(mock.patch.dict(os.environ))
        os.environ.pop('GALE_UNIT_WORKERS', None)
        os.environ.pop('GALE_LOAD_LIMIT', None)

    def test_groups_pass_only_their_own_classes_to_the_same_script(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / 'cases.py'
            script.write_text("import sys\nsys.exit(' '.join(sys.argv[1:]))\n")
            groups = {'one': ['A', 'B'], 'two': ['C']}
            m = {'by_id': {t: {'run': [str(script)], 'classes': classes} for t, classes in groups.items()},
                 'order': {t: i for i, t in enumerate(groups)}}
            results = harness.Runner(m).run_unit(list(groups))
            for t, classes in groups.items():
                self.assertEqual(results[t][2], f"{script} exit 1: {' '.join(classes)}")

    def test_the_chain_units_run_one_after_the_other(self):
        """They share T1's ports; beside each other, one would spend its time limit on the other's lock."""
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp, 'case.py')
            script.write_text("import sys, time\nprint(time.monotonic(), flush=True)\ntime.sleep(1.5)\n"
                              "print(time.monotonic())\n")
            units = ('unit:key-cut', 'unit:stuck-transmitter', 'unit:voice')
            runner = harness.Runner({'by_id': {u: {} for u in units}},
                                    env=dict(os.environ, GALE_UNIT_WORKERS='3', GALE_LOAD_LIMIT='1000'))
            with mock.patch.object(harness, 'chain_env', return_value={}), \
                    mock.patch.object(harness.os, 'cpu_count', return_value=4):
                done = runner.unit_files([(u, str(script)) for u in units])
            first, second, other = ([float(t) for t in done[u, str(script)][1].split()] for u in units)
            self.assertGreaterEqual(second[0], first[1])
            self.assertLess(other[0], first[1])  # a unit without the stand does not wait

    def test_5066_uses_rehearsal_backend_and_keeps_unit_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            runner = harness.Runner({'by_id': {'unit:5066': {}}},
                                    env=dict(GALE_REHEARSE_BUILD=tmp, GALE_UNIT_LOGS=tmp))
            key = ('unit:5066', 'tests/test_s5066_6a.py')
            def launch(*args, env, stderr, **kwargs):
                self.assertEqual(env['GALE_M110A_TX_FILE'], str(Path(tmp, 'm110a_tx_file')))
                stderr.write('backend failed')
                return mock.Mock(**{'poll.return_value': 1})
            with mock.patch.object(harness.test_slot, 'start_command', launch), \
                    mock.patch.object(harness.test_slot, 'stop_command'):
                self.assertEqual(runner.unit_files([key])[key][0], 1)
            log, = Path(tmp).glob('*.stderr.log')
            self.assertEqual(log.read_text(), 'backend failed')

    def test_m110d_stream_gets_the_unit_builds_programs(self):
        built = Path(harness.REPO, 'local/modem-build/bin')
        self.assertLessEqual({('unit:rx-offline', built / name, 'modem') for name in ('m110d_rx', 'm110d_tx')},
                             set(harness.preflight.unit('unit:rx-offline', ['tests/test_m110d_stream.py'])))
        for env, expected in (({}, str(built)), ({'M110D_BIN': '/other'}, '/other')):
            launch = mock.Mock(return_value=mock.Mock(**{'poll.return_value': 0}))
            with tempfile.TemporaryDirectory() as tmp, mock.patch.object(harness, 'local_scratch', return_value=tmp), \
                    mock.patch.object(harness.test_slot, 'start_command', launch), \
                    mock.patch.object(harness.test_slot, 'stop_command'):
                harness.Runner({'by_id': {'unit:rx-offline': {}}}, env=env).unit_files(
                    [('unit:rx-offline', 'tests/test_m110d_stream.py')])
            self.assertEqual(launch.call_args.kwargs['env']['M110D_BIN'], expected)

    CORE_VARS = {'tests/test_core_channels.py': 'GALE_REHEARSE_CORE', 'tests/test_gale_msg.py': 'PNA_CORE_BIN'}

    def test_the_core_files_get_the_core_their_preflight_names(self):
        for path, var in self.CORE_VARS.items():
            self.assertEqual(harness.load()['file_needs'][path], [f'rehearsal:{var}:appliance-core'])
            for env, expected in (({}, None), ({var: '/other/core'}, '/other/core')):
                launch = mock.Mock(return_value=mock.Mock(**{'poll.return_value': 0}))
                with tempfile.TemporaryDirectory() as tmp, mock.patch.object(harness, 'local_scratch', return_value=tmp), \
                        mock.patch.object(harness.test_slot, 'start_command', launch), \
                        mock.patch.object(harness.test_slot, 'stop_command'):
                    harness.Runner({'by_id': {'unit:core-services': {}}},
                                   env=dict(env, GALE_REHEARSE_BUILD=tmp)).unit_files([('unit:core-services', path)])
                    self.assertEqual(launch.call_args.kwargs['env'][var], expected or str(Path(tmp, 'appliance-core')))

    def test_the_core_files_are_built_with_the_rehearsal_core(self):
        core = Path(os.environ.get('GALE_REHEARSE_BUILD') or Path.home() / '.cache/greybeard-ale/rehearse', 'appliance-core')
        for path in self.CORE_VARS:
            with mock.patch.dict(harness.os.environ), mock.patch.object(harness.preflight, 'binary'):
                for var in set(self.CORE_VARS.values()) | {'GALE_REHEARSE_CORE'}:
                    harness.os.environ.pop(var, None)
                programs = harness.preflight.unit('unit:core-services', [path])
            self.assertIn(('unit:core-services', core, 'rehearsal'), programs)

    def test_the_core_files_without_a_core_are_not_run_and_name_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            runner = harness.Runner(harness.load(), env={'GALE_REHEARSE_BUILD': tmp})
            for path in self.CORE_VARS:
                self.assertEqual(runner.missing_needs(path),
                                 [f'appliance-core ({self.CORE_VARS[path]} or the rehearsal build)'])
            core = Path(tmp, 'appliance-core')
            core.write_text('')
            core.chmod(0o755)
            for path in self.CORE_VARS:
                self.assertEqual(runner.missing_needs(path), [])

    def test_reencode_serial_gets_the_unit_builds_programs(self):
        path, modem = 'tests/test_reencode_serial.py', Path(harness.REPO, 'local/modem-build/bin')
        for env, build in (({}, Path(harness.REPO, 'build')), ({'GALE_TEST_BUILD': '/other'}, Path('/other'))):
            programs = {'M110D_RX': modem / 'm110d_rx', 'M110D_TX': modem / 'm110d_tx',
                        'APPC_RX': build / 'appc_rx', 'APPC_TX': build / 'appc_tx'}
            with mock.patch.dict(harness.os.environ, env), mock.patch.object(harness.preflight, 'binary'):
                if not env:
                    harness.os.environ.pop('GALE_TEST_BUILD', None)
                wanted = {p for _, p, _ in harness.preflight.unit('unit:modem', [path])}
            self.assertLessEqual(set(programs.values()), wanted)
            launch = mock.Mock(return_value=mock.Mock(**{'poll.return_value': 0}))
            with tempfile.TemporaryDirectory() as tmp, mock.patch.object(harness, 'local_scratch', return_value=tmp), \
                    mock.patch.object(harness.test_slot, 'start_command', launch), \
                    mock.patch.object(harness.test_slot, 'stop_command'):
                harness.Runner({'by_id': {'unit:modem': {}}}, env=env).unit_files([('unit:modem', path)])
            got = launch.call_args.kwargs['env']
            self.assertEqual({k: got[k] for k in programs}, {k: str(v) for k, v in programs.items()})

    def test_unit_pool_caps_concurrent_processes(self):
        active = peak = 0

        def launch(*args, **kwargs):
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            return mock.Mock(**{'poll.return_value': 0})

        def stop(process):
            nonlocal active
            active -= 1

        with mock.patch.object(harness.test_slot, 'start_command', launch), \
                mock.patch.object(harness.test_slot, 'stop_command', stop):
            for cores, workers, expected in [(8, None, 3), (6, '1', 1), (8, '5', 5), (2, '4', 2)]:
                with self.subTest(cores=cores, workers=workers), mock.patch.object(harness.os, 'cpu_count', return_value=cores):
                    peak = 0
                    env = {} if workers is None else {'GALE_UNIT_WORKERS': workers}
                    runner = harness.Runner({'by_id': {'unit:x': {}}}, env=env)
                    results = runner.unit_files([('unit:x', str(i)) for i in range(7)])
                    self.assertEqual((len(results), peak, active), (7, expected, 0))

    def test_worker_flag_overrides_env_and_invalid_settings_are_refused(self):
        with mock.patch.dict(os.environ, GALE_UNIT_WORKERS='2'):
            self.assertEqual(harness.parse(['gate', '--unit-workers', '1'])[1]['workers'], 1)
            self.assertEqual(harness.parse(['run'])[1]['workers'], 2)
        for value in ('0', '-1', 'bad'):
            with self.assertRaises(harness.UsageError):
                harness.parse(['run', '--unit-workers', value])
        with mock.patch.dict(os.environ, GALE_LOAD_LIMIT='nan'), self.assertRaises(harness.UsageError):
            harness.parse(['gate'])

    def test_load_wait_reaps_active_unit_then_resumes(self):
        for cores, env, limit in [(6, {}, 5), (8, {}, 7), (8, {'GALE_LOAD_LIMIT': '2.5'}, 2.5)]:
            with self.subTest(cores=cores, limit=limit):
                clock = 0
                events, lines = [], []

                def sleep(seconds):
                    nonlocal clock
                    clock += seconds

                def launch(cmd, **kwargs):
                    self.assertEqual(float(kwargs['env']['GALE_LOAD_LIMIT']), limit)
                    events.append(('start', cmd[2], clock))
                    return mock.Mock(**{'poll.return_value': 0})

                def stop(process):
                    events.append(('stop', clock))

                self.load.side_effect = [(limit - 0.1, 0, 0)] + [(limit, 0, 0)] * 61 + [(0, 0, 0)]
                runner = harness.Runner({'by_id': {'unit:x': {}}}, env=env, out=lines.append)
                with tempfile.TemporaryDirectory() as scratch, mock.patch.object(harness, 'local_scratch', return_value=scratch), \
                        mock.patch.object(harness.os, 'cpu_count', return_value=cores), \
                        mock.patch.object(harness.time, 'monotonic', lambda: clock), \
                        mock.patch.object(harness.time, 'sleep', sleep), \
                        mock.patch.object(harness.test_slot, 'start_command', launch), \
                        mock.patch.object(harness.test_slot, 'stop_command', stop):
                    runner.unit_files([('unit:x', 'a'), ('unit:x', 'b')])
                self.assertEqual(events, [('start', 'a', 0), ('stop', 0), ('start', 'b', 61), ('stop', 61)])
                self.assertEqual(lines, [f'waiting: load {limit:.2f} >= {limit:g}'] * 2)

    def test_modem_harness_limits_build_and_serializes_nested_jobs(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(os.environ, HARNESS_UNIT_DIR=tmp, GALE_UNIT_WORKERS='2', GALE_LOAD_LIMIT='5'), \
                mock.patch.object(harness.test_slot, 'slot_path', return_value=Path(tmp) / 'slot.lock'), \
                mock.patch.object(m110_modem.os, 'cpu_count', return_value=8), \
                mock.patch.object(m110_modem.subprocess, 'run') as run, \
                mock.patch.object(m110_modem.subprocess, 'check_output', return_value='Total Tests: 9'), \
                mock.patch.object(m110_modem.subprocess, 'call', return_value=0) as ctest:
            self.assertEqual(m110_modem.main('m75'), 0)
            self.assertIn('-DM110_SERIAL_TESTS=ON', run.call_args_list[0].args[0])
            self.assertEqual(run.call_args.args[0][-2:], ['--parallel', '2'])
            self.assertEqual(ctest.call_args.args[0][-3:], ['-j', '1', '--output-on-failure'])

    def test_target_wall_time_counts_overlap_once(self):
        m = {'by_id': {'unit:x': {'run': ['a', 'b']}}, 'order': {'unit:x': 0}}
        runner = harness.Runner(m)
        completed = {('unit:x', 'a'): (0, 'OK\n', 10, 15), ('unit:x', 'b'): (0, 'OK\n', 11, 14)}
        with mock.patch.object(runner, 'unit_files', return_value=completed):
            self.assertEqual(runner.run_unit(['unit:x']), {'unit:x': (harness.PASS, 5, '')})

    def test_worktree_scratch_keeps_unix_socket_paths_short(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / 'bind.py'
            script.write_text(
                "import os, socket\nfrom pathlib import Path\n"
                "root = Path(os.environ['TMPDIR'])\n"
                "assert root.resolve().parent == Path.cwd() / '.t/tmp'\n"
                "assert os.environ['TMP'] == os.environ['TEMP'] == str(root)\n"
                "with socket.socket(socket.AF_UNIX) as sock:\n"
                "    sock.bind(str(root / ('s' * 70)))\n")
            runner = harness.Runner({"by_id": {"unit": {}}}, env=dict(os.environ, CLAUDE_JOB_DIR="", TMPDIR=tmp))
            key = ('unit', str(script))
            rc, output, _, _ = runner.unit_files([key])[key]
            self.assertEqual(rc, 0, output)

    def test_parallel_units_keep_order_results_notes_and_per_file_scratch(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            files = {}
            for name, source in {
                'pass1': "while not (root / 'pass2.ready').exists(): time.sleep(0.01)",
                'pass2': "while not (root / 'pass1.ready').exists(): time.sleep(0.01)",
                'extra_pass': "time.sleep(0.25)",
                'fail': "sys.exit('failure detail')",
                'timeout': "time.sleep(60)",
            }.items():
                path = directory / (name + '.py')
                path.write_text(
                    "import os, sys, time\nfrom pathlib import Path\n"
                    f"root = Path({tmp!r})\n"
                    f"(root / '{name}.batch').write_text(str(Path(os.environ['HARNESS_UNIT_DIR']).resolve()))\n"
                    f"(root / '{name}.ready').write_text(str(Path(os.environ['TMPDIR']).resolve()))\n"
                    f"{source}\nprint('OK')\n")   # a child that ran prints something: silence is NOT RUN
                files[name] = str(path)
            runs = {'first': [files['pass1'], files['extra_pass']], 'second': [files['pass2'], files['fail']],
                    'third': [files['timeout']]}
            m = {'by_id': {t: {'run': run, 'kind': 'unit', 'needs': []} for t, run in runs.items()},
                 'order': {t: i for i, t in enumerate(runs)}}
            runner = harness.Runner(m, env=dict(os.environ, CLAUDE_JOB_DIR="", TMPDIR=tmp))
            with mock.patch.object(harness, 'UNIT_TIMEOUT', 2), mock.patch.object(harness.os, 'cpu_count', return_value=4):
                results = runner.run_unit(['third', 'second', 'first'])
            self.assertEqual(list(results), list(runs))
            self.assertEqual(results['first'][::2], (harness.PASS, ''))
            self.assertGreaterEqual(results['first'][1], 0.25)
            self.assertEqual(results['second'][::2], (harness.FAIL, f"{files['fail']} exit 1: failure detail"))
            self.assertEqual(results['third'][::2], (harness.HARNESS, f"{files['timeout']} timed out"))
            self.assertGreaterEqual(results['third'][1], 2)
            paths = [Path((directory / f'{name}.ready').read_text()) for name in files]
            self.assertEqual(len(set(paths)), len(files))
            batches = {Path((directory / f'{name}.batch').read_text()) for name in files}
            self.assertEqual(len(batches), 1)
            paths.extend(batches)
            for path in paths:
                self.assertIn(Path(ROOT).resolve(), path.parents)
                self.assertNotIn(directory.resolve(), path.parents)
            self.assertTrue(all(not path.exists() for path in paths))
            self.assertEqual(harness.batches(m, list(reversed(runs))), [('unit', list(runs))])
            m['by_id']['second']['needs'] = ['first']
            self.assertEqual(harness.batches(m, list(runs)), [('unit', ['first']), ('unit', ['second', 'third'])])


class SlotProcesses(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.slot = self.root / '.local/state/greybeard-ale/test-slot.lock'
        self.slot.parent.mkdir(parents=True)
        self.env = dict(os.environ, HOME=tmp.name, GALE_STATION_LOCK=str(self.root / 'station.lock'))
        for field in (harness.test_slot.SLOT_FD, harness.test_slot.STATION_FD):
            self.env.pop(field, None)
        self.cli = [sys.executable, '-I', str(Path(ROOT, 'tools', 'test_slot.py'))]

    def test_remote_host_start_and_setup_report_elapsed_time(self):
        for action, label in [(('up', 'ondemand-1'), 'host start'),
                              (('run', 'ondemand-1', 'bash /scratch/setup.sh'), 'setup and build')]:
            output = []
            runner = harness.RemoteT1({}, out=output.append)
            with mock.patch.object(harness, 'threading') as timer, \
                    mock.patch.object(harness.time, 'monotonic', side_effect=[0, 60, 120]), \
                    mock.patch.object(harness.subprocess, 'run') as compute:
                timer.Event.return_value.wait.side_effect = [False, False, True]
                timer.Thread.side_effect = lambda target, daemon: mock.Mock(start=target)
                runner.compute(*action)
            compute.assert_called_once()
            self.assertEqual(output, [f'remote: waiting for {label} ondemand-1 ({n}s elapsed)'
                                      for n in (60, 120)])

    def test_walk_lock_progress_is_visible_before_child_exit(self):
        output = []
        runner = harness.Runner({}, out=output.append)
        line = 'waiting for the T1 ports lock (60s elapsed)\nwaiting: load 5.10 >= 5'
        child = mock.Mock()
        cmd = ['fake-walk']
        child.communicate.side_effect = [
            subprocess.TimeoutExpired(cmd, 0.2, output=(line + '\n').encode()),
            subprocess.TimeoutExpired(cmd, 0.2, output=(line + '\n').encode()),
            (line, '')]
        with mock.patch.object(harness.test_slot, 'start_command', return_value=child), \
                mock.patch.object(harness.test_slot, 'stop_command'):
            runner.call(cmd)
        self.assertEqual(output, line.splitlines())

    def test_slot_reports_unchanged_holder_every_minute(self):
        slot = harness.test_slot
        now, output = [0], []
        with self.slot.open('a') as lock:
            self.assertTrue(slot.try_lock(lock.fileno()))

            def tick(_):
                now[0] += 60
                if now[0] == 180:
                    lock.close()

            with mock.patch.object(slot, 'slot_path', return_value=self.slot), \
                    mock.patch.object(slot, 'inherited_slot', return_value=None), \
                    mock.patch.object(slot.time, 'monotonic', side_effect=lambda: now[0]), \
                    mock.patch.object(slot.time, 'sleep', side_effect=tick), \
                    slot.acquire('gate', 'test', out=output.append):
                pass
        self.assertEqual(len(output), 3)
        for elapsed, line in zip((0, 60, 120), output):
            self.assertIn('waiting for test slot', line)
            self.assertIn(f'{elapsed}s elapsed', line)

    def launch(self, command):
        p = subprocess.Popen(command, cwd=ROOT, env=self.env, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
        self.addCleanup(p.wait, 5)
        self.addCleanup(p.kill)
        return p

    def wait_for(self, condition):
        until = time.monotonic() + 5
        while not condition():
            if time.monotonic() > until:
                self.fail('condition did not become true in five seconds')
            time.sleep(0.02)

    def acquired(self, path):
        if not path.exists():
            return False
        with path.open() as lock:
            return harness.test_slot.try_lock(lock.fileno())

    def fake_tree(self, fd_var):
        ready = self.root / 'ready'
        source = """
import os, pathlib, signal, subprocess, sys, time
fd = int(os.environ[sys.argv[2]])
signal.signal(signal.SIGTERM, signal.SIG_IGN)
p = subprocess.Popen(['sleep', '60'], pass_fds=(fd,), start_new_session=True)
ready = pathlib.Path(sys.argv[1])
ready.with_suffix('.new').write_text(f'{os.getpid()} {p.pid}')
ready.with_suffix('.new').replace(ready)
time.sleep(60)
"""
        return ready, [sys.executable, '-c', source, str(ready), fd_var]

    def assert_tree_cleaned(self, parent, ready, lock, signum):
        self.wait_for(ready.exists)
        pids = [int(pid) for pid in ready.read_text().split()]
        for pid in pids:
            def cleanup(pid=pid):
                if harness.test_slot.pid_alive(pid):
                    with contextlib.suppress(ProcessLookupError):
                        os.kill(pid, signal.SIGKILL)
            self.addCleanup(cleanup)
        self.assertFalse(self.acquired(lock))
        parent.send_signal(signum)
        parent.wait(5)
        self.wait_for(lambda: self.acquired(lock) and
                      not any(harness.test_slot.pid_alive(pid) for pid in pids))

    def test_fake_gate_releases_slot_on_term_kill_and_interrupt(self):
        ready, command = self.fake_tree(harness.test_slot.SLOT_FD)
        driver = """
import signal, sys
sys.path.insert(0, 'tools')
import harness
signal.signal(signal.SIGTERM, harness.terminate)
signal.signal(signal.SIGINT, harness.terminate)
harness.plan_preflight = lambda *args: None
harness.laid_files = lambda source: LAID
harness.assembly = lambda: tuple(map(__import__('pathlib').Path, ASSEMBLY))
harness.Runner.walk = lambda *args: sys.argv[2:]
harness.RemoteT1.execute = lambda *args: signal.pause()
# --no-reuse: a real gate pass recorded for this tree (a re-gate) must not stand in for the fake walk.
raise SystemExit(harness.main(['gate', *GATE_CHECKS, '--no-reuse', '--paths', 'tools/harness.py', *sys.argv[1].split()]))
""".replace('*GATE_CHECKS', '*' + repr(GATE_CHECKS)).replace('LAID', repr(LAID)).replace('ASSEMBLY', repr(tuple(map(str, ASSEMBLY))))
        for remote in ('', '--remote'):
            for signum in (signal.SIGTERM, signal.SIGKILL, signal.SIGINT):
                with self.subTest(remote=remote, signum=signum):
                    ready.unlink(missing_ok=True)
                    parent = self.launch([sys.executable, '-c', driver, remote, *command])
                    self.assert_tree_cleaned(parent, ready, self.slot, signum)
                    expected = -signum if signum == signal.SIGKILL else 128 + signum
                    self.assertEqual(parent.returncode, expected)

    def test_both_slot_wrappers_release_the_fixture_lock_after_kill(self):
        for args, lock, fd_var in (
            (['run', 'worker', 'fixture'], self.slot, harness.test_slot.SLOT_FD),
            (['station-run', 'fixture'], Path(self.env['GALE_STATION_LOCK']), harness.test_slot.STATION_FD),
        ):
            with self.subTest(command=args[0]):
                ready, command = self.fake_tree(fd_var)
                ready.unlink(missing_ok=True)
                parent = self.launch([*self.cli, *args, *command])
                self.assert_tree_cleaned(parent, ready, lock, signal.SIGKILL)

    def test_a_successful_call_reaps_a_detached_child(self):
        source = """
import subprocess
print(subprocess.Popen(['sleep', '60'], start_new_session=True).pid, flush=True)
"""
        rc, text, _ = harness.Runner(harness.load(), env=self.env).call(
            [sys.executable, '-c', source], timeout=5)
        self.assertEqual(rc, 0, text)
        self.assertFalse(harness.test_slot.pid_alive(int(text)))

    def test_an_adopted_exit_is_reaped_while_the_command_is_still_running(self):
        source = """
from pathlib import Path
import subprocess, sys, time
pid = int(subprocess.check_output(
    [sys.executable, '-c',
     "import subprocess; print(subprocess.Popen(['true'], stdout=subprocess.DEVNULL).pid)"]))
deadline = time.monotonic() + 2
while Path(f'/proc/{pid}').exists() and time.monotonic() < deadline:
    time.sleep(0.01)
assert not Path(f'/proc/{pid}').exists(), pid
"""
        rc, text, _ = harness.Runner(harness.load(), env=self.env).call(
            [sys.executable, '-c', source], timeout=5)
        self.assertEqual(rc, 0, text)

    def test_status_lists_the_orphan_holding_an_inherited_lock_fd(self):
        ready = self.root / 'ready'
        locker = """
import os, pathlib, subprocess, sys
sys.path.insert(0, 'tools')
import test_slot
with test_slot.acquire('worker', 'fixture') as fd:
    child = subprocess.Popen(['sleep', '60'], pass_fds=(fd,))
    path = pathlib.Path(sys.argv[1])
    path.with_suffix('.new').write_text(f'{os.getpid()} {child.pid}')
    path.with_suffix('.new').replace(path)
"""
        driver = """
import subprocess, sys, time
subprocess.run([sys.executable, '-c', *sys.argv[1:]], check=True)
time.sleep(60)
"""
        # Keep a subreaper up while the locker exits so cleanup can reap
        # the deliberate orphan after status sees its inherited lock.
        process = harness.test_slot.start_command([sys.executable, '-c', driver, locker, str(ready)],
                                                  cwd=ROOT, env=self.env)
        self.addCleanup(harness.test_slot.stop_command, process)
        self.wait_for(ready.exists)
        pid, orphan = map(int, ready.read_text().split())
        self.wait_for(lambda: not harness.test_slot.pid_alive(pid))
        # The fixture tests the slot only. Keep status away from the host's systemctl.
        out = subprocess.check_output([*self.cli, 'status'], env=dict(self.env, PATH=str(self.root)), text=True, timeout=5)
        self.assertIn(f'holder pid {pid} is dead; the slot is held by an orphan: {orphan}', out)


if __name__ == '__main__':
    unittest.main()
