"""Offline tests of P0 and the P1 job library. No network.

    python3 -I proofs/p0/test_preflight.py
"""
import json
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

    def test_failed_in_both_arms_is_rejected(self):
        """Zero bytes, identical true, both receivers failed: no measurement."""
        self.write(failed="RunError: boom")
        code, out = self.verify()
        self.assertEqual(code, 1)
        self.assertIn("failed", out)

    def test_failed_in_one_arm_is_rejected(self):
        self.write()
        r = json.loads((self.att / "result.json").read_text())
        r["arms"]["cand"]["failed"] = "x"
        r["arms"]["cand"]["exact"] = H.exact(self.MODE, r["arms"]["cand"])
        r["identical"] = False
        (self.att / "result.json").write_text(json.dumps(r))
        self.assertEqual(self.verify()[0], 1)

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

    def test_summary_leaves_a_failed_result_out(self):
        self.write(failed="RunError: boom")
        r = subprocess.run([sys.executable, "-I", str(JOB / "summarize.py"), str(self.att)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        s = json.loads(r.stdout)
        self.assertEqual((s["segments_accepted"], len(s["refused"])), (0, 1))
        mode = next(m for m in s["modes"] if m["mode"] == self.MODE)
        self.assertEqual((mode["verdict"], mode["accepted"], mode["differ_segments"]), ("incomplete", 0, []))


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
