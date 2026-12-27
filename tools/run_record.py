#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""One small result file for each run, sent to one git repository (docs/harness.md, "Run records").

    run_record.py show [N]     the newest N runs in the results repository (default 20)
    run_record.py send         send the records that wait on this computer
    run_record.py where        the results repository that this computer uses

The runners write the records: tools/harness.py, and tools/leg_stop.py for a menu run. A record holds ids, exit codes
and times. It has no free text, so no call, frequency, address or failure reason can be in it: the log has those.

Results repository: MARSCOM_RESULTS (a path or a git address, or "off"), else mARScom-results.git in the folder of the
bare repositories (MARSCOM_BARE_REPOS, default /opt/repos) when it is there. With neither, records stay on this computer.

A record that cannot be written or sent prints a line. It never changes the result of a run.
"""
import contextlib
import datetime as dt
import fcntl
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid

REPO = Path(__file__).resolve().parents[1]
SPOOL = REPO / 'local/test-results/runs'
PARENT = 'MARSCOM_RUN'      # the run that started this one. Only a run without a parent sends
SEND_S = 20                 # the most time that one send can take
RESULTS = {0: 'PASS', 1: 'FAIL', 2: 'REFUSED', 3: 'UNKNOWN', 4: 'NOT APPLICABLE', 5: 'HARNESS', 130: 'STOPPED',
           129: 'STOPPED', 143: 'STOPPED'}
STEP_RESULTS = {'PASS', 'FAIL', 'REFUSED', 'UNKNOWN', 'NOT APPLICABLE', 'HARNESS', 'NOT RUN', 'STOPPED'}
RUN_ID = re.compile(r'[0-9a-f]{32}')
COMMIT = re.compile(r'[0-9a-f]{7,64}')      # a person can give the pinned commit in its short form
NAME = re.compile(r'[a-z0-9][a-z0-9:_.-]{0,79}')
FIELDS = {'version', 'run', 'parent', 'kind', 'started', 'ended', 'seconds', 'exit', 'result', 'suite', 'clean',
          'pinned', 'steps'}
STEP_FIELDS = {'id', 'result', 'exit', 'seconds'}
# The forms of a call sign and a frequency. A step name read from a log can only be a fixed label, and this is the
# second guard on it.
UNSAFE = re.compile(r'(?<![a-z0-9])(?:[a-z]{1,4}\d{1,4}[a-z]{1,4}|[a-z]{2,4}\d{2,4}|\d[a-z]{1,4}\d{1,4}[a-z]{0,4}|'
                    r'\d{4,}[.-]\d+|\d+-?[mk]?hz)(?![a-z0-9])')


def utc():
    return dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def result_of(code):
    return RESULTS.get(code, 'HARNESS')


def git(*args, cwd=None, deadline=None):
    """The output of git. It asks nothing, and with a deadline its whole process group ends there."""
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env.update(GIT_TERMINAL_PROMPT='0', GIT_SSH_COMMAND=os.environ.get('GIT_SSH_COMMAND')
               or 'ssh -o BatchMode=yes -o ConnectTimeout=5')
    cmd = ['git', '-c', 'core.hooksPath=/dev/null', '-c', 'commit.gpgsign=false', '-c', 'gc.auto=0', *map(str, args)]
    p = subprocess.Popen(cmd, cwd=cwd, env=env, text=True, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, start_new_session=True)
    try:
        out, err = p.communicate(timeout=None if deadline is None else max(.1, deadline - time.monotonic()))
    except BaseException:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(p.pid, signal.SIGKILL)
        p.communicate()
        raise
    if p.returncode:
        raise subprocess.CalledProcessError(p.returncode, cmd, out, err)
    return out.strip()


def started_at(pid):
    """The kernel's start time of a process, so that a reused process number is not taken for the run."""
    try:
        return Path(f'/proc/{pid}/stat').read_text().rpartition(')')[2].split()[19]
    except (OSError, IndexError):
        return None


def validate(doc):
    """Refuse a record with any other field, or with a value that is not an id, a code or a time."""
    def number(value):
        return value is None or (type(value) in (int, float) and value >= 0)

    def code(value):
        return value is None or (type(value) is int and 0 <= value <= 255)

    ok = (isinstance(doc, dict) and set(doc) == FIELDS and doc['version'] == 1
          and RUN_ID.fullmatch(doc['run']) and (doc['parent'] is None or RUN_ID.fullmatch(doc['parent']))
          and NAME.fullmatch(doc['kind']) and doc['result'] in STEP_RESULTS and code(doc['exit'])
          and number(doc['seconds']) and doc['clean'] in (True, False, None)
          and all(doc[k] is None or COMMIT.fullmatch(doc[k]) for k in ('suite', 'pinned'))
          and all(doc[k] is None or dt.datetime.strptime(doc[k], '%Y-%m-%dT%H:%M:%SZ') for k in ('started', 'ended'))
          and doc['started'] and (doc['steps'] is None or isinstance(doc['steps'], list)))
    ok = ok and all(isinstance(s, dict) and set(s) == STEP_FIELDS and NAME.fullmatch(s['id'])
                    and s['result'] in STEP_RESULTS and code(s['exit']) and number(s['seconds'])
                    for s in doc['steps'] or [])
    if not ok:
        raise ValueError('invalid run record')
    return doc


class Run:
    """One run. The file is written at the start and after each step, so a run that dies leaves what it did."""

    def __init__(self, kind, names=(), spool=None, env=None):
        env = os.environ if env is None else env
        self.names = [(re.compile(rf'(?<![a-z0-9]){re.escape(n.lower())}(?![a-z0-9])'), chr(ord('a') + i))
                      for i, n in enumerate(names)]
        self.lock = threading.Lock()
        self.began = time.monotonic()
        parent = env.get(PARENT) or None
        head = clean = None
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            deadline = time.monotonic() + 10
            head = git('rev-parse', 'HEAD', cwd=REPO, deadline=deadline)
            clean = not git('status', '--porcelain', '--untracked-files=no', cwd=REPO, deadline=deadline)
        pinned = (env.get('GALE_DEPLOY_COMMIT') or '').lower()
        self.doc = dict(version=1, run=uuid.uuid4().hex, parent=parent if parent and RUN_ID.fullmatch(parent) else None,
                        kind=self.name(kind), started=utc(), ended=None, seconds=None, exit=None, result='UNKNOWN',
                        suite=head, clean=clean, pinned=pinned if COMMIT.fullmatch(pinned) else None, steps=[])
        self.path = Path(spool or SPOOL) / (self.doc['run'] + '.json')
        self.process = [os.getpid(), started_at(os.getpid())]
        self.write()

    @property
    def id(self):
        return self.doc['run']

    def name(self, text):
        """The id of a step or a kind: the station names given to this run become a, b, ..."""
        text = str(text).lower()
        for rx, letter in self.names:
            text = rx.sub(letter, text)
        text = re.sub(r'[^a-z0-9:_.-]+', '-', text).strip('-:_.')[:80]
        return text if NAME.fullmatch(text) else 'unnamed'

    def write(self):
        validate(self.doc)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix('.new')
        tmp.write_text(json.dumps(dict(self.doc, process=self.process), indent=1) + '\n')
        os.replace(tmp, self.path)

    def step(self, name, result, seconds=None, code=None):
        """One step that ended. A second result of the same step replaces the first."""
        with self.lock:
            row = dict(id=self.name(name), result=result, exit=code, seconds=seconds)
            steps = self.doc['steps'] = [s for s in self.doc['steps'] or [] if s['id'] != row['id']]
            steps.append(row)
            self.write()

    def end(self, code, steps=None, known=True):
        """The run ended. steps replaces the list. known=False: the steps cannot be read, which is not "no steps"."""
        with self.lock:
            code = 128 - code if code < 0 else code
            self.doc.update(ended=utc(), seconds=round(time.monotonic() - self.began, 1), exit=code,
                            result=result_of(code))
            if steps is not None:
                self.doc['steps'] = [dict(id=self.name(n), result=r, exit=c, seconds=s) for n, r, c, s in steps]
            elif not known:
                self.doc['steps'] = None
            self.write()


# Nothing is recorded until a runner is started as a program. A test that imports a runner writes and sends nothing.
enabled = False


@contextlib.contextmanager
def quiet(out):
    """A fault of the record is one line. It is never a fault of the run."""
    try:
        yield
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        detail = (getattr(exc, 'stderr', None) or '').strip().splitlines()
        out(f'run record: {type(exc).__name__}: {detail[-1] if detail else exc}; the result of the run does not change')


def start(kind, names=(), out=print):
    if enabled:
        with quiet(out):
            return Run(kind, names)
    return None


# --- a menu run --------------------------------------------------------------------------------------------------

OUTCOME = re.compile(r'(?:soak )?(?P<label>[^:].*?): (?:(?P<code>\d+|-): )?(?P<outcome>exit \d+|t\d exit \d+|not run|NOT RUN|'
                     r'refused|no hold attempted).*')


def menu_steps(text):
    """(name, result, exit, seconds) of each line of the last "== steps" list of a menu log; None with no list.

    Only the name and the code are read. The rest of the line can hold a reason, and is left in the log.
    """
    parts = re.split(r'(?m)^(?:soak )?== steps.*\n', text)
    if len(parts) < 2:
        return None
    rows = {}
    for line in parts[-1].splitlines():
        m = OUTCOME.fullmatch(line.rstrip())
        if not m:
            continue
        label = re.split(r'[(,]', m['label'])[0].strip(' -')
        # "t0 exit 0, t1 exit 1" is one line of two codes: the first that is not 0 counts.
        said = line[m.start('outcome'):]
        codes = [int(c) for c in re.findall(r'\bexit (\d+)', said if said.startswith('t') else m['outcome'])]
        code = next((c for c in codes if c), codes[0] if codes else None)
        if m['code'] and m['code'] != '-':
            code = int(m['code'])
        if m['outcome'].startswith('refused') and code is None:
            code = 2
        if not label or UNSAFE.search(label.lower()):
            label = 'withheld'
        if m['outcome'] in ('not run', 'NOT RUN', 'no hold attempted'):
            rows[label] = (label, 'NOT RUN', None, None)
        else:
            rows[label] = (label, result_of(code), code if code is None or code <= 255 else 255, None)
    return list(rows.values())


class Menu:
    """A menu run as its supervisor sees it (tools/leg_stop.py): the choice, the exit code and the menu's own log."""

    def __init__(self, command, names=(), out=print):
        self.logs = REPO / 'local/test-menu'
        self.out = out
        after = next((command[i + 1:] for i, a in enumerate(command) if a.endswith('test-menu.sh')), [])
        self.choice = after[0] if after and NAME.fullmatch(after[0]) else 'menu'
        self.before = self.listing()
        self.run = start('menu:' + self.choice, names, out)

    def listing(self):
        return set(self.logs.glob('*.log')) if self.logs.is_dir() else set()

    def env(self):
        return {PARENT: self.run.id} if self.run else {}

    def end(self, code):
        if not self.run:
            return code
        with quiet(self.out):
            new = [p for p in self.listing() - self.before]
            # Two new logs: another menu of this checkout ran, and a guess could give this run its steps.
            steps = menu_steps(new[0].read_text(errors='replace')) if len(new) == 1 else None
            self.run.end(code, steps, known=steps is not None)
        send(self.out)
        return code


# --- sending -----------------------------------------------------------------------------------------------------

def address(env=None):
    env = os.environ if env is None else env
    if env.get('MARSCOM_RESULTS'):
        return None if env['MARSCOM_RESULTS'] == 'off' else env['MARSCOM_RESULTS']
    bare = Path(env.get('MARSCOM_BARE_REPOS') or '/opt/repos') / 'mARScom-results.git'
    return str(bare) if bare.is_dir() else None


def waiting(spool):
    """{file: record} of the runs that ended. A run whose process is gone ended without a result: UNKNOWN, exit 3."""
    ready = {}
    for path in sorted(Path(spool).glob('*.json')):
        try:
            doc = json.loads(path.read_text())
            pid, born = doc.pop('process')
            if doc['ended'] is None:
                if born is not None and started_at(pid) == born:
                    continue
                doc.update(exit=3, result='UNKNOWN')
            validate(doc)
            if path.stem != doc['run']:
                raise ValueError('wrong name')
        except FileNotFoundError:
            continue
        except (OSError, ValueError, KeyError, TypeError):
            with contextlib.suppress(OSError):
                path.rename(path.with_suffix('.bad'))    # kept for a person, and it cannot hold up the others
            continue
        ready[path] = doc
    return ready


def place(doc):
    return Path('runs') / doc['started'][:4] / doc['started'][5:7] / f'{doc["started"].replace(":", "")}-{doc["run"]}.json'


def tip(tree, where, deadline):
    """Fetch the results. False for a new repository with no main yet."""
    if not git('ls-remote', where, 'refs/heads/main', cwd=tree, deadline=deadline):
        return False
    git('fetch', '-q', '--no-tags', '--depth=1', where, 'refs/heads/main', cwd=tree, deadline=deadline)
    return True


def push(where, docs, deadline):
    """Add the records in one commit on the tip of main. Each has its own name, so two computers never conflict."""
    with tempfile.TemporaryDirectory(prefix='run-record-') as tree:
        git('init', '-q', tree, deadline=deadline)
        pause = .2
        while True:
            if tip(tree, where, deadline):
                git('checkout', '-q', '-f', '--detach', 'FETCH_HEAD', cwd=tree, deadline=deadline)
            else:
                git('checkout', '-q', '--orphan', 'first', cwd=tree, deadline=deadline)
            for doc in docs:
                path = Path(tree) / place(doc)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(validate(doc), indent=1) + '\n')
            git('add', '-A', '--', 'runs', cwd=tree, deadline=deadline)
            if not git('status', '--porcelain', cwd=tree, deadline=deadline):
                return      # an earlier send arrived and its answer was lost
            git('-c', 'user.name=mARScom harness', '-c', 'user.email=harness@localhost', 'commit', '-q', '-m',
                f'{len(docs)} run record{"s" if len(docs) != 1 else ""}', cwd=tree, deadline=deadline)
            try:
                git('push', '-q', where, 'HEAD:refs/heads/main', cwd=tree, deadline=deadline)
                return
            except subprocess.CalledProcessError as exc:
                # Another computer was first: take its tip and try again. Any other refusal is a fault to show.
                if not re.search(r'fetch first|non-fast-forward|cannot lock ref|incorrect old value|failed to update ref',
                                 exc.stderr or '') or time.monotonic() + pause >= deadline:
                    raise
            time.sleep(pause * (1 + os.getpid() % 7 / 7))
            pause = min(pause * 1.5, 2)


def send(out=print, spool=None, env=None):
    """Send what waits, and drop each record only after it arrived. True when nothing is left to send."""
    env = os.environ if env is None else env
    spool = Path(spool or SPOOL)
    if env.get(PARENT) or not spool.is_dir():
        return True             # the run that started this one sends for both
    sent = False
    with quiet(out):
        with open(spool / 'send.lock', 'a') as lock:
            deadline = time.monotonic() + SEND_S
            while True:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError('another send of this checkout is still busy') from None
                    time.sleep(.1)
            ready = waiting(spool)
            if not ready:
                return True
            where = address(env)
            if not where:
                out(f'run record: {len(ready)} kept in {spool}: no results repository on this computer')
                return False
            push(where, list(ready.values()), deadline)
            for path in ready:
                path.unlink(missing_ok=True)
            sent = True
            out(f'run record: {len(ready)} sent')
    if not sent:
        out(f'run record: not sent, kept in {spool} for the next run')
    return sent


# --- reading -----------------------------------------------------------------------------------------------------

def show(count, out=print):
    where = address()
    if not where:
        out('run record: no results repository on this computer: set MARSCOM_RESULTS')
        return 2
    with tempfile.TemporaryDirectory(prefix='run-record-') as tree:
        deadline = time.monotonic() + 60
        try:
            git('init', '-q', tree, deadline=deadline)
            docs = []
            if tip(tree, where, deadline):
                git('checkout', '-q', '--detach', 'FETCH_HEAD', cwd=tree, deadline=deadline)
                for path in sorted(Path(tree).glob('runs/*/*/*.json'), key=lambda p: p.name, reverse=True)[:count]:
                    docs.append(validate(json.loads(path.read_text())))
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
            out(f'run record: cannot read the results: {(getattr(exc, "stderr", None) or str(exc)).strip()}')
            return 3
    for doc in docs:
        steps = doc['steps']
        bad = [f'{s["id"]} {s["result"]}' for s in steps or [] if s['result'] != 'PASS']
        took = f'{doc["seconds"]:.0f} s' if doc['seconds'] is not None else 'no end'
        said = 'steps not known' if steps is None else f'{len(steps) - len(bad)}/{len(steps)} steps passed'
        out(f'{doc["started"]}  {doc["result"]:14} {doc["kind"]:18} {(doc["suite"] or "?")[:12]}  {took}, {said}'
            + (f': {", ".join(bad)}' if bad else ''))
    if not docs:
        out('no run is recorded yet')
    return 0


def main(argv):
    if argv == ['send']:
        return 0 if send() else 3
    if argv == ['where']:
        print(address() or 'none: records stay on this computer')
        return 0
    if argv[:1] == ['show'] and len(argv) <= 2 and all(a.isdigit() and int(a) for a in argv[1:]):
        return show(int(argv[1]) if argv[1:] else 20)
    print(__doc__.strip(), file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
