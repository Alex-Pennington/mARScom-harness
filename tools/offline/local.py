#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Opt-in offline change check for a local assembly. See LOCAL.md."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import local_worker
import verdict


def git(root, *args):
    return subprocess.check_output(['git', '--no-optional-locks', '--no-replace-objects', '-C', root,
                                    '-c', 'core.fsmonitor=false', *args], timeout=30,
                                   stderr=subprocess.PIPE, env=dict(os.environ, GIT_ALLOW_PROTOCOL="file", GIT_NO_LAZY_FETCH="1"))


def rev(root, ref):
    return git(root, 'rev-parse', '--verify', '--end-of-options', ref).decode().strip()


def changes(root, base):
    """The merge base through the real working tree, including both sides of moves."""
    at = git(root, 'merge-base', rev(root, base + '^{commit}'), 'HEAD').decode().strip()
    tracked = git(root, 'diff', '--name-only', '--no-renames', '--no-ext-diff', '-z', at, '--')
    new = git(root, 'ls-files', '--others', '--exclude-standard', '-z')
    return at, sorted({os.fsdecode(p) for p in (tracked + new).split(b'\0') if p})


def fingerprint(root, base):
    at, paths = changes(root, base)
    edits = {}
    for name in paths:
        path = root / name
        if not path.exists() and not path.is_symlink():
            edits[name] = 'deleted'
        elif path.is_symlink():
            edits[name] = ('link', os.readlink(path))
        elif path.is_file():
            with path.open('rb') as f:
                edits[name] = (path.stat().st_mode, hashlib.file_digest(f, 'sha256').hexdigest())
        else:
            raise ValueError(f'cannot fingerprint {name}')
    return dict(base=at, tree=rev(root, 'HEAD^{tree}'), changes=edits)


def sources(root, base):
    core = root.parent / 'station-core/P'
    station = fingerprint(root, base)
    pair = json.loads((root.parent / 'station-candidate.json').read_text())
    if (fingerprint(core, 'HEAD')['changes'] or rev(core, 'HEAD^{tree}') != pair['core_tree']
            or rev(core, 'HEAD') != pair['core_commit'] or rev(core, 'marscom-release') != pair['core_commit']):
        raise ValueError('dirty or mismatched core, restore paired assembly')
    reviewed = json.loads((HERE.parents[1] / 'truth/review-inputs.json').read_bytes())['receipt']
    if any(pair.get(k) != value for k, value in reviewed.items()):
        raise ValueError('unreviewed source pair, rebuild from the offline review index')
    git(root, 'merge-base', '--is-ancestor', pair['commit'], 'HEAD')
    return dict(station=station, core=pair['core_tree'], receipt=verdict.digest(pair),
                python=sys.version, reuse=False)


def prepare(root, source, scope, index):
    sys.path.insert(0, str(root / 'tools'))
    import harness
    m = harness.load()
    changed = list(source['station']['changes'])
    if scope == 'development':
        targets, unknown = harness.select(m, changed)
        patterns = {t['id']: [harness.glob_re(p) for p in harness.target_paths(t)] for t in m['targets']}
        broad = [harness.glob_re(p) for p in m['run_everything']]
        reasons = {path: ('run_everything' if any(p.match(path) for p in broad) else
                          'unmapped, adds both tiers' if path in unknown else
                          [tid for tid, pats in patterns.items() if any(p.match(path) for p in pats)])
                   for path in changed}
    else:
        targets = ['t0', *m['systems']['units'], 't1']
        unknown, reasons = [], {scope: list(targets)}
    if scope == 'simulation':
        import local_extra
        if not index:
            raise ValueError('simulation requires --index pointing at the local index checkout')
        extra, cases = local_extra.hosted(index, m)
        targets += [t for t in cases if t not in targets]
        source['hosted'] = extra
    blocked, work, cases = {}, [], []
    if scope == 't6':
        targets = ['t0', 't1', 't1:station-tables', *harness.expand(m, ['choice6']), 'st:first-send-live']
    for tid in targets:
        target = m['by_id'][tid]
        cases.append(tid)
        cases.extend(local_worker.children(m, tid, root))
        if scope == 't6':
            blocked[tid] = 'Munin and matching table receipts required before any station work'
        elif tid in ('t1', 't1:station-tables'):
            blocked[tid] = 'requires installed station tables, no SSH in an offline run'
        elif target['kind'] in ('station', 'local'):
            blocked[tid] = 'requires operator or station inputs'
        elif target['kind'] == 't1' and tid[3:] not in local_worker.T1_PHASE:
            blocked[tid] = 'no verified offline adapter'
        elif target['kind'] in ('t0', 't1', 'unit') or tid == 't0':
            work.append(tid)
        else:
            raise ValueError('unknown target ' + tid)
    if scope == 'simulation':
        cases.extend(source['hosted']['obligations'])
    source.update(work=work, blocked=blocked, selected=targets, inclusion=reasons, unknown=unknown)
    return verdict.make_plan(scope, source['station']['tree'], source['core'], source, cases)


def offline_env(out):
    allow = {'PATH', 'HOME', 'LANG', 'LC_ALL', 'GALE_LOAD_LIMIT', 'GALE_UNIT_WORKERS',
             'GALE_CHROME', 'PLAYWRIGHT_BROWSERS_PATH', 'GREYBEARD_PI_CLUSTER'}
    env = {k: v for k, v in os.environ.items() if k in allow}
    env.update(GIT_ALLOW_PROTOCOL='file', GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1',
               GIT_TERMINAL_PROMPT='0', MARSCOM_RESULTS='off', XDG_STATE_HOME=str(out / 'state'),
               npm_config_offline='true', PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD='1')
    return env


def save(path, obj):
    temp = path.with_suffix('.part')
    temp.write_text(json.dumps(obj, indent=2, allow_nan=False) + '\n')
    os.replace(temp, path)


def finish(plan, rows, out, code, clean):
    result = verdict.authority.finish_receipts(plan, rows, child_exit=code, cleanup=clean)
    save(out / 'result.json', result)
    print(f"{result['outcome']} ({plan['scope']}, never qualification) {out / 'result.json'}")
    bad = [x for x in result['cases'] if x['outcome'] != 'PASS']
    for item in bad[:5]:
        print(f"{item['outcome']} {item['id']} — {item['reason']} ({item['evidence']})")
    for problem in result['problems'][:3]:
        print(problem)
    if result['exit']:
        print('Inspect the private log and restore missing prerequisites before a new run.')
    return result['exit']


def check(args):
    root = args.root.resolve()
    if args.scope == 'development' and not args.base:
        raise ValueError('development needs --base REF from local integration history')
    base = args.base or 'HEAD'
    source = sources(root, base)
    before = verdict.digest(source)
    if getattr(args, 'origin', None):
        source['origin'] = args.origin
    source['timeout'] = args.timeout
    source['adapters'] = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                          for p in [*HERE.glob('local*.py'), HERE / 'verdict.py', HERE / 'checkout.py', verdict.HARNESS]}
    plan = prepare(root, source, args.scope, args.index)
    out = (args.output or root / 'local' / 'truth').resolve() / plan['run_id']
    out.mkdir(parents=True, mode=0o700)
    save(out / 'inputs.json', source)
    save(out / 'work.json', source['work'])
    save(out / 'expected.json', plan)
    save(out / 'plan.json', plan)
    print(f"Plan {out / 'plan.json'} — {len(plan['cases'])} cases, fresh work only")
    print('Launch:', *source['work'])
    for tid, why in source['blocked'].items():
        print(f'NOT RUN {tid}: {why}')
    if args.preview:
        print('PREVIEW ONLY, no evidence of execution')
        return 0
    rows = [verdict.row(plan, tid, 'NOT RUN', 0, 'inputs.json', reason)
            for tid, reason in source['blocked'].items()]
    code, clean = 0, True
    start = time.monotonic()
    try:
        env = offline_env(out)
        if source['work']:
            try:
                subprocess.run(['unshare', '-rn', 'true'], timeout=10, check=True, env=env)
            except (OSError, subprocess.SubprocessError):
                print('REFUSED: cannot create offline network namespace')
                return finish(plan, rows, out, 2, True)
            command = local_worker.isolated([sys.executable, '-IB', HERE / 'local_worker.py', out])
            code, clean, _ = verdict.bounded(command, root, out / 'gate.log', timeout=args.timeout,
                                             cleanup_timeout=160, env=env)
            stream = out / 'gate.jsonl'
            if stream.exists():
                with stream.open() as records:
                    for line in records:
                        if not line.endswith('\n'):
                            raise ValueError('truncated gate stream')
                        rows.append(json.loads(line))
        if args.scope == 'simulation' and clean and code in (0, 1, 2):
            import local_extra
            extra_rc, clean = local_extra.run(plan, source['hosted'], root, args, out, env, rows, start + args.timeout)
            if extra_rc and code != 1:
                code = extra_rc
        if before != verdict.digest(sources(root, base)):
            raise ValueError('worktree changed during execution')
        if getattr(args, 'checkout_input', None):
            checkout_root, source_base = args.checkout_input
            if (fingerprint(checkout_root, source_base) != args.origin['source'] or
                    rev(checkout_root, source_base + '^{commit}') != args.origin['source']['base']):
                raise ValueError('component checkout changed during execution')
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
        print(f'HARNESS: {exc}', file=sys.stderr)
        code = 5
    return finish(plan, rows, out, code, clean)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path.cwd(), help='assembled station checkout')
    parser.add_argument('--scope', choices=['development', 'regression', 'simulation', 't6'], default='development')
    parser.add_argument('--base', help='local integration ref in the assembled station')
    parser.add_argument('--output', type=Path, help='parent of private run directories')
    parser.add_argument('--preview', action='store_true')
    parser.add_argument('--index', type=Path, help='local mARScom index, for simulation')
    parser.add_argument('--component', help='stage changes from the current repository, e.g. mARScom-station')
    parser.add_argument('--timeout', type=int, default=28800, help='whole run wall limit in seconds')
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error('timeout must be positive')
    os.umask(0o077)
    try:
        if args.component:
            import checkout
            return checkout.check(args)
        return check(args)
    except (OSError, ValueError, KeyError, SyntaxError, ImportError, subprocess.SubprocessError) as exc:
        print(f'REFUSED: check integration base and paired assembly: {exc}', file=sys.stderr)
        return 2
