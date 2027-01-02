# SPDX-License-Identifier: GPL-3.0-or-later
"""Verify the reviewed index in a new, offline checkout. Never update a release."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent


def require(value, reason):
    if not value:
        raise ValueError(reason)


def git(path, *args):
    env = dict(PATH=os.defpath, HOME='/nonexistent', GIT_ALLOW_PROTOCOL='file', GIT_CONFIG_NOSYSTEM='1',
               GIT_CONFIG_GLOBAL=os.devnull, GIT_NO_REPLACE_OBJECTS='1', GIT_NO_LAZY_FETCH='1')
    return subprocess.check_output(['git', '-C', path, '-c', 'user.name=Review',
                                    '-c', 'user.email=review@localhost', *args],
                                   text=True, env=env, timeout=90).strip()


def prepare(src, mirrors, out):
    pins = json.loads((HERE/'sources.json').read_bytes())
    spec = json.loads((HERE/'review-inputs.json').read_bytes())
    for name, sha in pins.items():
        require(git(src/name, 'rev-parse', 'HEAD') == sha and not git(src/name, 'status', '--porcelain'),
                'wrong or dirty checkout ' + name)
    require(not out.exists(), 'need a new directory')
    git(src, 'clone', '-q', '--no-hardlinks', '--no-checkout', str(src/'mARScom'), str(out))
    git(out, 'checkout', '-q', '--detach', pins['mARScom'])
    git(out, 'remote', 'remove', 'origin')
    children = dict(row.split() for row in (out/'station-pins.txt').read_text().splitlines())
    require(children and all(pins.get(n) == sha for n, sha in children.items()), 'wrong checkout for index')
    require(json.loads((out/'station-candidate.json').read_bytes()) == spec['receipt'], 'wrong receipt')
    for name in ('station-pins.txt', 'station-files.txt', 'station-removed.txt'):
        expected = spec['removed_sha256'] if name == 'station-removed.txt' else spec['receipt'][name]
        require(hashlib.sha256((out/name).read_bytes()).hexdigest() == expected, 'changed ' + name)
    print('Review workspace', git(out, 'rev-parse', 'HEAD'))


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('src', type=Path)
    ap.add_argument('mirrors', type=Path)
    ap.add_argument('out', type=Path)
    args = ap.parse_args()
    try:
        prepare(args.src.resolve(), args.mirrors.resolve(), args.out.resolve())
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        sys.exit('REFUSED: ' + str(exc))
