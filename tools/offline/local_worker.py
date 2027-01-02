# SPDX-License-Identifier: GPL-3.0-or-later
"""Observe the installed Runner's actual unit outputs and walk summaries in a private worker."""
import json
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from verdict import authority, row

T1_PHASE = {
    'appa-tx': 'Appendix A transmit', 'wid0-poor': '110D WID 0 on ITU Poor',
    '110d-channel': '110D channel measurement', '110d-full': '110D channel measurement',
    'power': 'T1 power primitive', 'tuner': 'T1 tuner primitive', 'pair': 'playwright',
    'real-core': 'real-core specs', 'stand': 'controller stand', 'aqc': 'AQC stand',
    'groundzero': 'Ground Zero', 'payload-modes': 'T1 payload modes', 'wwv-clock': 'T1 WWV clock',
    'standing-routing': 'reply-windows stand', 'emcon': 'controller stand',
    'frontend': 'controller stand', 'lqa': 'controller stand', 'idle-cpu': 'T1 idle CPU notice',
}


def isolated(command):
    """Never fall back to the host network, even for a newly added test."""
    return ['unshare', '-rn', 'sh', '-c',
            'if command -v ip >/dev/null; then ip link set lo up >/dev/null 2>&1 || :; fi; '
            'exec "$@"', 'offline', *command]


def methods(path, classes):
    return authority.unit_inventory(path, classes)[1]


def children(manifest, tid, root):
    target = manifest['by_id'][tid]
    if target['kind'] == 'unit':
        for path in target['run']:
            case = f'{tid}/{path}'
            yield case
            for name in methods(root / path, target.get('classes')):
                yield case + '::' + name
    elif tid == 't0':
        for target in manifest['targets']:
            if target['kind'] == 't0':
                yield 't0/' + target['run']


# The worker transports observations. Only the candidate harness classifies them.
check_unit = authority.check_unit
check_walk = authority.check_walk


def worker(out):
    import harness
    import agent_walk

    root = Path.cwd()
    plan = json.loads((out / 'plan.json').read_text())
    authority.check_plan(plan)
    targets = json.loads((out / 'work.json').read_text())
    manifest = harness.load()
    if not targets or any(t in ('t1', 't1:station-tables') or
                          manifest['by_id'][t]['kind'] not in ('unit', 't0', 't1', 'tier')
                          for t in targets):
        return 2
    scratch = harness.local_scratch(os.environ)
    os.environ.update(dict.fromkeys(('TMPDIR', 'TMP', 'TEMP'), scratch))
    tempfile.tempdir = scratch

    def record(case, status, seconds, log, reason):
        item = row(plan, case, status, seconds or 0, str(log.relative_to(out)), reason or status)
        with (out / 'gate.jsonl').open('a') as fp:
            fp.write(json.dumps(item) + '\n')

    class Observed(harness.Runner):
        serial = 0

        # Retain the frozen installation's child processes and prerequisites.
        # Use the candidate harness for the group even on pre-56 assemblies.
        run_unit = authority.Runner.run_unit

        def unit_files(self, files):
            self.completed = super().unit_files(files)
            return self.completed

        def count_skips(self, text, target, path):
            skips = authority.Runner.count_skips(self, text, target, path)
            rc, _, start, end = self.completed[target, path]
            case = f'{target}/{path}'
            self.serial += 1
            log = out / f'unit-{self.serial}.log'
            log.write_text(text)
            names = [c[len(case) + 2:] for c in plan['cases'] if c.startswith(case + '::')]
            status, reason, methods = authority.unit_observations(target, path, rc, text, names, skips)
            self.files.setdefault(target, []).append((status, reason))
            record(case, status, end - start, log, reason)
            for name, outcome, event in methods:
                record(case + '::' + name, outcome, 0, log, event)
            return skips

        def run_batch(self, kind, tids):
            # An unclassified harness fault is not evidence of a transient.
            if set(tids) & self.started:
                return {t: ('HARNESS', 0, 'no automatic retry') for t in tids}
            self.started.update(tids)
            self.files = {}
            self.current = tids
            self.walk_result = None
            got = super().run_batch(kind, tids)
            for target in got:
                for status, reason in self.files.get(target, ()):
                    got[target] = authority.merge_observation(got[target], status, reason)
                log = out / 'gate.log'
                if self.walk_result:
                    check, note, log = self.walk_result
                    got[target] = authority.merge_observation(got[target], check, note)
                status, seconds, reason = got[target]
                if reason and log == out / 'gate.log':
                    reason = 'see gate.log for runner diagnostics'
                record(target, status, seconds, log, reason)
            return got

        def call(self, cmd, **kwargs):
            self.serial += 1
            folder = out / f'walk-{self.serial}'
            folder.mkdir()
            log = folder / 'last.json'
            harness.T0_ONLY_SUMMARY = str(log)
            rc, text, seconds = super().call([*cmd, '--summary-dir', str(folder)], **kwargs)
            output = folder / 'walk.log'
            output.write_text(text)
            if rc:
                self.walk_result = harness.rc_result(rc), f'walk exit {rc}', output
            else:
                doc = json.loads(log.read_text())
                if self.current[0].startswith('t0'):
                    full = self.current == ['t0']
                    required = agent_walk.t0_ids() if full else agent_walk.t0_only(
                        [manifest['by_id'][t]['run'] for t in self.current])
                    for phase in doc['phases']:
                        for st in phase['steps']:
                            key = st['case'] = agent_walk.t0_check_id(st['label'])
                            if full and key in required:
                                record('t0/' + key, {'pass': 'PASS', 'fail': 'FAIL'}.get(st['result'], 'NOT RUN'),
                                       st['seconds'], log, st['result'])
                    check = check_walk(doc, required, 'T0')
                else:
                    name = self.current[0].split(':', 1)[1]
                    phases = [T1_PHASE[name]]
                    if name not in ('power', 'tuner'):
                        phases.append('inputs')
                        if name not in ('appa-tx', 'wid0-poor', '110d-channel', '110d-full'):
                            phases.append('build')
                    check = check_walk(doc, phases, 'T1')
                self.walk_result = *check, log
            return rc, text, seconds

    harness.SUMMARY_DIR = str(out / 'harness')
    runner = Observed(manifest, 'worker')
    runner.unit_root = root
    runner.unit_summary = out / 'harness'
    runner.started = set()
    return harness.do_run(manifest, targets, targets, 'worker', print, runner=runner, reuse=False,
                          no_table=True, workers=harness.unit_workers(os.environ.get('GALE_UNIT_WORKERS', 3)))


if __name__ == '__main__':
    sys.path.insert(0, str(Path.cwd() / 'tools'))
    try:
        sys.exit(worker(Path(sys.argv[1])))
    except (ValueError, KeyError, TypeError, OSError, ImportError) as exc:
        print(f'HARNESS: {exc}')
        sys.exit(5)
