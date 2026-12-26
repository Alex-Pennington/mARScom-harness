"""Fail when a pull request changes a STEP or MENU file and its text has no line "Owner: agreed".

It marks such a change. It cannot prove that the owner agreed.
owner_line.py H.layers.json, with BASE, HEAD_SHA and BODY in the environment.
"""
import json
import os
import subprocess
import sys

with open(sys.argv[1], encoding="utf-8") as f:
    modules = json.load(f)["modules"]
changed = subprocess.check_output(
    ["git", "diff", "--name-only", "--no-renames", "-z", f"{os.environ['BASE']}...{os.environ['HEAD_SHA']}"],
    text=True).split("\0")
marked = sorted(name for name in changed if modules.get(name) in ("STEP", "MENU"))
for name in marked:
    print(f"{modules[name]} {name}")
if marked and "Owner: agreed" not in os.environ.get("BODY", "").splitlines():
    sys.exit('The pull request changes STEP or MENU files and its text has no line "Owner: agreed".')
print("PASS")
