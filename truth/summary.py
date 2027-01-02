#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Summarize two existing, complete offline activation panels. No commands are run."""
import argparse
from collections import Counter
import csv
from hashlib import sha256
import json
from math import fsum, isfinite
from pathlib import Path
import re
from statistics import median
import sys

COMPONENTS = {f'mARScom-{name}': name for name in
              ('apps', 'network', 'audit', 'contracts', 'directory', 'harness', 'log', 'HMI')}
COMPONENTS.update(station='station', P='core', bP='core', bN='network', verification='apps')
SCENARIOS = ('docs', 'scanner', 'ui', 'shared', 'new', 'mixed')
STATUS = ('PASS', 'FAIL', 'NOT RUN', 'HARNESS')
BASE_FIELDS = ('scope', 'format', 'authority', 'core', 'suite', 'inputs', 'run_id', 'plan_id')


def require(test):
    if not test:
        raise ValueError('incomplete or inconsistent evidence')


def fingerprint(data):
    return sha256(json.dumps(data, separators=(',', ':'), sort_keys=True).encode()).hexdigest()


def hexid(value, size=64):
    require(re.fullmatch(f'[a-f0-9]{{{size}}}', value))
    return value


def duration(value):
    require(type(value) in (int, float) and isfinite(value) and value >= 0)
    return value


def planner(base):
    manifest = json.loads((base / 'double/manifest.json').read_text())
    runs = json.loads((base / 'timing.json').read_text())
    require(manifest['format'] == 'marscom-freeze-1' and manifest['receipt'] == 'matched')
    require(set(runs) == set(SCENARIOS))
    stats = {}
    for name in SCENARIOS:
        rows = runs[name]['observations']
        require([r['stage'] for r in rows] == ['first', 'repeat'] * 3)
        require(len({(r['output'], r['lines']) for r in rows}) == 1)
        require(type(rows[0]['lines']) == int and rows[0]['lines'] >= 0)
        seconds = [duration(r['seconds']) for r in rows]
        medians = dict(first=median(seconds[::2]), repeat=median(seconds[1::2]))
        require(medians == runs[name]['median'])
        stats[name] = dict(first_repeat_s=list(zip(seconds[::2], seconds[1::2])),
                           median_s=medians, lines=rows[0]['lines'],
                           output_sha256=hexid(rows[0]['output']),
                           input_list_sha256=fingerprint(runs[name]['paths']))
    return dict(suite=hexid(manifest['station']['commit'], 40),
                core=hexid(manifest['core']['commit'], 40),
                harness=hexid(manifest['pins']['mARScom-harness'], 40),
                freeze_inputs_sha256=fingerprint(manifest['inputs']),
                planner_only=stats)


def classify(row):
    argv = row['argv']
    command = Path(argv[0]).name
    here = Path(row['cwd']).name
    if command == 'git':
        require(argv[1] in ('clone', 'checkout'))
        return 'setup', argv[1], COMPONENTS[Path(argv[-1]).name if argv[1]=='clone' else here]
    if command in ('cmake', 'make'):
        build = Path(argv[argv.index('-B' if command == 'cmake' else '-C')+1]).name
        require(build in ('bP', 'bN'))
        return 'build', command, COMPONENTS[build]
    if command == 'node':
        kind = 'tap'
    elif argv[1:2] == ['-IB']:
        kind = {'activate_unit.py': 'unittest', 'workflows.py': 'workflow'}[Path(argv[2]).name]
    else:
        require(here in ('bP', 'bN') and command.startswith('test_'))
        kind = 'native'
    return 'execution', kind, COMPONENTS[here]


def panel(folder, number, cases, commands):
    def read(name):
        return json.loads((folder / (name + '.json')).read_text())
    plan, result, binary, history = map(read, ('plan', 'result', 'binary', 'commands'))
    receipts = [json.loads(x) for x in (folder / 'receipts.jsonl').read_text().splitlines()]
    require(result['format'] == 'marscom-local-2' and result['scope'] == 'offline-activation')
    require(plan['plan_id'] == fingerprint({k:v for k,v in plan.items() if k != 'plan_id'}))
    require(result['digest'] == fingerprint({k:v for k,v in result.items() if k != 'digest'}))
    require(result['observations_sha256'] == fingerprint(receipts))
    require(all(r[key] == plan[key] for r in [result, *receipts] for key in BASE_FIELDS))
    require(binary['commit'] == plan['core'])
    require(sorted(result['cases'], key=lambda r:r['id']) == sorted(receipts, key=lambda r:r['id']))
    require(len(plan['cases']) == len(set(plan['cases'])) == len(receipts) == 557)
    require(sorted(plan['cases']) == sorted(r['id'] for r in receipts))
    require(all(type(result[key]) == int for key in ('exit', 'child_exit')))
    require(all(type(result[key]) == bool for key in ('cleanup', 'qualified')))
    require(result['outcome'] in STATUS)
    revisions, lookup, linked, jobs = {}, {}, set(), set()
    records = []
    for i, item in enumerate(history):
        require(item['log'] == f'{i:03}.log' and type(item['rc']) == int and type(item['cleanup']) == bool)
        phase, kind, owner = classify(item)
        if kind == 'checkout':
            require(owner not in revisions)
            revisions[owner] = hexid(item['argv'][-1], 40)
        if kind == 'make':
            jobs.add(int(item['argv'][item['argv'].index('-j')+1]))
        row = dict(run=number, command=i, phase=phase, owner=owner, kind=kind,
                   seconds=duration(item['seconds']), rc=item['rc'], cleanup=item['cleanup'])
        records.append(row)
        lookup[item['log']] = row
    require(len(revisions)==10 and len(jobs)==1 and 1 <= min(jobs) <= 16)
    require(revisions['station']==plan['suite'] and revisions['core']==plan['core'])
    require(Counter(r['phase'] for r in records)==dict(setup=20, build=4, execution=76))
    commands.extend(records)
    for receipt in sorted(receipts, key=lambda x:x['id']):
        owner = COMPONENTS[receipt['id'].split('/',1)[0]]
        outcome = receipt['outcome']
        require(outcome in STATUS and receipt['attempt']==1 and type(receipt['attempt'])==int)
        seconds = duration(receipt['seconds'])
        if receipt['evidence'] == 'plan.json':
            require(outcome == 'NOT RUN' and seconds == 0)
            cmd, method, seconds = None, 'unstarted', None
        else:
            record = lookup[receipt['evidence']]
            require(record['phase']=='execution' and record['owner']==owner)
            cmd = record['command']
            linked.add(cmd)
            if record['kind']=='tap':
                require(seconds == 0)
                method, seconds = 'command_only', None
            elif record['kind']=='unittest':
                method = 'test'
            else:
                require(seconds == record['seconds'])
                method = 'command'
        cases.append(dict(run=number, case_sha256=sha256(receipt['id'].encode()).hexdigest(),
                          owner=owner, attempt=1, outcome=outcome, seconds=seconds,
                          timing=method, command=cmd))
    require(linked == {r['command'] for r in records if r['phase']=='execution'})
    def total(rows):
        return round(fsum(row['seconds'] for row in rows), 6)
    owners = {}
    for owner in sorted(revisions):
        rows = [r for r in records if r['owner']==owner]
        owners[owner] = dict(commands=len(rows), total_s=total(rows),
                             execution_s=total(r for r in rows if r['phase']=='execution'),
                             outcomes=Counter(r['outcome'] for r in cases if r['run']==number and r['owner']==owner))
    phase_s = dict(assembly=None, build=None, queue=None, setup=None, execution=None,
                   cleanup=None, retry=None, wall=None)
    for phase in ('setup', 'build', 'execution'):
        phase_s[phase] = total(r for r in records if r['phase']==phase)
    top = [dict(command=r['command'], owner=r['owner'], kind=r['kind'], seconds=round(r['seconds'],6))
           for r in sorted(records, key=lambda x:-x['seconds'])[:5]]
    return dict(run=number, run_id=hexid(plan['run_id'],32), plan_id=hexid(plan['plan_id']),
                authority=hexid(plan['authority']), inputs=hexid(plan['inputs']),
                revisions=revisions, binary_sha256=hexid(binary['sha256']), jobs=min(jobs),
                result_sha256=hexid(result['digest']), receipts_sha256=hexid(result['observations_sha256']),
                case_set_sha256=fingerprint(sorted(plan['cases'])), command_summary_sha256=fingerprint(records),
                outcome=result['outcome'], exit=result['exit'], child_exit=result['child_exit'],
                cleanup=result['cleanup'], qualified=result['qualified'],
                outcomes=Counter(r['outcome'] for r in receipts), retries_observed=0,
                commands=len(records), command_sum_s=total(records), phase_s=phase_s,
                slowest=top, by_component=owners)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('base','first','second','output'):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    cases, commands = [], []
    base = planner(args.base)
    panels = [panel(path, i, cases, commands) for i,path in enumerate((args.first,args.second),1)]
    left, right = panels
    require(left['run_id'] != right['run_id'])
    same = {k:left[k]==right[k] for k in ('inputs','revisions','authority','binary_sha256','case_set_sha256','jobs')}
    matches = [dict(suite=p['revisions']['station']==base['suite'], core=p['revisions']['core']==base['core'],
                    harness=p['revisions']['harness']==base['harness']) for p in panels]
    summary = dict(baseline=base, activation=panels, same_between_panels=same,
                   matches_baseline=matches, interpretation=[
        'First and immediate repeat measure planner subprocesses only, using assemblies 1, 2, 1. Cache state was uncontrolled.',
        'Activation uses independent disposable checkouts. Setup covers clones and checkouts. Build covers CMake and Make. Execution includes wrappers.',
        'Command sums exclude gaps between commands. Exit, cleanup and qualification are reported separately from timings.',
        'No wall, assembly, queue or standalone cleanup durations in these inputs. All receipts are first attempts. Null means unavailable.',
        'Owner denotes the executing component, not fault attribution. Nested case timings must never be added to command durations.',
        'Case keys are SHA-256 of UTF-8 case IDs. Command numbers are zero-based. Untimed TAP cases share a command. Unstarted cases have no command.',
        'These are recorded outcomes, with no verdict changes. The activation panel is a subset of the required checks.'])
    args.output.mkdir(mode=0o700, parents=False, exist_ok=False)
    (args.output/'summary.json').write_text(json.dumps(summary, indent=2)+'\n')
    for name, rows in (('cases',cases), ('commands',commands)):
        with (args.output/(name+'.csv')).open('x', newline='') as stream:
            writer=csv.DictWriter(stream, list(rows[0]), lineterminator='\n')
            writer.writeheader()
            writer.writerows(rows)


if __name__=='__main__':
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError, IndexError):
        sys.exit('Refused incomplete or inconsistent evidence, or output unavailable. Use a fresh destination.')
