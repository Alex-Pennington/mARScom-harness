"""Check one run's receipt against the controller's files and record what a later comparison needs. Standard library only.

    python3 -I record.py JOB.json REQUEST --job-dir JOBS/REQUEST-1 --bundle SHA256.zip --cluster CLUSTER_CLONE

It checks first and writes only when everything agrees: the bundle's SHA-256, the bundle and commits named by every
accepted result, every result's figures recomputed from the bytes its receivers delivered, the accepted count, verdicts
and missing segments recomputed from the results, the commits and flags of the ledger's arms block, the status against
the controller's job state (JOBS/../requests/REQUEST/job), and the hash of the summary file. Then it adds "run", "test", "build", "processor", "limits" and "detail" to the receipt and writes
RUN-detail.json next to the ledger file. It reads the job folder, the bundle and the clone, and never writes to them.
"""
import argparse
import datetime
import hashlib
import json
import re
import subprocess
import sys
import types
import zipfile
import zlib
from pathlib import Path

ARMS = ("base", "cand")
SAME = ("got_sha256", "found", "messages", "eom", "failed")
RECEIVER = dict(serial="m110_lan", appc="appc_rx", appd="m110d_rx")
CAP_FACTOR, CAP_PAD = 4, 64 * 1024      # verify.py's bound on what one receiver may deliver
MEASURING = ("task.py", "hour99.py", "verify.py")
MODEM_DIRS = ("conformance/", "tools/")


class Refused(Exception):
    pass


def sha(data):
    return hashlib.sha256(data).hexdigest()


def need(ok, why):
    if not ok:
        raise Refused(why)


def digest(rows):
    return sha(json.dumps(rows, separators=(",", ":")).encode())


def dump(obj):
    return (json.dumps(obj, indent=1, ensure_ascii=False) + "\n").encode()


def show(cluster, commit, path):
    r = subprocess.run(["git", "-C", str(cluster), "show", f"{commit}:{path}"], capture_output=True)
    need(r.returncode == 0, f"the cluster clone has no {path} at {commit}")
    return r.stdout


def job_module(source):
    """The bundle's own hour99.py: the mode list and segment plan of this job. The bundle's hash is checked first."""
    module = types.ModuleType("hour99")
    exec(compile(source, "hour99.py", "exec"), module.__dict__)
    return module


def delivered(z, arm, sent):
    """The bytes one receiver delivered, decompressed within verify.py's bound."""
    limit = CAP_FACTOR * len(sent) + CAP_PAD
    with z.open(f"attempt/got-{arm}.z") as f:
        raw = f.read(limit + 1025)
    d = zlib.decompressobj()
    out = d.decompress(raw, limit + 1)
    need(len(raw) <= limit + 1024 and len(out) <= limit and d.eof,
         f"got-{arm}.z is over the size bound or not a whole stream")
    return out


def check_bytes(z, name, r, key, H):
    """A result's figures again, from the delivered bytes. The task's own flags are not trusted."""
    sent = H.payload(*key)
    need(r.get("payload_sha256") == sha(sent), f"{name}: the payload is not this segment's")
    for arm in ARMS:
        a, got = r["arms"][arm], delivered(z, arm, sent)
        need(sha(got) == a["got_sha256"] and len(got) == a["got_bytes"],
             f"{name}: {arm} delivered bytes are not the recorded ones")
        counted = H.errors(sent, got)
        for k in ("wrong", "missing", "extra"):
            need(a[k] == counted[k], f"{name}: {arm} {k} is {a[k]}, the bytes give {counted[k]}")
        need(a["exact"] == bool(H.exact(key[0], dict(a, **counted))), f"{name}: {arm} exact flag does not follow")


def read_accepted(job_dir, bundle_sha, pins, H):
    """{(mode, segment): result}, {mode: result hashes} and the sets of arch, kernel and python, from every accepted ZIP."""
    seen, hashes, machines = {}, {}, dict(arch=set(), kernel=set(), python=set())
    files = sorted((Path(job_dir) / "accepted").glob("*.zip"))
    need(files, "the job folder has no accepted result")
    for f in files:
        with zipfile.ZipFile(f) as z:
            m = json.loads(z.read("metrics.json"))
            raw = z.read("attempt/result.json")
            r = json.loads(raw)
            need(m.get("bundle") == bundle_sha, f"{f.name}: ran another bundle")
            need(r.get("pins") == pins["commits"], f"{f.name}: names other commits")
            key = (r["mode"], r["segment"])
            need(key[0] in H.MODES and 0 <= key[1] < H.SEGMENTS, f"{f.name}: not a segment of this job")
            need(m.get("task") == f"seg/{key[0]}/{key[1]:02d}", f"{f.name}: the result is of another task")
            need(key not in seen, f"{f.name}: a second accepted result for {key}")
            for arm in ARMS:
                want = pins["binaries"][arm][RECEIVER[H.receiver(key[0])]]
                need(r["arms"][arm]["binary"] == want, f"{f.name}: {arm} receiver is not the bundle's")
            need(re.fullmatch(r"[0-9a-f]{64}", str(r.get("input_sha256"))), f"{f.name}: the input's hash is not recorded")
            check_bytes(z, f.name, r, key, H)
        for k in machines:
            machines[k].add(m.get(k))
        seen[key] = r
        hashes.setdefault(key[0], []).append(sha(raw))
    return seen, hashes, machines


def check_summary(path, receipt, hashes):
    """The committed summary is the receipt's, and was made from exactly these result files."""
    need(path.is_file() and sha(path.read_bytes()) == receipt["summary"]["sha256"],
         "the summary file's SHA-256 is not the receipt's")
    modes = json.loads(path.read_bytes())["modes"]
    need({m["mode"]: sorted(m["results_sha256"]) for m in modes if m["results_sha256"]}
         == {k: sorted(v) for k, v in hashes.items()}, "the summary file was not made from these results")


def recompute(seen, H):
    """The receipt's figures again, from the results alone."""
    verdicts = dict(identical=0, differs=0, failed=0, incomplete=0)
    lists = dict(differs=[], failed=[], incomplete=[])
    missing, differing, failed_arm = {}, {}, {}
    for mode in H.MODES:
        rows = {k: seen[(mode, k)] for k in range(H.SEGMENTS) if (mode, k) in seen}
        gone = [k for k in range(H.SEGMENTS) if k not in rows]
        both = [k for k, r in rows.items() if all(r["arms"][a]["failed"] is not None for a in ARMS)]
        differ = [k for k, r in rows.items()
                  if k not in both and any(r["arms"]["base"][x] != r["arms"]["cand"][x] for x in SAME)]
        one = [k for k, r in rows.items() if any(r["arms"][a]["failed"] is not None for a in ARMS)]
        verdict = "failed" if both else "differs" if differ else "incomplete" if gone else "identical"
        verdicts[verdict] += 1
        if verdict in lists:
            lists[verdict].append(mode)
        for table, value in ((missing, gone), (differing, differ), (failed_arm, one)):
            if value:
                table[mode] = value
    return dict(segments_planned=len(H.MODES) * H.SEGMENTS, segments_accepted=len(seen), verdicts=verdicts,
                verdict_modes=lists, missing_segments=missing, differing_segments=differing,
                failed_arm_segments=failed_arm)


def check_receipt(receipt, got):
    for key, value in got.items():
        want = receipt.get(key)
        if key == "verdicts":
            want = {k: (want or {}).get(k, 0) for k in value}
        elif key == "verdict_modes":
            want = {k: sorted((want or {}).get(k, [])) for k in value}
            value = {k: sorted(v) for k, v in value.items()}
        need(want == value, f"the receipt's {key} is not what the results give")


def board_of(source):
    """The one board model enroll.py's model check admits, or None when it admits several or cannot be read."""
    code = "\n".join(line for line in source.decode().splitlines() if not line.lstrip().startswith("#"))
    found = set()
    for arg in re.findall(r'row\["model"\](?:\.startswith\(| *== *| +in +)(\([^)]*\)|"[^"]*")', code):
        found.update(re.findall(r'"([^"]*)"', arg))
    return found.pop() if len(found) == 1 else None


def check_state(job_dir, request, receipt, missing):
    """The receipt's status against the results and the controller's record of the job."""
    path = Path(job_dir).resolve().parents[1] / "requests" / request / "job"
    job = json.loads(path.read_bytes())
    need(job.get("id") == request and job.get("workload") == receipt["workload"], "the job record is of another job")
    state = job.get("status")
    need(receipt.get("cluster_state") == state, f"the receipt's cluster_state is not the controller's: {state}")
    need(state in ("completed", "interrupted"), f"the controller's job state is {state}")
    want = "stopped" if state == "interrupted" else "incomplete" if missing else "complete"
    need(receipt.get("status") == want, f"the receipt's status is {receipt.get('status')}, the job gives {want}")
    for key, mine in (("started", "started_utc"), ("finished", "ended_utc")):
        when = datetime.datetime.fromtimestamp(int(job[key]), datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        need(receipt.get(mine) == when, f"the receipt's {mine} is {receipt.get(mine)}, the job gives {when}")


def detail_of(run, seen, H):
    modes = []
    for mode in H.MODES:
        rows = [(k, seen[(mode, k)]) for k in range(H.SEGMENTS) if (mode, k) in seen]
        whole = len(rows) == H.SEGMENTS
        arms = {}
        for arm in ARMS:
            recs = [(k, r["arms"][arm]) for k, r in rows]
            arms[arm] = dict(
                outcomes=digest([[k, a["got_sha256"], a["found"], a["messages"], a["eom"], a["failed"] is not None]
                                 for k, a in recs]) if whole else None,
                **{x: sum(a[x] for _, a in recs) for x in ("exact", "wrong", "missing", "extra")})
        modes.append(dict(mode=mode, accepted=len(rows),
                          inputs=digest([[k, r["input_sha256"]] for k, r in rows]) if whole else None, arms=arms))
    return dict(schema="p1-run-detail/1", run=run, segments_per_mode=H.SEGMENTS, segment_s=H.SEGMENT_S, modes=modes)


def record(ledger_path, request, job_dir, bundle, cluster, run=None):
    ledger_path = Path(ledger_path)
    root = ledger_path.resolve().parents[2]
    ledger = json.loads(ledger_path.read_bytes())
    need(ledger.get("schema") == "proof-ledger/1", "not a proof-ledger/1 file")
    found = [r for r in ledger.get("receipts", []) if r.get("request") == request]
    need(len(found) == 1, f"the ledger has {len(found)} receipts for request {request}")
    receipt = found[0]

    bundle_sha = sha(Path(bundle).read_bytes())
    need(bundle_sha == receipt["bundle_sha256"], "the bundle's SHA-256 is not the receipt's")
    need(Path(job_dir).resolve().name.startswith(request + "-"), "the job folder is of another request")
    context = json.loads((Path(job_dir) / "context").read_bytes())
    need(context.get("bundle") == bundle_sha, "the job folder ran another bundle")
    need(context.get("workload") == receipt["workload"], "the job folder is of another workload")

    with zipfile.ZipFile(bundle) as z:
        pins = json.loads(z.read("pins.json"))
        files = {n: z.read(n) for n in z.namelist()
                 if n in MEASURING or n.endswith(".whl") or (n.startswith(MODEM_DIRS) and n.endswith(".py"))}
    for arm, key in (("base", "modem_base"), ("cand", "modem_cand")):
        need(pins["commits"][key] == receipt[key], f"the bundle's {key} is not the receipt's")
    flags = dict(base=pins.get("base_cxxflags", ""), cand=pins["candidate_cxxflags"])
    for arm, key in (("base", "modem_base"), ("cand", "modem_cand")):
        block = (ledger.get("arms") or {}).get(arm) or {}
        need(block.get("commit") == receipt[key], f"the ledger's {arm} arm does not name the receipt's commit")
        need(block.get("cxxflags") == flags[arm], f"the ledger's {arm} arm flags are not the bundle's")
    H = job_module(files["hour99.py"])
    seen, hashes, machines = read_accepted(job_dir, bundle_sha, pins, H)
    got = recompute(seen, H)
    check_receipt(receipt, got)
    check_state(job_dir, request, receipt, got["missing_segments"])
    check_summary(root / receipt["summary"]["file"], receipt, hashes)

    commit, folder = receipt["job_commit"], "workloads/" + receipt["workload"]
    files["summarize.py"] = show(cluster, commit, f"{folder}/summarize.py")
    limit = re.search(rb"^resources:\n(?:  .*\n)*?  peak_ram_mib: (\d+)$", show(cluster, commit, f"{folder}/job.yaml"), re.M)
    board = board_of(show(cluster, commit, "provision/enroll.py"))
    models = "enrols no other model" if board else "does not admit exactly one model"
    if run is None:
        suffix = re.search(r"-v(\d+)$", receipt["workload"])
        run = f"{ledger['job']}-v{suffix[1] if suffix else 1}"
    need(re.fullmatch(r"[A-Za-z0-9._-]+", run), "the run id has characters a file name may not hold")
    need(all(r.get("run") != run for r in ledger["receipts"] if r is not receipt), f"another receipt is run {run}")

    detail = dump(detail_of(run, seen, H))
    target = ledger_path.parent / f"{run}-detail.json"
    one = {k: next(iter(v)) if len(v) == 1 else sorted(map(str, v)) for k, v in machines.items()}
    receipt.update(
        run=run,
        test={n: sha(files[n]) for n in sorted(files)},
        build=dict(cxxflags=flags,
                   binaries=pins["binaries"], receivers_differ=pins["receivers_differ"]),
        processor=dict(type=board, **one,
                       source=f"type: greybeard-pi-cluster provision/enroll.py at the job commit {models}; "
                              "arch, kernel and python: every accepted metrics.json"),
        limits=dict(peak_ram_mib=int(limit[1]) if limit else None),
        detail=dict(file=target.resolve().relative_to(root).as_posix(), sha256=sha(detail)))
    target.write_bytes(detail)
    ledger_path.write_bytes(dump(ledger))
    return run


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("ledger")
    p.add_argument("request")
    p.add_argument("--job-dir", required=True)
    p.add_argument("--bundle", required=True)
    p.add_argument("--cluster", required=True)
    p.add_argument("--run")
    a = p.parse_args()
    try:
        print("recorded", record(a.ledger, a.request, a.job_dir, a.bundle, a.cluster, a.run))
    except (Refused, OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile, zlib.error) as e:
        sys.exit(f"REFUSED, nothing written: {type(e).__name__}: {e}")


if __name__ == "__main__":
    main()
