"""Offline tests of P0 and the P1 job library. No network.

    python3 -I proofs/p0/test_preflight.py
"""
import argparse
import json
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
JOB = HERE.parent / "p1" / "ring84-hour99"
CORE = HERE.parent / "p1" / "core1228-hour99"      # the job whose candidate is built as shipped
sys.path[:0] = [str(HERE), str(JOB)]
import hour99 as H  # noqa: E402
import preflight as P  # noqa: E402

LEDGER = {"pins": {"modem_base": "a" * 40, "modem_cand": "b" * 40},
          "candidate": {"files": ["x.h"], "macro": "RING"}}


def fake_compare(patch, files=("x.h",)):
    return lambda path: {"files": [{"filename": f, "patch": patch} for f in files], "ahead_by": 1, "behind_by": 0}


class Candidate(unittest.TestCase):
    def run_with(self, patch, files=("x.h",)):
        old = P.gh_json
        P.gh_json = fake_compare(patch, files)
        try:
            return P.check_candidate(None, LEDGER, None)
        finally:
            P.gh_json = old

    def test_guarded_addition_passes(self):
        r = self.run_with("@@ -1 +1 @@\n ctx\n+#ifdef RING\n+int a;\n+#endif\n")
        self.assertEqual(r["added_lines"], 3)

    def test_unguarded_addition_fails(self):
        with self.assertRaises(P.Fail):
            self.run_with("@@ -1 +1 @@\n+int a;\n")

    def test_other_macro_fails(self):
        with self.assertRaises(P.Fail):
            self.run_with("@@ -1 +1 @@\n+#ifdef OTHER\n+int a;\n+#endif\n")

    def test_removal_fails(self):
        with self.assertRaises(P.Fail):
            self.run_with("@@ -1 +1 @@\n-int a;\n")

    def test_extra_file_fails(self):
        with self.assertRaises(P.Fail):
            self.run_with("@@ -1 +1 @@\n+#ifdef RING\n+#endif\n", files=("x.h", "y.cpp"))


SHIPPED = {"pins": {"modem_base": "a" * 40, "modem_cand": "b" * 40},
           "candidate": {"files": ["x.h"], "macro": None, "as_shipped": True, "receivers_differ": ["appc_rx", "m110_lan"]}}


class AsShipped(unittest.TestCase):
    """A candidate built with no flag: exact file list, a descendant of the baseline, the expected binaries differ."""

    def candidate(self, ledger=SHIPPED, files=("x.h",), behind=0):
        old = P.gh_json
        P.gh_json = lambda path: dict(fake_compare("@@ -1 +1 @@\n-int a;\n+int b;\n", files)(path), behind_by=behind)
        try:
            return P.check_candidate(None, ledger, None)
        finally:
            P.gh_json = old

    def test_listed_files_pass(self):
        self.assertTrue(self.candidate()["as_shipped"])

    def test_extra_file_fails(self):
        with self.assertRaises(P.Fail):
            self.candidate(files=("x.h", "y.cpp"))

    def test_missing_file_fails(self):
        with self.assertRaises(P.Fail):
            self.candidate(files=())

    def test_candidate_behind_the_baseline_fails(self):
        with self.assertRaises(P.Fail):
            self.candidate(behind=1)

    def test_null_macro_without_as_shipped_fails(self):
        with self.assertRaises(P.Fail):
            self.candidate(dict(SHIPPED, candidate=dict(files=["x.h"], macro=None)))

    def flags(self, differ=("appc_rx", "m110_lan"), cxxflags="", build=None, same=("m110d_rx",)):
        d = Path(tempfile.mkdtemp(prefix="flags-test-"))
        self.addCleanup(shutil.rmtree, d)
        text = (CORE / "build.sh").read_text()
        (d / "build.sh").write_text(build(text) if build else text)
        ledger = dict(SHIPPED, pins={k: v for k, v in zip(("modem_base", "modem_cand"), dict(
            re.findall(r"^(BASE|CAND)=([0-9a-f]{40})$", text, re.M)).values())})
        names = ("m110_lan", "appc_rx", "m110d_rx")
        pins = dict(commits=ledger["pins"], candidate_cxxflags=cxxflags, receivers_differ=list(differ),
                    binaries={a: {n: "0" if n in same else a for n in names} for a in H.ARMS})
        (d / "pins.json").write_text(json.dumps(pins))
        return P.check_flags(d, ledger, argparse.Namespace(pins=str(d / "pins.json")))

    def test_shipped_build_passes(self):
        self.assertEqual(self.flags()["receivers_differ"], ["appc_rx", "m110_lan"])

    def test_control_receiver_that_differs_fails(self):
        with self.assertRaises(P.Fail):
            self.flags(differ=("appc_rx", "m110_lan", "m110d_rx"), same=())

    def test_identical_receiver_expected_to_differ_fails(self):
        with self.assertRaises(P.Fail):
            self.flags(differ=("m110_lan",), same=("appc_rx", "m110d_rx"))

    def test_hashes_that_contradict_the_list_fail(self):
        with self.assertRaises(P.Fail):
            self.flags(same=("appc_rx", "m110d_rx"))

    def test_bundle_with_flags_fails(self):
        with self.assertRaises(P.Fail):
            self.flags(cxxflags="-DRING")

    def test_build_script_with_a_define_fails(self):
        with self.assertRaises(P.Fail):
            self.flags(build=lambda t: t.replace('build base "$BASE" ""', 'export CXXFLAGS=-DRING\nbuild base "$BASE" ""'))


class Pattern(unittest.TestCase):
    def test_modes(self):
        self.assertEqual((len(H.SERIAL), len(H.APPC), len(H.APPD), len(set(H.MODES))), (13, 31, 55, 99))

    def test_unbroken_across_segments(self):
        for mode in ("600S", "D3S", "C9600VL"):
            a = b"".join(H.payload(mode, k) for k in range(4))
            self.assertEqual(a, (H._period_bytes(H.order(mode)) * 400)[:len(a)])

    def test_errors_positional(self):
        e = H.errors(b"\x00\x00\x00", b"\x01\x00")
        self.assertEqual((e["wrong"], e["missing"], e["extra"], e["bit_errors"]), (1, 8, 0, 9))

    def test_seeds_unique(self):
        seeds = {H.seed(m, k) for m in H.MODES for k in range(H.SEGMENTS)}
        self.assertEqual(len(seeds), 99 * H.SEGMENTS)


class Verifier(unittest.TestCase):
    """verify.py on a made-up attempt of a task that is not the smoke task."""
    MODE, SEG = "600S", 3

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="verify-test-"))
        for f in ("verify.py", "hour99.py"):
            shutil.copy(JOB / f, self.dir / f)
        self.binaries = {a: dict(m110_lan=a + "1" * 60, appc_rx=a + "2" * 60, m110d_rx=a + "3" * 60) for a in H.ARMS}
        self.commits = dict(modem_base="a" * 40, modem_cand="b" * 40)
        (self.dir / "pins.json").write_text(json.dumps(dict(commits=self.commits, binaries=self.binaries)))
        self.att = self.dir / "att"
        self.att.mkdir()

    def tearDown(self):
        shutil.rmtree(self.dir)

    def arm(self, arm, got, failed):
        sent = H.payload(self.MODE, self.SEG)
        rec = dict(binary=self.binaries[arm]["m110_lan"], failed=failed, found="none", messages=0, eom=False,
                   got_sha256=H.sha256(got), got_bytes=len(got), cpu_s=0.5, **H.errors(sent, got))
        rec["exact"] = H.exact(self.MODE, rec)
        return rec

    def write(self, got=b"", failed=None, stream=None):
        sent = H.payload(self.MODE, self.SEG)
        arms = {a: self.arm(a, got, failed) for a in H.ARMS}
        seed = H.seed(self.MODE, self.SEG)
        r = dict(schema="p1-ring84-segment/1", mode=self.MODE, segment=self.SEG, seed=seed, phase=H.phase(self.MODE, self.SEG),
                 bytes=len(sent), segment_s=H.SEGMENT_S, payload_sha256=H.sha256(sent), pins=self.commits,
                 order=list(H.ARMS) if seed % 2 == 0 else list(H.ARMS[::-1]), arms=arms, identical=True)
        (self.att / "result.json").write_text(json.dumps(r))
        for a in H.ARMS:
            (self.att / f"got-{a}.z").write_bytes(zlib.compress(got, 9) if stream is None else stream)

    def verify(self):
        r = subprocess.run([sys.executable, "-I", str(self.dir / "verify.py"), "--mode", self.MODE, "--segment", str(self.SEG),
                            "--seed", str(H.seed(self.MODE, self.SEG)), "--attempt-dir", str(self.att), "--exit", "0"],
                           capture_output=True, text=True, cwd=self.dir)
        return r.returncode, r.stdout

    def test_wrong_decode_without_failure_is_accepted(self):
        self.write()
        self.assertEqual(self.verify(), (0, "accept\n"))

    def set_arms(self, base_failed=None, cand_failed=None, cand_got=None):
        """Rewrite the attempt: the arms hold no data; a failed arm has the task's failed record. cand_got replaces the
        candidate's delivered bytes (record and stream both)."""
        sent = H.payload(self.MODE, self.SEG)
        r = json.loads((self.att / "result.json").read_text())
        for arm, failed in (("base", base_failed), ("cand", cand_failed)):
            got = cand_got if (arm == "cand" and cand_got is not None) else b""
            rec = self.arm(arm, got, failed)
            r["arms"][arm] = rec
            (self.att / f"got-{arm}.z").write_bytes(zlib.compress(got, 9))
        r["identical"] = H.same_arms(r["arms"]["base"], r["arms"]["cand"])
        (self.att / "result.json").write_text(json.dumps(r))
        return r

    def summary(self):
        r = subprocess.run([sys.executable, "-I", str(JOB / "summarize.py"), str(self.att)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        s = json.loads(r.stdout)
        return s, next(m for m in s["modes"] if m["mode"] == self.MODE)

    def test_failed_in_both_arms_is_accepted_and_the_verdict_is_failed(self):
        """Both receivers failed with the same message, so the task's flag says identical: the verdict is still failed."""
        self.write(failed="RunError: boom")
        self.assertEqual(self.verify(), (0, "accept\n"))
        s, mode = self.summary()
        self.assertEqual(s["segments_accepted"], 1)
        self.assertEqual((mode["verdict"], mode["failed_segments"], mode["differ_segments"]), ("failed", [self.SEG], []))
        self.assertEqual(s["verdicts"]["failed"], 1)
        self.assertEqual(s["verdicts"]["identical"], 0)
        self.assertEqual(mode["arms"]["cand"]["failed"], 1)
        self.assertEqual(mode["arms"]["base"]["failed_messages"], [dict(segment=self.SEG, message="RunError: boom")])

    def test_both_failed_is_failed_whatever_the_flag_says(self):
        self.write(failed="RunError: boom")
        r = json.loads((self.att / "result.json").read_text())
        self.assertTrue(r["identical"])
        self.assertEqual(H.segment_verdict(r), "failed")

    def test_failed_in_candidate_only_differs(self):
        self.write()
        self.set_arms(cand_failed="RunError: candidate crashed")
        self.assertEqual(self.verify(), (0, "accept\n"))
        s, mode = self.summary()
        self.assertEqual((mode["verdict"], mode["differ_segments"], mode["failed_segments"]), ("differs", [self.SEG], []))
        self.assertEqual((mode["arms"]["base"]["failed"], mode["arms"]["cand"]["failed"]), (0, 1))
        self.assertEqual(mode["arms"]["cand"]["failed_messages"][0]["message"], "RunError: candidate crashed")

    def test_failed_in_baseline_only_differs(self):
        self.write()
        self.set_arms(base_failed="RunError: baseline crashed")
        self.assertEqual(self.verify(), (0, "accept\n"))
        s, mode = self.summary()
        self.assertEqual((mode["verdict"], mode["differ_segments"]), ("differs", [self.SEG]))
        self.assertEqual((mode["arms"]["base"]["failed"], mode["arms"]["cand"]["failed"]), (1, 0))

    def test_failed_message_is_capped_in_the_summary(self):
        self.write(failed="x" * 400)
        r = json.loads((self.att / "result.json").read_text())
        r["arms"]["cand"]["failed"] = "y" * 900
        (self.att / "result.json").write_text(json.dumps(r))
        _, mode = self.summary()
        self.assertEqual(len(mode["arms"]["cand"]["failed_messages"][0]["message"]), 400)

    def test_failed_message_longer_than_the_task_keeps_is_rejected(self):
        self.write(failed="x" * 401)
        code, out = self.verify()
        self.assertEqual(code, 1)
        self.assertIn("failed is not a message", out)

    def test_overlong_stream_under_the_cap_is_accepted_with_its_extra_bits(self):
        sent = H.payload(self.MODE, self.SEG)
        got = sent + bytes(50_000)
        self.assertLess(len(got), 4 * len(sent) + 64 * 1024)
        self.write()
        self.set_arms(cand_got=got)
        self.assertEqual(self.verify(), (0, "accept\n"))
        _, mode = self.summary()
        self.assertEqual(mode["arms"]["cand"]["extra_bits"], 8 * 50_000)
        self.assertEqual(mode["verdict"], "differs")

    def test_stream_over_the_cap_is_rejected_with_its_reason(self):
        sent = H.payload(self.MODE, self.SEG)
        self.write(stream=zlib.compress(bytes(4 * len(sent) + 64 * 1024 + 1), 9))
        code, out = self.verify()
        self.assertEqual(code, 1)
        self.assertIn("gives more than", out)
        self.assertIn("reject:", out)

    def test_failed_smoke_task_is_rejected(self):
        """The smoke task demands an exact decode in both arms; a failure there is not a measurement."""
        sent = H.payload("2400S", 0)
        self.MODE, self.SEG = "2400S", 0
        self.write(failed="RunError: boom")
        code, out = self.verify()
        self.assertEqual(code, 1)
        self.assertIn("smoke", out)
        del sent

    def test_oversized_stream_is_rejected_by_the_bound(self):
        self.write(stream=zlib.compress(bytes(8_000_000), 9))
        code, out = self.verify()
        self.assertEqual(code, 1)
        self.assertIn("gives more than", out)

    def test_truncated_stream_is_rejected(self):
        self.write(stream=zlib.compress(b"abc" * 100)[:-4])
        self.assertEqual(self.verify()[0], 1)

    def test_oversized_result_is_rejected(self):
        self.write()
        (self.att / "result.json").write_bytes(b" " * (2 << 20) + b"{}")
        code, out = self.verify()
        self.assertEqual(code, 1)
        self.assertIn("longer than", out)

    def test_summary_refuses_an_unreadable_result_with_a_reason(self):
        self.write()
        (self.att / "result.json").write_text('{"schema": "other"}')
        s, _ = self.summary()
        self.assertEqual(s["segments_accepted"], 0)
        self.assertEqual(len(s["refused"]), 1)
        self.assertTrue(s["refused"][0]["reason"])


class Children(unittest.TestCase):
    """task.py leaves no child behind and sets the parent-death signal on each."""

    def setUp(self):
        import task
        self.T, self.popen, self.term = task, subprocess.Popen, signal.getsignal(signal.SIGTERM)
        task.Children.started.clear()
        task.Children.install()

    def tearDown(self):
        self.T.Children.reap()
        subprocess.Popen, _ = self.popen, signal.signal(signal.SIGTERM, self.term)

    def test_reap_kills_and_waits_for_a_running_child(self):
        p = subprocess.Popen(["sleep", "60"], stdin=subprocess.PIPE)
        self.assertIsNone(p.poll())
        self.assertEqual(self.T.Children.reap(), 1)
        self.assertIsNotNone(p.returncode)
        self.assertEqual(self.T.Children.reap(), 0)

    def test_every_child_has_the_parent_death_signal(self):
        code = "import ctypes,sys;v=ctypes.c_int();ctypes.CDLL(None).prctl(2,ctypes.byref(v));print(v.value)"
        p = subprocess.Popen([sys.executable, "-I", "-c", code], stdout=subprocess.PIPE, text=True)
        self.assertEqual(p.communicate()[0].strip(), str(int(signal.SIGKILL)))


if __name__ == "__main__":
    unittest.main()
