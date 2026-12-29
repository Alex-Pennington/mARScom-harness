import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'tools'))
import first_send_live as live

ACTIVE = 'ActiveState=active\nActiveEnterTimestampMonotonic=3100000\n'
# GALE_FIRST_SEND_EVIDENCE captured by the unmodified keyboard flow against the stub.
STUB = json.loads((HERE / 'fixtures/first-send.json').read_text())
# The same attempt as the step judges it: the other station holds the message.
GOOD = dict(STUB, received=True)


class Core:
    """One station's line API, with made-up values: the calls the step makes."""

    def __init__(self, address, book=(), keyer='answering'):
        self.address, self.keyer = address, keyer
        self.book = [dict(e) for e in book]
        self.rows = []
        self.asked = []

    def __call__(self, req):
        self.asked.append(req['cmd'])
        cmd = req['cmd']
        if cmd == 'key_status':
            return {'ok': True, 'keying': {'gale_key': self.keyer}}
        if cmd == 'services_list':
            return {'ok': True, 'services': [{'service': 'mars', 'worked': True, 'transmit': True}]}
        if cmd == 'status':
            return {'ok': True, 'station': self.address}
        if cmd == 'identity_get':
            return {'ok': True, 'identities': [{'service': 'mars', 'addresses': [self.address], 'file_found': True}]}
        if cmd == 'book_list':
            return {'ok': True, 'entries': [dict(e) for e in self.book]}
        if cmd == 'book_put':
            self.book.append({'name': req['name'], 'kind': 'station', 'call': req['call'], 'service': req['service']})
            return {'ok': True}
        if cmd == 'book_remove':
            self.book = [e for e in self.book if e['name'] != req['name']]
            return {'ok': True}
        if cmd == 'list':
            return {'ok': True, 'messages': [dict(r) for r in self.rows]}
        if cmd == 'get':
            rows = [dict(r) for r in self.rows if r['id'] == req['id']]
            return {'ok': bool(rows), 'messages': rows}
        raise AssertionError(cmd)


def row(direction, body='TEXT', ident='QQ9AAA-4', at=10):
    return {'id': ident, 'direction': direction, 'body': body, 'created_at': at}


class FirstSend(unittest.TestCase):
    def attempt(self, probe=ACTIVE * 2 + '42.5', audit=GOOD, status=0):
        output = []
        with tempfile.TemporaryDirectory() as scratch, patch.object(live.station_read, 'on', return_value=(0, 'plain\n' + probe)), \
                patch.object(live, 'browser', return_value=(status, audit)) as browser:
            rc = live.run('har', Path(scratch), output.append)
            path, = Path(scratch).glob('*.json')
            row = json.loads(path.read_text())
        self.assertEqual(row['result'], 'FAIL' if rc else 'PASS')
        self.assertEqual(browser.called, probe == ACTIVE * 2 + '42.5')
        return rc, row, output[0]

    def test_root_clock_on_both_hosts(self):
        # Run the actual remote shell with a fake LVM stack and systemd.
        fake = """
findmnt() { echo 253:1; }
lsblk() { test "$3" = /dev/block/253:1 || exit 1; printf '%s\\n' lvm DISK part disk; }
systemctl() {
  case "$*" in
    *-.mount) echo MOUNT ;;
    *) echo ActiveState=active; echo ActiveEnterTimestampMonotonic=550000000 ;;
  esac
}
cut() { echo 600; }
"""
        for station in live.LABELS:
            for disk, mount, age in [('crypt', 500, 100), ('crypt', 200, 400), ('crypt', 300, 300),
                                     ('part', 500, 600), ('crypt', 0, None), ('crypt', 601, None)]:
                def remote(host, command):
                    self.assertEqual(host, station)
                    script = fake.replace('DISK', disk).replace('MOUNT', str(mount * 1000000))
                    result = subprocess.run(['sh', '-c', script + command], capture_output=True, text=True)
                    return result.returncode, result.stdout

                with self.subTest(station=station, disk=disk, mount=mount), \
                        patch.object(live.station_read, 'on', side_effect=remote):
                    with tempfile.TemporaryDirectory() as scratch, \
                            patch.object(live, 'browser', return_value=(0, GOOD)) as browser:
                        rc = live.run(station, Path(scratch), out=lambda _: None)
                        row = json.loads(next(Path(scratch).glob('*.json')).read_text())
                    self.assertEqual(row['boot_age_s'], age)
                    self.assertEqual(rc, 0 if age == 100 else 2)
                    self.assertEqual(browser.called, age == 100)

    def test_each_unit_is_read_from_its_own_manager(self):
        # As systemd answers on a station: a manager that does not have the unit says inactive, 0.
        fake = """
findmnt() { echo 259:2; }
lsblk() { echo part; echo disk; }
systemctl() {
  case "$*" in
    '--user show appliance-core.service '*|'--system show gale-kiosk.service '*)
      echo ActiveState=active; echo ActiveEnterTimestampMonotonic=5000000 ;;
    *) echo ActiveState=inactive; echo ActiveEnterTimestampMonotonic=0 ;;
  esac
}
cut() { echo 42.5; }
"""
        def remote(_, command):
            result = subprocess.run(['sh', '-c', fake + command], capture_output=True, text=True)
            return result.returncode, result.stdout

        with patch.object(live.station_read, 'on', side_effect=remote):
            self.assertEqual(live.boot('gangleri'), (42.5, ''))

    def test_disk_check_fails_closed(self):
        for reply in [(1, ''), (0, 'unknown')]:
            with patch.object(live.station_read, 'on', return_value=reply):
                self.assertEqual(live.check_disk('gangleri'), 2)

    def test_recent_boot_required(self):
        for raw, reason in [('300', 'uptime'), ('nan', 'uptime')]:
            rc, row, msg = self.attempt(ACTIVE * 2 + raw)
            self.assertEqual(rc, 2)
            self.assertIn(reason, msg)
            self.assertEqual(row['keystrokes'], 0)
        for bad in ('inactive', '0', '999999999'):
            unit = ACTIVE.replace('active', bad) if bad == 'inactive' else ACTIVE.replace('3100000', bad)
            self.assertEqual(self.attempt(ACTIVE + unit + '42.5')[0], 2)

    def test_cold_screen_required_even_on_zero_exit(self):
        rc, _, msg = self.attempt(audit=dict(GOOD, cold=False))
        self.assertEqual(rc, 2)
        self.assertIn('cold MAIN', msg)

    def test_confirmation_and_bound_required(self):
        for audit in (dict(GOOD, confirmed=False), dict(GOOD, keydowns=[1] * 12), dict(GOOD, keydowns=[]), {}, dict(GOOD, keydowns=True)):
            self.assertNotEqual(self.attempt(audit=audit)[0], 0)
        self.assertNotEqual(self.attempt(status=1)[0], 0)

    def walk_it(self, mine, peer, audit=STUB, status=0, arrives=None, during=None):
        """browser() for har against two made-up cores: Playwright is replayed, and arrives is the row that the other
        station has after it."""
        def replay(argv, cwd, env, timeout):
            self.assertIn('--project=first-send-live', argv)
            self.assertEqual(env['GALE_WEB_URL'], f'http://127.0.0.1:{live.walk.WEB_PORT}/')
            self.assertEqual(env['GALE_API'], '1')
            self.name = env['GALE_FIRST_SEND_NAME']
            self.assertIn(self.name, [e['name'] for e in mine.book])
            if during:
                during()
            mine.rows.append(row('out'))
            if arrives:
                peer.rows.append(arrives)
            Path(env['GALE_FIRST_SEND_EVIDENCE']).write_text(json.dumps(dict(audit, id='QQ9AAA-4')))
            return status, 'private browser diagnostic'

        with patch.object(live.walk, '_free_port', side_effect=[1, 2]), patch.object(live.walk, 'open_tunnel') as tunnel, \
                patch.object(live.emcon_start, 'line_ask', side_effect=lambda port: {1: mine, 2: peer}[port]), \
                patch.object(live, 'in_emcon'), patch.object(live, 'RECEIVE_S', 0), \
                patch.object(live.walk, '_run_group', side_effect=replay), patch.object(live.walk, '_stop') as stop:
            try:
                return live.browser('har')
            finally:
                self.assertEqual([c.args[:2] for c in tunnel.call_args_list], [('har', True), ('gangleri', False)])
                self.assertEqual(stop.call_count, 2)

    def test_live_replays_stub_audit_through_walk(self):
        mine, peer = Core('QQ9AAA'), Core('QQ9BBB')
        rc, audit = self.walk_it(mine, peer, arrives=row('in', at=20))
        self.assertEqual((rc, audit['received'], self.name), (0, True, 'A'))
        self.assertEqual(mine.book, [])  # what the step added is gone
        rc, result, _ = self.attempt(audit=dict(audit, private='discard', screen_state='sent', screen_receipted=False))
        self.assertEqual(rc, 0)
        self.assertRegex(result.pop('commit'), r'^[a-f0-9]{40}$')
        self.assertTrue(result.pop('utc').endswith('+00:00'))
        self.assertEqual(result, dict(mode='first-send', station='B', boot_age_s=42.5, keystrokes=11, received=True,
                                      screen_state='sent', screen_receipted=False, result='PASS'))
        self.assertNotIn('QQ9', json.dumps(result))

    def test_a_local_sent_with_nothing_at_the_other_station_fails(self):
        for arrives in (None, row('in', body='OTHER', at=20), row('in', ident='QQ9AAA-3', at=20), row('out', at=20)):
            mine, peer = Core('QQ9AAA'), Core('QQ9BBB')
            _, audit = self.walk_it(mine, peer, arrives=arrives)
            self.assertFalse(audit['received'], arrives)
            rc, result, said = self.attempt(audit=dict(audit, screen_state='unacked', screen_receipted=False))
            self.assertEqual((rc, result['received'], result['screen_state'], result['keystrokes']),
                             (1, False, 'unacked', 11))
            self.assertIn('other station', said)
        # A browser report cannot claim the receipt for itself.
        _, audit = self.walk_it(Core('QQ9AAA'), Core('QQ9BBB'), audit=dict(STUB, received=True))
        self.assertFalse(audit['received'])

    def test_a_message_the_other_station_had_before_is_not_new(self):
        mine, peer = Core('QQ9AAA'), Core('QQ9BBB')
        peer.rows.append(row('in'))
        self.assertFalse(self.walk_it(mine, peer)[1]['received'])

    def test_a_name_that_is_there_is_used_and_left(self):
        have = {'name': 'B', 'kind': 'station', 'call': 'QQ9BBB', 'service': 'mars'}
        other = {'name': 'A', 'kind': 'station', 'call': 'QQ9CCC', 'service': 'mars'}
        mine = Core('QQ9AAA', [other, have])
        self.walk_it(mine, Core('QQ9BBB'))
        self.assertEqual((self.name, mine.book), ('B', [other, have]))
        self.assertNotIn('book_put', mine.asked)
        # A taken letter is not overwritten.
        mine = Core('QQ9AAA', [other])
        self.walk_it(mine, Core('QQ9BBB'))
        self.assertEqual((self.name, mine.book), ('B', [other]))

    def test_the_added_name_is_removed_on_every_path(self):
        def fail():
            raise live.walk.DriverError('made up')

        mine = Core('QQ9AAA')
        with self.assertRaises(live.walk.DriverError):
            self.walk_it(mine, Core('QQ9BBB'), during=fail)
        self.assertEqual(mine.book, [])
        mine = Core('QQ9AAA')
        self.assertEqual(self.walk_it(mine, Core('QQ9BBB'), status=1)[0], 1)
        self.assertEqual(mine.book, [])
        # A name that cannot be removed is said, and fails the step.
        stuck = Core('QQ9AAA')
        keep = stuck.__call__
        ask = lambda req: {'ok': False} if req['cmd'] == 'book_remove' else keep(req)
        with self.assertRaises(live.NotRemoved):
            with live.book_name(ask, 'mars', 'QQ9BBB'):
                pass

    def test_a_keyer_that_does_not_run_is_refused_before_the_first_key(self):
        mine = Core('QQ9AAA', keyer='not answering')
        with self.assertRaises(live.Refused):
            self.walk_it(mine, Core('QQ9BBB'))
        self.assertNotIn('book_put', mine.asked)
        for reply in ({'ok': False, 'error': 'unknown cmd'}, {'ok': True}, {'ok': True, 'keying': {}},
                      {'ok': True, 'keying': {'gale_key': 'none'}}, {'ok': True, 'keying': {'gale_key': 'busy'}}):
            live.keyer_runs(lambda _r, r=reply: r)
        with patch.object(live, 'boot', return_value=(42.5, '')), tempfile.TemporaryDirectory() as scratch, \
                patch.object(live, 'browser', side_effect=live.Refused('the keyer of the sending station does not run')):
            said = []
            self.assertEqual(live.run('har', Path(scratch), said.append), 2)
            self.assertIn('keyer', said[0])

    def test_a_station_not_in_emcon_after_the_restart_fails(self):
        on = {'ok': True, 'emcon': True, 'emcon_cause': 'restart'}
        idle = {'core_start_ns': 9, 'fitted': True, 'ok': True, 'keyed': False, 'last_key_ns': 0, 'grants': []}
        live.in_emcon('har', lambda _r: on, lambda: idle)
        for status, record in ((dict(on, emcon=False), idle), (dict(on, emcon_cause='operator'), idle),
                               (on, dict(idle, last_key_ns=9)), (on, None)):
            with self.assertRaises(live.NotInEmcon):
                live.in_emcon('har', lambda _r, s=status: s, lambda r=record: r)
        with patch.object(live, 'boot', return_value=(42.5, '')), tempfile.TemporaryDirectory() as scratch, \
                patch.object(live, 'browser', side_effect=live.NotInEmcon('not in EMCON')):
            self.assertEqual(live.run('har', Path(scratch), lambda _s: None), 1)

    def test_the_limit_of_each_case(self):
        """After a restart F11 and y count: at most 11. With EMCON released already: fewer than 10."""
        for after, most in ((True, 11), (False, 9)):
            for n, ok in ((0, False), (1, True), (most, True), (most + 1, False)):
                self.assertIs(live.within(dict(STUB, after_restart=after, keydowns=[1] * n)), ok, (after, n))
        rc, row, _ = self.attempt(audit=dict(GOOD, keydowns=[1] * 12))
        self.assertEqual((rc, row['keystrokes'], row['result']), (1, 12, 'FAIL'))

    def test_a_file_that_does_not_name_its_case_is_refused(self):
        for bad in (None, 'true', 1):
            self.assertFalse(live.within(dict(STUB, after_restart=bad)))
            self.assertEqual(self.attempt(audit=dict(GOOD, after_restart=bad))[0], 2)
        rc, _, said = self.attempt(audit={k: v for k, v in GOOD.items() if k != 'after_restart'})
        self.assertEqual(rc, 2)
        self.assertIn('did not report after_restart', said)

    def test_the_live_step_is_the_case_after_a_restart(self):
        rc, _, said = self.attempt(audit=dict(GOOD, after_restart=False, keydowns=[1] * 9))
        self.assertEqual(rc, 2)
        self.assertIn('after a restart', said)


if __name__ == '__main__':
    unittest.main()
