#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Activate a frozen panel from local Git objects only. See ACTIVATE.md."""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import local
import verdict

CORE = "station-core/P"
EXTRA = {"mARScom-harness", "mARScom-directory", "mARScom-HMI", "mARScom-log"}
VIEWS = "mARScom-audit/phase21/test_views.py"
WORKFLOW = "mARScom-apps/verification/workflows.py"
PRIVATE = {"mARScom-audit/phase19/test_dispatch.py", "mARScom-audit/phase26/test_admission.py",
           "mARScom-audit/phase40/test_fresh.py"}
NATIVE = {
    "bP": ["test_core_api", "test_setup_status", "test_forms", "test_guide", "test_received",
           "test_acp127", "test_templates", "test_service_rules"],
    "bN": ["test_frame", "test_network", "test_read_cursor"],
}


def plan_for(manifest):
    pins = manifest["revisions"]
    cases = [f"{file}::{name}" for file, names in manifest["cases"].items() for name in names]
    cases.extend(f"{folder}/{target}" for folder, targets in NATIVE.items() for target in targets)
    cases.extend([WORKFLOW])
    code = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in [*HERE.glob("activate*.py"), HERE / "verdict.py", HERE / "local.py", verdict.HARNESS]}
    return verdict.make_plan("offline-activation", pins["station"], pins[CORE],
                             dict(manifest=manifest, code=code, python=sys.version), cases)


def tap(text):
    """Read the named outcomes and the final plan from one Node test file."""
    seen = 0
    for line in text.splitlines():
        match = re.fullmatch(r"(not ok|ok) (\d+) - (.+?)(?: # (SKIP|TODO)\b.*)?", line)
        if match:
            seen += 1
            if int(match[2]) != seen:
                raise ValueError("TAP test number missing or repeated")
            status = "NOT RUN" if match[4] else "PASS" if match[1] == "ok" else "FAIL"
            yield match[3], status, 0, match[4] or match[1]
    if (not seen or re.findall(r"(?m)^1\.\.(\d+)$", text) != [str(seen)]
            or not text.endswith("\n") or "Bail out!" in text):
        raise ValueError("missing or incomplete TAP plan")


def require_loopback(dev=Path("/proc/net/dev")):
    """Refuse a host with extra interfaces, missing procfs or a down loopback."""
    devices = dev.read_text().splitlines()[2:]
    if [line.partition(":")[0].strip() for line in devices] != ["lo"]:
        raise ValueError("need an offline namespace with only lo, see ACTIVATE.md")
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))


def unique_fields(items):
    obj = dict(items)
    if len(obj) != len(items):
        raise ValueError("duplicate workflow field")
    return obj


def completed(case, text):
    if case == WORKFLOW:
        try:
            data = json.loads(text, object_pairs_hook=unique_fields)
        except ValueError:
            return False
        if not isinstance(data, dict):
            return False
        forms = data.get("forms")
        counters = dict(received=4, duplicates=0, invalid_refused=2)
        expected = {str(n): hashlib.sha256(bytes((i * 37 + n) % 256 for i in range(n))).hexdigest()
                    for n in (1, 64, 512, 1024)}
        return (all(type(data.get(k)) is int and data[k] == v for k, v in counters.items())
                and isinstance(forms, list) and len(forms) > 0
                and all(isinstance(form, str) and form.strip() for form in forms)
                and len(set(forms)) == len(forms) and data.get("machine_mode") is False
                and data.get("acked_files") == expected)
    target = Path(case).name
    label = {"test_network": "network", "test_read_cursor": "read_cursor"}.get(target, target)
    return text.splitlines()[-1:] == [label + ": all checks passed"] and "CHECK failed" not in text


class Run:
    def __init__(self, manifest, out, work):
        self.manifest, self.out, self.work = manifest, out, work
        self.plan = plan_for(manifest)
        local.save(out / "expected.json", self.plan)
        local.save(out / "plan.json", self.plan)
        self.rows, self.history = [], []
        self.clean = True
        self.env = local.offline_env(out)
        self.env.pop("GREYBEARD_PI_CLUSTER", None)
        self.env.update(HOME=str(work), TMPDIR=str(work), GIT_NO_REPLACE_OBJECTS="1")
        if os.getenv("CMAKE_PREFIX_PATH"):
            self.env["CMAKE_PREFIX_PATH"] = os.environ["CMAKE_PREFIX_PATH"]

    def command(self, argv, cwd, timeout=120):
        log = self.out / f"{len(self.history):03}.log"
        rc, self.clean, elapsed = verdict.bounded(argv, cwd, log, timeout=timeout, env=self.env)
        self.history.append(dict(log=log.name, cwd=str(cwd), argv=list(map(str, argv)),
                                 seconds=elapsed, rc=rc, cleanup=self.clean))
        local.save(self.out / "commands.json", self.history)
        if not self.clean or rc not in (0, 1, 2):
            raise RuntimeError(f"stopped at {log.name}, exit {rc}, cleanup {self.clean}")
        return log, rc, elapsed

    def snapshot(self, assembly, sources):
        for name, pin in self.manifest["revisions"].items():
            source = (sources if name in EXTRA else assembly) / name
            dest = self.work / name
            if not source.is_dir() or local.rev(source, "HEAD") != pin:
                raise ValueError(f"need {name} at {pin}")
            if local.git(source, "status", "--porcelain"):
                raise ValueError(f"dirty checkout: {name}")
            log, rc, _ = self.command(["git", "clone", "-q", "--no-hardlinks", "--no-checkout",
                                       source, dest], self.work)
            if rc or self.command(["git", "checkout", "-q", "--detach", pin], dest)[1]:
                raise ValueError(f"cannot materialize {name} at {pin}, see {log.name}")
        (self.work / "P").symlink_to(self.work / CORE, target_is_directory=True)
        (self.work / "contracts").symlink_to(self.work / "mARScom-contracts", target_is_directory=True)

    def build(self, folder, src, jobs):
        build = self.work / folder
        targets = NATIVE[folder] + (["appliance-core"] if folder == "bP" else [])
        for cmd in (["cmake", "-S", self.work / src, "-B", build, "-G", "Unix Makefiles",
                     "-DCMAKE_BUILD_TYPE=Debug", "-DCMAKE_CXX_FLAGS_DEBUG=-O0"],
                    ["make", "-C", build, "-j", str(jobs), *targets]):
            log, rc, _ = self.command(cmd, self.work, 1800)
            if rc:
                raise RuntimeError(f"build failed, see {log.name}")
        if folder == "bP":
            core = build / "appliance-core"
            self.env.update(GALE_REHEARSE_CORE=str(core), PNA_CORE_BIN=str(core))
            local.save(self.out / "binary.json", {"sha256": hashlib.sha256(core.read_bytes()).hexdigest(),
                                                   "commit": self.plan["core"]})

    def record(self, case, outcome, seconds, evidence, reason):
        item = verdict.row(self.plan, case, outcome, seconds, evidence, reason)
        self.rows.append(item)
        with (self.out / "receipts.jsonl").open("a") as stream:
            print(json.dumps(item), file=stream)

    def unit(self, file, names):
        if file in PRIVATE:
            for name in names:
                self.record(f"{file}::{name}", "NOT RUN", 0, "plan.json",
                            "fixture requires direct access to the private store")
            return
        repo, path = file.split("/", 1)
        js = path.endswith(".js")
        results = self.out / f"{len(self.history):03}.jsonl"
        argv = (["node", "--test", "--test-reporter=tap", path] if js else
                [sys.executable, "-IB", HERE / "activate_unit.py", path, results])
        log, rc, _ = self.command(argv, self.work / repo)
        stream = tap(log.read_text()) if js else map(json.loads, results.read_text().splitlines())
        failed = False
        for name, status, seconds, reason in stream:
            self.record(f"{file}::{name}", status, seconds, log.name, reason)
            failed |= status in ("FAIL", "HARNESS")
        if rc and not failed:
            raise RuntimeError(f"nonzero wrapper exit {rc}, see {log.name}")

    def probe(self, case, args=()):
        target = self.work / case
        argv = ([sys.executable, "-IB", target, self.work, self.work / "mARScom-audit"]
                if case == WORKFLOW else [target, *args])
        log, rc, seconds = self.command(argv, target.parent)
        if rc:
            status, reason = "FAIL", f"child exited {rc}"
        elif completed(case, log.read_text()):
            status, reason = "PASS", ""
        else:
            status, reason = "HARNESS", "missing positive completion record"
        self.record(case, status, seconds, log.name, reason)

    def run(self, args):
        require_loopback()
        self.snapshot(args.assembly.resolve(), args.sources.resolve())
        # Run evidence readers even on a machine missing the native toolchain.
        for file, names in self.manifest["cases"].items():
            if file != VIEWS and not file.startswith("station/"):
                self.unit(file, names)
        self.build("bP", CORE + "/src/appliance-core", args.jobs)
        for name in NATIVE["bP"]:
            self.probe("bP/" + name)
        for file, names in self.manifest["cases"].items():
            if file == VIEWS or file.startswith("station/"):
                self.unit(file, names)
        self.probe(WORKFLOW)
        self.build("bN", "mARScom-network", args.jobs)
        for name in NATIVE["bN"]:
            self.probe("bN/" + name, [self.work / "mARScom-network/tests/services"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("assembly", type=Path)
    parser.add_argument("sources", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--jobs", type=int, choices=range(1, 17), default=3)
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True, mode=0o700)
    manifest = json.loads((HERE.parents[1] / "truth/activation.json").read_text())
    code = 0
    with tempfile.TemporaryDirectory(prefix="activation-") as work:
        run = Run(manifest, out, Path(work))
        try:
            run.run(args)
        except (OSError, ValueError, KeyError, subprocess.SubprocessError, RuntimeError) as exc:
            code = 5 if isinstance(exc, RuntimeError) else 2
            print(f"Activation stopped: {exc}", file=sys.stderr)
            (out / "stop.log").write_text(str(exc) + "\n")
    print(Counter(item["outcome"] for item in run.rows))
    return local.finish(run.plan, run.rows, out, code, run.clean)
