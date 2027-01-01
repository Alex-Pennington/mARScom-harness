#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for choice 6's front-end step (tools/frontend_leg.py, issue #116): the station side asks gale-rx's control socket for
`frontend` (with check, it writes nothing), saga judges each station's answer (0 pass, 1 a pair still differs after its
write, 2 a read that failed or a refusal), and the exit is the worst station's.

  PYTHONDONTWRITEBYTECODE=1 python3 -I tests/test_frontend_leg.py
"""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "tools"))

import frontend_leg as L  # noqa: E402
import station_read  # noqa: E402

OK = {"ok": True, "vfo": "A", "checked": 13, "written": []}
WROTE = {"ok": True, "vfo": "A", "checked": 13, "written": [
    {"addr": "0148", "what": "14M IPO/ATT", "before": "3046", "after": "0046"}]}
NOT_APPLIED = {"ok": False, "code": "not-applied", "reason": "0148 14M IPO/ATT: read 3046, wanted 0046"}
READ = {"ok": False, "code": "read", "reason": "no usable answer at 0068"}
MEMORY = {"ok": False, "code": "refused", "reason": "the radio is in memory mode"}


class Judge(unittest.TestCase):
    def judge(self, rep, check=False):
        lines = []
        return L.judge("gangleri", rep, lines.append, check), lines

    def test_a_radio_that_is_right_passes(self):
        rc, lines = self.judge(OK)
        self.assertEqual(rc, 0)
        self.assertIn("none needed writing", lines[0])

    def test_written_pairs_are_named_with_their_before_and_after(self):
        rc, lines = self.judge(WROTE)
        self.assertEqual(rc, 0)
        self.assertIn("0148 3046 to 0046", lines[0])

    def test_check_fails_on_a_difference_and_never_claims_a_write(self):
        rc, lines = self.judge(WROTE, check=True)
        self.assertEqual(rc, 1)
        self.assertIn("differs on 1 pair", lines[0])

    def test_a_pair_no_frame_may_carry_is_a_warn_and_the_step_passes(self):
        warn = "WARN 7M IPO (0110): the pair 2008 holds byte 08 (PTT on), which no frame carries, so it is not written; set it with the radio's panel IPO key"
        rep = dict(OK, blocked=[warn])
        for check in (False, True):
            rc, lines = self.judge(rep, check)
            self.assertEqual(rc, 0)
            self.assertIn("WARN 7M IPO", lines[0])
            self.assertTrue(lines[-1].startswith("PASS gangleri"))

    def test_a_pair_that_still_differs_is_a_failure(self):
        self.assertEqual(self.judge(NOT_APPLIED)[0], 1)

    def test_a_failed_read_and_a_refusal_are_exit_2_and_say_refused(self):
        for rep in (READ, MEMORY, {"ok": False, "reason": "unknown request"}):
            rc, lines = self.judge(rep)
            self.assertEqual(rc, 2, rep)
            self.assertTrue(lines[0].startswith("refused: gangleri"), lines)

    def test_no_dial_is_printed(self):
        for rep in (OK, WROTE, NOT_APPLIED, READ):
            rc, lines = self.judge(rep)
            self.assertNotRegex(" ".join(lines), r"\b\d{7,8}\b")


class Run(unittest.TestCase):
    def run_(self, answers, check=False):
        lines = []
        rc = L.run(("gangleri", "har"), lambda st, chk: answers[st], lines.append, check)
        return rc, lines

    def test_exit_is_the_worst_station(self):
        self.assertEqual(self.run_({"gangleri": OK, "har": WROTE})[0], 0)
        self.assertEqual(self.run_({"gangleri": OK, "har": NOT_APPLIED})[0], 1)
        self.assertEqual(self.run_({"gangleri": NOT_APPLIED, "har": READ})[0], 2)
        self.assertEqual(self.run_({"gangleri": READ, "har": OK})[0], 2)

    def test_both_stations_are_judged_even_after_a_failure(self):
        rc, lines = self.run_({"gangleri": READ, "har": OK})
        self.assertEqual(sum(1 for ln in lines if ln.startswith("== ")), 2)


class StationSide(unittest.TestCase):
    def side(self, asker, check=False):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = L.station_side(check, "/nowhere", asker)
        return rc, json.loads(buf.getvalue())

    def test_it_asks_for_frontend_and_prints_the_answer(self):
        seen = []
        rc, rep = self.side(lambda path, req: seen.append(req) or OK)
        self.assertEqual((rc, rep), (0, OK))
        self.assertEqual(seen, [{"cmd": "frontend"}])

    def test_check_asks_for_a_read_only_answer(self):
        seen = []
        self.side(lambda path, req: seen.append(req) or OK, check=True)
        self.assertEqual(seen, [{"cmd": "frontend", "check": True}])

    def test_a_socket_that_does_not_answer_is_exit_3(self):
        def asker(path, req):
            raise OSError("no socket")
        rc, rep = self.side(asker)
        self.assertEqual((rc, rep["ok"], rep["code"]), (3, False, "driver"))


class Stations:
    """A fake ssh: the units of each station, what a start makes of one, and Har's DUMMY LOAD."""

    def __init__(self, units, started="active", dummy="confirmed"):
        self.units, self.started, self.dummy, self.starts = units, started, dummy, []

    def __call__(self, station, cmd, timeout=30):
        if "dummy_load" in cmd:
            return 0, self.dummy + "\n"
        if cmd.startswith("sudo -n systemctl start "):
            unit = cmd.split()[-1]
            self.starts.append((station, unit))
            self.units[station][unit] = self.started
            return (0 if self.started == "active" else 1), ""
        if station not in self.units:
            return 255, "no answer"
        return 0, "".join(f"{u} {s}\n" for u, s in self.units[station].items())


def units(state):
    return {u: state for u in station_read.KEYERS}


class Keyers(unittest.TestCase):
    """The transmit services before the first step that can transmit (issue #30)."""

    def start(self, fake, locked=True):
        lines = []
        with mock.patch("test_slot.inherited_station", return_value=8 if locked else None):
            rc = station_read.start_keyers(lines.append, fake, wait=lambda s: None)
        return rc, lines

    def test_all_running_does_nothing(self):
        fake = Stations({"gangleri": units("active"), "har": {}}, dummy="none")
        self.assertEqual((self.start(fake, locked=False), fake.starts), ((0, []), []))

    def test_stopped_units_are_started_and_logged(self):
        fake = Stations({"gangleri": units("inactive"), "har": {}})
        rc, lines = self.start(fake)
        self.assertEqual(rc, 0, lines)
        self.assertEqual(fake.starts, [("gangleri", u) for u in station_read.KEYERS])
        self.assertIn("transmit services: gangleri: gale-key.service is inactive: starting it", lines)
        self.assertIn("transmit services: gangleri: gale-key.service is active", lines)

    def test_a_unit_that_is_not_installed_is_not_a_failure(self):
        fake = Stations({"gangleri": units("active"), "har": {"gale-appa-tx.service": "failed"}})
        self.assertEqual(self.start(fake)[0], 0)
        self.assertEqual(fake.starts, [("har", "gale-appa-tx.service")])

    def test_a_unit_that_does_not_become_active_stops_and_is_named(self):
        for after in ("failed", "activating", "inactive"):
            fake = Stations({"gangleri": units("inactive"), "har": {}}, started=after)
            rc, lines = self.start(fake)
            self.assertEqual(rc, 2, after)
            self.assertEqual(lines[-1], "refused: transmit services: gangleri: gale-key-approver.service did not "
                                        f"become active (it is {after})")
            self.assertEqual(len(fake.starts), 1)

    def test_nothing_starts_without_the_dummy_load_and_the_station_lock(self):
        for dummy, locked in (("none", True), ("", True), ("confirmed", False)):
            fake = Stations({"gangleri": units("inactive"), "har": {}}, dummy=dummy)
            rc, lines = self.start(fake, locked)
            self.assertEqual((rc, fake.starts), (2, []), lines)
            self.assertTrue(lines[0].startswith("refused: transmit services: "))

    def test_a_station_that_cannot_be_asked_stops(self):
        rc, lines = self.start(Stations({"gangleri": units("active")}))
        self.assertEqual((rc, lines), (2, ["refused: transmit services: har cannot be asked"]))


class OnlyChoice6(unittest.TestCase):
    def proc(self, *chain):
        """A /proc with a chain of processes, the first the parent of the step."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for i, args in enumerate(chain):
            os.mkdir(f"{tmp.name}/{100 + i}")
            with open(f"{tmp.name}/{100 + i}/cmdline", "wb") as fh:
                fh.write("\0".join(args).encode() + b"\0")
            with open(f"{tmp.name}/{100 + i}/stat", "w") as fh:
                fh.write(f"{100 + i} (a b) S {101 + i if i + 1 < len(chain) else 1} 0")
        return tmp.name

    def test_only_the_menu_choice_6_starts_them(self):
        for args, t6 in ((["6"], True), (["steps", "frontend"], False), (["mode-matrix"], False), ([], False)):
            proc = self.proc(["bash"], ["bash", "/x/scripts/test-menu.sh", *args])
            self.assertIs(L.under_t6(100, proc), t6, args)

    def test_main_starts_them_only_after_a_pass_in_choice_6(self):
        for rc, t6, argv, called in ((0, True, [], True), (0, False, [], False), (1, True, [], False),
                                     (0, True, ["--check"], False)):
            with mock.patch.object(L, "run", return_value=rc), mock.patch.object(L, "under_t6", return_value=t6), \
                    mock.patch.object(station_read, "start_keyers", return_value=2) as start, \
                    redirect_stdout(io.StringIO()):
                self.assertEqual(L.main(argv), 2 if called else rc)
            self.assertEqual(start.called, called, (rc, t6, argv))


if __name__ == "__main__":
    unittest.main()
