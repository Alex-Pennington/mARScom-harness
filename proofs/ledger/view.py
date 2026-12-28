"""Write proofs/RUNS.md, the plain view of every ledger file. Standard library only.

    python3 -I view.py            write RUNS.md
    python3 -I view.py --check    exit 1 when RUNS.md is stale
"""
import argparse
import json
import sys
from pathlib import Path

MODES, SEGMENTS = 99, 5940
PROTOCOL = "99 modes x 60 separate transmissions of 60 s. NOT a continuous hour."


def verdict(r):
    """The wording of a run. A pass needs the figures, never the status string alone."""
    v, accepted = r.get("verdicts") or {}, r.get("segments_accepted")
    if r.get("status") == "stopped" or r.get("cluster_state") == "interrupted":
        return "stopped, not a result"
    if r.get("status") != "complete" or accepted != SEGMENTS or v.get("incomplete", 0) or r.get("missing_segments"):
        return "incomplete"
    if v.get("identical") == MODES and not v.get("differs") and not v.get("failed"):
        return "passed"
    differ, failed = v.get("differs", 0), v.get("failed", 0)
    if failed:
        return f"complete, not passed: {differ} modes differ, {failed} modes failed in both arms"
    if differ:
        return f"complete, {differ} modes differ"
    return "incomplete"


def ranges(numbers):
    out = []
    for n in sorted(numbers):
        if out and n == out[-1][1] + 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in out)


def features(arm):
    on = (arm or {}).get("features_on")
    if on is None:
        return "not recorded"
    return ", ".join(f"{f['name']} (PR #{f['pr']})" for f in on) or "none (default build)"


def load(ledger_dir):
    """Every ledger, its runs newest first, and the exact counts of each run from its detail file."""
    ledgers, runs = [], []
    for path in sorted(Path(ledger_dir).glob("*.json")):
        data = json.loads(path.read_bytes())
        if not isinstance(data, dict) or data.get("schema") != "proof-ledger/1":
            continue
        ledgers.append((path.name, data))
        for r in data.get("receipts", []):
            exact = None
            detail = Path(ledger_dir) / Path((r.get("detail") or {}).get("file") or "absent").name
            if detail.is_file():
                modes = json.loads(detail.read_bytes())["modes"]
                exact = {a: sum(m["arms"][a]["exact"] for m in modes) for a in ("base", "cand")}
            runs.append(dict(receipt=r, ledger=data, file=path.name, exact=exact,
                             name=r.get("run") or r.get("request", "unnamed")))
    runs.sort(key=lambda x: (x["receipt"].get("ended_utc", ""), x["name"]), reverse=True)
    return ledgers, runs


def arm_of(run, arm):
    """The ledger's arms block for one side, only when it names the commit the receipt ran."""
    block = (run["ledger"].get("arms") or {}).get(arm) or {}
    key = "modem_base" if arm == "base" else "modem_cand"
    return block if block.get("commit") == run["receipt"].get(key) else {}


def run_section(run):
    r = run["receipt"]
    out = [f"### {run['name']}: {verdict(r)}", "",
           f"- Date: {r.get('started_utc', 'not recorded')} to {r.get('ended_utc', 'not recorded')}"]
    p = r.get("processor") or {}
    out.append(f"- Processor: {p.get('type') or 'not recorded'}, {p.get('arch') or 'arch not recorded'}, "
               f"kernel {p.get('kernel') or 'not recorded'}, Python {p.get('python') or 'not recorded'}")
    for arm, key, label in (("base", "modem_base", "Baseline"), ("cand", "modem_cand", "Candidate")):
        a = arm_of(run, arm)
        flags = ((r.get("build") or {}).get("cxxflags") or {}).get(arm, a.get("cxxflags"))
        out += [f"- {label}: {r.get(key, 'not recorded')}",
                f"  - flags: {'not recorded' if flags is None else flags or 'none'}",
                f"  - features on: {features(a)}"]
        skipped = a.get("not_exercised")
        out.append("  - NOT exercised:" + (" not recorded" if skipped is None else " nothing listed" if not skipped else ""))
        out += [f"    - {s}" for s in skipped or []]
    out.append(f"- Segments accepted: {r.get('segments_accepted')} of {r.get('segments_planned')}")
    v = r.get("verdicts") or {}
    out.append("- Modes: " + ", ".join(f"{v.get(k, 0)} {k}" for k in ("identical", "differs", "failed", "incomplete")))
    for k in ("differs", "failed"):
        names = (r.get("verdict_modes") or {}).get(k)
        if names:
            out.append(f"  - {k}: {', '.join(names)}")
    if run["exact"] and v.get("identical") is not None:
        out.append(f"- Exact segments: baseline {run['exact']['base']}, candidate {run['exact']['cand']}")
    missing = r.get("missing_segments") or {}
    if not missing:
        out.append("- Missing segments: none")
    else:
        none = [m for m, k in missing.items() if len(k) == 60]
        out.append(f"- Missing segments: {sum(map(len, missing.values()))}, in {len(missing)} modes")
        if none:
            out.append(f"  - no accepted segment at all: {len(none)} modes")
        out += [f"  - {m}: {ranges(k)}" for m, k in missing.items() if m not in none]
    out.append("- Evidence:")
    links = [("cluster pull request", r.get("cluster_pr")), ("end report", r.get("end_report"))]
    for label, key in (("summary", "summary"), ("per-mode digests", "detail"), ("P0 receipt", "p0_receipt")):
        ref = (r.get(key) or {}).get("file")
        links.append((label, ref.removeprefix("proofs/") if ref else None))
    links.append(("ledger", f"ledger/{run['file']}"))
    out += [f"  - [{label}]({url})" for label, url in links if url]
    return out + [""]


def core_section(core, ledgers, runs):
    commit = core["commit"]
    out = [f"### {commit[:8]}: {core['what']}", "", f"- Commit: {commit}"]
    as_cand = [x for x in runs if x["receipt"].get("modem_cand") == commit]
    as_base = [x for x in runs if x["receipt"].get("modem_base") == commit
               and verdict(x["receipt"]) != "stopped, not a result"]
    passed = [x for x in as_cand if verdict(x["receipt"]) == "passed"]
    if passed:
        x = passed[0]
        out.append(f"- Passed as candidate in {x['name']}, with this switched on: {features(arm_of(x, 'cand'))}.")
        default = any(arm_of(y, a).get("features_on") == [] for y in as_cand + as_base
                      for a, k in (("base", "modem_base"), ("cand", "modem_cand")) if y["receipt"].get(k) == commit)
        if not default:
            out.append("- Its default build has no run.")
    elif as_base:
        x = max(as_base, key=lambda y: (y["receipt"].get("segments_accepted", 0), y["receipt"].get("ended_utc", "")))
        count = (f"exact in {x['exact']['base']} of {x['receipt'].get('segments_accepted')} accepted segments"
                 if x["exact"] else "exact count not recorded")
        out.append(f"- Only served as the baseline: {count} in {x['name']}. No passing run as candidate.")
    elif as_cand:
        out.append("- No complete passing run.")
    else:
        out.append("- Has no run.")
    if as_cand and not passed:
        out += [f"- Ran as candidate, not passed: {x['name']}, {verdict(x['receipt'])}." for x in as_cand]
    for name, data in ledgers:
        arm = (data.get("arms") or {}).get("cand") or {}
        if arm.get("commit") == commit and not data.get("receipts"):
            out.append(f"- Prepared, not run: {data.get('job', name)}.")
    return out + [""]


def render(ledger_dir):
    ledgers, runs = load(ledger_dir)
    cores_file = Path(ledger_dir) / "cores.json"
    cores = json.loads(cores_file.read_bytes()) if cores_file.is_file() else []
    out = ["# 99-hour runs", "",
           "Written by `ledger/view.py` from the ledger. Do not edit.", "", PROTOCOL, "",
           '"passed" means: all 99 modes identical between baseline and candidate, 5940 of 5940 segments accepted.',
           "A pass belongs to the commit AND to what was switched on.", "",
           "## Which core commit last passed", ""]
    passed = [x for x in runs if verdict(x["receipt"]) == "passed"]
    if passed:
        x = passed[0]
        out += [f"- {x['receipt']['modem_cand']}",
                f"- run {x['name']}, ended {x['receipt'].get('ended_utc', 'not recorded')}",
                f"- switched on: {features(arm_of(x, 'cand'))}", ""]
    else:
        out += ["- none", ""]
    out += ["## Runs, newest first", ""]
    for run in runs:
        out += run_section(run)
    if not runs:
        out += ["- none", ""]
    waiting = [(n, d) for n, d in ledgers if not d.get("receipts")]
    if waiting:
        out += ["## Prepared, not run", ""]
        for name, data in waiting:
            out += [f"### {data.get('job', name)}: prepared, not run", ""]
            for arm, label in (("base", "Baseline"), ("cand", "Candidate")):
                a = (data.get("arms") or {}).get(arm) or {}
                out.append(f"- {label}: {a.get('commit', 'not recorded')}, features on: {features(a)}")
            out += [f"- [ledger](ledger/{name})", ""]
    out += ["## Core commits", ""]
    for core in cores:
        out += core_section(core, ledgers, runs)
    if not cores:
        out += ["- none listed", ""]
    return "\n".join(out).rstrip() + "\n"


def main(argv=None):
    here = Path(__file__).resolve().parent
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--check", action="store_true")
    p.add_argument("--ledger-dir", type=Path, default=here)
    p.add_argument("--out", type=Path, default=here.parent / "RUNS.md")
    a = p.parse_args(argv)
    text = render(a.ledger_dir)
    if not a.check:
        a.out.write_text(text, encoding="utf-8")
        return 0
    if a.out.is_file() and a.out.read_text(encoding="utf-8") == text:
        return 0
    print(f"{a.out.name} is stale: run python3 -I proofs/ledger/view.py")
    return 1


if __name__ == "__main__":
    sys.exit(main())
