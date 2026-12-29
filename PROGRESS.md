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

## 2026-12-29

Session `tyr-harness-p0p1-1228-1212` (Tyr; host Munin). It took over the ring84-hour99 P0/P1 proofs for mARScom-modem
PR #90 from `scoped-worker-p0-1-worker-worker-1228-0611`, and landed them through PR #40.

### What changed

- `proofs/p1/ring84-hour99/`: all six findings of the cluster's first review fixed (submission.json also_read, bounded
  reads, process-tree reaping, README declarations). The P1 verdict is recomputed from the two arms: one failed arm
  gives `differs`, two give `failed`, and the task's `identical` flag is not trusted. An overlong stream under
  4 x segment + 64 KiB is a measurement, and every refusal carries a reason. `peak_ram_mib` goes from 320 to 448, and
  the job is named `-v3`. Alex agreed to the verdict rules and the limit in Tyr's question dialog; his agreement is
  recorded on PR #40.
- `proofs/p1/ring84-hour99/findings-75L-memory.md`: on 75L/11, 75L/27, 75L/30 and 75S/43, the baseline receiver's
  75 bps excision fires falsely at stream_rx's digital-zero tail, and allocates about 88 MiB, in both arms. An
  independent review reproduced it. The modem side is repaired in mARScom-modem PR 93, by its own Ymir.
- `proofs/ledger/ring84-hour99.json`: a v2 receipt (`incomplete`: 97 identical, 2 incomplete) and a v3 receipt
  (`complete`), each with its summary file.
- The first submission's checker had a false pass and hid crashes. Cluster request 1798462248805693016-e04942f64318 was
  stopped on the controller (`./fleet stop`), on Alex's ruling.

### Verified

- v3 cluster request 1798477692502301797-c925a4172938 (greybeard-pi-cluster PR #94): `./fleet result` on Saga shows
  status completed, 5940 of 5940 accepted, 0 missing, 0 failed tasks.
- `summarize.py` on the 5940 accepted results: verdicts identical 99, differs 0, failed 0, incomplete 0, refused 0.
  The summary file in `proofs/ledger/ring84-hour99-v3-summary.json` has SHA-256 c8909626…822b8f9a, re-hashed by Tyr.
  The highest peak, 75S/43, is 335.1 MiB, against the 448 MiB limit.
- `python3 -W error::ResourceWarning -I proofs/p0/test_preflight.py`: 25 tests OK on Munin, run on the last tree that
  changed the tested code. That receipt is reused here; the code has not changed since.
- `python3 -I proofs/p0/preflight.py ... --pins ... --cluster ...`: all 7 checks pass on the final v3 job. Receipt:
  `proofs/p0/receipts/p0-ring84-hour99-20261228T171412Z.json`.
- PR #40 is merged `--no-ff`, on main at both saga and GitHub.

### Sessions started

- `ymir-mARScom-modem-coordinator-1228-75l` (job 62bb56f0, on Saga): it reported the modem fault fixed in
  mARScom-modem PR 93. Its state now is not known from this host. Stop it on Saga with `claude stop 62bb56f0`.
- `tyr-radioberry-hours21-1229` (job 55720647, Munin): running the 21-hour Radioberry decode for Alex. Stop it with
  `claude stop 55720647`.
- In-process scoped workers and review agents: all finished.

### Tokens

- `~/claude-doctor/tools/weekly-tokens.py` is missing on Munin (`ls`: No such file or directory). Not recorded.

### Next

- Worktrees `P0-1-review-fixes`, `P1-failed-verdict`, `P1-v2-submit` and `P1-v3` stay. Each holds an ignored scratch
  clone of greybeard-pi-cluster (clean, pushed), and the removal guard refuses a nested repository. `P0-1-worker`
  belongs to the session that handed over.
- Open in mARScom-modem, owned by its Ymir: a 75L burst that ends in noise still makes a false excision hit in 4 of 30
  messages.
- No follow-up issues: the open ones are outside this work.
