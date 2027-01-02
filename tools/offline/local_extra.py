# SPDX-License-Identifier: GPL-3.0-or-later
"""The local index matrix additions. Every entry has an obligation, even if unavailable."""
import hashlib
import json
from pathlib import Path
import re
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import local_worker
import verdict


def hosted(index, manifest):
    jobs = (index / 'ci/jobs.json').read_bytes()
    extra, targets = {}, []
    for job in json.loads(jobs):
        for name in job['cases'].split():
            if name in manifest['by_id']:
                if manifest['by_id'][name]['kind'] != 't0':
                    targets.append(name)  # t0 already includes every named T0 check
            else:
                key = 'index/' + job['name'] + '/' + name
                if key in extra:
                    raise ValueError('duplicate index obligation: ' + key)
                extra[key] = int(job['limit']) * 60
    if not extra or not targets:
        raise ValueError('empty index matrix')
    extra.update({'review/syntax': 600, 'review/layers': 1200, 'review/owner': 600})
    return dict(jobs=hashlib.sha256(jobs).hexdigest(), obligations=extra), targets


def commands(name, root, index, out, env):
    """Yield each prerequisite and test in execution order, never run the network setup script."""
    base = root.parent
    contracts, station = base / 'mARScom-contracts', base / 'mARScom-station'
    core = base / 'station-core/P'
    web = base / 'mARScom-web'
    py = [sys.executable, '-IB']
    if name == 'layers':
        yield root, [*py, contracts / 'check_harness.py', root], env
    elif name == 'owner':
        # The same STEP/MENU marking as owner_line.py, with no implied approval.
        yield root, [*py, Path(__file__).resolve(), contracts / 'v1/H.layers.json', out / 'inputs.json'], env
    elif name == 'syntax':
        yield base / 'mARScom-harness', [*py, Path(__file__).resolve()], env
    elif name == 'contracts-gate':
        # The pinned check imports check_layers from its own directory.
        # Match the index command in the worker's clean, offline environment.
        yield base, [sys.executable, '-B', contracts / 'check.py', root, core], env
        yield contracts, [sys.executable, '-B', '-m', 'unittest', '-v', 'test_contracts', 'test_phase2'], env
    elif name == 'station-legs':
        for test in ('standing', 'ale', 'emcon'):
            yield root, [*py, f'tests/test_{test}_leg.py', '-v'], env
    elif name == 'test_harness.py':
        yield root, [*py, 'tests/test_harness.py', '-v'], env
    elif name == 'summary-page-without-cluster':
        yield root, [*py, 'conformance/test_summary_page.py'], {
            k: v for k, v in env.items() if k != 'GREYBEARD_PI_CLUSTER'}
    elif name == 'cluster':
        if env.get('GREYBEARD_PI_CLUSTER'):
            yield env['GREYBEARD_PI_CLUSTER'], ['git', 'rev-parse', '--verify', 'HEAD'], env
    elif name == 'select':
        yield root, [*py, 'tools/harness.py', 'plan', '--paths', 'docs/rx-events.md', 'tools/bigbrain.py',
                     'tools/gale_rx.py', 'tools/modem_verdict.py', 'tools/content_check.py',
                     'conformance/summary_page.py', 'third_party/m110-modem/test/rx/reencode_serial.py'], env
    elif name in ('ctest-station', 'ctest-core'):
        src = root if name == 'ctest-station' else core / 'src/appliance-core'
        target = out / name
        yield root, ['cmake', '-S', src, '-B', target, '-DBUILD_TESTING=ON', '-DCMAKE_BUILD_TYPE=Release'], env
        yield root, ['cmake', '--build', target, '-j4'], env
        yield root, ['ctest', '--test-dir', target, '-j2', '--output-on-failure', '--no-tests=error'], env
    elif name == 'real-decoders':
        work = out / 'decoders'
        yield station, [*py, 'verification/qualify_bigbrain.py', '--modem', base / 'mARScom-modem',
                        '--link', base / 'mARScom-link', '--work', work, '--report', out / 'decoder-report.json'], env
        for test in ('bigbrain', 'content_serial', 'm110d_stream'):
            yield root, [*py, f'tests/test_{test}.py', '-v'], dict(
                env, **dict.fromkeys(('BIGBRAIN_BIN', 'M110D_BIN', 'APPC_BIN'), str(work / 'bin')))
    elif name == 'spec-check' and (web / 'node_modules').is_dir():
        yield web, ['npm', 'run', 'typecheck'], env
        yield web, [*py, index / 'ci/tags.py', web], env
    elif name in ('pair', 'fresh', 'roundtrip-all', 'roundtrip-both-ways'):
        if (web / 'node_modules/.bin/playwright').is_file():
            src = core / 'src/appliance-core'
            build = out / ('browser-' + name)
            yield web, ['npm', 'run', 'build'], env
            yield web, ['cmake', '-S', src, '-B', build, '-DCMAKE_BUILD_TYPE=Release'], env
            yield web, ['cmake', '--build', build, '-j4', '--target', 'appliance-core'], env
            mode = 'roundtrip' if name.startswith('roundtrip-') else name
            grep = ['--grep', 'round trip both ways'] if name == 'roundtrip-both-ways' else []
            yield web, [*py, 'verification/browser.py', build / 'appliance-core',
                        src / 'tests/fixtures/services', mode, *grep], env
    elif name == 't1:full-without-station-tables' and env.get('GALE_CHROME'):
        yield root, [*py, index / 'check-candidate.py', base], env
        yield root, [*py, 'tools/agent_walk.py', 't1', '--skip-station-tables', '--slot', 'gate',
                     '--summary-dir', out / 'full-walk'], dict(env, GALE_NO_TABLE='1')


def run(plan, hosted, root, args, out, env, rows, deadline):
    scratch = out / 'tmp'
    scratch.mkdir()
    env = dict(env, TMPDIR=str(scratch))
    for number, (case, limit) in enumerate(hosted['obligations'].items()):
        name = case.split('/')[-1]
        start = time.monotonic()
        status, reason = 'NOT RUN', {
            'pictures': 'screenshot job is outside the tag-only harness contract',
            'cluster': 'provide a local GREYBEARD_PI_CLUSTER checkout',
        }.get(name, 'missing preloaded inputs or no local adapter')
        log = out / 'inputs.json'
        for n, (cwd, command, child_env) in enumerate(commands(name, root, args.index.resolve(), out, env)):
            left = min(deadline, start + limit) - time.monotonic()
            if left <= 0:
                raise ValueError('local run budget exhausted')
            log = out / f'index-{number}-{n}.log'
            rc, clean, _ = verdict.bounded(local_worker.isolated(command), cwd, log, timeout=left, env=child_env)
            text = log.read_text(errors='replace')
            if not clean or rc in (129, 130, 143):
                rows.append(verdict.row(plan, case, 'HARNESS', time.monotonic() - start, log.name,
                                        'worker stopped or cleanup unconfirmed'))
                return rc or 5, clean
            if name == 'summary-page-without-cluster':
                expected = 'set GREYBEARD_PI_CLUSTER to a greybeard-pi-cluster checkout'
                if rc != 1 or text.strip() != expected:
                    status, reason = 'FAIL', 'expected the precise missing-cluster refusal'
                    break
                status, reason = 'PASS', 'asserted exit 1 and the exact missing-cluster refusal'
            elif name == 'owner' and rc == 2:
                status, reason = 'REFUSED', 'STEP or MENU changed, owner decision required'
                break
            elif rc:
                status, reason = ('HARNESS' if rc == 5 or rc >= 125 else 'FAIL'), f'child exit {rc}'
                break
            elif verdict.authority.unit_skips(text).blocked:
                status, reason = 'NOT RUN', 'nested skip or empty discovery'
                break
            elif name == 't1:full-without-station-tables' and n == 1:
                doc = json.loads((out / 'full-walk/last.json').read_text())
                required = ('inputs', 'build', 'controller stand', 'reply-windows stand',
                            'real-core specs', 'T1 payload modes', 'T1 power primitive',
                            'T1 tuner primitive', 'Appendix A transmit', '110D WID 0 on ITU Poor',
                            '110D channel measurement', 'AQC stand', 'T1 WWV clock')
                status, reason = local_worker.check_walk(doc, required, 'T1')
            elif name in ('pair', 'fresh', 'roundtrip-all', 'roundtrip-both-ways') and n == 3:
                status, reason = 'NOT RUN', 'browser exit lacks a verified per-spec plan'
            elif name in ('ctest-station', 'ctest-core') and n == 2:
                status, reason = 'NOT RUN', 'CTest exit lacks an independent frozen registration list'
            elif name in ('test_harness.py', 'station-legs') or (name in ('contracts-gate', 'real-decoders') and n > 0):
                status, reason = local_worker.check_unit(text, [])
                if status != 'PASS':
                    break
            else:
                status, reason = 'PASS', ''
        rows.append(verdict.row(plan, case, status, time.monotonic() - start, log.name, reason))
    return 0, True


if __name__ == '__main__':
    import subprocess
    if len(sys.argv) == 3:
        modules = json.loads(Path(sys.argv[1]).read_text())['modules']
        paths = json.loads(Path(sys.argv[2]).read_text())['station']['changes']
        marked = [p for p in paths if modules.get(p) in ('STEP', 'MENU')]
        if marked:
            print('Owner decision required', *marked)
        sys.exit(2 if marked else 0)
    for name in subprocess.check_output(['git', 'ls-files', '-z', '*.py', '*.sh']).decode().split('\0')[:-1]:
        if name.endswith('.sh'):
            subprocess.run(['bash', '-n', '--', name], check=True)
        else:
            compile(Path(name).read_bytes(), name, 'exec')
