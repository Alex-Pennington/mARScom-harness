# SPDX-License-Identifier: GPL-3.0-or-later
"""One historical regression at a time, using only the local checkout and Git objects."""
import argparse
import copy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT/'truth'))
sys.path.insert(0, str(HERE))
import inventory
import verdict

# One exact edge per fix, checked against the parent AND corrected revision.
# Only the identified edge is taken out of the current manifest.
EDGES = [
    ('8c9d091','unit:install-gaps','paths','scripts/station_scan.sh'),
    ('1761736','unit:keying','run','tests/test_setup_never_keys.py'),
    ('eaf9956','unit:keying','paths','scripts/station_radio.py'),
    ('c434292','unit:kiosk','paths','tools/jitc_scan.py'),
    ('6865079',None,'run_everything','tools/run_record.py'),
    ('d11a21d','unit:install-gaps','run','tests/test_install_download.py'),
    ('0e4ebac','t1:emcon','paths','tools/emcon_start.py'),
    ('015bb2b','unit:5066','run','tests/test_live_check_chain.py'),
    ('e6fbd87',None,'targets','unit:keying-chain'),
    ('e42a7af','unit:install-gaps','run','tests/test_install_tx.py'),
    ('2e91606','unit:core-services','run','tests/test_operator_setup.py'),
    ('10c59ed','unit:install-gaps','run','tests/test_install_progress.py'),
    ('fec3e49',None,'file_needs','conformance/test_summary_page.py'),
    ('465ab96',None,'targets','t1:real-core'),
]
# Keep the assertions and all other source bytes fixed, replace only the old module.
MODULES = [
    ('225ce72','tools/run_record.py','tests/test_run_record.py','Release.test_rows_that_a_later_run_adds_to_the_shared_table_keep_the_evidence'),
    ('a57f733','tools/run_record.py','tests/test_run_record.py','Release.test_a_later_run_does_not_change_the_evidence_of_a_run'),
    ('55c1605','tools/run_record.py','tests/test_run_record.py','Release.test_a_recording_is_listed_and_never_opened'),
    ('9c607a7','tools/standing_leg.py','tests/test_standing_leg.py','TestMessages.test_the_marker_in_free_text_is_both_whole_lines_one_after_the_other'),
    ('9149e9c','tools/ale_leg.py','tests/test_ale_leg.py','ScanPickFollowsThePark.test_the_wrap_skips_18aale'),
    ('f9b2ce9','tools/first_send_live.py','tests/test_first_send_live.py','FirstSend.test_each_unit_is_read_from_its_own_manager'),
    ('75f9b06','proofs/ledger/view.py','proofs/ledger/test_ledger.py','View.test_default_build_is_decided_by_the_flags'),
    ('cd52eb1','proofs/ledger/compare.py','proofs/ledger/test_ledger.py','Compare.test_unrecorded_facts'),
    ('29c5329','proofs/ledger/record.py','proofs/ledger/test_ledger.py','Record.test_refuses_other_dates'),
]


def get(ref, path):
    return subprocess.check_output(['git', '-C', ROOT, 'show', ref + ':' + path], timeout=30)


def edge_rows(doc):
    return {'rows': inventory.manifest_rows(doc)}


def edge(doc, target, field):
    if target:
        return next(t[field] for t in doc['targets'] if t['id'] == target)
    if field == 'targets':
        return {t['id']: t for t in doc['targets']}
    return doc.get(field, {})


def lost_edges():
    path = 'tools/harness_targets.json'
    original = json.loads((ROOT/path).read_bytes())
    reference = edge_rows(original)
    for fix, target, field, item in EDGES:
        before, fixed = [json.loads(get(ref, path)) for ref in (fix+'^', fix)]
        if item in edge(before, target, field) or item not in edge(fixed, target, field):
            raise ValueError('history no longer proves ' + fix)
        changed = copy.deepcopy(original)
        if field == 'targets':
            changed['targets'] = [t for t in changed['targets'] if t['id'] != item]
            key = 'target:' + item
        elif field == 'file_needs':
            del changed[field][item]
            key = 'input:' + item
        else:
            edge(changed, target, field).remove(item)
            key = ('target:' if field == 'run' else 'select:') + (target or field)
        regression, _ = inventory.compare(reference, edge_rows(changed), {})
        clean, _ = inventory.compare(reference, edge_rows(original), {})
        yield dict(kind='coverage', fix=fix, fault=item,
                   caught=not clean and any(s.startswith(('CHANGED '+key+':', 'LOST '+key+' ')) for s in regression),
                   reason=key)


def wrapper_faults():
    data = json.loads((ROOT/'truth/observations.json').read_text())
    names = [c[0] for c in data['cases']]
    plan = verdict.make_plan('diagnostic', data['station_commit'], 'historical', data['run'], names)
    for fault, code, seconds, job, _, _ in data['cases']:
        def play(failed):
            stream = ''.join(f'CASE {name} rc={code if name == failed else 0} {seconds if name == failed else 0}s\n'
                             for name in names)
            return verdict.authority.replay(plan, stream, child_exit=0)
        result = play(fault)
        bad = [c['id'] for c in result['cases'] if c['outcome'] == 'FAIL']
        yield dict(kind='wrapper', job=job, fault=fault, caught=bool(code) and bad == [fault]
                   and result['exit'] == 1 and play(None)['exit'] == 0, reason='nonzero CASE under exit 0')


def old_modules(assembly, out):
    # Each directory is an isolated copy. Do not write to the checkout or the source pair.
    for fix, module, test, case in MODULES:
        with tempfile.TemporaryDirectory(dir=out) as tmp:
            root = Path(tmp)
            for name in (['proofs/ledger'] if module.startswith('proofs/') else ['tools', 'tests', 'scripts', 'plans'] + (['apps/gale-web'] if fix == '9149e9c' else [])):
                src = ROOT if name.startswith('proofs/') else assembly/'station'
                shutil.copytree(src/name, root/name, symlinks=True)
            for name in (test, module):
                if (root/name).is_symlink() or (root/name).read_bytes() != (ROOT/name).read_bytes():
                    raise ValueError('suite differs for ' + name)
            dest = root/module
            good = dest.read_bytes()
            old = get(fix+'^', module)
            if good == old:
                raise ValueError('no regression inserted ' + fix)
            statuses = []
            for label, payload in [('clean', good), ('old', old), ('restored', good)]:
                dest.write_bytes(payload)
                log = out/(fix+'-'+label+'.log')
                env = dict(HOME=tmp, PATH=os.defpath, TMPDIR=tmp, LANG='C.UTF-8', MARSCOM_RESULTS='off')
                result = subprocess.run(['unshare', '-rn', sys.executable, '-IB', test, case], cwd=root,
                                        env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                        stderr=subprocess.STDOUT, timeout=60)
                log.write_bytes(result.stdout)
                text = result.stdout.decode(errors='replace')
                statuses.append(verdict.authority.challenge_observation(result.returncode, text, case))
            yield dict(kind='old module', fix=fix, fault=case, reason=module, controls=statuses,
                       caught=statuses == ['PASS', 'FAIL', 'PASS'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('assembly', type=Path)
    parser.add_argument('out', type=Path)
    a = parser.parse_args()
    out = a.out.resolve()
    out.mkdir(parents=True)
    rows = []
    for source in (lost_edges(), wrapper_faults(), old_modules(a.assembly.resolve(), out)):
        for r in source:
            rows.append(r)
            print('CAUGHT' if r['caught'] else 'MISS', r.get('fix',r.get('job')), r['fault'], r.get('controls',''), flush=True)
            (out/'results.json').write_text(json.dumps(rows, indent=1)+'\n')
    count = sum(r['caught'] for r in rows)
    print(f'{count}/{len(rows)} detected')
    return int(count != 30 or count != len(rows))
