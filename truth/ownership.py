#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check source ownership and rehearse restoration on disposable local checkouts (#17)."""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from freeze import PLANS

PINS = 'station-pins.txt'
RECEIPT = 'station-candidate.json'
TARGETS = 'tools/harness_targets.json'
MENU = 'scripts/test-menu.sh'
PAIR = [('station', 'commit', 'base'), ('station-core/P', 'core_commit', 'core_base')]


def require(ok, why):
    if not ok:
        raise ValueError(why)


def run(cwd, *args):
    env = dict(PATH=os.defpath, HOME='/nonexistent', LANG='C.UTF-8', GIT_ALLOW_PROTOCOL='file',
               GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull, GIT_OPTIONAL_LOCKS='0',
               MARSCOM_RESULTS='off')
    p = subprocess.run(args, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                       capture_output=True, text=True, timeout=120, check=True)
    return p.stdout


def git(path, *args):
    return run(path, 'git', '--no-replace-objects', '-c', 'core.fsmonitor=false',
               '-c', 'core.filemode=true', '-c', 'core.hooksPath=/dev/null', *args).strip()


def tree(path):
    rows = {}
    for line in git(path, 'ls-tree', '-rz', 'HEAD').rstrip('\0').split('\0'):
        info, name = line.split('\t', 1)
        mode, _, blob = info.split()
        rows[name] = [mode, blob]
    return rows


def check_receipt(index, root):
    for name in (PINS, RECEIPT):
        require((root / name).read_bytes() == (index / name).read_bytes(), 'changed ' + name)
    receipt = json.loads((index / RECEIPT).read_bytes())
    for name in (PINS, 'station-files.txt'):
        require(hashlib.sha256((index / name).read_bytes()).hexdigest() == receipt[name],
                'wrong index digest ' + name)
    for name, commit, _ in PAIR:
        require(git(root/name, 'rev-parse', 'HEAD') == receipt[commit], 'wrong ' + name + ' revision')
        require(not git(root/name, 'status', '--porcelain'), 'dirty ' + name)
    return receipt


def bindings(lines):
    owners = {}
    for line in lines:
        owner, source, dest = line.split()
        require(dest not in owners, 'duplicate owner for ' + dest)
        owners[dest] = ('mARScom-' + owner, source)
    return owners


def overlay(owners, children, effective):
    for target, (repo, name) in owners.items():
        require(name in children[repo] and children[repo][name] == effective.get(target),
                'wrong blob or mode for ' + target)


def alternatives(owners, children, effective):
    """Source aliases at known child roots. A path shipped elsewhere is a distinct role."""
    mapped = set(owners.values())
    copies = []
    for target in sorted(owners):
        if not (target.startswith(('tools/', 'tests/', 'scripts/', 'apps/gale-web/e2e-roundtrip/'))
                or target == 'docs/test-procedure.md'):
            continue
        names = {target, 'operator/'+target, 'harness/'+target, 'integration/'+target,
                 target.removeprefix('apps/gale-web/')}
        for repo, files in children.items():
            for name in sorted(names & files.keys()):
                if (repo, name) not in mapped:
                    copies.append(dict(target=target, repo=repo, source=name,
                                       matches=files[name] == effective[target], mode_blob=files[name]))
    return copies


def manifest_delta(selected, alternate):
    def compare(a, b):
        return dict(omitted=sorted(a.keys() - b.keys()), extra=sorted(b.keys() - a.keys()),
                    changed=sorted(k for k in a.keys() & b.keys() if a[k] != b[k]))
    def targets(m):
        return {t['id']: t for t in m['targets']}
    diff = {'targets': compare(targets(selected), targets(alternate))}
    for name in ('components', 'file_needs', 'systems'):
        diff[name] = compare(selected.get(name, {}), alternate.get(name, {}))
    diff['other_fields'] = sorted(k for k in (selected.keys() | alternate.keys()) - diff.keys()
                                  if selected.get(k) != alternate.get(k))
    return diff


def fingerprint(index, root, files):
    """Use the actual CLI. Plans and tracked discovery must match byte for byte."""
    check_receipt(index, root)
    run(root, sys.executable, '-IB', index / 'check-candidate.py', root)
    result = {}
    for label, command in {**PLANS, 'list --json': ['list', '--json'],
                           'idle coverage': ['plan', '--paths', 'tools/idle_cpu_leg.py']}.items():
        out = run(root/'station', sys.executable, '-IB', 'tools/harness.py', *command)
        result[label] = hashlib.sha256(out.encode()).hexdigest()
    for part, name in [('station', 'station'), ('core', 'station-core/P')]:
        found = tree(root/name)
        require(found == files[part], 'file or mode drift in ' + part)
        result[part] = dict(files=len(found), executable=sum(m == '100755' for m, _ in found.values()))
    m = json.loads((root/'station'/TARGETS).read_bytes())
    result['discovery'] = dict(targets=len(m['targets']), station_steps=len(m['systems']['choice6']),
                               unit_entries=sum(len(t['run']) for t in m['targets'] if t['kind'] == 'unit'),
                               manifest=files['station'][TARGETS][1])
    return result


def rejected(check, reason):
    try:
        check()
    except ValueError as e:
        if str(e) == reason:
            return reason
        raise
    raise ValueError('failed to detect ' + reason)


def rehearse(index, first, second, receipt, pins, files, before):
    """Every write, including the deliberately wrong checkouts, stays inside a new scratch root."""
    caught = {}
    with tempfile.TemporaryDirectory() as folder:
        scratch = Path(folder)
        # check-candidate reads only the child HEADs. The two paired repositories have
        # separate object stores. No checkout or branch change runs on an input.
        for name in pins:
            (scratch / name).symlink_to(first / name, target_is_directory=True)
        for name, key, _ in PAIR:
            git(scratch, 'clone', '-q', '--no-hardlinks', '--no-checkout', str(first/name), name)
            git(scratch/name, 'checkout', '-q', '--detach', receipt[key])
        for name in (PINS, RECEIPT):
            shutil.copy2(first / name, scratch / name)

        def check():
            return check_receipt(index, scratch)
        check()
        for name in (PINS, RECEIPT):
            file = scratch / name
            if name == PINS:
                file.write_bytes(file.read_bytes().replace(pins['mARScom-harness'].encode(), b'0'*40))
            else:
                file.write_text(json.dumps(dict(receipt, core_commit='0'*40)))
            caught[name] = rejected(check, 'changed ' + name)
            shutil.copy2(second / name, file)
            check()

        station = scratch / 'station'
        for target in (MENU, TARGETS):
            file = station / target
            require(not file.is_symlink() and file.is_file(), 'expected a regular file')
            if target == MENU:
                file.chmod(file.stat().st_mode ^ 0o111)
            else:
                # Both copies agree on this pair. Remove one explicit exception
                # from the disposable copy and compare the actual selector.
                altered = json.loads(file.read_bytes())
                altered['no_tests'].remove('tools/idle_cpu_leg.py')
                file.write_text(json.dumps(altered))
                raw = run(station, sys.executable, '-IB', 'tools/harness.py', 'plan',
                          '--paths', 'tools/idle_cpu_leg.py')
                require(hashlib.sha256(raw.encode()).hexdigest() != before['idle coverage'],
                        'missing idle route must change the plan')
                require('unit:' not in raw and 't0' in raw and 't1' in raw,
                        'unexpected fallback for the unmapped idle leg')
            caught[target] = rejected(check, 'dirty station')
            git(station, 'restore', '--source=HEAD', '--worktree', '--', target)
            check()

        for name, key, base in PAIR:
            git(scratch/name, 'checkout', '-q', '--detach', receipt[base])
            caught[name] = rejected(check, 'wrong ' + name + ' revision')
            git(scratch/name, 'checkout', '-q', '--detach', receipt[key])
            check()
        after = fingerprint(index, scratch, files)
        require(after == before, 'commands or discovery changed after rollback')
        return caught, after


def inspect(index, freeze):
    require(not git(index, 'status', '--porcelain', '--untracked-files=no'), 'dirty index inputs')
    baseline = json.loads((freeze / 'manifest.json').read_bytes())
    first, second = freeze / 'assembly1', freeze / 'assembly2'
    receipt = check_receipt(index, first)
    pins = dict(line.split() for line in (index/PINS).read_text().splitlines())
    require(pins == baseline['pins'] and all(re.fullmatch('mARScom-[a-z0-9-]+', n) for n in pins),
            'bad frozen pins')
    files = {part: {name: row[:2] for name, row in entries.items()}
             for part, entries in baseline['files'].items()}
    children = {}
    for name, pin in pins.items():
        for root in (first, second):
            require(git(root/name, 'rev-parse', 'HEAD') == pin and not git(root/name, 'status', '--porcelain'),
                    'dirty or wrong child ' + name)
        children[name] = tree(first / name)
    owners = bindings((index/'station-files.txt').read_text().splitlines())
    overlay(owners, children, files['station'])
    copies = alternatives(owners, children, files['station'])
    # Remove only unmapped alternatives from an in-memory projection. Never retire source files.
    for item in copies:
        del children[item['repo']][item['source']]
    overlay(owners, children, files['station'])
    delta = manifest_delta(*(json.loads((first / repo / TARGETS).read_bytes())
                             for repo in ('mARScom-harness', 'mARScom-station')))
    before = fingerprint(index, first, files)
    require(fingerprint(index, second, files) == before, 'assemblies differ')
    caught, after = rehearse(index, first, second, receipt, pins, files, before)
    return dict(index=git(index, 'rev-parse', 'HEAD'), pins=pins, owners=owners, copies=copies,
                owner_counts=Counter(repo for repo, source in owners.values()), manifest_delta=delta,
                before=before, after=after, rejected=caught, rollback='verified',
                retirement='NOT RUN', reason='Cross-repository integration and owner review outstanding')


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('index', type=Path)
    ap.add_argument('freeze', type=Path)
    args = ap.parse_args()
    try:
        report = inspect(args.index.resolve(), args.freeze.resolve())
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        print('REFUSED:', exc, file=sys.stderr)
        sys.exit(2)
    print(json.dumps(report, indent=1))
    sys.exit(2)  # the offline rehearsal does not authorize retiring any source
