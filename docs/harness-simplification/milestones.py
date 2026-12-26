#!/usr/bin/env python3
"""Optional one-time GitHub bookkeeping. No harness imports or CI.
Preview offline with python3 milestones.py. With an authenticated gh CLI,
python3 milestones.py --apply creates missing milestones and links existing
tasks. No issue creation, deletion, reassignment or change to test execution.
"""
import argparse
import json
import subprocess

REPO = "Alex-Pennington/mARScom-harness"
GROUPS = [
    [
        "M1 • Establish the coverage baseline",
        "Reproduce the existing suite locally and account for every check, prerequisite and known failure before changing execution.",
        [
            [
                6,
                "M1.1 • Freeze the effective suite and reconcile the Munin changes"
            ],
            [
                7,
                "M1.2 • Map every assertion and station obligation to its execution path"
            ],
            [
                8,
                "M1.3 • Capture timing, repeat work and known failures"
            ]
        ]
    ],
    [
        "M2 • Make local results authoritative",
        "One command returns a trustworthy verdict without GitHub CI. Every wait ends with evidence and safe cleanup.",
        [
            [
                9,
                "M2.1 • Run the assembled suite independently of GitHub CI"
            ],
            [
                10,
                "M2.2 • Produce one verdict from the complete expected case list"
            ],
            [
                11,
                "M2.3 • Bound waits and preserve safe cleanup on cancellation"
            ],
            [
                12,
                "M2.4 • Give agents a single local change-check command"
            ]
        ]
    ],
    [
        "M3 • Remove redundant work",
        "Prove equivalent coverage while eliminating duplicate builds, repeated deterministic work and unintended soak runs.",
        [
            [
                13,
                "M3.1 • Audit broad triggers and prove safe selection in shadow mode"
            ],
            [
                14,
                "M3.2 • Share identical builds and coalesce concurrent requests"
            ],
            [
                15,
                "M3.3 • Reuse only proven deterministic results and resume safely"
            ],
            [
                16,
                "M3.4 • Separate empty queues from deliberate soak testing"
            ]
        ]
    ],
    [
        "M4 • Prove parity and hand off",
        "Verify the old and new paths against identical inputs, demonstrate rollback and switch only after independent review.",
        [
            [
                17,
                "M4.1 • Consolidate ownership without changing the assembled program"
            ],
            [
                18,
                "M4.2 • Challenge the candidate with representative regressions"
            ],
            [
                19,
                "M4.3 • Switch defaults only after parity and publish the recovery procedure"
            ]
        ]
    ]
]

def api(method, path, payload=None):
    cmd = ["gh", "api", "--hostname", "github.com", "--method", method, "repos/"+REPO+"/"+path]
    if payload is not None:
        cmd += ["--input", "-"]
    return json.loads(subprocess.check_output(cmd, text=True,
        input=json.dumps(payload) if payload is not None else None))

def check(number, title, target):
    row = api("GET", f"issues/{number}")
    current = row.get("milestone") or {}
    if "pull_request" in row or row["title"] != title or (current and current["title"] != target):
        raise SystemExit(f"Review changed issue #{number} before continuing")
    return current.get("number")

def apply():
    for title, _, items in GROUPS:
        for n, name in items:
            check(n, name, title)
    existing = []
    page = 1
    while True:
        rows = api("GET", f"milestones?state=all&per_page=100&page={page}")
        existing.extend(rows)
        if len(rows) < 100:
            break
        page += 1
    for title, desc, items in GROUPS:
        found = [m for m in existing if m["title"] == title]
        if len(found)>1 or (found and found[0]["state"]!="open"):
            raise SystemExit("Review existing milestone "+title)
        m = found[0] if found else api("POST","milestones",{"title":title,"description":desc})
        for n, name in items:
            if check(n,name,title) is None:
                api("PATCH",f"issues/{n}",{"milestone":m["number"]})
            if check(n,name,title) != m["number"]:
                raise SystemExit(f"Could not verify #{n}")
        print(m["html_url"], "verified",len(items),"issues")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    if parser.parse_args().apply:
        apply()
    else:
        for title, _, items in GROUPS:
            print(title, [n for n,_ in items])
