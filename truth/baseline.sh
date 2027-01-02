#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Inputs are local. The first operation that can execute suite code denies network access.
set -euo pipefail
cd "$(dirname "$0")/.."
src=$(realpath -e "${1:?give the directory containing the source checkouts}")
mirrors=$(realpath -e "${2:?give the local bare mirrors}")
out=$(realpath -m "${3:?give a fresh output directory}")
umask 077
mkdir "$out"
unset GITHUB_TOKEN GH_TOKEN
export MARSCOM_RESULTS=off
index="$out/index"
unshare -rn python3 -IB truth/review_index.py "$src" "$mirrors" "$index" || exit 2
python3 -IB truth/freeze.py assemble "$index" "$mirrors" "$out/double"
for n in 1 2; do
    a=$out/double/assembly$n
    unshare -rn python3 -IB truth/inventory.py scan "$a" "$a/mARScom-contracts" "$out/scan$n.json" \
        --hosted "$index/ci" --workflow .github/workflows/harness.yml
done
python3 -IB truth/inventory.py compare "$out/scan1.json" "$out/scan2.json"
a=$out/double/assembly1
python3 -IB truth/inventory.py scan "$a" "$a/mARScom-contracts" "$out/loaded.json" \
    --hosted "$index/ci" --workflow .github/workflows/harness.yml --load "$(command -v python3)"
unshare -rn python3 -IB truth/catalog.py "$src" "$out/double/manifest.json" "$out/loaded.json" "$out/review"
unshare -rn python3 -IB truth/profile_plans.py "$out/double" "$out/timing.json"
echo "Inventory collected. Qualification NOT RUN. Review $out/review"
