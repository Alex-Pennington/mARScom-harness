# SPDX-License-Identifier: GPL-3.0-or-later
"""Load the candidate harness by path, without shadowing the installed runner."""
import contextlib
import ctypes
import importlib.util
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

HARNESS = Path(__file__).resolve().parents[1] / 'harness.py'
if Path(sys.argv[0]).resolve() == HARNESS and hasattr(sys.modules['__main__'], 'finish_receipts'):
    authority = sys.modules['__main__']
else:
    _spec = importlib.util.spec_from_file_location('_harness_receipts', HARNESS)
    authority = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(authority)

# Receipts and decisions are defined only in tools/harness.py. This module
# supplies the process supervisor, shared by the isolated review commands.
digest = authority.digest
duration = authority.duration
make_plan = authority.make_plan
row = authority.row
binding = authority.binding
BIND = authority.BIND


def _supervise(parent, command):
    """Linux subreaper in its own process. Descendants may start new sessions.

    Only this process reaps its children. Never signal another test holder.
    The outer deadline includes a separate ceiling on this cleanup loop.
    """
    interrupted = False
    child = None

    def stop(*_):
        nonlocal interrupted
        interrupted = True
        if child is not None and child.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(child.pid, signal.SIGTERM)

    for sig in (signal.SIGHUP, signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, stop)
    prctl = ctypes.CDLL(None, use_errno=True).prctl
    if prctl(36, 1, 0, 0, 0) or prctl(1, signal.SIGTERM, 0, 0, 0):  # CHILD_SUBREAPER, PDEATHSIG
        raise OSError(ctypes.get_errno(), 'cannot supervise descendants')
    if os.getppid() != parent or interrupted:
        return 125
    pid = os.getpid()
    children = Path(f'/proc/{pid}/task/{pid}/children')
    def adopted_pids():
        try:
            return children.read_text().split()
        except FileNotFoundError:
            # As in tools/test_slot.py, some kernels have no task/children.
            found = []
            for status in Path('/proc').glob('[0-9]*/status'):
                try:
                    fields = status.read_bytes().splitlines()
                except (FileNotFoundError, PermissionError, ProcessLookupError):
                    continue
                if any(line.split() == [b'PPid:', str(pid).encode()] for line in fields):
                    found.append(status.parent.name)
            return found

    child = subprocess.Popen(command, process_group=0)
    if interrupted:
        stop()
    while child.poll() is None and not interrupted:
        time.sleep(.025)
    if interrupted:
        with contextlib.suppress(subprocess.TimeoutExpired):
            child.wait(timeout=.3)
    # With no concurrent reaper a PID stays ours through the kill, even if the
    # leader exits first. Once descendants die we adopt their children in turn.
    while True:
        try:
            if os.waitpid(-1, os.WNOHANG)[0]:
                continue
        except ChildProcessError:
            rc = child.returncode
            return 125 if rc is None else rc if rc >= 0 else 128 - rc
        for adopted in adopted_pids():
            with contextlib.suppress(ProcessLookupError):
                os.kill(int(adopted), signal.SIGKILL)
        time.sleep(.01)


def bounded(command, cwd, log, *, timeout, cleanup_timeout=5, env=None, progress=60):
    """Return (exit, cleanup confirmed, duration). The log survives cancellation."""
    if not all(duration(x) and x > 0 for x in (timeout, cleanup_timeout, progress)):
        raise ValueError('need finite positive time budgets')
    start = time.monotonic()
    interrupted = None

    def cancel(sig, _):
        nonlocal interrupted
        interrupted = sig

    with contextlib.ExitStack() as stack:
        out = stack.enter_context(open(log, 'xb'))
        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            stack.callback(signal.signal, sig, signal.signal(sig, cancel))
        proc = subprocess.Popen([sys.executable, '-IB', str(Path(__file__).resolve()),
                                 str(os.getpid()), *command],
                                cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=out,
                                stderr=subprocess.STDOUT, start_new_session=True)
        report_at = start + progress
        while not interrupted:
            now = time.monotonic()
            if now >= start + timeout:
                break
            if now >= report_at:
                print(f'waiting for supervisor {proc.pid} ({now-start:.1f}s elapsed, {log})',
                      file=sys.stderr, flush=True)
                report_at = now + progress
            try:
                rc = proc.wait(timeout=min(.1, start + timeout - now))
            except subprocess.TimeoutExpired:
                continue
            if not interrupted:
                return rc, rc >= 0, time.monotonic() - start
        proc.terminate()
        try:
            rc = proc.wait(timeout=cleanup_timeout)
            clean = rc >= 0
        except subprocess.TimeoutExpired:
            # Keep the subreaper to finish reaping rather than orphaning a worker.
            clean = False
        out.write(f'\nstopped: signal={interrupted}, timeout={timeout}, cleanup={clean}\n'.encode())
        return (128 + interrupted if interrupted else 5), clean, time.monotonic() - start


if __name__ == '__main__':
    sys.exit(_supervise(int(sys.argv[1]), sys.argv[2:]))
