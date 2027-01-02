# SPDX-License-Identifier: GPL-3.0-or-later
"""Reconcile the cross-repository candidate list with the separately executed panel."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools/offline'))
import verdict


def reason(name, info, installed):
    repo, path = name.split('/', 1)
    if repo in ('mARScom-web', 'mARScom-web-ARS'):
        return 'Web outside this activation panel'
    if name.startswith('mARScom/history/'):
        return 'historical phase, retain as independent evidence'
    if repo == 'mARScom' or path.endswith('.spec.ts'):
        return 'manual or missing browser route, requires review'
    if path in installed and info['installed'] is None:
        return 'alternative copy, other owner supplies this station path'
    if path.startswith('integration/scripts/') or 'ale_key_timing' in path or 'test-menu' in path:
        return 'installer, VM, physical measurement or menu, no cloud launch'
    if repo == 'mARScom-modem':
        return 'requires reviewed native build and matching fixtures'
    if info['installed'] and info['targets']:
        return 'source bytes differ from deployed selection'
    if not info['cases']:
        return 'entry point or helper requires review'
    return 'no verified receipt in the frozen panel'


def reconcile(catalog, panel, plan, results, installed):
    if catalog.get('format') != 'marscom-catalog-1' or catalog['unreadable']:
        raise ValueError('incomplete inventory')
    if catalog['repos'] != json.loads((HERE/'sources.json').read_text()):
        raise ValueError('wrong source set')
    if plan['scope'] != 'offline-activation' or plan['suite'] != panel['revisions']['station'] \
            or plan['core'] != panel['revisions']['station-core/P']:
        raise ValueError('wrong pair or scope')
    if not catalog['never_started'] or not results['cleanup'] or results['qualified'] is not False:
        raise ValueError('empty catalog, cleanup unconfirmed or invalid qualification')
    checked = verdict.authority.read_receipts(plan, results)
    by_id = {row['id']: row['outcome'] for row in checked['cases']}
    by_name = {f"{row['repo']}/{row['path']}": row for row in catalog['files']}
    items = {}
    for name in catalog['never_started']:
        if name in items:
            raise ValueError('duplicate candidate')
        if name in panel['cases']:
            cases = [by_id[f'{name}::{test}'] for test in panel['cases'][name]]
            status = checked['groups'][name]
            items[name] = dict(outcome=status, reason='frozen panel', counts=Counter(cases))
        else:
            items[name] = dict(outcome='NOT RUN', reason=reason(name, by_name[name], installed))
    return dict(files=items, by_reason=Counter(row['reason'] for row in items.values()),
                by_status=Counter(row['outcome'] for row in items.values()), qualified=False,
                panel_exit=checked['exit'],
                exit=verdict.authority.proof_exit(checked, complete=all(k in panel['cases'] for k in items)))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    for name in ('baseline', 'activation'):
        ap.add_argument(name, type=Path)
    args = ap.parse_args()
    def read(path):
        return json.loads(path.read_bytes())
    catalog = read(args.baseline/'review/catalog.json')
    manifest = read(args.baseline/'double/manifest.json')
    result = reconcile(catalog, read(HERE/'activation.json'), read(args.activation/'plan.json'),
                       read(args.activation/'result.json'), manifest['files']['station'])
    print(json.dumps(result, indent=1))
    return result['exit']


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print('REFUSED:', exc, file=sys.stderr)
        sys.exit(2)
