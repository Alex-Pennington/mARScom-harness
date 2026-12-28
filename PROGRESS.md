# Progress

## 2026-12-28: wrap of `tyr-mARScom-harness-track-1228-2228`

### What changed

- PR #41 is merged: the record, comparison and view of the 99-hour runs. The entry "run ledger" below has the details.

### Verified

- `python3 -I proofs/ledger/test_ledger.py` on Gangleri: 31 tests, OK. `python3 -I proofs/ledger/view.py --check`: exit 0.
- An agent that did not write the work recomputed all three runs from the controller's receipts: no mismatch.

### Next

- `tyr-mARScom-modem-land-1228-2215` lands the `core1228-hour99` entry and its result. No issue opened or closed.

### Sessions started

- No session of its own. Four subagents, all finished: builder, checker, fixer, second checker. Nothing to stop.
- Tokens, measured before the wrap: coordinator 33 requests, 6,433,084 tokens, peak context 256,306, no compaction.
  Subagents: 19 requests and 2,256,610; 13 and 1,764,259; 10 and 1,237,394; 16 and 1,691,032.

## 2026-12-28: run ledger

Scoped worker of `tyr-mARScom-harness-track-1228-2228`, branch `feat/run-ledger-1228`.

### What changed

- `proofs/ledger/record.py` checks a receipt against the controller's files and records test-file hashes, build,
  processor, memory limit and per-mode digests. It recomputes every result from the delivered bytes, and checks the
  `arms` block and the status against the controller's job state.
- `compare.py` compares two runs (exit 3: same, but not all 99 modes compared). `view.py` writes `proofs/RUNS.md`.
  `checks.py` holds what both require of a receipt and its detail file: "passed" needs a checked, consistent record.
- `ring84-hour99.json`: an `arms` block, the v2 and v3 receipts enriched, and the stopped first job added as
  `ring84-hour99-v1` with its own summary file. The ring is exercised in 12 serial modes only. `cores.json` lists the
  core commits of interest.

### Verified

- `python3 -I proofs/ledger/test_ledger.py` on Gangleri (Python 3.12.3): 31 tests, OK. `view.py --check`: exit 0.
- `record.py` accepted all three runs from the controller's files; summary and detail files are unchanged.
- `compare.py ring84-hour99-v2 ring84-hour99-v3`: same in 97 of 97 modes, 75S and 75L not compared, exit 3.
- The first job's `summarize.py` output has the SHA-256 its end report states.

### Next

- The `core1228-hour99` run (branch `proof/core1228-hour99`): its owner adds the receipt when the run ends, then runs
  `record.py` and `view.py` (`proofs/README.md`, "Add a run"). `RUNS.md` needs `view.py` as soon as that ledger lands.
- No issue filed.

## 2026-12-28

Session `scoped-worker-p0-1-worker-worker-1228-0611`, branch `work/P0-1-worker`. Handed to `tyr-harness-1228-1212`.

### What changed

- New `proofs/` tree, separate from T0/T1/T6: tier definitions (`proofs/README.md`), P0 preflight
  (`proofs/p0/preflight.py`, offline tests in `proofs/p0/test_preflight.py`), the P1 cluster job
  `proofs/p1/ring84-hour99/` (mARScom-modem PR #90, Viterbi ring, against main 8441166b: 99 modes x 60 segments of 60 s,
  both arms on one input file), the ledger `proofs/ledger/ring84-hour99.json`, the handoff `proofs/HANDOFF.md`.
- The P1 channel is the modem's `m110d_chan` with the HOURS_99.md bench-cable figures. The coordinator accepted this
  deviation in the question dialog.
- Qualify cases come from the real arm64 smoke attempt of cluster build run 52289528696.

### Verified

- `python3 -I proofs/p0/test_preflight.py`: 9 tests, OK, exit 0.
- `bash -n proofs/p1/ring84-hour99/build.sh`: exit 0.
- `python3 -I proofs/p0/preflight.py proofs/p1/ring84-hour99 --pins proofs/.work/bundle-52289528696-pins.json --cluster proofs/.work/greybeard-pi-cluster`:
  all 7 checks pass, exit 0. Receipt: `proofs/p0/receipts/p0-ring84-hour99-20261228T121040Z.json`.
- Cluster build run 52292240468: build, measurement (251.3 MiB, 55.2 s) and 10 of 10 qualify cases pass. The arm64
  smoke task seg/2400S/00 was exact in both arms and identical.
- Ten local x86 segments: exact and identical in both arms, all accepted by `verify.py` (`proofs/.work/runseg.sh`).

### Next

- Cluster PR Alex-Pennington/greybeard-pi-cluster#92 is CHANGES NEEDED: six review findings, listed in
  `proofs/HANDOFF.md`. Owner now: `tyr-harness-1228-1212`. No issue filed: the PR thread carries them.
- After the fixes: resubmit, queue, the end report, the ledger receipt, the harness PR.
