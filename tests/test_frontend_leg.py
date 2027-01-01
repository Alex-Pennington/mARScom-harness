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
import re
import shlex
import subprocess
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
    """A fake ssh: the units of each station. It fails the test on any command that is not the read of the units."""

    READ = re.compile(r"systemctl show( -p \w+)+( [\w-]+\.service)+\Z")

    def __init__(self, **units):
        self.units, self.asked = units, []

    def __call__(self, station, cmd, timeout=30):
        if not self.READ.match(cmd):
            raise AssertionError(f"{station}: not a read: {cmd}")
        self.asked.append(station)
        if station not in self.units:
            return 255, "no answer"
        blocks = []
        for unit in (w for w in cmd.split() if w.endswith(".service")):
            state = self.units[station].get(unit[:-len(".service")])
            blocks.append(f"Id={unit}\nLoadState={'loaded' if state else 'not-found'}\nActiveState={state or 'inactive'}\n")
        return 0, "\n".join(blocks)


ALL = {"gale-key-approver": "active", "gale-key": "active", "gale-appa-tx": "active"}
REFUSED = "refused: transmit services: "
FAULT = (" These services start with the computer, so this is a fault. Find the cause. Do not start a service by hand "
         "to pass the test.")


class Keyers(unittest.TestCase):
    """The transmit services before the first step that can transmit (issue #30)."""

    def check(self, **units):
        lines = []
        return L.check_keyers(run=Stations(**units), out=lines.append), lines

    def test_all_active_passes(self):
        self.assertEqual(self.check(gangleri=ALL, har=ALL), (0, []))

    def test_a_unit_that_is_not_installed_is_not_a_failure(self):
        self.assertEqual(self.check(gangleri=ALL, har={}), (0, []))
        self.assertEqual(self.check(gangleri=ALL, har={"gale-appa-tx": "active"}), (0, []))

    def test_a_unit_in_any_other_state_stops_and_is_named(self):
        for unit in ALL:
            for state in ("inactive", "failed", "activating", "deactivating", "reloading"):
                rc, lines = self.check(gangleri=dict(ALL, **{unit: state}), har={})
                self.assertEqual((rc, lines), (2, [f"{REFUSED}gangleri: {unit}.service is {state}.{FAULT}"]))

    def test_one_line_names_every_unit_on_both_stations(self):
        rc, lines = self.check(gangleri=dict(ALL, **{"gale-key": "failed"}), har={"gale-appa-tx": "inactive"})
        self.assertEqual((rc, lines), (2, [f"{REFUSED}gangleri: gale-key.service is failed; "
                                           f"har: gale-appa-tx.service is inactive.{FAULT}"]))

    def test_a_station_that_cannot_be_asked_stops_and_is_named(self):
        self.assertEqual(self.check(gangleri=ALL), (2, [REFUSED + "har cannot be asked."]))
        self.assertEqual(self.check(har={}), (2, [REFUSED + "gangleri cannot be asked."]))

    def test_an_answer_that_does_not_name_every_unit_is_no_answer(self):
        for out in ("", "Id=gale-key.service\nLoadState=not-found\nActiveState=inactive\n"):
            self.assertIsNone(station_read.keyers("har", lambda st, cmd: (0, out)), out)

    def test_a_read_that_failed_is_no_answer_whatever_it_printed(self):
        whole = Stations(har=ALL)("har", "systemctl show -p Id " + " ".join(station_read.KEYERS))[1]
        self.assertEqual(len(station_read.keyers("har", lambda st, cmd: (0, whole))), 3)
        self.assertIsNone(station_read.keyers("har", lambda st, cmd: (1, whole)))


class OnlyChoice6(unittest.TestCase):
    def main(self, argv=(), front_end=0, t6=True, **units):
        """main() with the front end step answered and a fake ssh; no process may start here."""
        fake, buf = Stations(**units), io.StringIO()
        with mock.patch.object(L, "run", return_value=front_end), mock.patch.object(L, "under_t6", return_value=t6), \
                mock.patch.object(station_read, "on", fake), \
                mock.patch.object(subprocess, "Popen", side_effect=AssertionError("a process was started")), \
                redirect_stdout(buf):
            rc = L.main(list(argv))
        return rc, fake.asked, buf.getvalue().splitlines()

    def test_choice_6_reads_both_stations_and_a_stopped_unit_is_exit_2(self):
        rc, asked, lines = self.main(gangleri=dict(ALL, **{"gale-key": "inactive"}), har={})
        self.assertEqual((rc, asked), (2, ["gangleri", "har"]))
        self.assertTrue(lines[0].startswith(REFUSED + "gangleri: gale-key.service is inactive."), lines)
        self.assertEqual(lines[-1], "the front end step: refused (exit 2)")

    def test_choice_6_passes_with_the_units_active(self):
        self.assertEqual(self.main(gangleri=ALL, har={})[:2], (0, ["gangleri", "har"]))

    def test_no_read_outside_choice_6_or_after_a_front_end_that_did_not_pass(self):
        for kw in ({"t6": False}, {"front_end": 1}, {"front_end": 2}, {"argv": ["--check"]}):
            self.assertEqual(self.main(**kw)[:2], (kw.get("front_end", 0), []), kw)

    UNKNOWN = "transmit services: the caller of this step is not known. The services are read, as in choice 6."

    def test_a_caller_that_is_not_known_is_said_and_the_units_are_read(self):
        rc, asked, lines = self.main(t6=None, gangleri=ALL, har={})
        self.assertEqual((rc, asked, lines), (0, ["gangleri", "har"], [self.UNKNOWN, "the front end step: exit 0"]))
        rc, asked, lines = self.main(t6=None, gangleri=dict(ALL, **{"gale-key": "inactive"}), har={})
        self.assertEqual((rc, lines[0], lines[-1]), (2, self.UNKNOWN, "the front end step: refused (exit 2)"))
        self.assertTrue(lines[1].startswith(REFUSED + "gangleri: gale-key.service is inactive."), lines)

    def test_a_known_caller_has_no_line_about_it(self):
        for t6 in (True, False):
            self.assertNotIn(self.UNKNOWN, self.main(t6=t6, gangleri=ALL, har={})[2], t6)

    def proc(self, *chain):
        """A /proc with a chain of processes from pid 100 up. Each is (command line, stat) as text; None: no such file."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for pid, (args, parent) in enumerate(chain, 100):
            os.mkdir(f"{tmp.name}/{pid}")
            for name, text in (("cmdline", None if args is None else "".join(a + "\0" for a in args)),
                               ("stat", None if parent is None else f"{pid} (a) b) S {parent} 0")):
                if text is not None:
                    with open(f"{tmp.name}/{pid}/{name}", "w") as fh:
                        fh.write(text)
        return tmp.name

    def test_a_chain_that_is_read_to_its_end_answers_yes_or_no(self):
        step, menu = (["bash"], 101), (["bash", "/x/scripts/test-menu.sh", "6"], 1)
        self.assertIs(L.under_t6(100, self.proc(step, menu)), True)
        self.assertIs(L.under_t6(100, self.proc(step, (["bash", "/x/scripts/test-menu.sh", "steps"], 1))), False)
        self.assertIs(L.under_t6(100, self.proc(step, (["init"], 0))), False)

    def test_a_chain_that_is_not_read_to_its_end_is_not_known(self):
        ok = (["bash"], 101)
        for what, chain in (("no such process", [ok]),
                            ("ended between the two reads", [(["bash"], None)]),
                            ("ended: no command line", [([], 1)]),
                            ("a higher parent ended", [ok, (["bash"], None)]),
                            ("no command line file", [(None, 1)]),
                            ("a stat that cannot be parsed", [(["bash"], "x")])):
            self.assertIsNone(L.under_t6(100, self.proc(*chain)), what)

    def test_choice_6_found_below_a_parent_that_cannot_be_read_is_choice_6(self):
        self.assertIs(L.under_t6(100, self.proc((["bash", "/x/scripts/test-menu.sh", "6"], 101))), True)

    def test_choice_6_is_known_from_the_processes_above_the_step(self):
        """A real menu process, with the step in a command substitution as c_frontend runs it."""
        ask = f"import sys; sys.path.insert(0, {os.path.dirname(L.__file__)!r}); import frontend_leg as L; print(L.under_t6())"
        with tempfile.TemporaryDirectory() as tmp:
            menu = os.path.join(tmp, "test-menu.sh")
            with open(menu, "w") as fh:
                fh.write(f'f() {{ local out; out=$({shlex.quote(sys.executable)} -I -c {shlex.quote(ask)}); echo "$out"; }}\nf\n')
            for args, t6 in ((["6"], True), (["steps", "frontend"], False), (["mode-matrix"], False), ([], False)):
                p = subprocess.run(["bash", menu, *args], capture_output=True, text=True, timeout=60)
                self.assertEqual(p.stdout.strip(), str(t6), (args, p.stderr))


if __name__ == "__main__":
    unittest.main()
