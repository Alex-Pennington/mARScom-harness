#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Freeze the effective suite (M1.1): assemble it twice from local mirrors with no network, and record what it is.

    freeze.py mirror   INDEX MIRRORS [--pin REPO=SHA]...        the only command that uses the network
    freeze.py assemble INDEX MIRRORS WORK [--pin REPO=SHA]... [--map "OWNER SOURCE TARGET"]...
    freeze.py compare  A.json B.json

INDEX is a checkout of the index (mARScom). assemble runs the index's own prepare-suite.sh, unchanged, in a network
namespace without an interface; github.com addresses are answered from MIRRORS. It writes WORK/manifest.json.
With --pin or --map the pins are not the published ones, so the two receipt steps cannot apply and are left out; the
manifest says so. Nothing here runs a test, reads a station or changes an input.

Exit 0: both assemblies are equal (compare: the manifests are equal). 1: they differ, or the assembly failed.
2: "REFUSED: ...", a missing input."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

GITHUB = 'https://github.com/Alex-Pennington/'
# The bases station-tree.py checks out. A base it names that is missing here fails the assembly, never passes it.
BASES = {'greybeard-ale-public': '76d5c2b940365713f88582571730d332f2f2e8e6',
         'phoenix_nest_mars': 'f1e2d4024907cf46389875acc77d6846b5e70cc2'}
RECEIPT_STEPS = ('python3 -IB "$index/check-candidate.py" .\n', 'python3 -IB "$index/test-candidate.py" .\n')
PLANS = {'list': ['list'],
         **{f'plan {p}': ['plan', '--paths', p] for p in (
             'scripts/station_scan.sh', '.gitignore', 'tools/harness.py', 'apps/gale-web/e2e-roundtrip/voice.spec.ts')},
         'plan t0 t1 choice6 --stations': ['plan', 't0', 't1', 'choice6', '--stations']}


class Refused(Exception):
    pass


def git(repo, *args):
    return subprocess.run(['git', '--no-optional-locks', '-C', str(repo), *args], capture_output=True, text=True,
                          check=True).stdout


def pins_of(index, overrides):
    try:
        pins = dict(line.split() for line in (index/'station-pins.txt').read_text().splitlines())
    except (OSError, ValueError) as exc:
        raise Refused(f'no readable station-pins.txt in {index}') from exc
    for item in overrides:
        repo, _, sha = item.partition('=')
        if len(sha) != 40:
            raise Refused(f'--pin {item}: give REPO=FULL_SHA')
        pins[repo] = sha
    return pins


def has(mirror, sha):
    return subprocess.run(['git', '-C', str(mirror), 'cat-file', '-e', sha + '^{tree}'],
                          capture_output=True).returncode == 0


def mirror(index, mirrors, overrides):
    for repo, sha in {**BASES, **pins_of(index, overrides)}.items():
        dest = mirrors/f'{repo}.git'
        if not dest.is_dir():
            subprocess.run(['git', 'init', '-q', '--bare', str(dest)], check=True)
        if not has(dest, sha):
            subprocess.run(['git', '-C', str(dest), 'fetch', '-q', '--depth=1', f'{GITHUB}{repo}.git', sha], check=True)
        # A clone copies branches only, so each commit gets one.
        git(dest, 'update-ref', f'refs/heads/pin-{sha}', sha)
        print(repo, sha)


def offline(argv, cwd, mirrors=None):
    """Run argv with no network interface. Returns (exit code, output)."""
    env = {k: v for k, v in os.environ.items()
           if not k.lower().endswith('_proxy') and not k.startswith(('GIT_', 'GALE_', 'CI_CORE', 'GH_', 'GITHUB_'))}
    # The computer's own git settings (commit signing, hooks) are not an input.
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1')
    if mirrors:
        env.update(GIT_CONFIG_COUNT='1', GIT_CONFIG_KEY_0=f'url.{mirrors}/.insteadOf', GIT_CONFIG_VALUE_0=GITHUB)
    p = subprocess.run(['unshare', '-rn', *map(str, argv)], cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors='replace')
    return p.returncode, p.stdout


def candidate(index, work, pins, maps):
    """A copy of the index with other pins or map lines, without the receipt steps those make meaningless."""
    copy = work/'index'
    shutil.copytree(index, copy, ignore=shutil.ignore_patterns('.git'))
    (copy/'station-pins.txt').write_text(''.join(f'{r} {s}\n' for r, s in pins.items()))
    with (copy/'station-files.txt').open('a') as f:
        f.writelines(line + '\n' for line in maps)
    script = (copy/'prepare-suite.sh').read_text()
    for step in RECEIPT_STEPS:
        if script.count(step) != 1:
            raise Refused('prepare-suite.sh does not have the known receipt steps')
        script = script.replace(step, '')
    (copy/'prepare-suite.sh').write_text(script)
    return copy


def files(repo, owners):
    out = {}
    for row in git(repo, 'ls-tree', '-r', '-z', 'HEAD').split('\0')[:-1]:
        meta, path = row.split('\t', 1)
        mode, _, blob = meta.split()
        out[path] = [mode, blob, owners.get(path, 'base')]
    return out


def describe(index, root):
    owners = {}
    for line in (index/'station-files.txt').read_text().splitlines():
        owner, source, target = line.split()
        owners[target] = f'{owner} {source}'
    station, core = root/'station', root/'station-core/P'
    core_files = files(core, {})
    for path, row in core_files.items():
        if path.startswith('src/appliance-core/'):
            row[2] = 'assembled by apps'
    plans = {}
    for name, args in PLANS.items():
        rc, text = offline([sys.executable, '-IB', 'tools/harness.py', *args], station)
        plans[name] = {'exit': rc, 'lines': text.replace(str(root), 'ROOT').splitlines()}
    return {'station': {'commit': git(station, 'rev-parse', 'HEAD').strip(),
                        'tree': git(station, 'rev-parse', 'HEAD^{tree}').strip()},
            'core': {'commit': git(core, 'rev-parse', 'HEAD').strip(),
                     'tree': git(core, 'rev-parse', 'HEAD^{tree}').strip()},
            'plans': plans, 'files': {'station': files(station, owners), 'core': core_files}}


def differences(a, b, where=''):
    if isinstance(a, dict) and isinstance(b, dict):
        for key in sorted(a.keys() | b.keys()):
            name = f'{where} {key}'.strip()
            if key not in a:
                yield f'only in the second: {name}'
            elif key not in b:
                yield f'only in the first: {name}'
            else:
                yield from differences(a[key], b[key], name)
    elif a != b:
        text = lambda v: f'{len(v)} lines' if isinstance(v, list) and len(v) > 3 else json.dumps(v)
        yield f'differs: {where}: {text(a)} -> {text(b)}'


def assemble(index, mirrors, work, overrides, maps):
    pins = pins_of(index, overrides)
    for repo, sha in {**BASES, **pins}.items():
        if not has(mirrors/f'{repo}.git', sha):
            raise Refused(f'no local mirror of {repo} {sha}')
    if subprocess.run(['unshare', '-rn', 'true'], capture_output=True).returncode:
        raise Refused('no network namespace here, so an offline assembly cannot be proven')
    try:
        work.mkdir(parents=True)
    except FileExistsError:
        raise Refused(f'{work} exists: give a new directory') from None
    other = bool(overrides or maps)
    source = candidate(index, work, pins, maps) if other else index
    got, seconds = [], []
    for n in (1, 2):
        started = time.monotonic()
        root = work/f'assembly{n}'
        rc, text = offline(['bash', source/'prepare-suite.sh', root, *(mirrors/f'{b}.git' for b in BASES)], work, mirrors)
        (work/f'assembly{n}.log').write_text(text)
        seconds.append(round(time.monotonic() - started, 1))
        if rc:
            print('\n'.join(text.splitlines()[-15:]))
            print(f'FAIL: assembly {n} exit {rc} ({work}/assembly{n}.log)')
            return 1
        got.append(describe(source, root))
    delta = list(differences(*got))
    digest = lambda name: hashlib.sha256((source/name).read_bytes()).hexdigest()
    doc = {'format': 'marscom-freeze-1', 'pins': pins, 'bases': BASES, 'map_added': maps,
           'receipt': 'not checked: other pins than the index' if other else 'matched',
           'inputs': {n: digest(n) for n in ('station-pins.txt', 'station-files.txt', 'station-tree.py')},
           **got[0]}
    (work/'manifest.json').write_text(json.dumps(doc, indent=1, sort_keys=True) + '\n')
    for line in delta:
        print(line)
    count = {k: len(v) for k, v in doc['files'].items()}
    print(f"station {doc['station']['tree']} core {doc['core']['tree']} files {count} receipt {doc['receipt']}")
    print(f"{'FAIL: the two assemblies differ' if delta else 'PASS: two equal offline assemblies'}, {seconds} s")
    return int(bool(delta))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    for name in ('mirror', 'assemble'):
        p = sub.add_parser(name)
        p.add_argument('index', type=Path)
        p.add_argument('mirrors', type=Path)
        if name == 'assemble':
            p.add_argument('work', type=Path)
            p.add_argument('--map', action='append', default=[])
        p.add_argument('--pin', action='append', default=[])
    p = sub.add_parser('compare')
    p.add_argument('a', type=Path)
    p.add_argument('b', type=Path)
    a = ap.parse_args(argv)
    try:
        if a.cmd == 'mirror':
            a.mirrors.mkdir(parents=True, exist_ok=True)
            mirror(a.index.resolve(), a.mirrors.resolve(), a.pin)
            return 0
        if a.cmd == 'assemble':
            return assemble(a.index.resolve(), a.mirrors.resolve(), a.work.resolve(), a.pin, a.map)
        try:
            docs = [json.loads(p.read_text()) for p in (a.a, a.b)]
        except (OSError, ValueError) as exc:
            raise Refused(f'no readable manifest: {exc}') from exc
        delta = list(differences(*docs))
        print('\n'.join(delta) or 'equal')
        return int(bool(delta))
    except Refused as exc:
        print(f'REFUSED: {exc}')
        return 2


if __name__ == '__main__':
    sys.exit(main())
