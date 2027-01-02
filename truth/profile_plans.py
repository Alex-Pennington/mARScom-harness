# SPDX-License-Identifier: GPL-3.0-or-later
"""Time the existing planner on two clean assemblies. No gate or hardware commands."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import time

SAMPLES = {
    "docs": ["docs/harness.md"],
    "scanner": ["scripts/station_scan.sh"],
    "ui": ["apps/gale-web/e2e-roundtrip/voice.spec.ts"],
    "shared": ["tools/harness.py"],
    "new": ["new/unregistered.py"],
    "mixed": [".gitignore", "tools/ale_leg.py", "scripts/station_scan.sh"],
}


def collect(root, repeats=3):
    result = {}
    for name, paths in SAMPLES.items():
        observations = []
        for i in range(repeats):
            cwd = root / f"assembly{1+i%2}" / "station"
            for stage in ("first", "repeat"):
                start = time.monotonic()
                proc = subprocess.run([sys.executable, "-IB", "tools/harness.py", "plan", "--paths", *paths],
                                      cwd=cwd, env={"PATH": os.defpath, "HOME": "/nonexistent", "LANG": "C.UTF-8"},
                                      capture_output=True, timeout=60)
                elapsed = time.monotonic() - start
                if proc.returncode:
                    raise RuntimeError(f"{name} plan exit {proc.returncode}")
                stdout = proc.stdout.replace(str(cwd.resolve()).encode(), b"ROOT")
                observations.append(dict(stage=stage, seconds=round(elapsed, 4),
                                         output=hashlib.sha256(stdout).hexdigest(),
                                         lines=len(stdout.splitlines())))
        if len({v["output"] for v in observations}) != 1:
            raise ValueError(f"{name} has inconsistent plans")
        result[name] = dict(paths=paths, observations=observations,
                            median={key: statistics.median(v["seconds"] for v in observations
                                                           if v["stage"] == key)
                                    for key in ("first", "repeat")})
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("freeze", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    data = collect(args.freeze)
    args.out.write_text(json.dumps(data, indent=2) + "\n")
    for label, item in data.items():
        print(label, item["median"], item["observations"][0]["lines"])
