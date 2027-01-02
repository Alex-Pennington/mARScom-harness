# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare two fresh activation runs. A repeatable failure still exits red."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools/offline'))
import activate
import verdict


def read(root):
    def load(name):
        return json.loads((root / name).read_bytes(), object_pairs_hook=activate.unique_fields)
    plan, result = load('plan.json'), load('result.json')
    expected = activate.plan_for(json.loads((HERE/'activation.json').read_bytes()))
    if any(plan[k] != expected[k] for k in ('scope', 'suite', 'core', 'cases')):
        raise ValueError('wrong activation panel')
    raw = (root/'receipts.jsonl').read_bytes()
    if not raw.endswith(b'\n'):
        raise ValueError('truncated receipts')
    rows = [json.loads(line, object_pairs_hook=activate.unique_fields) for line in raw.splitlines()]
    if (result['cleanup'] is not True or len(rows) != len(plan['cases']) or
            {row['id'] for row in rows} != set(plan['cases']) or
            any(verdict.binding(row) != verdict.binding(plan) for row in rows)):
        raise ValueError('incomplete or inconsistent receipts')
    verdict.authority.read_receipts(plan, result, rows)
    history = load('commands.json')
    logs = {f'{i:03}.log' for i in range(len(history))}
    if not history or not all(cmd['cleanup'] is True and cmd['log'] == f'{i:03}.log'
                              and verdict.duration(cmd['seconds']) and cmd['argv']
                              for i, cmd in enumerate(history)):
        raise ValueError('missing command or unconfirmed cleanup')
    if any(not (root/name).is_file() or (root/name).is_symlink() for name in logs):
        raise ValueError('missing local command log')
    for item in rows:
        name = item['evidence']
        if name == 'plan.json' and item['outcome'] == 'NOT RUN':
            continue
        if name not in logs or not (root/name).stat().st_size:
            raise ValueError('missing local case evidence')
    binary = load('binary.json')
    if binary['commit'] != plan['core'] or not re.fullmatch('[0-9a-f]{64}', binary['sha256']):
        raise ValueError('wrong core build')
    facts = dict(plan_id=plan['plan_id'], result_sha256=hashlib.sha256((root/'result.json').read_bytes()).hexdigest(),
                 matches_current_inputs=plan['inputs'] == expected['inputs'],
                 binary_sha256=binary['sha256'], commands=len(history), cleanup=True,
                 child_seconds=round(sum(c['seconds'] for c in history), 2),
                 totals=Counter(row['outcome'] for row in result['cases']), exit=result['exit'])
    return result, facts


def compare(first, second):
    a, left = read(first)
    b, right = read(second)
    if a['run_id'] == b['run_id'] or a['plan_id'] == b['plan_id']:
        raise ValueError('different fresh runs required')
    delta = [x['id'] for x, y in zip(a['cases'], b['cases'], strict=True) if x['outcome'] != y['outcome']]
    same_build = left['binary_sha256'] == right['binary_sha256']
    summary = dict(format='activation-repeat-1', suite=a['suite'], core=a['core'], checked=len(a['cases']),
                   first=left, second=right, same_binary=same_build, changed_outcomes=delta, qualified=False)
    consistent = not delta and same_build and left['matches_current_inputs'] and right['matches_current_inputs']
    return summary, verdict.authority.proof_exit(a, b, consistent=consistent)


if __name__ == '__main__':
    if len(sys.argv) != 3:
        sys.exit('give two independent local activation directories')
    try:
        comparison, status = compare(*map(Path, sys.argv[1:]))
        print(json.dumps(comparison, indent=2))
        sys.exit(status)
    except (KeyError, ValueError, TypeError, OSError) as exc:
        print('REFUSED:', exc, file=sys.stderr)
        sys.exit(2)
