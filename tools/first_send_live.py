"""Stage 8 row 3.3. Never an unattended queue step.
Before reboot, run python3 -I tools/first_send_live.py --check-disk gangleri|har.
On encrypted stations a person at the host must enter the disk passphrase.
After the attended reboot run scripts/test-menu.sh first-send-live --station gangleri|har
within 300s of root mount on encrypted hosts or kernel boot otherwise.

The named station sends; the other one receives. To is a one-letter name in the sender's station book, added when the
book has none for the other station and removed at the end. A pass needs the count of keys and, for the same attempt,
a new received message on the other station with the message's ID and exact text. The delivery state on the sender's
screen is recorded as the screen has it. The result holds no call, address, ID or text.
"""
import contextlib
import datetime as dt
import json
import math
import os
from pathlib import Path
import string
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import agent_walk as walk
import emcon_start
import station_read
from power_primitive import ROOT_DISK

LABELS = {'gangleri': 'A', 'har': 'B'}
MAX_AGE = 300
# Alex, 2026-12-28: after a restart the release of EMCON (F11 and y) counts, and the send takes at most 11 keys.
# With EMCON released already it takes fewer than 10.
AFTER_RESTART, RELEASED = 11, 9
RECEIVE_S = 120   # how long the other station has to hold the message
# The state words of the sender's OUTBOX row (the core's). Recorded as shown: "sent" or "unacked" is not delivery.
STATES = ('queued', 'held', 'written', 'sending', 'sent', 'unacked', 'delivered', 'acked', 'failed', 'cancelled',
          'expired')
# appliance-core serves gale-web. Monotonic activation times are microseconds since
# boot, immune to the wall clock stepping when the terminal synchronizes.
# The core is a unit of the station's user (station_read.py reads it so too), the kiosk a unit of the system.
UNITS = ('appliance-core.service', 'gale-kiosk.service')
MANAGER = {'appliance-core.service': '--user', 'gale-kiosk.service': '--system'}
PROBE = f"""disk=$(
{ROOT_DISK}
) || exit 1
set -e
if [ "$disk" = encrypted ]; then
  systemctl show -p ActiveEnterTimestampMonotonic --value -- -.mount
else
  echo plain
fi
{chr(10).join(f'systemctl {MANAGER[u]} show {u} -p ActiveState -p ActiveEnterTimestampMonotonic' for u in UNITS)}
cut -d' ' -f1 /proc/uptime"""


def check_disk(station):
    rc, raw = station_read.on(station, ROOT_DISK)
    if rc or raw.strip() not in ('plain', 'encrypted'):
        print('REFUSED: cannot verify root disk. Do not reboot.')
        return 2
    print(f'{station}: {raw.strip()} root. Never queue first-send-live.')
    if raw.strip() == 'encrypted':
        print('Reboot needs a person at the host to enter the disk passphrase.')
    return 0


def boot(station):
    rc, raw = station_read.on(station, PROBE)
    if rc:
        return None, 'cannot read terminal uptime and unit activation times'
    lines = raw.splitlines()
    try:
        uptime = float(lines.pop())
        if not math.isfinite(uptime) or uptime < 0:
            raise ValueError
    except (ValueError, IndexError):
        return None, 'invalid terminal uptime'
    try:
        root = lines.pop(0)
        mounted = 0 if root == 'plain' else int(root)
        if root != 'plain' and not 0 < mounted <= uptime * 1_000_000:
            raise ValueError
    except (IndexError, ValueError):
        return None, 'cannot verify root mount activation'
    age = uptime - mounted / 1_000_000
    if age >= MAX_AGE:
        clock = 'time since root mount' if mounted else 'terminal uptime'
        return age, f'{clock} must be under {MAX_AGE}s. Retry after an attended reboot.'
    if len(lines) != 2 * len(UNITS):
        return age, 'missing unit activation data'
    for i, unit in enumerate(UNITS):
        try:
            fields = dict(line.split('=', 1) for line in lines[i*2:i*2+2])
            entered = int(fields['ActiveEnterTimestampMonotonic'])
        except (ValueError, KeyError):
            return age, f'cannot verify {unit} activation'
        if fields.get('ActiveState') != 'active' or not mounted < entered <= uptime * 1_000_000:
            return age, f'{unit} must be active with an activation after boot'
    return age, ''


class NotInEmcon(RuntimeError):
    """The station does not follow the rule that each start is in EMCON."""


def in_emcon(station, ask, read=None):
    """Before the operator's keys: EMCON is on by the restart, and nothing was keyed since the core started."""
    s = ask({'cmd': 'status'})
    if s.get('emcon') is not True or s.get('emcon_cause') != 'restart':
        raise NotInEmcon('the station is not in EMCON after the restart')
    bad = emcon_start.key_problems((read or emcon_start.ssh_read(station))())
    if bad:
        raise NotInEmcon('; '.join(bad))


class Refused(RuntimeError):
    """Refused before the operator's keys. Its words name no call."""


class NotRemoved(RuntimeError):
    """The name this step added to the sender's book is still there."""


class _Io:
    """One station's line API, as agent_walk asks a station."""

    def __init__(self, ask):
        self.api = ask


def keyer_runs(ask):
    """Refuses when the core says that the keyer does not answer. A core that does not say is not judged by this."""
    reply = ask({'cmd': 'key_status'})
    keying = reply.get('keying') if isinstance(reply, dict) else None
    if isinstance(keying, dict) and keying.get('gale_key') == 'not answering':
        raise Refused('the keyer of the sending station does not run')


def other_station(station, ask, peer_ask):
    """(service, the address the other station has in it): the run's one service, read from both cores."""
    peer = next(s for s in LABELS if s != station)
    service = walk.rt_service({station: _Io(ask), peer: _Io(peer_ask)},
                              {'SERVICE': os.environ.get(walk.SUITE_ENV_PREFIX + 'SERVICE', '')}, (station, peer))
    address = walk.service_address(peer_ask, service)[0]
    if not address:
        raise Refused('the other station has no address in the service of the run')
    return service, address


def book_entries(ask):
    reply = ask({'cmd': 'book_list'})
    if reply.get('ok') is not True:
        raise Refused("the sender's station book cannot be read")
    return reply.get('entries') or []


@contextlib.contextmanager
def book_name(ask, service, address):
    """A one-letter name of the sender's book for the other station. One that is there is used and left; else one is
    added, and removed on every way out."""
    entries = book_entries(ask)
    for e in entries:
        name = str(e.get('name', ''))
        if len(name) == 1 and name.isalpha() and e.get('kind') == 'station' and e.get('call') == address \
                and (e.get('service') or e.get('world')) == service:
            yield name
            return
    taken = {str(e.get('name', '')).upper() for e in entries}
    name = next((c for c in string.ascii_uppercase if c not in taken), None)
    if not name:
        raise Refused("the sender's station book has no one-letter name free")
    try:
        # Inside the try: an add whose reply is lost is removed too.
        if ask({'cmd': 'book_put', 'name': name, 'kind': 'station', 'call': address, 'service': service}).get('ok') is not True:
            raise Refused("the sender's station book refused the name for the other station")
        yield name
    finally:
        try:
            ask({'cmd': 'book_remove', 'name': name})
            left = any(str(e.get('name', '')).upper() == name for e in book_entries(ask))
        except (OSError, ValueError, Refused):
            left = True
        if left:
            raise NotRemoved("the name added to the sender's station book could not be removed: remove it by hand")


def in_box(ask):
    """{id: time of arrival} of the newest received messages."""
    reply = ask({'cmd': 'list', 'dir': 'in', 'include_processed': 'Y', 'limit': '1000'})
    if reply.get('ok') is not True:
        raise Refused("the other station's in box cannot be read")
    return {m.get('id'): m.get('created_at', 0) for m in reply.get('messages') or [] if m.get('direction') == 'in'}


def row_of(ask, message_id, direction):
    reply = ask({'cmd': 'get', 'id': message_id})
    rows = reply.get('messages') if reply.get('ok') is True else None
    row = rows[0] if rows else {}
    return row if row.get('id') == message_id and row.get('direction') == direction else {}


def received(ask, peer_ask, message_id, before, wait=None, sleep=time.sleep, clock=time.monotonic):
    """The other station has a new received message with this attempt's ID and the exact text the sender holds. An ID
    that was in its in box before the keys is not new (a sender's numbers start again after a fresh setup)."""
    if not message_id or message_id in before:
        return False
    text = row_of(ask, message_id, 'out').get('body')
    if not text:
        return False
    newest = max(before.values(), default=0)
    end = clock() + (RECEIVE_S if wait is None else wait)
    while True:
        row = row_of(peer_ask, message_id, 'in')
        if row:
            return row.get('body') == text and row.get('created_at', 0) >= newest
        if clock() >= end:
            return False
        sleep(2)


def within(audit):
    """The count of keydowns is in the limit of its case. A file that does not name its case is not."""
    after = audit.get('after_restart')
    return type(after) is bool and 0 < len(audit.get('keydowns', [])) <= (AFTER_RESTART if after else RELEASED)


def browser(station):
    """(Playwright's exit status, its evidence, with what the other station holds as 'received')."""
    peer = next(s for s in LABELS if s != station)
    with tempfile.TemporaryDirectory() as scratch:
        evidence = Path(scratch) / 'audit.json'
        port, peer_port = walk._free_port(), walk._free_port()
        peer_logs = Path(scratch) / 'peer'
        peer_logs.mkdir()
        tunnels = []
        try:
            tunnels.append(walk.open_tunnel(station, True, port, None, scratch))
            tunnels.append(walk.open_tunnel(peer, False, peer_port, None, str(peer_logs)))
            ask, peer_ask = emcon_start.line_ask(port), emcon_start.line_ask(peer_port)
            in_emcon(station, ask)
            keyer_runs(ask)
            service, address = other_station(station, ask, peer_ask)
            with book_name(ask, service, address) as name:
                before = in_box(peer_ask)
                env = dict(os.environ, GALE_WEB_URL=f'http://127.0.0.1:{walk.WEB_PORT}/',
                           GALE_API=str(port), GALE_FIRST_SEND_EVIDENCE=str(evidence), GALE_FIRST_SEND_NAME=name,
                           GALE_FIRST_SEND_OUTPUT=str(Path(scratch) / 'output'))
                # Never relay a Playwright diagnostic or page snapshot to the menu log.
                rc, _ = walk._run_group(['node_modules/.bin/playwright', 'test', '--project=first-send-live',
                                         'first-send.spec.ts'], walk.GALE_WEB, env=env, timeout=150)
                audit = json.loads(evidence.read_text()) if evidence.exists() else {}
                if audit:
                    audit['received'] = received(ask, peer_ask, audit.get('id'), before)
            return rc, audit
        finally:
            for tunnel in tunnels:
                walk._stop(tunnel)


def run(station, results=ROOT / 'local/test-results', out=print):
    now = dt.datetime.now(dt.timezone.utc)
    label = LABELS[station]
    commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    age, reason = boot(station)
    count = 0
    rc = 2
    # Three separate records: the keys at the sender, the text at the receiver, the state on the sender's screen.
    arrived = state = receipted = None
    if not reason:
        try:
            status, audit = browser(station)
            events = audit.get('keydowns', [])
            if not isinstance(events, list) or any(type(n) is not int or n <= 0 for n in events):
                raise ValueError
            count = len(events)
            arrived = audit.get('received') is True if audit else None
            if 'screen_state' in audit:
                state = audit['screen_state'] if audit['screen_state'] in STATES else 'other'
                receipted = audit.get('screen_receipted') is True
            if not audit:
                reason = 'browser did not report a start screen'
            elif audit.get('cold') is not True:
                reason = 'start screen was not cold MAIN in OPERATE'
            elif type(after := audit.get('after_restart')) is not bool:
                reason = 'browser did not report after_restart'
            elif not after:
                reason = 'the live step is the case after a restart'
            elif status or audit.get('confirmed') is not True or not within(audit):
                rc, reason = 1, f'first send not confirmed in at most {AFTER_RESTART} keydowns, EMCON release included'
            elif not arrived:
                rc, reason = 1, 'the other station does not have the message of this attempt'
            else:
                rc = 0
        except NotInEmcon as e:
            rc, count, reason = 1, 0, str(e)
        except (Refused, walk._NoService) as e:
            count, reason = 0, str(e)
        except NotRemoved as e:
            rc, reason = 1, str(e)
        except (OSError, subprocess.SubprocessError, walk.DriverError, ValueError, AttributeError):
            count, reason = 0, 'tunnel, browser or audit read failed'
    result = 'FAIL' if rc else 'PASS'
    row = dict(mode='first-send', station=label, commit=commit, utc=now.isoformat(),
               keystrokes=count, received=arrived, screen_state=state, screen_receipted=receipted,
               result=result, boot_age_s=age)
    results.mkdir(parents=True, exist_ok=True)
    path = results / f'first-send-{label}-{now:%Y%m%dT%H%M%S%fZ}.json'
    path.write_text(json.dumps(row) + '\n')
    out(f'first-send {label} {result} ({count} keydowns)' + (f' {reason}' if reason else ''))
    return rc


if __name__ == '__main__':
    if sys.argv[1:] in (['--help'], ['-h']):
        print(__doc__)
        sys.exit(0)
    if len(sys.argv) == 3 and sys.argv[1] == '--check-disk' and sys.argv[2] in LABELS:
        sys.exit(check_disk(sys.argv[2]))
    if not sys.stdin.isatty():
        print(__doc__)
        sys.exit(2)
    if len(sys.argv) != 2 or sys.argv[1] not in LABELS or not os.getenv('GALE_STATION_LOCK_FD'):
        sys.exit('Use scripts/test-menu.sh first-send-live --station NAME')
    sys.exit(run(sys.argv[1]))
