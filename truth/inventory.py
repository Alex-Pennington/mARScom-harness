#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""List every test obligation of an assembled suite, and compare two lists (M1.2). It reads files and runs nothing.

    inventory.py scan ASSEMBLY CONTRACTS OUT.json [--hosted CI_DIR] [--workflow FILE]... [--load PYTHON]
    inventory.py compare BASE.json CANDIDATE.json [--successors FILE.json]
    inventory.py summary OUT.json

ASSEMBLY holds station/, station-core/P/ and station-files.txt's owners in manifest.json (freeze.py writes it beside the
assembly). CONTRACTS is a checkout with v1/H.layers.json: it says which files are the harness.

A row is one obligation: a test case, a function or a constant of the harness, a target, an order, a menu step, a
manual procedure, a hosted check. With --load, PYTHON (the version that the suite uses, with its packages) also loads
each registered test file with no network and lists its cases, so that an inherited, shared or split case counts; it runs
no case. A file that does not load is REFUSED. "digest" is its code without comments, "limits" its numbers, "checks" its count of
assertions, "runs" the targets that run it, "via" the targets with a test that starts it. "opaque" says why reading cannot tell all: a person must look.

compare exits 1 for each lost row, changed row, and test case that no target runs and that the base does not have.
--successors {"old id": {"to": "new id or null", "reviewer": "name", "why": "..."}} records a reviewed change: "to" must
be a row of the candidate; null, a check that ends, needs "owner": "agreed". Exit 2: "REFUSED: ...", a missing input."""
import argparse
import ast
import collections
import concurrent.futures
import fnmatch
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

PYTHON = '%d.%d' % sys.version_info[:2]      # the digest of Python code depends on it
ASSERTS = re.compile(r'^(assert\w*|fail|expect\w*)$')
TS_CALL = re.compile(r'\b(test|it|describe)((?:\.\w+)*)\s*\(')
SKIP = re.compile(r'\b(skip|skipIf|skipUnless|skipTest|fixme|todo|only|expectedFailure|SkipTest)\b')
C_TEST = re.compile(r'(^|/)(tests?/.*|test_[^/]+|[^/]+_test)\.(cpp|cc|cxx|c|sh|py|cmake)$')


class Refused(Exception):
    pass


def digest(value):
    data = value if isinstance(value, bytes) else json.dumps(value, sort_keys=True).encode()
    return hashlib.sha256(data).hexdigest()[:16]


def clip(text, n=160):
    return text if len(text) <= n else text[:n] + '…'


# Python

def without_docstrings(tree):
    for node in ast.walk(tree):
        body = getattr(node, 'body', None)
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and body \
                and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                and isinstance(body[0].value.value, str):
            node.body = body[1:] or [ast.Pass()]
    return tree


def python_row(nodes):
    text = '\n'.join(ast.unparse(n) for n in nodes)
    walk = [x for n in nodes for x in ast.walk(n)]
    calls = [getattr(x.func, 'attr', getattr(x.func, 'id', '')) for x in walk if isinstance(x, ast.Call)]
    row = {'digest': digest(text), 'checks': sum(isinstance(x, ast.Assert) for x in walk)
           + sum(bool(ASSERTS.match(c)) for c in calls),
           'limits': [x.value for x in walk if isinstance(x, ast.Constant) and type(x.value) in (int, float)]}
    if 'subTest' in calls:
        row['opaque'] = 'subTest: the count of cases is known only in a run'
    if SKIP.search(text):
        row['skips'] = True
    return row


def python_rows(path, text):
    tree = without_docstrings(ast.parse(text))
    rows, rest = {}, []

    def body(nodes, prefix, in_class):
        for node in nodes:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                row = python_row([node])
                case = node.name.startswith('test') and (
                    in_class or Path(path).name.startswith('test_')) and not (
                    path.startswith('tools/') and path.endswith(('_leg.py', '/test_service.py')))
                key = f'{"case" if case else "code"}:{path}::{prefix}{node.name}'
                while key in rows:      # the same name twice: Python keeps the last, so show both
                    key += "'"
                rows[key] = row
            elif isinstance(node, ast.ClassDef):
                head = ast.ClassDef(node.name, node.bases, node.keywords, [ast.Pass()], node.decorator_list)
                if hasattr(node, 'type_params'):
                    head.type_params = node.type_params
                rows[f'code:{path}::{prefix}{node.name}'] = python_row([head])
                body(node.body, f'{prefix}{node.name}.', True)
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                target = node.targets[0] if isinstance(node, ast.Assign) else node.target
                key = f'value:{path}::{prefix}{ast.unparse(target)}'
                while key in rows:
                    key += "'"
                rows[key] = {**python_row([node]), 'text': clip(ast.unparse(node))}
            else:
                rest.append(node)
    body(tree.body, '', False)
    if rest:
        rows[f'code:{path}::(module)'] = python_row(rest)
    # The order of the rows of a table or of a file's functions is not an obligation; the order in a body is.
    if re.search(r'\bsetattr\(|\bload_tests\b|\btype\(\s*[\'"]', text) and Path(path).name.startswith('test'):
        for key in rows:
            if key.endswith('::(module)') or key.startswith('case:'):
                rows[key].setdefault('opaque', 'the file can make cases when it runs')
    return rows


# TypeScript and JavaScript: a scanner that knows strings, templates, comments and regular expressions, no parser.

def blank_literals(text):
    """text with each comment, string and regular expression replaced by spaces of the same length."""
    out, i, n = list(text), 0, len(text)
    stack = []                       # brace depth at each open ${ of a template
    depth, last = 0, ''

    def wipe(a, b):
        for k in range(a, min(b, n)):
            if out[k] != '\n':
                out[k] = ' '

    def template(k):
        """From inside a template: the index after its end, or after a ${."""
        start = k
        while k < n:
            if text[k] == '\\':
                k += 2
            elif text[k] == '`':
                wipe(start, k)
                return k + 1, False
            elif text.startswith('${', k):
                wipe(start, k + 1)
                return k + 2, True
            else:
                k += 1
        raise ValueError('a template does not end')
    while i < n:
        c = text[i]
        if text.startswith('//', i):
            j = text.find('\n', i)
            j = n if j < 0 else j
            wipe(i, j)
            i = j
            continue
        if text.startswith('/*', i):
            j = text.find('*/', i) + 2
            if j < 2:
                raise ValueError('a comment does not end')
            wipe(i, j)
            i = j
            continue
        if c in '\'"':
            j = i + 1
            while j < n and text[j] != c and text[j] != '\n':
                j += 2 if text[j] == '\\' else 1
            wipe(i + 1, j)
            i, last = j + 1, 'x'
            continue
        if c == '`':
            i, opened = template(i + 1)
            if opened:
                stack.append(depth)
                depth += 1
                last = '{'
            else:
                last = 'x'
            continue
        if c == '/' and (last in '(,=:[!&|?{};+->\n' or last == '' or re.search(r'\b(return|case)\s*$', text[max(0, i-8):i])):
            j, group = i + 1, False
            while j < n and text[j] != '\n' and (text[j] != '/' or group):
                group = {'[': True, ']': False}.get(text[j], group)
                j += 2 if text[j] == '\\' else 1
            if j < n and text[j] == '/':
                wipe(i + 1, j)
                i, last = j + 1, 'x'
                continue
        if c == '{':
            depth += 1
        elif c == '}':
            depth -= 1
            if stack and depth == stack[-1]:
                stack.pop()
                i, opened = template(i + 1)
                if opened:
                    stack.append(depth)
                    depth += 1
                last = '{' if opened else 'x'
                continue
        if not c.isspace():
            last = c
        i += 1
    if depth or stack:
        raise ValueError('the braces do not balance')
    return ''.join(out)


def end_of_call(plain, start):
    """The index after the parenthesis that closes the one at start."""
    depth = 0
    for i in range(start, len(plain)):
        depth += {'(': 1, ')': -1}.get(plain[i], 0)
        if not depth:
            return i + 1
    raise ValueError('a call does not end')


def script_row(text, plain):
    # Take the comments out: they are spaces in plain and not inside a literal; the literals stay as written.
    code = re.sub(r'\s+', ' ', re.sub(r'(?m)(^|\s)//.*$|/\*.*?\*/', ' ', text, flags=re.S if '/*' in text else 0)
                  if '/*' not in text else re.sub(r'(?m)(^|\s)//.*$', ' ', re.sub(r'/\*.*?\*/', ' ', text, flags=re.S)))
    row = {'digest': digest(code.strip()), 'checks': len(re.findall(r'\b(?:expect\w*|assert\w*|check)\b\s*[.(]', plain)),
           'limits': [float(x.replace('_', '')) for x in re.findall(r'(?<![\w.])\d[\d_]*(?:\.\d+)?(?![\w.])', plain)]}
    if SKIP.search(plain):
        row['skips'] = True
    return row


def script_rows(path, text):
    try:
        plain = blank_literals(text)
        rows, spans = {}, []
        for m in TS_CALL.finditer(plain):
            if m.start() and plain[m.start()-1] == '.':
                continue
            stop = end_of_call(plain, m.end() - 1)
            args = text[m.end():stop].lstrip()
            title = re.match(r'''(['"`])((?:\\.|(?!\1).)*)\1''', args, re.S)
            word = m.group(1) + m.group(2)
            if not title and word not in ('test.beforeEach', 'test.afterEach', 'test.beforeAll', 'test.afterAll'):
                if m.group(1) == 'describe' or m.group(2):
                    continue             # test.setTimeout(...), test.skip(condition): part of the body or the module row
            if m.group(1) == 'describe':
                continue                 # its cases have their own rows; its own words are in the module row
            name = title.group(2) if title else word
            key = f'case:{path}::{name}'
            while key in rows:
                key += "'"
            row = script_row(text[m.start():stop], plain[m.start():stop])
            if not title or (title.group(1) == '`' and '${' in name):
                row['opaque'] = 'the title or the count of cases is made in a run'
            rows[key] = row
            spans.append((m.start(), stop))
        rest, rest_plain, at = '', '', 0
        for a, b in sorted(spans):
            if a >= at:
                rest, rest_plain, at = rest + text[at:a], rest_plain + plain[at:a], b
        rows[f'code:{path}::(module)'] = script_row(rest + text[at:], rest_plain + plain[at:])
        return rows
    except ValueError as exc:
        return {f'code:{path}::(file)': {'digest': digest(text), 'checks': len(re.findall(r'\bexpect\(', text)),
                                        'opaque': f'not read into cases: {exc}'}}


# Shell

def shell_rows(path, text):
    rows, rest, name, held = {}, [], None, []
    for line in text.splitlines():
        code = re.sub(r'(^|\s)#.*$', '', line).rstrip()
        if not code.strip():
            continue
        if name is None:
            m = re.match(r'([A-Za-z_]\w*)\(\)\s*[{(]', code)
            if m and not re.search(r'[})]\s*$', code[m.end():]):
                name, held = m.group(1), [code]
                continue
            if m:
                rows[f'code:{path}::{m.group(1)}'] = {'digest': digest(code)}
                continue
            v = re.match(r'(?:readonly |export )?([A-Z][A-Z0-9_]*)=(.*)', code)
            if v and f'value:{path}::{v.group(1)}' not in rows:
                rows[f'value:{path}::{v.group(1)}'] = {'digest': digest(code), 'text': clip(code)}
            rest.append(code)
            continue
        held.append(code)
        if re.match(r'[})]', code):
            rows[f'code:{path}::{name}'] = {'digest': digest(held), 'limits': [
                int(x) for x in re.findall(r'(?<![\w.$])\d+(?![\w.])', '\n'.join(held))]}
            name = None
    if name:
        rows[f'code:{path}::{name}'] = {'digest': digest(held), 'opaque': 'the end of the function was not found'}
    rows[f'code:{path}::(script)'] = {'digest': digest(rest)}
    return rows


# The suite

def tracked(repo):
    out = subprocess.run(['git', '-c', 'safe.directory=*', '--no-optional-locks', '-C', str(repo), 'ls-files', '-z'],
                         capture_output=True, check=True).stdout
    return [p.decode('utf-8', 'surrogateescape') for p in out.split(b'\0') if p]


def t0_filters(text):
    """{test file: [-k patterns]} of the T0 checks that run a part of a file."""
    got = {}
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.List):
            args = [e.value if isinstance(e, ast.Constant) else None for e in node.elts]
            files = [a for a in args if isinstance(a, str) and re.match(r'(tests|tools)/.*\.py$', a)]
            keys = [args[i+1] for i, a in enumerate(args[:-1]) if a == '-k']
            if files and keys:
                got[files[0]] = keys
    return got


LOADER = '''
import importlib.util, os, sys, unittest
path = sys.argv[1]
sys.argv = [path]
spec = importlib.util.spec_from_file_location(os.path.basename(path)[:-3], path)
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)
def ids(suite):
    for t in suite:
        if isinstance(t, unittest.TestSuite):
            yield from ids(t)
        elif type(t).__name__ == '_FailedTest':
            raise SystemExit('a test failed to load: ' + t.id())
        else:
            yield t.id().split('.', 1)[1]
print('CASES', *ids(unittest.defaultTestLoader.loadTestsFromModule(module)), sep='\\n')
'''


def loaded_rows(station, targets, filters, owners, python):
    """One row for each case that Python's own loader finds, with the targets that run it."""
    by_file = collections.defaultdict(list)
    for t in targets:
        for path in target_files(t):
            if re.match(r'(tests|conformance|integration|tools/ui_audit)/.*\.py$', path):
                by_file[path].append(t)

    def load(path):
        env = {'PATH': '/usr/bin:/bin', 'HOME': '/nonexistent', 'LANG': 'C.UTF-8'}
        p = subprocess.run(['unshare', '-rn', python, '-IBc', LOADER, path], cwd=station, env=env, timeout=60,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True)
        if p.returncode or 'CASES' not in p.stdout.splitlines():
            raise Refused(f'{path} does not load: {(p.stderr.strip().splitlines() or ["no answer"])[-1]}')
        lines = p.stdout.splitlines()
        return lines[lines.index('CASES') + 1:]
    rows = {}
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        for path, names in zip(by_file, pool.map(load, by_file)):
            for name, count in collections.Counter(names).items():
                rows[f'loaded:{path}::{name}'] = {'digest': digest(count), 'owner': owners.get(path, 'none'),
                                                  'runs': runs_of(by_file[path], path, name, filters)}
    return rows


def runs_of(targets, path, name, filters):
    """The targets that run a case, by the classes and the filters that they name."""
    runs = set()
    for t in targets:
        if t.get('classes') and name.split('.')[0] not in t['classes']:
            continue
        keys = filters.get(path) if t['kind'] == 't0' else None
        if not keys or any(fnmatch.fnmatch(name, f'*{k}*') for k in keys):
            runs.add(t['id'])
    return sorted(runs)


def started_programs(station, targets):
    """{name of a file or program: targets} for what a registered Python test starts itself. A name in the words of a
    subprocess call counts, not one in a comment. The arguments can differ, so this is a lead for a person."""
    got = collections.defaultdict(set)
    for t in targets:
        if t['kind'] not in ('unit', 't0', 't1'):
            continue
        for path in target_files(t):
            if not path.endswith('.py') or not (station/path).is_file():
                continue
            for node in ast.walk(ast.parse((station/path).read_text())):
                if isinstance(node, ast.Call) and ast.unparse(node.func).startswith('subprocess.'):
                    for x in ast.walk(node):
                        if isinstance(x, ast.Constant) and isinstance(x.value, str) and re.fullmatch(r'[\w./-]+', x.value):
                            name = x.value.rsplit('/', 1)[-1]
                            # "sh", "show" or "main" says nothing: a wrong lead would hide a check that nothing runs.
                            if 'test' in name or re.search(r'\.(py|sh|cpp)$', name):
                                got[name].add(t['id'])
    return got


def add_starts(rows, started):
    """"via": the targets that reach a case, a CTest or a program through a test that starts it."""
    for key, row in rows.items():
        kind, _, rest = key.partition(':')
        if kind not in ('case', 'ctest', 'program') or row.get('runs'):
            continue
        names = {rest.partition('::')[0].rsplit('/', 1)[-1]} if kind != 'ctest' else set(row.pop('command', []))
        if kind == 'program':
            names.add(re.sub(r'\.(cpp|cc|c)$', '', next(iter(names))))
        via = set().union(*(started.get(n, set()) for n in names))
        if via:
            row['via'] = sorted(via)


def modem_groups(text):
    """{CTest name: group} from tools/m110_modem.py."""
    for node in ast.parse(text).body:
        if isinstance(node, ast.Assign) and ast.unparse(node.targets[0]) == 'GROUPS':
            groups = ast.literal_eval(node.value)
            return {case: f'unit:m110-modem-{name}' for name, (_, cases) in groups.items() for case in cases}
    raise Refused('tools/m110_modem.py has no GROUPS')


def target_files(t):
    run = t.get('run')
    return set(t.get('files', [])) | (set(run) if isinstance(run, list) else set())


def add_runs(rows, targets, filters):
    """Which targets run each case, by the files, classes and filters that they name."""
    by_file = collections.defaultdict(list)
    for t in targets:
        for path in target_files(t):
            by_file[path].append(t)
    for key, row in rows.items():
        kind, _, rest = key.partition(':')
        if kind != 'case':
            continue
        path, _, name = rest.partition('::')
        runs = runs_of(by_file.get(path, []), path, name, filters)
        if path.startswith('apps/gale-web/'):
            if '/e2e/' in path:
                if any(t['id'] == 't0:replay-e2e' for t in targets):
                    runs.append('t0:replay-e2e')
            elif '/e2e-roundtrip/' in path:
                runs.append('t1')
                row.setdefault('opaque', 'agent_walk.py picks the round trip cases of T1 and T3 by name')
            elif '/e2e-real/' in path:
                if any(t['id'] == 't1:real-core' for t in targets):
                    runs.append('t1:real-core')
                    row['opaque'] = 'pair, setup or controller needs Playwright receipt; tuner skip is not a pass'
            elif '/e2e-real/' not in path:
                runs.append('t0:unit-tests')
        row['runs'] = sorted(set(runs))


def manifest_rows(manifest, owner='harness'):
    """Include file-level prerequisites even when target counts do not change."""
    rows = {}
    for t in manifest['targets']:
        rows[f'target:{t["id"]}'] = {'digest': digest({k: v for k, v in t.items() if k not in ('paths', 'needs')}),
                                     'text': clip(json.dumps(t.get('run'))), 'owner': owner}
        rows[f'needs:{t["id"]}'] = {'digest': digest(t.get('needs', [])), 'text': ' '.join(t.get('needs', [])), 'owner': owner}
        rows[f'select:{t["id"]}'] = {'digest': digest(sorted(t.get('paths', []))), 'text': f'{len(t.get("paths", []))} paths', 'owner': owner}
    for name, members in manifest['systems'].items():
        rows[f'order:{name}'] = {'digest': digest(members), 'text': clip(' '.join(members), 600), 'owner': owner}
    for name in ('run_everything', 'no_tests'):
        rows[f'select:{name}'] = {'digest': digest(sorted(manifest.get(name, []))), 'text': f'{len(manifest.get(name, []))} paths', 'owner': owner}
    for path, needs in manifest.get('file_needs', {}).items():
        rows[f'input:{path}'] = {'digest': digest(needs), 'owner': owner}
    return rows


def scan(assembly, contracts, hosted=None, workflows=(), python=None):
    station, core = assembly/'station', assembly/'station-core/P'
    try:
        layers = json.loads((contracts/'v1/H.layers.json').read_text())
        manifest = json.loads((station/'tools/harness_targets.json').read_text())
        owners = {k: {p: r[2].split()[0] for p, r in v.items()} for k, v in
                  json.loads((assembly.parent/'manifest.json').read_text())['files'].items()}
        walk = (station/'tools/agent_walk.py').read_text()
        menu = (station/'scripts/test-menu.sh').read_text()
        procedure = (station/'docs/test-procedure.md').read_text()
        paths = {'station': tracked(station), 'core': tracked(core)}
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        raise Refused(f'cannot read the suite: {exc}') from exc
    rows = {}
    station_paths = set(paths['station'])
    modules = layers['modules']
    for path in sorted(modules.keys() - station_paths):
        rows[f'missing:{path}'] = {'digest': digest(modules[path]), 'owner': 'contracts',
                                    'opaque': 'the layer map names it; the suite has no such file'}
    harness = {p for p in station_paths if p in modules or re.match(r'tests/|tools/ui_audit/', p)
               or re.search(r'\.(spec|test)\.(ts|tsx|mjs|js)$', p) or p.startswith(('apps/gale-web/e2e', 'apps/gale-web/tests/'))
               or p in ('scripts/test-menu.sh', 'tools/remote_t1_host.sh', 'tools/suite_release.py', 'tools/ui_audit/vocab.py')
               or re.match(r'apps/gale-web/(playwright[^/]*|vite)\.config\.ts$', p)
               or re.match(r'(conformance|integration)/.*test_[^/]*\.py$', p)}
    for t in manifest['targets']:
        harness |= target_files(t) & station_paths
    for path in sorted(harness):
        file = station/path
        if file.is_symlink() or not file.is_file():
            continue
        data = file.read_bytes()
        try:
            text = data.decode()
            got = (python_rows if path.endswith('.py') else shell_rows if path.endswith('.sh') else
                   script_rows if re.search(r'\.(ts|tsx|mjs|js)$', path) else None)
            got = got(path, text) if got else None
        except (UnicodeDecodeError, SyntaxError):
            got = None
        if got is None:
            got = {f'fixture:{path}': {'digest': digest(data)}}
        for row in got.values():
            row['owner'] = owners['station'].get(path, 'none')
            if path in modules:
                row['layer'] = modules[path]
        rows.update(got)
    add_runs(rows, manifest['targets'], t0_filters(walk))
    if python:
        rows.update(loaded_rows(station, manifest['targets'], t0_filters(walk), owners['station'], python))
    # C, C++ and vendored tests: the programs by file, and each CTest registration by name.
    modem = station/'tools/m110_modem.py'
    groups = modem_groups(modem.read_text()) if modem.is_file() else {}
    for root, label in ((station, 'station'), (core, 'core')):
        for path in paths[label]:
            file = root/path
            if (label == 'core' or path.startswith(('third_party/', 'tests/'))) and C_TEST.search(path) \
                    and path not in harness and file.is_file():
                rows[f'program:{label}/{path}'] = {'digest': digest(file.read_bytes()), 'owner': owners[label].get(path, 'none'),
                                                   'opaque': 'a test program: its checks are not read into cases'}
            if file.name == 'CMakeLists.txt' and file.is_file():
                for m in re.finditer(r'(?im)^[^\n#]*\badd_test\s*\(\s*(?:NAME\s+)?"?([^\s")]+)((?:[^()]|\([^()]*\))*)\)', file.read_text()):
                    key = f'ctest:{label}/{path}::{m.group(1)}'
                    while key in rows:
                        key += "'"
                    rows[key] = {'digest': digest(re.sub(r'\s+', ' ', m.group(2)).strip()), 'owner': owners[label].get(path, 'none'),
                                 'runs': [groups[m.group(1)]] if m.group(1) in groups and path.startswith('third_party/m110-modem/') else [],
                                 'command': re.findall(r'COMMAND\s+"?(?:\$<TARGET_FILE:)?([\w.-]+)', m.group(2))[:1]
                                 + re.findall(r'/([\w-]+\.(?:py|sh))\b', m.group(2)),
                                 **({'opaque': 'the name is made by CMake'} if '$' in m.group(1) else {})}
    add_starts(rows, started_programs(station, manifest['targets']))
    for row in rows.values():
        row.pop('command', None)
    owner = owners['station'].get('tools/harness_targets.json', 'none')
    rows.update(manifest_rows(manifest, owner))
    names = re.search(r'^STEP_NAMES="([^"]*)"', menu, re.M)
    manual = re.search(r'^STEP_MANUAL="([^"]*)"', menu, re.M)
    if not names or not manual:
        raise Refused('the menu has no STEP_NAMES or no STEP_MANUAL')
    for label, m in (('steps', names), ('manual steps', manual)):
        rows[f'order:menu {label}'] = {'digest': digest(m.group(1).split()), 'text': ' '.join(m.group(1).split()),
                                       'owner': owners['station'].get('scripts/test-menu.sh', 'none')}
    for part in re.split(r'(?m)^(?=#{2,3} )', procedure)[1:]:
        head, _, body = part.partition('\n')
        rows[f'manual:{head.lstrip("# ")}'] = {
            'digest': digest(re.sub(r'\s+', ' ', body).strip()), 'owner': owners['station'].get('docs/test-procedure.md', 'none'),
            'limits': [float(x) for x in re.findall(r'(?<![\w.#])\d+(?:\.\d+)?(?![\w.])', body)],
            'opaque': 'words for a person: compare the text'}
    for path, layer in modules.items():
        rows[f'layer:{path}'] = {'digest': digest([layer, layers.get('allowed_external_includes', {}).get(path)]), 'text': layer, 'owner': 'contracts'}
    rows['layer:(rules)'] = {'digest': digest({k: v for k, v in layers.items() if k not in ('modules', 'allowed_external_includes')}), 'owner': 'contracts'}
    if hosted:
        ids = {t['id'] for t in manifest['targets']}
        script = (hosted/'bench.sh').read_text()
        for job in json.loads((hosted/'jobs.json').read_text()):
            for case in job['cases'].split():
                body = re.search(r'(?ms)^    (?:[\w.:|-]*\|)?' + re.escape(case) + r'(?:\|[\w.:|-]*)?\)(.*?);;', script)
                rows[f'hosted:{case}'] = {'digest': digest([case, body.group(1) if body else 'the target of this name']),
                                          'text': f'{job["name"]}, at most {job["limit"]} minutes', 'owner': 'index',
                                          'runs': [case] if case in ids else []}
    for file in workflows:
        text = file.read_text()
        for m in re.finditer(r'(?ms)^      - (?:name: ([^\n]+)\n.*?)?(?:run: )(.*?)(?=^      - |^  \w|\Z)', text):
            rows[f'hosted:{file.name}: {m.group(1) or clip(m.group(2).splitlines()[0], 60)}'] = {
                'digest': digest(re.sub(r'\s+', ' ', m.group(2)).strip()), 'owner': 'harness', 'runs': []}
    return {'format': 'marscom-inventory-1', 'python': PYTHON, 'rows': rows}


def compare(base, new, successors):
    """(lines of what is lost, changed or unregistered and not settled, lines of notes)"""
    a, b, bad, notes = base['rows'], new['rows'], [], []
    for old, s in successors.items():
        if old not in a:
            bad.append(f'the successor file names no base row: {old}')
        if not s.get('reviewer') or not s.get('why'):
            bad.append(f'no reviewer or no reason: {old}')
        if s.get('to') is None and s.get('owner') != 'agreed':
            bad.append(f'a check ends and the owner did not agree: {old}')
        if s.get('to') is not None and s['to'] not in b:
            bad.append(f'the successor is not in the candidate: {old} -> {s["to"]}')
    for key, row in a.items():
        if key in successors:
            notes.append(f'reviewed: {key} -> {successors[key].get("to")}')
            continue
        if key not in b:
            bad.append(f'LOST {key} (owner {row.get("owner")}, {row.get("checks", 0)} checks)')
            continue
        now, what = b[key], []
        if row['digest'] != now['digest']:
            if row.get('checks', 0) != now.get('checks', 0):
                what.append(f'checks {row.get("checks", 0)} -> {now.get("checks", 0)}')
            x, y = (collections.Counter(map(float, r.get('limits', []))) for r in (row, now))
            if x != y:
                what.append(f'numbers {sorted((x-y).elements())[:8]} -> {sorted((y-x).elements())[:8]}')
            if row.get('text') != now.get('text'):
                what.append(f'{row.get("text")} -> {now.get("text")}')
            what = what or ['code or order']
        if row.get('runs', []) != now.get('runs', []):
            what.append(f'runs in {row.get("runs", [])} -> {now.get("runs", [])}')
        if row.get('via', []) != now.get('via', []):
            what.append(f'started by {row.get("via", [])} -> {now.get("via", [])}')
        if not row.get('skips') and now.get('skips'):
            what.append('can now be skipped')
        if what:
            bad.append(f'CHANGED {key}: ' + '; '.join(what))
        if not now.get('owner'):
            bad.append(f'NO OWNER {key}')
    for key, row in b.items():
        if key not in a:
            if key.startswith(('case:', 'loaded:', 'ctest:', 'hosted:')) and not row.get('runs') and not row.get('via'):
                bad.append(f'UNREGISTERED {key}: no target runs it')
            else:
                notes.append(f'new: {key}')
    return bad, notes


def summary(doc):
    kinds = collections.defaultdict(lambda: collections.Counter())
    for key, row in doc['rows'].items():
        c = kinds[key.split(':')[0]]
        c['rows'] += 1
        c['checks'] += row.get('checks', 0)
        c['opaque'] += 'opaque' in row
        c['no target'] += 'runs' in row and not row['runs'] and not row.get('via')
        c['nested'] += 'via' in row
        c['no owner'] += row.get('owner') in (None, 'none')
    yield f'{"kind":10}{"rows":>8}{"checks":>8}{"opaque":>8}{"nested":>8}{"no target":>11}{"no owner":>10}'
    for kind, c in sorted(kinds.items()):
        yield f'{kind:10}' + ''.join(f'{c[k]:>{w}}' for k, w in (('rows', 8), ('checks', 8), ('opaque', 8), ('nested', 8), ('no target', 11), ('no owner', 10)))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('scan')
    for name in ('assembly', 'contracts', 'out'):
        p.add_argument(name, type=Path)
    p.add_argument('--hosted', type=Path)
    p.add_argument('--workflow', type=Path, action='append', default=[])
    p.add_argument('--load', metavar='PYTHON')
    p = sub.add_parser('compare')
    p.add_argument('base', type=Path)
    p.add_argument('candidate', type=Path)
    p.add_argument('--successors', type=Path)
    sub.add_parser('summary').add_argument('out', type=Path)
    a = ap.parse_args(argv)
    try:
        if a.cmd == 'scan':
            try:
                doc = scan(a.assembly.resolve(), a.contracts.resolve(), a.hosted, a.workflow, a.load)
            except FileNotFoundError as exc:
                raise Refused(str(exc)) from exc
            a.out.write_text(json.dumps(doc, indent=0, sort_keys=True) + '\n')
            print('\n'.join(summary(doc)))
            return 0
        try:
            docs = [json.loads(p.read_text()) for p in ([a.out] if a.cmd == 'summary' else [a.base, a.candidate])]
            successors = json.loads(a.successors.read_text()) if a.cmd == 'compare' and a.successors else {}
        except (OSError, ValueError) as exc:
            raise Refused(f'no readable inventory: {exc}') from exc
        if any(d.get('format') != 'marscom-inventory-1' or not d.get('rows') for d in docs):
            raise Refused('not an inventory, or an empty one')
        if a.cmd == 'summary':
            print('\n'.join(summary(docs[0])))
            return 0
        bad, notes = compare(*docs, successors)
        if docs[0].get('python') != docs[1].get('python'):
            raise Refused(f'made by Python {docs[0].get("python")} and {docs[1].get("python")}: scan both with one version')
        print('\n'.join(notes + bad))
        print(f'{"FAIL" if bad else "PASS"}: {len(bad)} obligations not settled, {len(notes)} notes')
        return int(bool(bad))
    except Refused as exc:
        print(f'REFUSED: {exc}')
        return 2


if __name__ == '__main__':
    sys.exit(main())
