# Handoff: ring84-hour99 (P0/P1 of mARScom-modem PR #90)

State on 2026-12-28.

## Done

* P0 `proofs/p0/preflight.py`: 7 checks, receipt JSON, and 9 offline tests that pass. A local run passed every check
  against x86 pins (receipt in the ignored `proofs/.work/p0-local/`). It is not yet run against the arm64 bundle's
  `pins.json`.
* P1 job `proofs/p1/ring84-hour99/`: 99 modes x 60 segments of 60 s, both arms receive one input file, and `verify.py`
  recomputes every figure. Ten local x86 segments (2400S/0, 75S/0, 75L/1, 75L/59, 600L/1, 4800S/0, C3200US/7, C9600VL/0,
  D0S/3, D12L/0) were all exact and identical in both arms, and all were accepted. Only `m110_lan` differs between the
  arms on x86.
* Cluster submission: scratch clone `proofs/.work/greybeard-pi-cluster`, branch `submit/p1-ring84-hour99-arm64` (pushed
  to GitHub). Build 1 failed on the 80-text-file rule (the NumPy sources). It is fixed: the wheel now ships whole. Build 2,
  run 52289528696, **built and ran the smoke task on arm64**: seg/2400S/00 was exact in both arms and identical, and the
  serial receiver binaries differ between the arms. It failed only on the temporary x86 qualify cases, as expected. The
  real smoke attempt is in the clone at `.tmp/submit/marscom-modem/p1-ring84-hour99-arm64/smoke/`.
* The coordinator accepted the m110d_chan channel swap for the first comparison (question dialog, 2026-12-28).

* Qualify cases rebuilt from the real arm64 smoke attempt: 10 cases, each verdict as expected against the bundle's
  pins.json (run 52289528696's bundle). The measurement keeps no other attempt, so there are no odd-seed cases.
* The smoke task has its own group, so the next build measures 4800S as well. `peak_ram_mib` is 320 (measured 251 MiB,
  75L/01). `expected_seconds` stays 1800 until 4800S is measured.
* P0 passed every check against that bundle's pins: `proofs/p0/receipts/p0-ring84-hour99-20261228T121040Z.json`.

* Build 3 (run 52292240468, after d7e7df7) passed the build, the measurement and all ten qualify cases. Measured
  251.3 MiB and 55.2 s for the longest task. submit.py pinned the build in commit b5eeca6 and opened cluster PR #92
  (https://github.com/Alex-Pennington/greybeard-pi-cluster/pull/92, OPEN). The review on b5eeca6 returned
  **JOB: CHANGES NEEDED**. Not queued. One review of the 4 allowed per 24 h on this PR is used. The cluster does not
  review an unchanged job again.
* Scratch clone `proofs/.work/greybeard-pi-cluster`: branch `submit/p1-ring84-hour99-arm64` at b5eeca6, clean, pushed.
  Its job folder is the harness copy at d7e7df7, plus the pins submit.py wrote in `job.yaml` and `README.md`. Nothing is
  running. No build or submission has been started since build 3.

## State on 2026-12-28 (work/P0-1-review-fixes)

* All six findings of review 1 are fixed in `proofs/p1/ring84-hour99/` (verify.py bounds, failed arms rejected, task.py
  child reaping, submission.json also_read, README bind and wheel). Offline tests in `proofs/p0/test_preflight.py`: 18 OK,
  run by Tyr on Gangleri at 36361c9 (not by this worker; Saga bans suites).
* Review 2 (49db1d9b) found: verify.py wrote bytecode into the bundle; README/task.py comment said SIGKILL for all
  children, but m110_lan uses its own SIGTERM hook. Both fixed. Review 3: APPROVED.
* Cluster PR #92 is MERGED (head 9fdd5ca1f386). **JOB: QUEUED**, request `1798462248805693016-e04942f64318`, Pi lane.
  Builds: 52294620014 (review 2), 52296316743 (review 3, approved).
* P0 receipt: `proofs/p0/receipts/p0-ring84-hour99-20261228T123515Z.json`, run against the bundle pins (unchanged by the
  fixes, binaries equal build 3).
* `proofs/p0/receipts/p0-ring84-hour99-20261228T121040Z.json` is the previous worker's receipt, from the older verify.py.

## Next, in order

Wait for the cluster's `JOB: ENDED` comment on PR #92, then steps 5 and 6 below.

## Older steps (kept for the record)


1. In the scratch clone: `python3 -B provision/submit.py marscom-modem/p1-ring84-hour99-arm64`. Rerunning it is always
   safe.
2. The qualify cases in the clone are **temporary x86 cases**. Their binary hashes are not the arm64 ones, so `good` will
   be rejected. Take the real smoke attempt from `.tmp/submit/marscom-modem/p1-ring84-hour99-arm64/smoke/`, and the
   measured `seg/75L/01` attempt from the run's artifacts (`gh run download`). Then run
   `python3 -I make_cases.py SMOKE_DIR ODD_DIR` in the job folder. If no odd-seed attempt is kept, drop the three 75L
   cases from `make_cases.py`.
3. Set the resources from the measurement message, in `gen_job.py` RESOURCES: `peak_ram_mib`, `expected_seconds` (at
   least 4x measured), and `timeout_seconds`. Regenerate `job.yaml`, and copy the job back to `proofs/p1/ring84-hour99/`
   (both copies stay identical).
4. Get the bundle's `pins.json` (unzip it from the build artifact). Run P0 with `--pins` and `--cluster`. Record the
   receipt hash in the ledger and commit the receipt under `proofs/p0/receipts/`.
5. Let `submit.py` follow the review and the queue to `JOB: QUEUED`. At `JOB: ENDED`, comment `Question for Tyr:` asking
   for `summarize.py` output and its SHA-256, as the job README's end report says.
6. Write the receipt into `proofs/ledger/ring84-hour99.json` `receipts[]`: kind P1, status, the cluster PR, job commit,
   bundle SHA-256, summary SHA-256, per-mode verdicts, missing segments and differing segments. Then open the harness PR.
