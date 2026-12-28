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
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.dont_write_bytecode = True
import checks as K  # noqa: E402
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


NAMES = tuple(f"M{i}" for i in range(99))


def detail(run, modes=NAMES, per=60):
    arm = dict(outcomes="o", exact=per, wrong=0, missing=0, extra=0)
    return dict(schema="p1-run-detail/1", run=run, segments_per_mode=per, segment_s=60,
                modes=[dict(mode=m, accepted=per, inputs="i", arms=dict(base=dict(arm), cand=dict(arm))) for m in modes])


def short(receipt_, detail_, mode=1, n=1):
    """Drop n segments of one mode, in the receipt and the detail alike."""
    detail_["modes"][mode].update(accepted=60 - n, inputs=None)
    receipt_.update(status="incomplete", segments_accepted=5940 - n,
                    missing_segments={detail_["modes"][mode]["mode"]: list(range(n))},
                    verdicts=dict(identical=98, differs=0, failed=0, incomplete=1))


def receipt(run):
    return dict(run=run, status="complete", cluster_state="completed", modem_base=BASE, modem_cand=CAND,
                segments_planned=5940, segments_accepted=5940, missing_segments={}, differing_segments={},
                failed_arm_segments={}, verdict_modes=dict(differs=[], failed=[], incomplete=[]),
                summary=dict(file="s"),
                verdicts=dict(identical=99, differs=0, failed=0, incomplete=0),
                test={n: "h" for n in C.MEASURING + ("numpy.whl",)},
                processor=dict(type="board", arch="arm", kernel="1", python="3"),
                build=dict(cxxflags=dict(base="", cand="-DX")), limits=dict(peak_ram_mib=1), bundle_sha256="z")


class Compare(Tmp):
    def pair(self, edit=None, edit_detail=None, both=None):
        receipts, details = [receipt("a"), receipt("b")], [detail("a"), detail("b")]
        if both:
            both(receipts[1], details[1])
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
        self.assertIn("same in 99 of 99", out)

    def test_candidates_differ(self):
        def edit(d):
            d["modes"][0]["arms"]["cand"].update(outcomes="p", wrong=7)

        def counts(r):
            r.update(verdicts=dict(identical=98, differs=1, failed=0, incomplete=0),
                     verdict_modes=dict(differs=["M0"], failed=[], incomplete=[]))
        self.pair(counts, edit)
        code, out = self.run_it()
        self.assertEqual(code, 1, out)
        self.assertIn("M0 differs", out)
        self.assertIn("wrong 7", out)
        self.assertIn("Baselines delivered the same in 99 of 99", out)

    def test_soft_differences_and_skipped_modes(self):
        self.pair(lambda r: r.update(modem_base=OTHER, limits=dict(peak_ram_mib=2)), both=short)
        code, out = self.run_it()
        self.assertEqual(code, 3, out)
        self.assertIn("memory limit MiB: 1 / 2", out)
        self.assertIn(f"baseline commit: {BASE} / {OTHER}", out)
        self.assertIn("Not compared, incomplete in either run: M1.", out)
        self.assertIn("Only 98 of 99 modes were compared.", out)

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

    def test_unrecorded_facts(self):
        for key in ("modem_cand", "modem_base", "build", "bundle_sha256", "limits"):
            with self.subTest(key):
                self.refused("not recorded", lambda r: r.pop(key))
        for key in ("kernel", "python"):
            with self.subTest(key):
                self.refused("not recorded", lambda r: r["processor"].pop(key))
        self.refused("cand flags", lambda r: r["build"]["cxxflags"].pop("cand"))

    def test_modes_plan_and_input(self):
        self.refused("mode list differs", edit_detail=lambda d: d["modes"].reverse())
        self.refused("segment plan differs", edit_detail=lambda d: d.update(segment_s=30))
        self.refused("the input differs in: M1", edit_detail=lambda d: d["modes"][1].update(inputs="j"))
        self.refused("digests are absent in: M0", edit_detail=lambda d: d["modes"][0].update(inputs=None))
        self.refused("digests are absent in: M0",
                     edit_detail=lambda d: d["modes"][0]["arms"]["cand"].update(outcomes=None))
        def none(r, d):
            for i in range(99):
                short(r, d, i, 60)
            r.update(segments_accepted=0, missing_segments={m: list(range(60)) for m in NAMES},
                     verdicts=dict(identical=0, differs=0, failed=0, incomplete=99))
        self.pair(both=none)
        self.assertIn("no mode is complete in both runs", self.run_it()[1])

    def test_status_and_detail(self):
        self.refused("stopped", lambda r: r.update(status="stopped"))
        self.refused("stopped", lambda r: r.update(cluster_state="interrupted"))
        self.refused("run status is absent", lambda r: r.pop("status"))
        self.refused("run status is failed", lambda r: r.update(status="failed"))
        self.refused("cluster_state is failed", lambda r: r.update(cluster_state="failed"))
        self.refused("cluster_state is absent", lambda r: r.pop("cluster_state"))
        self.refused("processor type is absent", lambda r: r["processor"].update(type=""))
        self.refused("processor arch is absent", lambda r: r["processor"].update(arch=""))
        self.refused("names run z", edit_detail=lambda d: d.update(run="z"))
        self.refused("accepted total", lambda r: r.update(segments_accepted=10))
        self.refused("accepted count", edit_detail=lambda d: d["modes"][5].update(accepted=59))
        self.refused("missing_segments is not recorded as empty", lambda r: r.update(missing_segments={"M1": [0]}))
        self.pair()
        (self.dir / "b-detail.json").write_text("{}")
        self.assertIn("detail file is absent", self.run_it()[1])
        (self.dir / "b-detail.json").unlink()
        self.assertEqual(self.run_it()[0], 2)
        self.assertIn("exactly one receipt", self.run_it("a", "nothing")[1])


def passing(**over):
    r = dict(receipt("r1"), ended_utc="2030-01-01T00:00:00Z")
    r.update(over)
    return r


def differing(run="r2", ended="2031-01-01T00:00:00Z"):
    return passing(run=run, ended_utc=ended, verdicts=dict(identical=98, differs=1, failed=0, incomplete=0),
                   verdict_modes=dict(differs=["M0"], failed=[], incomplete=[]), differing_segments={"M0": [1]})


ARMS = dict(base=dict(commit=BASE, cxxflags="", features_on=[], not_exercised=[]),
            cand=dict(commit=CAND, cxxflags="-DX", features_on=[dict(name="Ring", pr=1)], not_exercised=["x"]))


class View(Tmp):
    def checked(self, r, edit=None):
        """Write the run's detail file and record it in the receipt."""
        d = detail(r.get("run"))
        if edit:
            edit(d)
        self.save(f"{r.get('run')}-detail.json", d)
        data = (self.dir / f"{r.get('run')}-detail.json").read_bytes()
        r["detail"] = dict(file=f"proofs/ledger/{r.get('run')}-detail.json", sha256=sha(data))
        return r

    def text(self, *receipts, extra=(), cores=(), arms=ARMS):
        receipts = [r if "detail" in r else self.checked(r) for r in receipts]
        self.save("job.json", dict(schema="proof-ledger/1", job="j", arms=arms, receipts=receipts))
        for name, data in extra:
            self.save(name, data)
        self.save("cores.json", [dict(commit=c, what="w") for c in cores])
        return V.render(self.dir)

    def said(self, r, edit=None):
        r = self.checked(r, edit)
        return V.judge(r, K.load_detail(self.dir, r))

    def test_passed_and_differs(self):
        self.assertEqual(self.said(passing()), ("passed", []))
        self.assertEqual(self.said(differing())[0], "complete, 1 modes differ")
        for over, want in ((dict(status="incomplete"), "incomplete"), (dict(status="stopped"), V.STOPPED),
                           (dict(cluster_state="interrupted"), V.STOPPED)):
            self.assertEqual(self.said(passing(**over))[0], want, over)

    def test_contradictions(self):
        counts = dict(identical=99, differs=0, failed=0, incomplete=0)
        for over in (dict(verdicts=dict(counts, identical=98)), dict(verdicts=dict(counts, differs=1)),
                     dict(verdicts=dict(identical=99)), dict(verdicts={}), dict(cluster_state="failed"),
                     dict(segments_accepted=5939), dict(segments_accepted=5941), dict(segments_planned=10000),
                     dict(missing_segments={"M1": [1]}), dict(differing_segments={"M0": [1]}),
                     dict(failed_arm_segments={"M0": [1]}), dict(verdict_modes=dict(differs=["M0"])),
                     dict(verdict_modes=dict(differs=[], failed=[], incomplete=[], other=["M0"]))):
            said, why = self.said(passing(**over))
            self.assertEqual(said, V.CONTRADICTS, over)
            self.assertTrue(why, over)
        for edit in (lambda d: d.update(run="z"), lambda d: d["modes"].pop(), lambda d: d.pop("modes"),
                     lambda d: d.update(segment_s=30), lambda d: d["modes"][3].update(accepted=59),
                     lambda d: d["modes"][3]["arms"]["cand"].update(outcomes="p")):
            self.assertEqual(self.said(passing(), edit)[0], V.CONTRADICTS)
        r = self.checked(passing())
        r["detail"]["sha256"] = "0"
        self.assertEqual(V.judge(r, K.load_detail(self.dir, r))[0], V.CONTRADICTS)
        text = self.text(passing(cluster_state="failed"))
        self.assertIn("- Contradiction: cluster_state is failed, not completed", text)

    def test_unchecked_and_absent_fields(self):
        for key in ("run", "test", "build", "processor", "detail"):
            r = self.checked(passing())
            d = K.load_detail(self.dir, r)
            r.pop(key)
            self.assertNotEqual(V.judge(r, d)[0], "passed", key)
        for edit in (lambda r: r["processor"].update(type=None), lambda r: r["test"].update({"task.py": None}),
                     lambda r: r.pop("summary")):
            r = self.checked(passing())
            edit(r)
            self.assertEqual(V.judge(r, K.load_detail(self.dir, r))[0], "complete, not yet checked by record.py")
        r = passing()
        self.assertEqual(V.judge(r, None)[0], "complete, not yet checked by record.py")
        for key in list(r) + ["detail"]:
            one = self.checked(passing())
            one.pop(key, None)
            self.save("job.json", dict(schema="proof-ledger/1", job="j", arms=ARMS, receipts=[one]))
            self.save("cores.json", [dict(commit=CAND, what="w")])
            V.render(self.dir)
        self.save("job.json", dict(schema="proof-ledger/1", job="j", receipts=[{}]))
        self.assertIn("### unnamed: incomplete", V.render(self.dir))

    def test_incomplete_and_stopped_are_never_shown_as_passed(self):
        text = self.text(passing(status="stopped"), passing(run="r2", status="incomplete", segments_accepted=5),
                         cores=[CAND])
        self.assertIn("## Which core commit last passed\n\n- none", text)
        self.assertNotIn(": passed", text)
        self.assertNotIn("Passed as candidate", text)

    def test_top_block_and_limits(self):
        text = self.text(passing())
        self.assertIn("passed means the candidate delivered the same as the baseline; exact segments: "
                      "baseline 5940, candidate 5940, of 5940", text)
        for limit in V.LIMITS:
            self.assertEqual(text.count(limit), 1)

    def test_core_commits(self):
        text = self.text(passing(), cores=[CAND, BASE, OTHER])
        self.assertIn("NOT a continuous hour", text)
        self.assertIn("Passed as candidate in r1, with this switched on: Ring (PR #1).", text)
        self.assertIn("Its default build has no run.", text)
        self.assertIn("Only served as the baseline: exact in 5940 of 5940 accepted segments in r1.", text)
        self.assertIn("Has no run.", text)
        self.assertNotIn("did not pass", text)
        self.assertNotIn("|", text)

    def test_a_later_bad_run_is_not_hidden(self):
        text = self.text(passing(), differing(), passing(run="r3", status="stopped", ended_utc="2032"), cores=[CAND])
        core = text[text.index("## Core commits"):]
        self.assertLess(core.index("The newest run as candidate did not pass: r2, complete, 1 modes differ."),
                        core.index("- Commit:"))
        self.assertLess(core.index("  - r3: stopped"), core.index("  - r2: complete, 1 modes differ; switched on: Ring"))
        self.assertLess(core.index("  - r2:"), core.index("  - r1: passed; switched on: Ring (PR #1)"))

    def test_default_build_is_decided_by_the_flags(self):
        arms = copy.deepcopy(ARMS)
        arms["cand"]["cxxflags"] = ""
        text = self.text(passing(build=dict(cxxflags=dict(base="", cand=""))), cores=[CAND], arms=arms)
        self.assertIn("with this switched on: Ring (PR #1) (default build).", text)
        self.assertNotIn("Its default build has no run.", text)

    def test_features_need_agreeing_flags(self):
        text = self.text(passing(build=dict(cxxflags=dict(base="", cand=""))))
        self.assertIn("- switched on: not recorded", text)
        self.assertNotIn("Ring", text)

    def test_feature_limit_and_not_exercised_objects(self):
        arms = copy.deepcopy(ARMS)
        arms["cand"]["features_on"][0]["limit"] = "12 serial modes only"
        arms["cand"]["not_exercised"] = ["plain", dict(name="Probe", pr=91, why="off by default"), dict(name="Bare")]
        text = self.text(passing(), cores=[CAND], arms=arms)
        self.assertIn("  - features on: Ring (PR #1; 12 serial modes only)\n", text)
        self.assertIn("with this switched on: Ring (PR #1; 12 serial modes only).", text)
        self.assertIn("    - plain\n    - Probe (PR #91): off by default\n    - Bare\n", text)
        self.assertIn("  - features on: Ring (PR #1)\n", self.text(passing()))

    def test_newest_first(self):
        text = self.text(passing(), passing(run="r2", ended_utc="2031-01-01T00:00:00Z"))
        self.assertLess(text.index("### r2"), text.index("### r1"))

    def test_prepared_not_run(self):
        arms = dict(base=dict(commit=BASE, cxxflags="", features_on=[]),
                    cand=dict(commit=OTHER, cxxflags="", features_on=[dict(name="Fix", pr=93)],
                              not_exercised=[dict(name="Ring", pr=90, why="not set")]))
        text = self.text(extra=[("core.json", dict(schema="proof-ledger/1", job="core", arms=arms, receipts=[]))],
                         cores=[OTHER])
        self.assertIn("core: prepared, not run", text)
        self.assertIn("features on: Fix (PR #93) (default build)", text)
        self.assertIn("    - Ring (PR #90): not set", text)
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


HOUR99 = b'''MODES = ["75S", "75L"]
SEGMENTS = 2
SEGMENT_S = 60
def receiver(mode):
    return "serial"
def payload(mode, segment):
    return f"{mode}{segment}".encode()
def errors(sent, got):
    n = sum(a != b for a, b in zip(sent, got))
    return dict(wrong=n, missing=8 * max(len(sent) - len(got), 0), extra=8 * max(len(got) - len(sent), 0),
                bit_errors=n + 8 * abs(len(sent) - len(got)))
def exact(mode, arm):
    return arm["failed"] is None and arm["bit_errors"] == 0
'''
ENROLL = 'require(row["arch"] == "aarch64" and row["model"].startswith("Raspberry Pi 4 Model B"))\n'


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
        self.job = self.root / "jobs" / f"{REQUEST}-1"
        (self.job / "accepted").mkdir(parents=True)
        (self.job / "context").write_text(json.dumps(dict(bundle=self.bsha, workload="p/w-v3")))
        for mode, k in (("75S", 0), ("75S", 1), ("75L", 0)):
            self.result(mode, k)
        self.cluster = self.root / "cluster"
        files = {"workloads/p/w-v3/summarize.py": "s", "provision/enroll.py": ENROLL,
                 "workloads/p/w-v3/job.yaml": "resources:\n  cpus: 1\n  peak_ram_mib: 320\n"}
        for name, text in files.items():
            (self.cluster / name).parent.mkdir(parents=True, exist_ok=True)
            (self.cluster / name).write_text(text)
        git = ["git", "-C", str(self.cluster), "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
        for cmd in (["init", "-q"], ["add", "workloads", "provision"], ["commit", "-qm", "t"]):
            subprocess.run(git + cmd, check=True)
        commit = subprocess.check_output(git + ["rev-parse", "HEAD"], text=True).strip()
        (self.root / "requests" / REQUEST).mkdir(parents=True)
        self.state("completed")
        self.arms = dict(base=dict(commit=BASE, cxxflags=""), cand=dict(commit=CAND, cxxflags="-DX"))
        self.receipt = dict(
            request=REQUEST, workload="p/w-v3", job_commit=commit, bundle_sha256=self.bsha, modem_base=BASE,
            modem_cand=CAND, segments_planned=4, segments_accepted=3, status="incomplete", cluster_state="completed",
            started_utc="2030-01-01T00:00:00Z", ended_utc="2030-01-01T01:00:00Z",
            summary=dict(file="proofs/ledger/s.json"),
            verdicts=dict(identical=1, differs=0, failed=0, incomplete=1),
            verdict_modes=dict(differs=[], failed=[], incomplete=["75L"]), missing_segments={"75L": [1]},
            differing_segments={}, failed_arm_segments={})
        self.summarize()

    def summarize(self):
        """The summary of the results as they are now, and its hash in the receipt."""
        modes = {}
        for p in sorted((self.job / "accepted").glob("*.zip")):
            with zipfile.ZipFile(p) as z:
                data = z.read("attempt/result.json")
            modes.setdefault(json.loads(data)["mode"], []).append(sha(data))
        self.save("s.json", dict(modes=[dict(mode=m, results_sha256=h) for m, h in modes.items()]))
        self.receipt["summary"]["sha256"] = sha((self.dir / "s.json").read_bytes())

    def state(self, status, **over):
        job = dict(id=REQUEST, workload="p/w-v3", status=status, started=1893456000.9, finished=1893459600.2) | over
        (self.root / "requests" / REQUEST / "job").write_text(json.dumps(job))

    def result(self, mode, k, bundle=None, pins=None, got=None, payload=None, source=None, **over):
        sent = f"{mode}{k}".encode()
        got = sent if got is None else got
        arm = dict(got_sha256=sha(sent), got_bytes=len(sent), found=mode, messages=1, eom=True, failed=None,
                   exact=True, wrong=0, missing=0, extra=0)
        r = dict(mode=mode, segment=k, input_sha256=sha(b"in" + sent) if source is None else source, pins=pins or self.pins["commits"],
                 payload_sha256=payload or sha(sent),
                 arms=dict(base=dict(arm, binary="bin-a"), cand=dict(arm, binary="bin-b") | over))
        m = dict(bundle=bundle or self.bsha, task=f"seg/{mode}/{k:02d}", arch="aarch64", kernel="1", python="3")
        with zipfile.ZipFile(self.job / "accepted" / f"{mode}{k}.zip", "w") as z:
            z.writestr("metrics.json", json.dumps(m))
            z.writestr("attempt/result.json", json.dumps(r))
            z.writestr("attempt/got-base.z", zlib.compress(sent))
            z.writestr("attempt/got-cand.z", got if got[:1] == b"x" else zlib.compress(got))

    def record(self):
        self.save("job.json", dict(schema="proof-ledger/1", job="j", arms=self.arms, receipts=[self.receipt]))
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
        self.assertEqual(got["processor"]["type"], "Raspberry Pi 4 Model B")
        self.assertEqual(sorted(got["test"]), ["conformance/runner_lib.py", "hour99.py", "numpy.whl",
                                               "summarize.py", "task.py", "verify.py"])
        modes = json.loads(first["j-v3-detail.json"])["modes"]
        self.assertIsNotNone(modes[0]["inputs"])
        self.assertIsNone(modes[1]["inputs"])
        self.assertIsNone(modes[1]["arms"]["cand"]["outcomes"])
        for key, value in self.receipt.items():
            self.assertEqual(got[key], value)

    def refuses(self, words):
        self.save("job.json", dict(schema="proof-ledger/1", job="j", arms=self.arms, receipts=[self.receipt]))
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

    def test_refuses_flags_the_bytes_do_not_give(self):
        for over, words in ((dict(payload="0"), "payload"), (dict(got=b"75L1"), "delivered bytes"),
                            (dict(got_bytes=9), "delivered bytes"), (dict(wrong=5), "cand wrong is 5"),
                            (dict(missing=8), "cand missing"), (dict(extra=8), "cand extra"),
                            (dict(exact=False), "exact flag"), (dict(got=b"x-not-zlib"), "")):
            self.result("75L", 0, **over)
            if words:
                self.refuses(words)
            else:
                with self.assertRaises(zlib.error):
                    self.record()
        self.result("75L", 0, got=zlib.compress(bytes(10 ** 6)))
        self.refuses("size bound")

    def test_refuses_arms_that_disagree(self):
        for side, key, value, words in (("base", "commit", OTHER, "base arm does not name"),
                                        ("cand", "commit", OTHER, "cand arm does not name"),
                                        ("base", "cxxflags", "-DY", "base arm flags"),
                                        ("cand", "cxxflags", "", "cand arm flags")):
            good = copy.deepcopy(self.arms)
            self.arms[side][key] = value
            self.refuses(words)
            self.arms = good

    def test_refuses_results_the_summary_does_not_hold(self):
        self.result("75S", 1, source=sha(b"another input"))        # consistent in itself, but not what was summarized
        self.refuses("not made from these results")
        self.summarize()
        self.assertEqual(self.record(), "j-v3")

    def test_refuses_an_unrecorded_input(self):
        self.result("75S", 1, source="")
        self.summarize()
        self.refuses("input's hash is not recorded")

    def test_refuses_other_dates(self):
        self.receipt["ended_utc"] = "2031-01-01T00:00:00Z"
        self.refuses("ended_utc")

    def test_status_follows_the_job(self):
        good = dict(self.receipt)
        for status, state, controller, words in (
                ("complete", "completed", "completed", "the job gives incomplete"),
                ("stopped", "completed", "completed", "the job gives incomplete"),
                ("incomplete", "interrupted", "interrupted", "the job gives stopped"),
                ("incomplete", "completed", "failed", "not the controller's"),
                ("incomplete", "failed", "failed", "job state is failed")):
            self.receipt = dict(good, status=status, cluster_state=state)
            self.state(controller)
            self.refuses(words)
        self.receipt = dict(good, status="stopped", cluster_state="interrupted")
        self.state("interrupted")
        self.assertEqual(self.record(), "j-v3")

    def test_board_is_the_one_the_model_check_admits(self):
        self.assertEqual(R.board_of(ENROLL.encode()), "Raspberry Pi 4 Model B")
        for text in ('# Raspberry Pi 4 Model B\n', 'x = "Raspberry Pi 4 Model B"\n',
                     ENROLL + 'or row["model"] == "Other"\n', 'row["model"].startswith(("A", "B"))\n',
                     'row["model"] in ("A", "B")\n'):
            self.assertIsNone(R.board_of(text.encode()), text)


if __name__ == "__main__":
    unittest.main()
