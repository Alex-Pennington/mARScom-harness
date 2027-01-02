#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Plan comparisons and private offline measurements. No runner, menu or radio calls."""
import argparse
from collections import defaultdict
import json
import re
import uuid
from pathlib import Path
import subprocess
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from shadow_cache import digest, encoded, git, request, snapshot, unique

SCENARIOS = {
    'ignore': ['.gitignore'],
    'scanner': ['scripts/station_scan.sh'],
    'leg': ['tools/ale_leg.py'],
    'voice': ['apps/gale-web/e2e-roundtrip/voice.spec.ts'],
    'harness': ['tools/harness.py'],
    'deleted': ['scripts/station_scan.sh'],
    'renamed': ['scripts/station_scan.sh', 'scripts/scan_replacement.sh'],
    'unknown': ['new/unknown.input'],
    'mixed': ['scripts/station_scan.sh', 'tools/ale_leg.py', 'new/unknown.input'],
    'pins': ['station-pins.txt', 'station-files.txt'],
    'schema': ['docs/core-api.json'],
    'build': ['CMakeLists.txt'],
    'fixture': ['tests/station_fixture.py'],
}


def transitive(graph):
    callers = defaultdict(set)
    for importer, deps in graph.items():
        for dep in deps:
            callers[dep].add(importer)
    result = {}
    for name in graph:
        seen = {name}
        pending = [name]
        while pending:
            for item in callers[pending.pop()] - seen:
                pending.append(item)
                seen.add(item)
        result[name] = sorted(seen - {name})
    return result


def comparison(h, manifest, paths, stations, structural=False):
    """Use the real selector, exclusions and prerequisite expansion on the same manifest."""
    selected, unknown = h.select(manifest, paths, stations)
    manual = 'st:first-send-live'
    old = h.expand(manifest, [name for name in selected if name != manual
                              and (stations or not h.is_station(manifest, name))], stations)
    additions = []
    reasons = []
    if unknown:
        reasons.append('unmapped')
    if structural:
        reasons.append('removed or moved input')
    if any(Path(p).suffix in ('.json', '.proto', '.cmake', '.lock') or
           Path(p).name in ('station-pins.txt', 'station-files.txt', 'station-tree.py',
                            'station-removed.txt', 'CMakeLists.txt', 'Makefile')
           or 'generated' in Path(p).parts for p in paths):
        reasons.append('cross-tree, generated, schema or build input')
    if reasons:
        full = h.expand(manifest, ['t0', 'units', 't1'] + (['choice6'] if stations else []), stations)
        # The mandatory baseline remains intact. Only splice the full plan where the old
        # order is a subsequence. An incompatible partial order needs both plans for review.
        additions = [name for name in full if name not in old]
        proposed = [name for name in old if name not in full] + full
        iterator = iter(proposed)
        if not all(t in iterator for t in old):
            proposed = old
            reasons.append('order conflict: retain both plans')
    else:
        proposed = old
    return dict(paths=paths, stations_preview=stations, baseline=old, proposed=proposed,
                additional_full=full if reasons and proposed == old and additions else [],
                added=additions, reasons=reasons, manual=manual, unmapped=unknown)


def audit(h, station, graph, custom=None, structural=False):
    manifest = h.load()
    tracked = git(station, 'ls-files', '-z').rstrip('\0').split('\0')
    callers = transitive(graph)
    rules = []
    for pattern in manifest['run_everything']:
        matches = sorted(filter(h.glob_re(pattern).match, tracked))
        impact = sorted({user for path in matches for user in callers.get(path, ())})
        rules.append(dict(pattern=pattern, files=matches, importers=impact,
                          disposition='retain full' if matches else 'retain full: no tracked match'))
    scenarios = {'request': custom} if custom else SCENARIOS
    plans = [dict(name=name, **comparison(h, manifest, paths, stations,
                                          structural or name in ('deleted', 'renamed')))
             for name, paths in scenarios.items() for stations in (False, True)]
    return dict(rules=rules, plans=plans, units=manifest['systems']['units'],
                choice6=manifest['systems']['choice6'], policy='no narrowing, baseline authoritative')


def queue(mt, rows, deferred, group, rounds, required, source):
    """A comparison that assumes a changed dependency for every unresolved failure."""
    if group not in ('steps', 'matrix') or type(required) is not int or required < 0:
        raise ValueError('invalid queue or required count')
    if rounds is not None and (type(rounds) is not int or rounds < 1):
        raise ValueError('soak requires a positive finite count of complete rounds')
    gate, later, soak = mt.pick(rows, lambda row: True, deferred)
    matrix, steps, local = mt.runners()

    def owner(key):
        mode, way = key
        if key in local or way == 'self':
            return 'local'
        if mode in matrix:
            return 'matrix'
        return 'steps' if mode in steps else 'no runner'

    available = gate or later
    picks = [key for key in (available or soak) if owner(key) == group]
    result = dict(group=group, gate=gate, later=later, legacy_soak=picks if soak else [],
                  waiting=[(k, owner(k)) for k in available if owner(k) != group],
                  required=required, rounds=rounds, rows=[], setup=False, qualified=False,
                  source=source, status='NO WORK')
    if rounds is None:
        if available or required:
            result.update(status='NOT RUN', rows=picks if available else [])
    elif available or not picks or rounds < required:
        result['status'] = 'REFUSED'
    else:
        result.update(status='SOAK PLANNED', rows=picks)
    return result


def replay(mt, plan, receipt, directory):
    """Cross-check the bounded request against the Station publisher's own summaries."""
    expected = [list(key) for key in plan['rows']]
    if (plan['status'] != 'SOAK PLANNED' or receipt.get('plan') != digest(encoded(plan))
            or set(receipt) != {'plan', 'rounds'} or len(receipt['rounds']) != plan['rounds']):
        raise ValueError('wrong plan or round count')
    seen = set()
    changed = []
    menu = 'mode-matrix' if plan['group'] == 'matrix' else 'steps'
    previous = None
    for i, row in enumerate(receipt['rounds'], 1):
        run = row['run']
        if (type(row['round']) is not int or row['round'] != i or row['preflight'] is not True
                or row['cleanup'] is not True or row['order'] != expected
                or not re.fullmatch('[0-9a-f]{32}', run) or run in seen):
            raise ValueError('missing step, duplicate run, wrong direction/order or unsafe cleanup')
        seen.add(run)
        summary = mt.read_summary(directory / (run + '.json'))
        actual = [key for keys in summary['results'].values() for key in keys]
        if (summary['kind'] != 'soak' or summary['commits'] != [plan['source']['commit']]
                or summary['log'] != f'local/test-menu/{run}-{menu}.log'
                or sorted(actual) != sorted(expected)
                or (previous and mt.instant(summary['start_utc']) < previous)):
            raise ValueError('wrong soak scope, tree, time or coverage')
        previous = mt.instant(summary['end_utc'])
        if summary['changed'] or summary['exit_code']:
            changed.append(dict(round=i, changed=summary['changed'], exit_code=summary['exit_code']))
    return changed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--suite', type=Path, required=True, help='assembled station directory')
    sub = parser.add_subparsers(dest='cmd', required=True)
    for name in ['audit', 'syntax']:
        p = sub.add_parser(name)
        p.add_argument('--cache', type=Path, help='private scratch outside both checkouts')
        p.add_argument('--no-reuse', action='store_true')
        if name == 'audit':
            p.add_argument('--paths', nargs='+')
            p.add_argument('--structural', action='store_true', help='deletion or rename, give both sides')
    p = sub.add_parser('queue')
    p.add_argument('group', choices=('matrix', 'steps'))
    p.add_argument('--soak', type=int, metavar='ROUNDS')
    p.add_argument('--required', type=int, default=0, metavar='ROUNDS')
    p.add_argument('--receipt', type=Path)
    p.add_argument('--request', help='original request ID for receipt verification')
    args = parser.parse_args()
    station = args.suite.resolve()
    core = station.parent / 'station-core/P'
    sys.path.insert(0, str(station / 'tools'))
    source = dict(commit=git(station, 'rev-parse', 'HEAD'),
                  station=git(station, 'rev-parse', 'HEAD^{tree}'), core=git(core, 'rev-parse', 'HEAD^{tree}'))
    rc = 0
    if args.cmd == 'queue':
        import mode_table as mt
        if any(git(p, 'status', '--porcelain') for p in [station, core]):
            raise ValueError('queue needs frozen inputs')
        deferred = json.loads((station / 'docs/mode-table-deferred.json').read_bytes(), object_pairs_hook=unique)
        plan = queue(mt, mt.read(mt.TABLE, check=True), deferred, args.group, args.soak, args.required, source)
        if args.soak is not None:
            if args.receipt and not args.request:
                raise ValueError('supply the original --request for replay')
            plan['request'] = args.request or uuid.uuid4().hex
            if not re.fullmatch('[0-9a-f]{32}', plan['request']):
                raise ValueError('invalid request ID')
        result = dict(plan=plan, plan_id=digest(encoded(plan)))
        rc = 2  # no work or plan alone is never qualification
        if args.receipt:
            receipt = json.loads(args.receipt.read_bytes(), object_pairs_hook=unique)
            result['changed'] = replay(mt, plan, receipt, args.receipt.parent)
            rc = 1 if result['changed'] else 0
    else:
        if args.cache and any(args.cache.resolve().is_relative_to(root) for root in (station, core)):
            raise ValueError('keep shadow cache outside the source trees')
        task = 'imports' if args.cmd == 'audit' else 'syntax'
        value, trace = request(args.cache, task, lambda: snapshot(station, core),
                               reuse=bool(args.cache) and not args.no_reuse)
        result = dict(source=source, receipt=trace)
        if args.cmd == 'audit':
            import harness
            result.update(audit(harness, station, value, args.paths, args.structural))
        else:
            result.update(value)
    print(json.dumps(dict(shadow_only=True, **result), indent=1))
    return rc


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (ValueError, KeyError, TypeError, AttributeError, OSError, ImportError, SyntaxError,
            subprocess.SubprocessError) as exc:
        print('REFUSED:', exc, file=sys.stderr)
        sys.exit(2)
