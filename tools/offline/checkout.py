# SPDX-License-Identifier: GPL-3.0-or-later
"""Project a single repository's working changes onto a disposable, verified assembly."""
from argparse import Namespace
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import local


def mapped(index, name):
    if not name.startswith('mARScom-') or name not in json.loads((local.HERE.parents[1]/'truth'/'sources.json').read_bytes()):
        raise ValueError('unknown source repository')
    expected = json.loads((local.HERE.parents[1]/'truth'/'review-inputs.json').read_bytes())['receipt']['station-files.txt']
    data = (index/'station-files.txt').read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError('wrong or modified path map')
    routes = {}
    for line in data.decode().splitlines():
        repo, source, target = line.split()
        if 'mARScom-' + repo == name:
            routes.setdefault(source, []).append(target)
    return routes


def project(checkout, output, routes, changes):
    for source in changes:
        path = checkout/source
        if source not in routes:
            raise ValueError(f'unmapped source change {source}, reassemble all affected inputs')
        if path.is_symlink() or path.resolve() != path or (path.exists() and not path.is_file()):
            raise ValueError(f'unsupported source {source}')
        for dest in routes[source]:
            target = output/dest
            if (not target.is_file() or target.is_symlink() or target.resolve() != target
                    or not target.is_relative_to(output)):
                raise ValueError(f'unsafe or absent destination {dest}')
            if path.exists():
                shutil.copy2(path, target)
            else:
                target.unlink()


def check(args):
    if args.scope != 'development' or not args.base or not args.index or not args.output:
        raise ValueError('checkout review needs development scope, --base, --index and --output')
    checkout = Path(local.git(Path.cwd(), 'rev-parse', '--show-toplevel').decode().strip()).resolve()
    root = args.root.resolve()
    dest = args.output.resolve()
    if dest.is_relative_to(checkout) or dest.is_relative_to(root.parent):
        raise ValueError('keep --output outside the input trees')
    source = local.sources(root, 'HEAD')
    pair = json.loads((root.parent/'station-candidate.json').read_bytes())
    if source['station']['changes'] or local.rev(root, 'HEAD') != pair['commit']:
        raise ValueError('need a clean paired station')
    routes = mapped(args.index.resolve(), args.component)
    pin = json.loads((local.HERE.parents[1]/'truth'/'sources.json').read_bytes())[args.component]
    before = local.fingerprint(checkout, args.base)
    if before['base'] != pin or local.rev(checkout, args.base+'^{commit}') != pin:
        raise ValueError('integration base is not the reviewed source pin')
    dest.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest, prefix='checkout-') as tmp:
        workspace = Path(tmp)
        station = workspace/'station'
        local.git(workspace, 'clone', '-q', '--no-checkout', '--no-hardlinks', str(root), 'station')
        local.git(station, 'checkout', '-q', '--detach', pair['commit'])
        (workspace/'station-core').symlink_to(root.parent/'station-core', target_is_directory=True)
        shutil.copy2(root.parent/'station-candidate.json', workspace/'station-candidate.json')
        project(checkout, station, routes, before['changes'])
        if local.fingerprint(checkout, args.base) != before:
            raise ValueError('checkout changed while staging')
        print('Component', args.component, 'base', pin, 'changed', len(before['changes']))
        options = Namespace(**vars(args))
        options.root, options.base, options.output = station, 'HEAD', dest
        options.checkout_input = (checkout, args.base)
        options.origin = dict(component=args.component, source=before,
                              adapter=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                              routes={p: routes[p] for p in before['changes']})
        return local.check(options)
