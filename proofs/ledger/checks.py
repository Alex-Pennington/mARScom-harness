"""What a run's receipt and detail file must agree on. view.py and compare.py share it. Standard library only."""
import hashlib
import json
from pathlib import Path

MODES, PER_MODE, SEGMENTS = 99, 60, 5940
VERDICTS = ("identical", "differs", "failed", "incomplete")


def stopped(r):
    return r.get("status") == "stopped" or r.get("cluster_state") == "interrupted"


def load_detail(ledger_dir, r):
    """The run's detail data, or None when it is not recorded, absent or not the recorded file."""
    ref = r.get("detail") or {}
    path = Path(ledger_dir) / Path(ref.get("file") or "absent").name
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != ref.get("sha256"):
        return None
    try:
        data = json.loads(path.read_bytes())
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def detail_problems(r, d):
    """Where the detail file names another run or contradicts the receipt's counts."""
    try:
        out = []
        if d.get("run") != r.get("run"):
            out.append(f"the detail file names run {d.get('run')}")
        missing, v = r.get("missing_segments"), r.get("verdicts") or {}
        if not isinstance(missing, dict):
            return out + ["missing_segments is not recorded"]
        per, names = d["segments_per_mode"], [m["mode"] for m in d["modes"]]
        if len(set(names)) != len(names) or set(missing) - set(names):
            out.append("the detail's mode list repeats a mode or lacks one with missing segments")
        wrong = [m["mode"] for m in d["modes"] if m["accepted"] != per - len(missing.get(m["mode"], []))]
        if wrong:
            out.append(f"the detail's accepted count is not the receipt's in {len(wrong)} modes")
        if sum(m["accepted"] for m in d["modes"]) != r.get("segments_accepted"):
            out.append("the detail's accepted total is not the receipt's segments_accepted")
        if sum(v.get(k, 0) for k in VERDICTS) != len(names):
            out.append("the receipt's verdicts do not add up to the detail's modes")
        if v.get("identical") == len(names):
            unequal = [m["mode"] for m in d["modes"] if not m["arms"]["base"]["outcomes"]
                       or m["arms"]["base"]["outcomes"] != m["arms"]["cand"]["outcomes"]]
            if unequal:
                out.append(f"all modes are called identical, the detail does not show it in {len(unequal)} modes")
        return out
    except (KeyError, TypeError, AttributeError):
        return ["the detail file is not a run detail"]


def complete_problems(r):
    """Where a receipt with status "complete" contradicts itself."""
    out = [f"{k} is not recorded" for k in ("modem_base", "modem_cand") if not r.get(k)]
    if r.get("cluster_state") != "completed":
        out.append(f"cluster_state is {r.get('cluster_state') or 'not recorded'}, not completed")
    for key in ("segments_planned", "segments_accepted"):
        if r.get(key) != SEGMENTS:
            out.append(f"{key} is {r.get(key)}, not {SEGMENTS}")
    v = r.get("verdicts") or {}
    absent = [k for k in VERDICTS if not isinstance(v.get(k), int)]
    if absent:
        return out + [f"verdicts lack: {', '.join(absent)}"]
    if sum(v[k] for k in VERDICTS) != MODES:
        out.append(f"the verdicts count {sum(v[k] for k in VERDICTS)} modes, not {MODES}")
    if v["incomplete"]:
        out.append(f"{v['incomplete']} modes are incomplete")
    if r.get("missing_segments") != {}:
        out.append("missing_segments is not recorded as empty")
    for key in ("differing_segments", "failed_arm_segments"):
        if not isinstance(r.get(key), dict):
            out.append(f"{key} is not recorded")
        elif r[key] and not (v["differs"] or v["failed"]):
            out.append(f"{key} is not empty, but no mode differs or failed")
    lists = r.get("verdict_modes") or {}
    for key in sorted(set(lists) | set(VERDICTS[1:])):
        if key not in lists or len(lists[key]) != v.get(key, 0):
            out.append(f"verdict_modes {key} does not match the verdict count")
    return out
