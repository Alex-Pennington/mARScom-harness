# SPDX-License-Identifier: GPL-3.0-or-later
"""Cross-check repository test sources against the actual assembled inventory.

This reads files, never imports the programs and never starts tests. Outputs are
local evidence. Keep filenames, case IDs and source details out of public reports.
"""
import argparse
import ast
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import inventory

CODE = {'.py','.ts','.mts','.js','.tsx','.jsx','.mjs','.cjs','.sh','.c','.cpp','.cc','.cxx','.cmake','.go','.rs','.bash'}
TEST = re.compile(r'(^|[/_.-])(tests?|spec|check|checks|verify|verification|conformance|proofs|e2e)([_.\-/]|$)', re.I)
SKIP = re.compile(r'\b(skipIf|skipUnless|skipTest|SkipTest|skip|xfail|expectedFailure|fixme|xit|xdescribe|todo)\b')
ENV = re.compile(r"""(?:getenv|environ(?:\.get)?|process\.env)[(\[. ]*['"]?([A-Z][A-Z_0-9]{2,})""")
MOCK = re.compile(r'(?i)^(?:fake|mock|stub|dummy|standin|simulated)\w*core\w*$|^core$|^(?:fake|mock|stub)_core$')
CORE_STUB = re.compile(r'(?:^|/)(?:core/stub[^/]*|(?:fake|stub)[_-]?core[^/]*)\.(?:tsx?|m?js|py)$')
NATIVE = {'.c','.cpp','.cc','.cxx','.cmake','.go','.rs'}


def git(root, *args):
    return subprocess.check_output(['git', '-C', root, *args], timeout=90).decode().strip()


def fields(node):
    return sorted({key.value for item in ast.walk(node) if isinstance(item, ast.Dict)
                   for key in item.keys if isinstance(key, ast.Constant) and isinstance(key.value, str)
                   and re.fullmatch(r'[a-zA-Z_]\w*', key.value)})


def python_data(source, real_fields):
    tree = ast.parse(source)
    cases, skips, standins = [], [], []
    parents = {}
    for item in ast.walk(tree):
        for child in ast.iter_child_nodes(item):
            parents[child] = item
    for item in ast.walk(tree):
        if isinstance(item, ast.Call):
            func = ast.unparse(item.func).rsplit('.', 1)[-1]
            if SKIP.fullmatch(func):
                skips.append([item.lineno, func, sorted(set(ENV.findall(ast.unparse(item))))])
        if not isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        name = item.name
        if not isinstance(item, ast.ClassDef) and name.startswith('test'):
            parent = parents.get(item)
            cases.append((parent.name + '.' if isinstance(parent, ast.ClassDef) else '') + name)
        if MOCK.fullmatch(name) and not any('TestCase' in ast.unparse(b) for b in getattr(item, 'bases', [])):
            row = dict(name=name, line=item.lineno, literal_keys=fields(item),
                       review='Possible substitute. Check each endpoint against its real producer.')
            for node in ast.walk(item):
                if isinstance(node, ast.Assign) and any(ast.unparse(t) == 'self.resends' for t in node.targets):
                    if real_fields:
                        row['extra_resend_fields'] = sorted(set(fields(node.value)) - real_fields)
                        row['missing_resend_fields'] = sorted(real_fields - set(fields(node.value)))
            standins.append(row)
    return sorted(cases), sorted(skips), standins


def producer_fields(source):
    # Bound the query to the resend row. Other objects can legitimately include service.
    start = source.index('void write_resend_rows(')
    body = source[start:source.index('\n}', start)]
    start = body.index('w.begin_object().field("request"')
    return set(re.findall(r'\.field\("([a-zA-Z_]\w*)"', body[start:body.index('.end_object()', start)]))


def inspect_file(path, source, real_fields):
    suffix = Path(path).suffix
    if suffix == '.py':
        return python_data(source, real_fields)
    skip = [[i, match[1], sorted(set(ENV.findall(line)))] for i, line in enumerate(source.splitlines(), 1)
            if (match := SKIP.search(line)) and not line.lstrip().startswith(('#', '//'))]
    cases, standins = [], []
    if suffix in {'.ts','.js','.tsx','.mjs','.jsx'}:
        if re.search(r'\.(test|spec)\.', path):
            cases = [k.partition('::')[2] for k in inventory.script_rows(path, source) if k.startswith('case:')]
        if CORE_STUB.search(path) and '.test.' not in path:
            standins.append(dict(name=Path(path).stem, literal_keys=sorted(set(
                re.findall(r'[{,]\s*(\w+)\s*:', source))), review='Review against the real API, including generated keys.'))
    return cases, skip, standins


def checkouts(root):
    return sorted(p for p in root.iterdir() if p.is_dir() and (p/'.git').exists()
                  and (p.name == 'mARScom' or p.name.startswith('mARScom-')))


def catalog(sources, manifest, obligations):
    if not obligations.get('rows') or manifest.get('format') != 'marscom-freeze-1':
        raise ValueError('missing assembly or obligations')
    targets = json.loads((sources/'mARScom-harness/tools/harness_targets.json').read_text())
    if git(sources/'mARScom-harness', 'rev-parse', 'HEAD:tools/harness_targets.json') != manifest['files']['station']['tools/harness_targets.json'][1]:
        raise ValueError('catalog requires the matching target manifest')
    real_fields = producer_fields((sources/'mARScom-apps/appliance/src/api_server.cpp').read_text())
    starts, hints = defaultdict(set), defaultdict(set)
    for t in targets['targets']:
        for path in inventory.target_files(t):
            starts[path].add(t['id'])
    for key, row in obligations['rows'].items():
        if key.startswith(('case:', 'loaded:')):
            path = key.split(':', 1)[1].split('::')[0]
            starts[path].update(row.get('runs', []))
            hints[path].update(row.get('via', []))
    owners = {('mARScom-' + desc.split(' ', 1)[0], desc.split(' ', 1)[1]): (name, blob)
              for name, (_, blob, desc) in manifest['files']['station'].items() if ' ' in desc}
    files, never, skips, standins, repos, errors = [], [], [], [], {}, []
    for repo in checkouts(sources):
        if git(repo, 'status', '--porcelain', '--untracked-files=no'):
            raise ValueError('dirty input ' + repo.name)
        repos[repo.name] = git(repo, 'rev-parse', 'HEAD')
        for record in git(repo, 'ls-tree', '-rz', 'HEAD').strip('\0').split('\0'):
            if not record:
                continue
            meta, path = record.split('\t', 1)
            mode, kind, blob = meta.split()
            file = repo/path
            if kind != 'blob' or mode == '120000' or file.suffix not in CODE:
                continue
            effective, pinned = owners.get((repo.name, path), (None, None))
            direct = sorted(starts[effective]) if effective else []
            if not (direct or TEST.search(path) or CORE_STUB.search(path) or path.endswith('_checks.py')
                    or (file.suffix == '.py' and re.search(rb'(?m)^\s*(?:async )?def test_', file.read_bytes()))):
                continue
            ref = repo.name + '/' + path
            try:
                src = file.read_text()
                cases, skip, fake = inspect_file(path, src, real_fields)
            except (ValueError, SyntaxError, OSError) as exc:
                errors.append([ref, type(exc).__name__])
                continue
            nested = sorted(hints[effective]) if effective else []
            needs = set(ENV.findall(src)) | set(targets.get('file_needs', {}).get(effective, []))
            context = 'unmapped'
            if effective:
                context = 'same bytes' if blob == pinned else 'different bytes'
            registration = 'direct' if direct else 'nested candidate' if nested else 'no mapped start'
            if file.suffix in NATIVE and not direct:
                registration = 'native, check CTest and build conditions'
            elif not cases and not direct and not nested and file.suffix in {'.py','.ts','.tsx','.js','.mjs'}:
                registration = 'helper or standalone, review entry point'
            if registration == 'no mapped start' and not cases and not re.search(r'(^|/)(test[_-]|check[_-])', path):
                registration = 'helper or standalone, review entry point'
            if registration == 'no mapped start' or (context == 'different bytes' and cases):
                never.append(ref)
            row = dict(repo=repo.name, path=path, blob=blob, installed=effective, pin=context,
                       registration=registration, targets=direct, possible_via=nested, needs=sorted(needs),
                       cases=cases, observed='NOT RUN')
            files.append(row)
            skips.extend(dict(file=ref, line=i, guard=guard, needs=deps) for i, guard, deps in skip)
            standins.extend(dict(file=ref, **item) for item in fake)
    required = json.loads(Path(__file__).with_name('sources.json').read_text())
    missing = sorted((set(manifest['pins']) | required.keys()) - repos.keys())
    for repo in required.keys() & repos.keys():
        if required[repo] != repos[repo]:
            raise ValueError(f'wrong snapshot for {repo}. Review and refresh sources.json first')
    if missing:
        raise ValueError('missing repos ' + ', '.join(missing))
    return dict(format='marscom-catalog-1', repos=repos, files=files, never_started=never,
                skip_sites=skips, standins=standins, unreadable=errors)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    for name in ('sources', 'manifest', 'inventory', 'out'):
        ap.add_argument(name, type=Path)
    a = ap.parse_args()
    data = catalog(a.sources, json.loads(a.manifest.read_text()), json.loads(a.inventory.read_text()))
    a.out.mkdir(parents=True, exist_ok=False)
    for key in ('never_started','skip_sites','standins'):
        (a.out/(key + '.json')).write_text(json.dumps(data[key], indent=1) + '\n')
    (a.out/'catalog.json').write_text(json.dumps(data, indent=1) + '\n')
    print({key:len(data[key]) for key in data if key != 'format'})
    print(Counter(row['registration'] for row in data['files']))
    return 2 if data['unreadable'] else 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        sys.exit('REFUSED: ' + str(exc))
