"""Compare what the candidates of two recorded runs delivered. Standard library only.

    python3 -I compare.py RUN_A RUN_B [--ledger-dir DIR]

Exit 0: all 99 modes compared, and the two candidates delivered the same in each.
Exit 1: compared, and they differ.
Exit 2: NOT COMPARABLE, with every reason. A fact that is absent is never taken as "same".
Exit 3: the same in every mode compared, but some of the 99 modes were not compared.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))      # python3 -I leaves the script's folder off the path
sys.dont_write_bytecode = True
import checks as K  # noqa: E402

PROTOCOL = "99 modes x 60 separate transmissions of 60 s. NOT a continuous hour."
MEASURING = ("task.py", "hour99.py", "verify.py", "summarize.py", "conformance/runner_lib.py",
             "conformance/stream_rx.py", "conformance/progress_lib.py", "tools/live_110a.py", "tools/live_110d.py",
             "tools/modem_payload.py")
FIGURES = ("exact", "wrong", "missing", "extra")


def find(ledger_dir, run):
    """The receipt of a run and its detail file (None when absent or not the recorded one)."""
    hits = []
    for path in sorted(Path(ledger_dir).glob("*.json")):
        data = json.loads(path.read_bytes())
        if isinstance(data, dict) and data.get("schema") == "proof-ledger/1":
            hits += [r for r in data.get("receipts", []) if r.get("run") == run]
    if len(hits) != 1:
        return None, None
    return hits[0], K.load_detail(ledger_dir, hits[0])


def reasons(a, b):
    """Why runs a and b, each (name, receipt, detail), cannot be compared. Empty when they can."""
    out = []
    for name, r, d in (a, b):
        if r is None:
            out.append(f"{name}: the ledger does not hold exactly one receipt with this run id")
            continue
        if K.stopped(r):
            out.append(f"{name}: the run was stopped, it is not a result")
        else:
            if r.get("status") not in ("complete", "incomplete"):
                out.append(f"{name}: run status is {r.get('status') or 'absent'}")
            if r.get("cluster_state") != "completed":
                out.append(f"{name}: cluster_state is {r.get('cluster_state') or 'absent'}, not completed")
            if r.get("status") == "complete":
                out += [f"{name}: {why}" for why in K.complete_problems(r)]
        if d is None:
            out.append(f"{name}: detail file is absent or does not match its recorded SHA-256")
        else:
            out += [f"{name}: {why}" for why in K.detail_problems(r, d)]
        test = r.get("test") or {}
        absent = [n for n in MEASURING if not test.get(n)]
        if not any(n.endswith(".whl") and v for n, v in test.items()):
            absent.append("the NumPy wheel")
        if absent:
            out.append(f"{name}: measuring file hashes are absent: {', '.join(absent)}")
        flags = (r.get("build") or {}).get("cxxflags") or {}
        gone = [k for k, v in {"candidate commit": r.get("modem_cand"), **soft(r)}.items() if v is None or v == ""]
        gone += [f"{arm} flags" for arm in ("base", "cand") if not isinstance(flags.get(arm), str)]
        if gone:
            out.append(f"{name}: not recorded: {', '.join(gone)}")
        for key in ("type", "arch"):
            value = (r.get("processor") or {}).get(key)
            if not isinstance(value, str) or not value:
                out.append(f"{name}: processor {key} is absent or mixed")
    ra, rb, da, db = a[1], b[1], a[2], b[2]
    if ra is None or rb is None:
        return out
    ta, tb = ra.get("test") or {}, rb.get("test") or {}
    changed = sorted(n for n in set(ta) | set(tb) if ta.get(n) != tb.get(n))
    if ta and tb and changed:
        out.append(f"measuring test files differ: {', '.join(changed)}")
    for key in ("type", "arch"):
        x, y = (ra.get("processor") or {}).get(key), (rb.get("processor") or {}).get(key)
        if x and y and x != y:
            out.append(f"processor {key} differs: {x} / {y}")
    if da is None or db is None:
        return out
    if [m["mode"] for m in da["modes"]] != [m["mode"] for m in db["modes"]]:
        out.append("mode list differs")
        return out
    for key in ("segments_per_mode", "segment_s"):
        if not da.get(key) or da.get(key) != db.get(key):
            out.append(f"segment plan differs or is absent: {key} {da.get(key)} / {db.get(key)}")
    both = complete_in_both(da, db)
    unknown = [x["mode"] for x, y in both if not x.get("inputs") or not y.get("inputs")
               or any(not m["arms"][arm].get("outcomes") for m in (x, y) for arm in ("base", "cand"))]
    if unknown:
        out.append(f"input or outcome digests are absent in: {', '.join(unknown)}")
    other = [x["mode"] for x, y in both if x.get("inputs") and y.get("inputs") and x["inputs"] != y["inputs"]]
    if other:
        out.append(f"the input differs in: {', '.join(other)}")
    if not both and not out:
        out.append("no mode is complete in both runs")
    return out


def complete_in_both(da, db):
    n = da.get("segments_per_mode")
    return [(x, y) for x, y in zip(da["modes"], db["modes"]) if x["accepted"] == n and y["accepted"] == n]


def soft(r):
    p, build = r.get("processor") or {}, r.get("build") or {}
    return {"memory limit MiB": (r.get("limits") or {}).get("peak_ram_mib"), "kernel": p.get("kernel"),
            "python": p.get("python"), "baseline commit": r.get("modem_base"), "flags": build.get("cxxflags"),
            "bundle": r.get("bundle_sha256")}


def report(a, b):
    """The lines of the comparison and the exit code."""
    lines = [f"Compare {a[0]} and {b[0]}.", PROTOCOL]
    why = reasons(a, b)
    if why:
        return lines + ["NOT COMPARABLE"] + [f"- {w}" for w in why], 2
    (na, ra, da), (nb, rb, db) = a, b
    lines.append(f"Candidates: {na} {ra.get('modem_cand')} / {nb} {rb.get('modem_cand')}")
    sa, sb = soft(ra), soft(rb)
    diffs = [f"- {k}: {sa[k]} / {sb[k]}" for k in sa if sa[k] != sb[k]]
    lines += ["Differences that do not block:"] + (diffs or ["- none"])
    both = complete_in_both(da, db)
    names = {x["mode"] for x, _ in both}
    skipped = [x["mode"] for x in da["modes"] if x["mode"] not in names]
    differ = [(x, y) for x, y in both if x["arms"]["cand"]["outcomes"] != y["arms"]["cand"]["outcomes"]]
    base = [x["mode"] for x, y in both if x["arms"]["base"]["outcomes"] != y["arms"]["base"]["outcomes"]]
    lines.append(f"Candidates delivered the same in {len(both) - len(differ)} of {len(both)} modes complete in both runs.")
    for x, y in differ:
        lines.append(f"- {x['mode']} differs")
        for name, m in ((na, x), (nb, y)):
            lines.append(f"  {name}: " + ", ".join(f"{k} {m['arms']['cand'][k]}" for k in FIGURES))
    lines.append(f"Baselines delivered the same in {len(both) - len(base)} of {len(both)} modes complete in both runs."
                 + (f" They differ in: {', '.join(base)}." if base else ""))
    lines.append(f"Not compared, incomplete in either run: {', '.join(skipped) if skipped else 'none'}.")
    for name, r in ((na, ra), (nb, rb)):
        failed = (r.get("verdict_modes") or {}).get("failed")
        if failed:
            lines.append(f"{name}: both receivers failed in: {', '.join(failed)}. Sameness there is not a delivery.")
    if differ:
        return lines, 1
    if len(names) < K.MODES:
        return lines + [f"Only {len(names)} of {K.MODES} modes were compared."], 3
    return lines, 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("run_a")
    p.add_argument("run_b")
    p.add_argument("--ledger-dir", default=Path(__file__).resolve().parent)
    a = p.parse_args(argv)
    try:
        sides = [(run, *find(a.ledger_dir, run)) for run in (a.run_a, a.run_b)]
        lines, code = report(*sides)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        lines, code = ["NOT COMPARABLE", f"- unreadable ledger data: {type(e).__name__}: {e}"], 2
    print("\n".join(lines))
    return code


if __name__ == "__main__":
    sys.exit(main())
