# SPDX-License-Identifier: GPL-3.0-or-later
"""Negative controls for the offline activation panel. No hardware or binary required."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools/offline'))
import activate
import verdict


class Activation(unittest.TestCase):
    def test_inventory_has_no_orphaned_floor(self):
        panel = json.loads((HERE / "activation.json").read_text())
        self.assertTrue(all(panel["cases"].values()))
        self.assertLessEqual(activate.PRIVATE, panel["cases"].keys())
        self.assertNotIn("mARScom-web", panel["revisions"])
        self.assertNotIn("mARScom-web-ARS", panel["revisions"])
        plan = activate.plan_for(panel)
        self.assertEqual(len(plan["cases"]), 557)
        result = verdict.authority.finish_receipts(plan, [])
        self.assertEqual(result["outcome"], "NOT RUN")
        self.assertFalse(result["qualified"])

    def test_tap_retains_names_and_skips(self):
        data = "ok 1 - ran\nok 2 - absent # SKIP\nnot ok 3 - broken\n1..3\n"
        self.assertEqual([(r[0], r[1]) for r in activate.tap(data)],
                         [("ran", "PASS"), ("absent", "NOT RUN"), ("broken", "FAIL")])

    def test_tap_incomplete(self):
        for data in ("ok 1 - ran\n", "ok 1 - ran\n1..2\n", "ok 1 - ran\n1..1",
                     "ok 2 - ran\n1..1\n", "ok 1 - ran\nBail out!\n1..1\n"):
            with self.subTest(data=data), self.assertRaises(ValueError):
                list(activate.tap(data))

    def test_no_native_success_from_empty_or_wrong_program(self):
        for text in ("", "test_forms: all checks passed\n",
                     "CHECK failed\ntest_setup_status: all checks passed\n"):
            self.assertFalse(activate.completed("bP/test_setup_status", text))
        self.assertTrue(activate.completed("bP/test_setup_status", "test_setup_status: all checks passed\n"))

    def test_workflow_must_reach_all_transfers(self):
        files = {"1": "4bf5122f344554c53bde2ebb8cd2b7e3d1600ad631c385a5d7cce23c7785459a",
                 "64": "4fd817dcaa16924ddf8b172da321a4189440c800686d043b25121267078c9d45",
                 "512": "d7abbd3c7fdcbb571142e318a34ee5b67f1ed2ccd438d07a49cba76507edb264",
                 "1024": "85c1a4ba1d2345309bd0038e835f0536a88851fbd14c7ed266b958bd5180898f"}
        doc = dict(received=4, duplicates=0, invalid_refused=2, machine_mode=False,
                   forms=["x"], acked_files=files)
        self.assertTrue(activate.completed(activate.WORKFLOW, json.dumps(doc)))
        for bad in [dict(acked_files=dict.fromkeys(files, "")), dict(acked_files=list(files)),
                    dict(acked_files={**files, "1": files["64"]}), dict(acked_files={}),
                    dict(forms=["x", "x"]), dict(forms=[""]), dict(forms=[1]), dict(forms="x"),
                    dict(duplicates=False), dict(machine_mode=True)]:
            with self.subTest(bad=bad):
                self.assertFalse(activate.completed(activate.WORKFLOW, json.dumps({**doc, **bad})))
        # Loss of one complete delivery must invalidate even a zero-exit wrapper.
        for key in files:
            remaining = dict(files)
            del remaining[key]
            self.assertFalse(activate.completed(activate.WORKFLOW,
                                               json.dumps(dict(doc, acked_files=remaining))))
        for text in ["", "[]", '{"forms":["y"],' + json.dumps(doc)[1:]]:
            self.assertFalse(activate.completed(activate.WORKFLOW, text))

    def test_reject_non_loopback_environment(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "dev"
            for devices in ("", "eth0: data", "lo: data\neth0: data"):
                path.write_text("header\nheader\n" + devices)
                with self.assertRaisesRegex(ValueError, "offline namespace"):
                    activate.require_loopback(path)

    def test_callbacks_not_the_wrappers_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            case = path / "test_callbacks.py"
            case.write_text("""import unittest
class Sample(unittest.TestCase):
    @unittest.skip("missing binary")
    def test_not_run(self):
        pass
    def test_ok(self):
        self.assertTrue(True)
""")
            stream = path / "results.jsonl"
            proc = subprocess.run([sys.executable, "-IB", HERE.parent / "tools/offline/activate_unit.py", case, stream],
                                  cwd=path, timeout=10, capture_output=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            got = [json.loads(s)[:2] for s in stream.read_text().splitlines()]
            self.assertEqual(got, [["Sample.test_not_run", "NOT RUN"], ["Sample.test_ok", "PASS"]])

    def test_wrong_pair_cannot_launch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run = activate.Run(json.loads((HERE / "activation.json").read_text()), root, root)
            with self.assertRaisesRegex(ValueError, "need station"):
                run.snapshot(root, root)
            self.assertEqual(run.history, [])


if __name__ == "__main__":
    unittest.main()
