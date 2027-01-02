# SPDX-License-Identifier: GPL-3.0-or-later
"""Private, bounded cache for two pure shadow tasks. Never stores gate passes."""
import ast
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import stat
import subprocess
import sys
import tempfile
import time
import uuid


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError('duplicate evidence field')
    return obj


def git(path, *args):
    p = subprocess.run(['git', '--no-optional-locks', '-C', path, *args], check=True,
                       timeout=15, capture_output=True, text=True)
    return p.stdout.strip()


def snapshot(station, core):
    """Both clean trees are prerequisites. Read the exact bytes consumed, once."""
    files = {}
    for folder in ('tools', 'tests'):
        names = git(station, 'ls-files', '-z', '--', folder).rstrip('\0').split('\0')
        for name in sorted(n for n in names if n.endswith('.py')):
            path = station / name
            if path.is_symlink() or not path.is_file():
                raise ValueError('expected regular source: ' + name)
            files[name] = path.read_bytes()
    if not {'tools/harness.py', 'tests/test_harness.py'} <= files.keys():
        raise ValueError('missing harness inputs')
    closure = {
        'source': {name: digest(data) for name, data in files.items()},
        'tests': digest((station / 'tools/harness_targets.json').read_bytes()),
        'fixtures': digest((station / 'docs/mode-table-deferred.json').read_bytes()),
        'dependencies': digest(Path(ast.__file__).read_bytes()),
        'core': git(core, 'rev-parse', 'HEAD^{tree}'),
        'architecture': platform.machine(),
        'toolchain': [sys.version, digest(Path(sys.executable).read_bytes())],
        'flags': list(sys.flags),
        'environment': [sys.platform, sys.getfilesystemencoding(), sys.getrecursionlimit()],
        'parameters': ['exec', 'dont_inherit', 'optimize=0'],
        'seed': 'none',
        'policy': digest(Path(__file__).read_bytes()),
    }
    clean = not any(git(path, 'status', '--porcelain', '--untracked-files=all') for path in (station, core))
    return files, closure, clean


def compute(task, files):
    """No imports of the files being compiled. Both outputs are immutable JSON values on disk."""
    if task == 'syntax':
        for name, data in files.items():
            compile(data, name, 'exec', dont_inherit=True, optimize=0)
        return {'checked': sorted(files)}
    if task != 'imports':
        raise ValueError('task is not eligible')
    # Keep *all* modules sharing a basename. Ambiguity must never remove a dependency.
    modules = {}
    for path in files:
        modules.setdefault(Path(path).stem, set()).add(path)
    graph = {}
    for name, data in files.items():
        refs = set()
        for node in ast.walk(ast.parse(data, name)):
            if isinstance(node, (ast.ImportFrom, ast.Import)):
                names = [part.name for part in node.names]
                if isinstance(node, ast.ImportFrom) and node.module:
                    names.append(node.module)
                for value in names:
                    for part in value.split('.'):
                        refs.update(modules.get(part, ()))
        graph[name] = sorted(refs - {name})
    return graph


def private(path):
    st = path.lstat()
    if st.st_uid != os.getuid() or st.st_mode & 0o077 or not stat.S_ISDIR(st.st_mode):
        raise ValueError('cache needs a private, locally owned directory')


def atomic(path, value):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        try:
            tmp.write(encoded(value))
            tmp.flush()
            os.fsync(tmp.fileno())
            os.fchmod(tmp.fileno(), 0o400)
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def restore(path, key, task, files, now):
    if not path.exists():
        return None
    st = path.lstat()
    if (not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_nlink != 1
            or stat.S_IMODE(st.st_mode) != 0o400):
        raise ValueError('untrusted artifact')
    try:
        record = json.loads(path.read_bytes(), object_pairs_hook=unique)
        if record.pop('digest') != digest(encoded(record)):
            return None
        if (set(record) != {'producer', 'key', 'created', 'output'} or record['key'] != key
                or uuid.UUID(hex=record['producer']).hex != record['producer']
                or not 0 <= now - record['created'] < 3600):
            return None
        out = record['output']
        if task == 'syntax':
            valid = out == {'checked': sorted(files)}
        else:
            valid = set(out) == files.keys() and all(
                isinstance(v, list) and v == sorted(set(v)) and all(p in files for p in v)
                for v in out.values())
        return record if valid else None
    except (KeyError, ValueError, TypeError, AttributeError, OverflowError):
        return None


def request(root, task, snapshot_fn, *, reuse=True, scope='feedback', repetition=1, wait=60):
    """Reopen inputs on every request, including after waiting. Cache hits never qualify a run."""
    start = time.monotonic()
    if task not in ('imports', 'syntax'):
        raise ValueError('only imports and syntax are defined')
    if not math.isfinite(wait) or wait <= 0:
        raise ValueError('finite positive lock wait required')
    files, closure, clean = snapshot_fn()
    fields = {'source', 'tests', 'fixtures', 'dependencies', 'core', 'architecture', 'toolchain',
              'flags', 'environment', 'parameters', 'seed', 'policy'}
    if (set(closure) != fields or not all(closure.values()) or not files
            or closure['source'] != {name: digest(data) for name, data in files.items()}):
        raise ValueError('incomplete input closure')
    key = digest(encoded([task, closure]))
    consumer = uuid.uuid4().hex

    def trace(output, producer, mode):
        result = dict(task=task, key=key, consumer=consumer, producer=producer, mode=mode,
                      output_sha256=digest(encoded(output)), seconds=time.monotonic() - start)
        return output, result

    if not (reuse and clean and scope == 'feedback' and repetition == 1):
        return trace(compute(task, files), consumer, 'fresh')
    root.mkdir(parents=True, mode=0o700, exist_ok=True)
    private(root)
    path = root / (key + '.json')
    fd = os.open(root / (key + '.lock'), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        deadline = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise TimeoutError('producer lock still held')
                time.sleep(0.02)
        record = restore(path, key, task, files, time.time())
        mode = 'reused' if record else 'built'
        if not record:
            output = compute(task, files)
            record = dict(producer=consumer, key=key, created=time.time(), output=output)
        _, current, still_clean = snapshot_fn()
        if not still_clean or current != closure:
            raise ValueError('inputs changed during request')
        if mode == 'built':
            atomic(path, dict(record, digest=digest(encoded(record))))
        output, receipt = trace(record['output'], record['producer'], mode)
        atomic(root / (consumer + '.receipt'), receipt)
        return output, receipt
    finally:
        os.close(fd)
