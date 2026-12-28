"""Write proofs/RUNS.md, the plain view of every ledger file. Standard library only.

    python3 -I view.py            write RUNS.md
    python3 -I view.py --check    exit 1 when RUNS.md is stale
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))      # python3 -I leaves the script's folder off the path
sys.dont_write_bytecode = True
import checks as K  # noqa: E402

PROTOCOL = "99 modes x 60 separate transmissions of 60 s. NOT a continuous hour."
LIMITS = ("not a continuous hour of reception: each mode is 60 separate transmissions of 60 s",
          "one simulated channel only, the bench cable (20 Hz offset, 50 ppm clock error, 40 dB in 3 kHz): "
          "no MIL-STD table channel",
          "no radio, real time, interoperability or speed")
STOPPED = "stopped, not a result"
CONTRADICTS = "not passed: the record contradicts itself"


def judge(r, detail):
    """The wording of a run and the contradictions behind it. A pass needs a checked record, never the status alone."""
    if K.stopped(r):
        return STOPPED, []
    if r.get("status") != "complete":
        return "incomplete", []
    why = K.complete_problems(r)
    if r.get("detail"):
        if detail is None:
            why.append("the detail file is absent or does not match its recorded SHA-256")
        else:
            why += K.detail_problems(r, detail)
            if (detail.get("segments_per_mode"), detail.get("segment_s")) != (K.PER_MODE, 60) \
                    or len(detail.get("modes") or []) != K.MODES:
                why.append("the detail file is not of 99 modes x 60 segments of 60 s")
    if why:
        return CONTRADICTS, why
    v = r["verdicts"]
    if v["failed"]:
        return f"complete, not passed: {v['differs']} modes differ, {v['failed']} modes failed in both arms", []
    if v["differs"]:
        return f"complete, {v['differs']} modes differ", []
    test, p = r.get("test") or {}, r.get("processor") or {}
    if not all(r.get(k) for k in ("run", "build", "detail", "summary", "bundle_sha256")) \
            or not test or not all(test.values()) or not p.get("type") or not p.get("arch"):
        return "complete, not yet checked by record.py", []
    return "passed", []


def ranges(numbers):
    out = []
    for n in sorted(numbers):
        if out and n == out[-1][1] + 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in out)


def features(arm, flags):
    """What was switched on. Only the run's flags say whether it is the default build."""
    on = (arm or {}).get("features_on")
    if on is None:
        return "not recorded"
    names = ", ".join(f"{f.get('name', 'unnamed')} (PR #{f.get('pr', '?')}"
                      + (f"; {f['limit']}" if f.get("limit") else "") + ")" for f in on) or "none"
    return names + (" (default build)" if flags == "" else "")


def skipped_lines(arm):
    skipped = (arm or {}).get("not_exercised")
    out = ["  - NOT exercised:" + (" not recorded" if skipped is None else "" if skipped else " nothing listed")]
    for s in skipped or []:
        if isinstance(s, dict):
            s = (s.get("name", "unnamed") + (f" (PR #{s['pr']})" if s.get("pr") else "")
                 + (f": {s['why']}" if s.get("why") else ""))
        out.append(f"    - {s}")
    return out


def load(ledger_dir):
    """Every ledger, and its runs newest first with their verdicts and the exact counts from their detail files."""
    ledgers, runs = [], []
    for path in sorted(Path(ledger_dir).glob("*.json")):
        data = json.loads(path.read_bytes())
        if not isinstance(data, dict) or data.get("schema") != "proof-ledger/1":
            continue
        ledgers.append((path.name, data))
        for r in data.get("receipts", []):
            detail = K.load_detail(ledger_dir, r)
            try:
                exact = {a: sum(m["arms"][a]["exact"] for m in detail["modes"]) for a in ("base", "cand")}
            except (KeyError, TypeError):
                exact = None
            said, why = judge(r, detail)
            runs.append(dict(receipt=r, ledger=data, file=path.name, exact=exact, verdict=said, why=why,
                             name=r.get("run") or r.get("request") or "unnamed"))
    runs.sort(key=lambda x: (x["receipt"].get("ended_utc") or "", x["name"]), reverse=True)
    return ledgers, runs


def flags_of(run, arm):
    return ((run["receipt"].get("build") or {}).get("cxxflags") or {}).get(arm)


def arm_of(run, arm):
    """The ledger's arms block for one side, only when it names the commit and the flags the receipt ran."""
    block = (run["ledger"].get("arms") or {}).get(arm) or {}
    commit = run["receipt"].get("modem_base" if arm == "base" else "modem_cand")
    agrees = block.get("commit") == commit and flags_of(run, arm) is not None \
        and block.get("cxxflags") == flags_of(run, arm)
    return block if agrees else {}


def on_in(run, arm="cand"):
    return features(arm_of(run, arm), flags_of(run, arm))


def run_section(run):
    r = run["receipt"]
    out = [f"### {run['name']}: {run['verdict']}", ""]
    out += [f"- Contradiction: {w}" for w in run["why"]]
    out.append(f"- Date: {r.get('started_utc') or 'not recorded'} to {r.get('ended_utc') or 'not recorded'}")
    p = r.get("processor") or {}
    out.append(f"- Processor: {p.get('type') or 'not recorded'}, {p.get('arch') or 'arch not recorded'}, "
               f"kernel {p.get('kernel') or 'not recorded'}, Python {p.get('python') or 'not recorded'}")
    for arm, key, label in (("base", "modem_base", "Baseline"), ("cand", "modem_cand", "Candidate")):
        flags = flags_of(run, arm)
        out += [f"- {label}: {r.get(key) or 'not recorded'}",
                f"  - flags: {'not recorded' if flags is None else flags or 'none'}",
                f"  - features on: {on_in(run, arm)}"] + skipped_lines(arm_of(run, arm))
    accepted, planned = r.get("segments_accepted"), r.get("segments_planned")
    out.append(f"- Segments accepted: {'not recorded' if accepted is None else accepted} of "
               f"{'not recorded' if planned is None else planned}")
    v = r.get("verdicts") or {}
    out.append("- Modes: " + ", ".join(f"{v.get(k, '?')} {k}" for k in K.VERDICTS))
    for k in ("differs", "failed"):
        names = (r.get("verdict_modes") or {}).get(k)
        if names:
            out.append(f"  - {k}: {', '.join(names)}")
    if run["exact"]:
        out.append(f"- Exact segments: baseline {run['exact']['base']}, candidate {run['exact']['cand']}")
    missing = r.get("missing_segments")
    if not missing:
        out.append(f"- Missing segments: {'not recorded' if missing is None else 'none'}")
    else:
        none = [m for m, k in missing.items() if len(k) == K.PER_MODE]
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
    if r.get("p0_note"):
        out.append(f"  - {r['p0_note']}")
    return out + [""]


def core_section(core, ledgers, runs):
    commit = core["commit"]
    out = [f"### {commit[:8]}: {core['what']}", ""]
    as_cand = [x for x in runs if x["receipt"].get("modem_cand") == commit]
    as_base = [x for x in runs if x["receipt"].get("modem_base") == commit and x["verdict"] != STOPPED]
    newest = next((x for x in as_cand if x["verdict"] != STOPPED), None)
    if newest and newest["verdict"] != "passed":
        out.append(f"- The newest run as candidate did not pass: {newest['name']}, {newest['verdict']}.")
    out.append(f"- Commit: {commit}")
    passed = [x for x in as_cand if x["verdict"] == "passed"]
    if passed:
        x = passed[0]
        out.append(f"- Passed as candidate in {x['name']}, with this switched on: {on_in(x)}.")
    elif as_base:
        x = max(as_base, key=lambda y: (y["receipt"].get("segments_accepted") or 0,
                                        y["receipt"].get("ended_utc") or ""))
        count = (f"exact in {x['exact']['base']} of {x['receipt'].get('segments_accepted')} accepted segments"
                 if x["exact"] else "exact count not recorded")
        out.append(f"- {'Served' if as_cand else 'Only served'} as the baseline: {count} in {x['name']}. "
                   "No passing run as candidate.")
    elif as_cand:
        out.append("- No complete passing run.")
    else:
        out.append("- Has no run.")
    if as_cand:
        out.append("- Runs as candidate, newest first:")
        out += [f"  - {x['name']}: {x['verdict']}; switched on: {on_in(x)}" for x in as_cand]
    default = any(flags_of(x, a) == "" for a, side in (("base", as_base), ("cand", as_cand))
                  for x in side if x["verdict"] != STOPPED)
    if passed and not default:
        out.append("- Its default build has no run.")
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
           "Limits of every run:", ""] + [f"- {x}" for x in LIMITS] + ["", "## Which core commit last passed", ""]
    passed = [x for x in runs if x["verdict"] == "passed"]
    if passed:
        x = passed[0]
        out += [f"- {x['receipt']['modem_cand']}",
                f"- run {x['name']}, ended {x['receipt'].get('ended_utc') or 'not recorded'}",
                f"- switched on: {on_in(x)}",
                "- passed means the candidate delivered the same as the baseline; exact segments: "
                + (f"baseline {x['exact']['base']}, candidate {x['exact']['cand']}, of {K.SEGMENTS}"
                   if x["exact"] else "not recorded"), ""]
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
                out += [f"- {label}: {a.get('commit', 'not recorded')}",
                        f"  - features on: {features(a, a.get('cxxflags'))}"] + skipped_lines(a)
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
