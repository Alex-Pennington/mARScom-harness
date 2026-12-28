"""Offline tests of record.py, compare.py and view.py on small synthetic fixtures. Standard library and git only.

    python3 -I proofs/ledger/test_ledger.py
"""
import contextlib
import copy
import hashlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.dont_write_bytecode = True
import compare as C  # noqa: E402
import record as R  # noqa: E402
import view as V  # noqa: E402

WORK = HERE.parent / ".work"          # ignored by git; never the temp directory
BASE, CAND, OTHER = "a" * 40, "b" * 40, "c" * 40
REQUEST = "1-abc"


def sha(data):
    return hashlib.sha256(data).hexdigest()


class Tmp(unittest.TestCase):
    def setUp(self):
        WORK.mkdir(exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=WORK)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.dir = self.root / "proofs" / "ledger"
        self.dir.mkdir(parents=True)

    def save(self, name, obj):
        (self.dir / name).write_bytes(R.dump(obj))


def detail(run, modes=("A", "B")):
    arm = dict(outcomes="o", exact=2, wrong=0, missing=0, extra=0)
    return dict(schema="p1-run-detail/1", run=run, segments_per_mode=2, segment_s=60,
                modes=[dict(mode=m, accepted=2, inputs="i", arms=dict(base=dict(arm), cand=dict(arm))) for m in modes])


def receipt(run):
    return dict(run=run, status="complete", cluster_state="completed", modem_base=BASE, modem_cand=CAND,
                test={n: "h" for n in C.MEASURING + ("numpy.whl",)},
                processor=dict(type="board", arch="arm", kernel="1", python="3"),
                build=dict(cxxflags=dict(base="", cand="-DX")), limits=dict(peak_ram_mib=1), bundle_sha256="z")


class Compare(Tmp):
    def pair(self, edit=None, edit_detail=None):
        receipts, details = [receipt("a"), receipt("b")], [detail("a"), detail("b")]
        if edit:
            edit(receipts[1])
        if edit_detail:
            edit_detail(details[1])
        for r, d in zip(receipts, details):
            self.save(f"{r['run']}-detail.json", d)
            data = (self.dir / f"{r['run']}-detail.json").read_bytes()
            r["detail"] = dict(file=f"proofs/ledger/{r['run']}-detail.json", sha256=sha(data))
        self.save("job.json", dict(schema="proof-ledger/1", job="j", receipts=receipts))

    def run_it(self, a="a", b="b"):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = C.main([a, b, "--ledger-dir", str(self.dir)])
        return code, out.getvalue()

    def refused(self, words, edit=None, edit_detail=None):
        self.pair(edit, edit_detail)
        code, out = self.run_it()
        self.assertEqual(code, 2, out)
        self.assertIn("NOT COMPARABLE", out)
        self.assertIn(words, out)

    def test_same(self):
        self.pair()
        code, out = self.run_it()
        self.assertEqual(code, 0, out)
        self.assertIn("NOT a continuous hour", out)
        self.assertIn("same in 2 of 2", out)

    def test_candidates_differ(self):
        def edit(d):
            d["modes"][0]["arms"]["cand"].update(outcomes="p", wrong=7)
        self.pair(edit_detail=edit)
        code, out = self.run_it()
        self.assertEqual(code, 1, out)
        self.assertIn("A differs", out)
        self.assertIn("wrong 7", out)
        self.assertIn("Baselines delivered the same in 2 of 2", out)

    def test_soft_differences_and_skipped_modes(self):
        self.pair(lambda r: r.update(modem_base=OTHER, limits=dict(peak_ram_mib=2)),
                  lambda d: d["modes"][1].update(accepted=1, inputs=None))
        code, out = self.run_it()
        self.assertEqual(code, 0, out)
        self.assertIn("memory limit MiB: 1 / 2", out)
        self.assertIn(f"baseline commit: {BASE} / {OTHER}", out)
        self.assertIn("Not compared, incomplete in either run: B.", out)

    def test_measuring_files(self):
        for name in ("verify.py", "summarize.py", "task.py", "numpy.whl"):
            self.refused(f"measuring test files differ: {name}", lambda r: r["test"].update({name: "other"}))
        self.refused("absent: summarize.py", lambda r: r["test"].pop("summarize.py"))
        self.refused("the NumPy wheel", lambda r: r["test"].pop("numpy.whl"))
        self.refused("measuring file hashes are absent", lambda r: r.pop("test"))

    def test_processor(self):
        for key in ("type", "arch"):
            self.refused(f"processor {key} differs", lambda r: r["processor"].update({key: "x"}))
            self.refused(f"processor {key} is absent", lambda r: r["processor"].pop(key))
        self.refused("processor arch is absent or mixed", lambda r: r["processor"].update(arch=["a", "b"]))

    def test_modes_plan_and_input(self):
        self.refused("mode list differs", edit_detail=lambda d: d["modes"].pop())
        self.refused("segment plan differs", edit_detail=lambda d: d.update(segment_s=30))
        self.refused("the input differs in: B", edit_detail=lambda d: d["modes"][1].update(inputs="j"))
        self.refused("digests are absent in: A", edit_detail=lambda d: d["modes"][0].update(inputs=None))
        self.refused("digests are absent in: A",
                     edit_detail=lambda d: d["modes"][0]["arms"]["cand"].update(outcomes=None))
        self.refused("no mode is complete in both runs",
                     edit_detail=lambda d: [m.update(accepted=0, inputs=None) for m in d["modes"]])

    def test_status_and_detail(self):
        self.refused("stopped", lambda r: r.update(status="stopped"))
        self.refused("stopped", lambda r: r.update(cluster_state="interrupted"))
        self.refused("run status is absent", lambda r: r.pop("status"))
        self.pair()
        (self.dir / "b-detail.json").write_text("{}")
        self.assertIn("detail file is absent", self.run_it()[1])
        (self.dir / "b-detail.json").unlink()
        self.assertEqual(self.run_it()[0], 2)
        self.assertIn("exactly one receipt", self.run_it("a", "nothing")[1])


def passing(**over):
    r = dict(run="r1", status="complete", cluster_state="completed", modem_base=BASE, modem_cand=CAND,
             ended_utc="2030-01-01T00:00:00Z", segments_planned=5940, segments_accepted=5940,
             verdicts=dict(identical=99, differs=0, failed=0, incomplete=0), missing_segments={})
    r.update(over)
    return r


ARMS = dict(base=dict(commit=BASE, features_on=[], not_exercised=[]),
            cand=dict(commit=CAND, features_on=[dict(name="Ring", pr=1)], not_exercised=["x"]))


class View(Tmp):
    def text(self, *receipts, extra=(), cores=()):
        self.save("job.json", dict(schema="proof-ledger/1", job="j", arms=ARMS, receipts=list(receipts)))
        for name, data in extra:
            self.save(name, data)
        self.save("cores.json", [dict(commit=c, what="w") for c in cores])
        return V.render(self.dir)

    def test_pass_needs_the_figures(self):
        self.assertEqual(V.verdict(passing()), "passed")
        for over, want in (
                (dict(verdicts=dict(identical=98, differs=1, failed=0, incomplete=0)), "complete, 1 modes differ"),
                (dict(verdicts=dict(identical=98, differs=0, failed=0, incomplete=0)), "incomplete"),
                (dict(segments_accepted=5939), "incomplete"),
                (dict(missing_segments={"A": [1]}), "incomplete"),
                (dict(status="incomplete"), "incomplete"),
                (dict(status="stopped"), "stopped, not a result"),
                (dict(cluster_state="interrupted"), "stopped, not a result")):
            self.assertEqual(V.verdict(passing(**over)), want, over)
        self.assertIn("not passed", V.verdict(passing(verdicts=dict(identical=98, failed=1))))

    def test_incomplete_and_stopped_are_never_shown_as_passed(self):
        text = self.text(passing(status="stopped"), passing(run="r2", segments_accepted=5), cores=[CAND])
        self.assertIn("## Which core commit last passed\n\n- none", text)
        self.assertNotIn(": passed", text)
        self.assertNotIn("Passed as candidate", text)

    def test_core_commits(self):
        text = self.text(passing(), cores=[CAND, BASE, OTHER])
        self.assertIn("NOT a continuous hour", text)
        self.assertIn("Passed as candidate in r1, with this switched on: Ring (PR #1).", text)
        self.assertIn("Its default build has no run.", text)
        self.assertIn("Only served as the baseline: exact count not recorded in r1.", text)
        self.assertIn("Has no run.", text)
        self.assertNotIn("|", text)

    def test_newest_first(self):
        text = self.text(passing(), passing(run="r2", ended_utc="2031-01-01T00:00:00Z"))
        self.assertLess(text.index("### r2"), text.index("### r1"))

    def test_prepared_not_run(self):
        arms = dict(base=dict(commit=BASE, features_on=[]), cand=dict(commit=OTHER, features_on=[]))
        text = self.text(extra=[("core.json", dict(schema="proof-ledger/1", job="core", arms=arms, receipts=[]))],
                         cores=[OTHER])
        self.assertIn("core: prepared, not run", text)
        self.assertIn("Prepared, not run: core.", text)
        self.assertNotIn(": passed", text)

    def test_check(self):
        self.text(passing())
        out = self.root / "proofs" / "RUNS.md"
        args = ["--ledger-dir", str(self.dir), "--out", str(out)]
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(V.main(args + ["--check"]), 1)
            self.assertEqual(V.main(args), 0)
            self.assertEqual(V.main(args + ["--check"]), 0)
            out.write_text(out.read_text() + "edit\n")
            self.assertEqual(V.main(args + ["--check"]), 1)


HOUR99 = b'MODES = ["75S", "75L"]\nSEGMENTS = 2\nSEGMENT_S = 60\ndef receiver(mode):\n    return "serial"\n'


class Record(Tmp):
    def setUp(self):
        super().setUp()
        self.pins = dict(commits=dict(modem_base=BASE, modem_cand=CAND), candidate_cxxflags="-DX",
                         binaries=dict(base=dict(m110_lan="bin-a"), cand=dict(m110_lan="bin-b")),
                         receivers_differ=["m110_lan"])
        self.bundle = self.root / "bundle.zip"
        with zipfile.ZipFile(self.bundle, "w") as z:
            for name, data in (("hour99.py", HOUR99), ("task.py", b"t"), ("verify.py", b"v"), ("numpy.whl", b"n"),
                               ("conformance/runner_lib.py", b"r"), ("pins.json", json.dumps(self.pins).encode())):
                z.writestr(name, data)
        self.bsha = sha(self.bundle.read_bytes())
        self.job = self.root / f"{REQUEST}-1"
        (self.job / "accepted").mkdir(parents=True)
        (self.job / "context").write_text(json.dumps(dict(bundle=self.bsha, workload="p/w-v3")))
        for mode, k in (("75S", 0), ("75S", 1), ("75L", 0)):
            self.result(mode, k)
        self.cluster = self.root / "cluster"
        files = {"workloads/p/w-v3/summarize.py": "s", "provision/enroll.py": R.BOARD,
                 "workloads/p/w-v3/job.yaml": "resources:\n  cpus: 1\n  peak_ram_mib: 320\n"}
        for name, text in files.items():
            (self.cluster / name).parent.mkdir(parents=True, exist_ok=True)
            (self.cluster / name).write_text(text)
        git = ["git", "-C", str(self.cluster), "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
        for cmd in (["init", "-q"], ["add", "workloads", "provision"], ["commit", "-qm", "t"]):
            subprocess.run(git + cmd, check=True)
        commit = subprocess.check_output(git + ["rev-parse", "HEAD"], text=True).strip()
        (self.dir / "s.json").write_text("summary")
        self.receipt = dict(
            request=REQUEST, workload="p/w-v3", job_commit=commit, bundle_sha256=self.bsha, modem_base=BASE,
            modem_cand=CAND, segments_planned=4, segments_accepted=3,
            summary=dict(file="proofs/ledger/s.json", sha256=sha(b"summary")),
            verdicts=dict(identical=1, differs=0, failed=0, incomplete=1),
            verdict_modes=dict(differs=[], failed=[], incomplete=["75L"]), missing_segments={"75L": [1]},
            differing_segments={}, failed_arm_segments={})

    def result(self, mode, k, bundle=None, pins=None):
        arm = dict(got_sha256="g", found=mode, messages=1, eom=True, failed=None, exact=True, wrong=0, missing=0,
                   extra=0)
        r = dict(mode=mode, segment=k, input_sha256=f"{mode}{k}", pins=pins or self.pins["commits"],
                 arms=dict(base=dict(arm, binary="bin-a"), cand=dict(arm, binary="bin-b")))
        m = dict(bundle=bundle or self.bsha, task=f"seg/{mode}/{k:02d}", arch="aarch64", kernel="1", python="3")
        with zipfile.ZipFile(self.job / "accepted" / f"{mode}{k}.zip", "w") as z:
            z.writestr("metrics.json", json.dumps(m))
            z.writestr("attempt/result.json", json.dumps(r))

    def record(self):
        self.save("job.json", dict(schema="proof-ledger/1", job="j", receipts=[self.receipt]))
        return R.record(self.dir / "job.json", REQUEST, self.job, self.bundle, self.cluster)

    def files(self):
        return {p.name: p.read_bytes() for p in self.dir.iterdir()}

    def test_records_and_reruns_identically(self):
        self.assertEqual(self.record(), "j-v3")
        first = self.files()
        self.assertEqual(R.record(self.dir / "job.json", REQUEST, self.job, self.bundle, self.cluster), "j-v3")
        self.assertEqual(self.files(), first)
        got = json.loads(first["job.json"])["receipts"][0]
        self.assertEqual(got["limits"], dict(peak_ram_mib=320))
        self.assertEqual(got["processor"]["type"], R.BOARD)
        self.assertEqual(sorted(got["test"]), ["conformance/runner_lib.py", "hour99.py", "numpy.whl",
                                               "summarize.py", "task.py", "verify.py"])
        modes = json.loads(first["j-v3-detail.json"])["modes"]
        self.assertIsNotNone(modes[0]["inputs"])
        self.assertIsNone(modes[1]["inputs"])
        self.assertIsNone(modes[1]["arms"]["cand"]["outcomes"])
        for key, value in self.receipt.items():
            self.assertEqual(got[key], value)

    def refuses(self, words):
        self.save("job.json", dict(schema="proof-ledger/1", job="j", receipts=[self.receipt]))
        before = self.files()
        with self.assertRaisesRegex(R.Refused, words):
            R.record(self.dir / "job.json", REQUEST, self.job, self.bundle, self.cluster)
        self.assertEqual(self.files(), before)

    def test_refuses_each_receipt_mismatch(self):
        good = copy.deepcopy(self.receipt)
        for key, value, words in (
                ("bundle_sha256", "0" * 64, "bundle's SHA-256"), ("modem_base", OTHER, "modem_base"),
                ("modem_cand", OTHER, "modem_cand"), ("workload", "p/other", "another workload"),
                ("segments_accepted", 4, "segments_accepted"), ("segments_planned", 5, "segments_planned"),
                ("verdicts", dict(identical=2), "verdicts"), ("verdict_modes", dict(incomplete=[]), "verdict_modes"),
                ("missing_segments", {}, "missing_segments"), ("differing_segments", {"75S": [0]}, "differing"),
                ("failed_arm_segments", {"75S": [0]}, "failed_arm"),
                ("summary", dict(file="proofs/ledger/s.json", sha256="0"), "summary file")):
            self.receipt = dict(copy.deepcopy(good), **{key: value})
            self.refuses(words)

    def test_refuses_a_result_of_another_bundle_or_commit(self):
        self.result("75L", 0, bundle="0" * 64)
        self.refuses("another bundle")
        self.result("75L", 0, pins=dict(modem_base=BASE, modem_cand=OTHER))
        self.refuses("other commits")


if __name__ == "__main__":
    unittest.main()
