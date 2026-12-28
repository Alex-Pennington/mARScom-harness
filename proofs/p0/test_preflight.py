"""Offline tests of P0 and the P1 job library. No network.

    python3 -I proofs/p0/test_preflight.py
"""
import sys
import unittest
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


if __name__ == "__main__":
    unittest.main()
