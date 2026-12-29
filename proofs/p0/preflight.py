#!/usr/bin/env python3
"""P0: the preflight of a P1 comparison. One command, no questions, one exit code.

    python3 -I proofs/p0/preflight.py proofs/p1/ring84-hour99 [--pins BUNDLE_PINS.json] [--cluster CLONE] [--out DIR]

It checks, for the job folder given:

  pins       the baseline and candidate commits in the ledger, build.sh and the live refs agree; the pull request is open,
             or, when the ledger pins a branch ("ref") in place of one, the branch is at the candidate
  candidate  the candidate changes only the files the ledger allows, adds lines only behind the ledger's macro, removes none.
             When the ledger says the candidate is built as shipped (macro null, as_shipped true), it is instead a
             descendant of the baseline that changes exactly the ledger's files
  flags      build.sh builds the candidate clean, with the macro in both CMake projects, and the baseline without it;
             with --pins, the built bundle's pins.json names the same commits and a serial receiver that differs.
             As shipped: build.sh builds both arms with no flag, and pins.json names exactly the ledger's differing receivers
  fixtures   every pinned upstream file the bundle takes exists at its pinned commit
  modes      hour99.MODES is the 99-mode list that HOURS_99.md is made from; job.yaml has every mode x segment once, with
             the job's seeds, and the smoke task
  receipts   the ledger's receipts, and any cluster job that pins both commits: a matching complete receipt is reused
  verifier   the pattern against an independent register, and verify.py on every qualify case against its expectation

A check that cannot run fails. Exit 0 when every check passes, 1 when any fails. The receipt, with every input and
result, is written to --out (default proofs/p0/receipts/) as p0-<job>-<UTC time>.json.
"""
import argparse
import datetime
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODEM = "Alex-Pennington/mARScom-modem"
CLUSTER = "Alex-Pennington/greybeard-pi-cluster"
RADIOBERRY = "Alex-Pennington/greybeard-radioberry"


class Fail(Exception):
    pass


def run(cmd, **kw):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120, **kw)
    if r.returncode:
        raise Fail(f"{' '.join(map(str, cmd))[:120]}: exit {r.returncode}: {r.stderr.strip()[-300:]}")
    return r.stdout


def gh_json(path):
    return json.loads(run(["gh", "api", path]))


def ls_remote(repo, ref):
    out = run(["git", "ls-remote", f"https://github.com/{repo}.git", ref]).split()
    if not out:
        raise Fail(f"{repo} has no {ref}")
    return out[0]


def build_values(job):
    text = (job / "build.sh").read_text()
    vals = dict(re.findall(r"^(BASE|CAND)=([0-9a-f]{40})$", text, re.M))
    if set(vals) != {"BASE", "CAND"}:
        raise Fail("build.sh does not pin BASE and CAND")
    return text, vals


def check_pins(job, ledger, _a):
    _, vals = build_values(job)
    want = ledger["pins"]
    out = dict(build_sh=vals, ledger=want)
    if (vals["BASE"], vals["CAND"]) != (want["modem_base"], want["modem_cand"]):
        raise Fail(f"build.sh pins {vals} differ from the ledger {want}")
    out["live_main"] = ls_remote(MODEM, "refs/heads/main")
    if ("pr" in want) == ("ref" in want):
        raise Fail("the ledger pins needs a pull request (pr) or a branch (ref), and only one")
    if "ref" in want:
        out["live_ref_head"] = ls_remote(MODEM, want["ref"])
        if out["live_ref_head"] != want["modem_cand"]:
            raise Fail(f"{want['ref']} is {out['live_ref_head']}, the ledger pins {want['modem_cand']}: the candidate moved")
        out["main_moved"] = out["live_main"] != want["main_at_pin"]
        out["note"] = ("modem main has moved since the candidate was pinned; the candidate is tested as pinned"
                       if out["main_moved"] else "modem main is the one the candidate was pinned on")
        return out
    out["live_pr_head"] = ls_remote(MODEM, f"refs/pull/{want['pr']}/head")
    pr = gh_json(f"repos/{MODEM}/pulls/{want['pr']}")
    out["pr_state"], out["pr_head_sha"] = pr["state"], pr["head"]["sha"]
    if out["live_pr_head"] != want["modem_cand"] or pr["head"]["sha"] != want["modem_cand"]:
        raise Fail(f"PR #{want['pr']} head is {out['live_pr_head']}, the ledger pins {want['modem_cand']}: the candidate moved")
    if pr["state"] != "open":
        raise Fail(f"PR #{want['pr']} is {pr['state']}")
    out["main_moved"] = out["live_main"] != want["modem_base"]
    out["note"] = ("modem main has moved past the pinned baseline; the comparison stays against the pin"
                   if out["main_moved"] else "modem main is the pinned baseline")
    return out


def check_candidate(_job, ledger, _a):
    p = ledger["pins"]
    cmp = gh_json(f"repos/{MODEM}/compare/{p['modem_base']}...{p['modem_cand']}")
    files = sorted(f["filename"] for f in cmp["files"])
    if files != sorted(ledger["candidate"]["files"]):
        raise Fail(f"candidate changes {files}, the ledger allows {ledger['candidate']['files']}")
    macro, added, removed = ledger["candidate"]["macro"], 0, 0
    if macro is None:                                  # built as shipped: the file list is the whole allowance
        if ledger["candidate"].get("as_shipped") is not True:
            raise Fail("the ledger names no macro and does not say the candidate is built as shipped")
        if cmp["behind_by"] != 0:
            raise Fail(f"the candidate is {cmp['behind_by']} commits behind the baseline, so the file list is not the whole difference")
        return dict(files=files, macro=None, as_shipped=True, ahead_by=cmp["ahead_by"], behind_by=cmp["behind_by"])
    for f in cmp["files"]:
        depth = 0
        for line in f.get("patch", "").splitlines():
            if line.startswith("@@") or not line[:1] in "+-":
                continue
            if line.startswith("-"):
                removed += 1
                continue
            added += 1
            body = line[1:].strip()
            if body.startswith("#if"):
                if depth == 0 and body != f"#ifdef {macro}":
                    raise Fail(f"an added block opens with {body!r}, not #ifdef {macro}")
                depth += 1
            elif body.startswith("#endif"):
                depth -= 1
            elif depth == 0:
                raise Fail(f"added line outside #ifdef {macro}: {body[:80]!r}")
    if removed:
        raise Fail(f"candidate removes {removed} lines")
    return dict(files=files, added_lines=added, removed_lines=removed, macro=macro, ahead_by=cmp["ahead_by"],
                behind_by=cmp["behind_by"])


def check_flags(job, ledger, a):
    text, _ = build_values(job)
    macro = ledger["candidate"]["macro"]
    flag = "" if macro is None else f"-D{macro}"
    need = [f'build cand "$CAND" "{flag}"', 'build base "$BASE" ""']
    if macro is None:
        if ledger["candidate"].get("as_shipped") is not True:
            raise Fail("the ledger names no macro and does not say the candidate is built as shipped")
        if re.search(r"(?<![\w-])-D(?!CMAKE_|MODEM_AIR=)", text):
            raise Fail("build.sh defines something beyond the CMake settings: the candidate is not built as shipped")
    missing = [n for n in need if n not in text]
    if missing:
        raise Fail(f"build.sh lacks {missing}")
    configures = text.count('CXXFLAGS="$flags" cmake -S')
    if configures != 2:
        raise Fail(f"build.sh passes the flags to {configures} CMake configures, not both projects")
    if 'rm -rf "$work"' not in text or "-B \"$work/out-$arm/" not in text:
        raise Fail("build.sh does not build each arm clean in its own directory")
    out = dict(macro=macro, cmake_projects_with_flags=configures)
    if a.pins:
        pins = json.loads(Path(a.pins).read_text())
        p = ledger["pins"]
        if (pins["commits"]["modem_base"], pins["commits"]["modem_cand"]) != (p["modem_base"], p["modem_cand"]):
            raise Fail("the bundle's pins.json names other commits")
        if macro is None:
            want = ledger["candidate"]["receivers_differ"]
            if pins["candidate_cxxflags"] != "" or pins["receivers_differ"] != want:
                raise Fail(f"the bundle has flags {pins['candidate_cxxflags']!r} and differing receivers "
                           f"{pins['receivers_differ']}; as shipped they are none and {want}")
            same = [r for r in ("m110_lan", "appc_rx", "m110d_rx") if pins["binaries"]["base"][r] == pins["binaries"]["cand"][r]]
            if sorted(want + same) != ["appc_rx", "m110_lan", "m110d_rx"]:
                raise Fail(f"the bundle's binary hashes are identical for {same}, which contradicts receivers_differ {want}")
        elif pins["candidate_cxxflags"] != f"-D{macro}" or "m110_lan" not in pins["receivers_differ"]:
            raise Fail("the bundle's serial receivers are identical, or its flags differ: the ring is not in the candidate")
        out.update(bundle_pins=a.pins, receivers_differ=pins["receivers_differ"])
    else:
        out["bundle_pins"] = "not given: the built binaries are checked by make_bundle.py and by a later P0 with --pins"
    return out


def check_fixtures(job, ledger, _a):
    """Every modem file the bundle takes exists at the baseline, and the job's pattern is bench_set.py's at its pin."""
    import base64
    import make_bundle as M
    import hour99 as H
    p, seen = ledger["pins"], []
    for name in M.MODEM_FILES + ("third_party/m110-modem/m110d_chan/main.cpp",):
        meta = gh_json(f"repos/{MODEM}/contents/{name}?ref={p['modem_base']}")
        seen.append(dict(repo=MODEM, commit=p["modem_base"], path=name, blob=meta["sha"]))
    meta = gh_json(f"repos/{RADIOBERRY}/contents/tools/bench_set.py?ref={p['radioberry']}")
    text = base64.b64decode(meta["content"]).decode()
    ns = {}
    exec(compile(text[text.index("def pattern(np):"):text.index("def holds_eom(")], "bench_set", "exec"), ns)
    import numpy as np
    for mode in ("600S", "C3200VL", "D7L"):
        start, n = H.phase(mode, 5), H.segment_bytes(mode)
        if ns["pattern_bytes"](np, start + n, H.order(mode))[start:] != H.payload(mode, 5):
            raise Fail(f"{mode}: the job's pattern differs from bench_set.py at {p['radioberry']}")
    seen.append(dict(repo=RADIOBERRY, commit=p["radioberry"], path="tools/bench_set.py", blob=meta["sha"],
                     check="pattern_bytes equals hour99.payload for 600S, C3200VL, D7L segment 5"))
    return dict(files=seen, numpy_wheel_sha256=M.WHEEL[1])


def check_modes(job, ledger, _a):
    import hour99 as H
    src = ledger["mode_manifest"]
    meta = gh_json(f"repos/{CLUSTER}/contents/{src['path']}?ref={src['commit']}")
    import base64
    text = base64.b64decode(meta["content"]).decode()
    ns = {}
    exec(compile("\n".join(l for l in text.splitlines() if re.match(r"^(SERIAL|APPC|APPD|MODES) = ", l)), "modes", "exec"),
         {}, ns)
    if ns["MODES"] != H.MODES:
        raise Fail("hour99.MODES differs from the pinned manifest")
    counts = (len(H.SERIAL), len(H.APPC), len(H.APPD))
    if counts != (13, 31, 55) or len(set(H.MODES)) != 99:
        raise Fail(f"mode counts {counts}")
    tasks = re.findall(r"- \{id: seg/(\S+)/(\d\d), group: (\w+), seed: (\d+), params: \{mode: (\S+), seg: (\d+)\}\}",
                       (job / "job.yaml").read_text())
    got = {(m, int(k)): int(s) for m, k, _, s, m2, k2 in tasks if m == m2 and int(k) == int(k2)}
    want = {(m, k): H.seed(m, k) for m in H.MODES for k in range(H.SEGMENTS)}
    if len(tasks) != len(want) or got != want:
        raise Fail(f"job.yaml has {len(tasks)} tasks; {len(set(want) - set(got))} missing, seeds or params differ")
    if "task: seg/2400S/00" not in (job / "job.yaml").read_text():
        raise Fail("job.yaml has no smoke task seg/2400S/00")
    return dict(manifest=src, counts=dict(serial=13, appc=31, appd=55), tasks=len(tasks), segment_s=H.SEGMENT_S,
                segments=H.SEGMENTS, data_s_per_mode=H.SEGMENT_S * H.SEGMENTS)


def check_receipts(job, ledger, a):
    p = ledger["pins"]
    found = []
    if a.cluster:
        clone = Path(a.cluster)
        run(["git", "-C", str(clone), "fetch", "-q", "origin", "main"])
        head = run(["git", "-C", str(clone), "rev-parse", "origin/main"]).strip()
        hits = run(["git", "-C", str(clone), "grep", "-l", p["modem_cand"], "origin/main", "--", "workloads"]).splitlines() \
            if subprocess.run(["git", "-C", str(clone), "grep", "-q", p["modem_cand"], "origin/main", "--", "workloads"]).returncode == 0 else []
        for h in hits:
            path = h.split(":", 1)[1]
            body = run(["git", "-C", str(clone), "show", f"origin/main:{path}"])
            found.append(dict(file=path, pins_base=p["modem_base"] in body))
        cluster = dict(clone_head=head, files_pinning_candidate=found)
    else:
        cluster = "not searched: give --cluster"
        raise Fail("receipts: no cluster clone given, so existing receipts were not searched")
    reuse = [r for r in ledger.get("receipts", []) if r.get("kind") == "P1" and r.get("status") == "complete"
             and r.get("modem_base") == p["modem_base"] and r.get("modem_cand") == p["modem_cand"]
             and r.get("data_s_per_mode") == 3600]
    return dict(cluster=cluster, ledger_receipts=len(ledger.get("receipts", [])), reusable=reuse,
                decision="reuse the complete receipt" if reuse else "no matching one-hour receipt: run P1",
                known_non_matching=ledger.get("prior_evidence", []))


def check_verifier(job, _ledger, a):
    import hour99 as H
    state, bits = 0b11111111111, []                        # an independent register: Fibonacci, taps 11 and 9
    for _ in range(2047):
        bits.append((state >> 10) & 1)
        fb = ((state >> 10) ^ (state >> 8)) & 1
        state = ((state << 1) | fb) & 0x7FF
    if bits != H._period_bits() or sum(bits) != 1024:
        raise Fail("the pattern is not the 2^11-1 sequence")
    if not a.pins:
        raise Fail("verify.py reads the bundle's pins.json: give --pins, from the built bundle")
    import shutil
    import tempfile
    (ROOT / ".work").mkdir(exist_ok=True)
    bundle = Path(tempfile.mkdtemp(prefix="p0-verify-", dir=ROOT / ".work"))
    for f in ("verify.py", "hour99.py"):
        shutil.copy(job / f, bundle / f)
    shutil.copy(a.pins, bundle / "pins.json")
    cases = json.loads((job / "qualify" / "cases.json").read_text())
    results = []
    for c in cases:
        _, mode, seg = c["task"].split("/")
        cmd = [sys.executable, "-I", str(bundle / "verify.py"), "--mode", mode, "--segment", str(int(seg)), "--seed",
               str(H.seed(mode, int(seg))), "--attempt-dir", str(job / "qualify" / c["name"]), "--exit", str(c["exit"])]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=600, cwd=bundle)
        verdict = "accept" if r.returncode == 0 else "reject"
        results.append(dict(case=c["name"], expect=c["expect"], got=verdict, said=r.stdout.strip()[-200:]))
    wrong = [x for x in results if x["expect"] != x["got"]]
    if wrong or not any(x["expect"] == "accept" for x in results) or not any(x["expect"] == "reject" for x in results):
        raise Fail(f"verifier cases: {wrong or 'need at least one accept and one reject'}")
    return dict(cases=results)


CHECKS = [("pins", check_pins), ("candidate", check_candidate), ("flags", check_flags), ("fixtures", check_fixtures),
          ("modes", check_modes), ("receipts", check_receipts), ("verifier", check_verifier)]


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("job", type=Path)
    p.add_argument("--pins")
    p.add_argument("--cluster")
    p.add_argument("--out", type=Path, default=ROOT / "p0" / "receipts")
    a = p.parse_args()
    job = a.job.resolve()
    sys.path.insert(0, str(job))
    ledger_path = ROOT / "ledger" / f"{job.name}.json"
    ledger = json.loads(ledger_path.read_text())
    receipt = dict(schema="p0/1", job=job.name, started=datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds"),
                   ledger=str(ledger_path.relative_to(ROOT.parent)),
                   ledger_sha256=hashlib.sha256(ledger_path.read_bytes()).hexdigest(),
                   harness_commit=run(["git", "-C", str(ROOT), "rev-parse", "HEAD"]).strip(),
                   job_files={f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(job.iterdir()) if f.is_file()},
                   checks={})
    for name, fn in CHECKS:
        try:
            receipt["checks"][name] = dict(result="pass", **fn(job, ledger, a))
        except Fail as e:
            receipt["checks"][name] = dict(result="fail", reason=str(e))
        except Exception as e:                              # a check that cannot run fails
            receipt["checks"][name] = dict(result="fail", reason=f"could not run: {type(e).__name__}: {e}")
        print(f"{name:10} {receipt['checks'][name]['result']:5} {receipt['checks'][name].get('reason', '')}")
    receipt["verdict"] = "pass" if all(c["result"] == "pass" for c in receipt["checks"].values()) else "fail"
    a.out.mkdir(parents=True, exist_ok=True)
    stamp = receipt["started"].replace(":", "").replace("-", "").replace("+0000", "Z")
    dest = a.out / f"p0-{job.name}-{stamp}.json"
    dest.write_text(json.dumps(receipt, indent=1, sort_keys=True) + "\n")
    print(f"P0 {receipt['verdict']}: {dest}")
    return 0 if receipt["verdict"] == "pass" else 1


if __name__ == "__main__":
    sys.exit(main())
