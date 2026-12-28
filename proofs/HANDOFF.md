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

## State on 2026-12-28 (work/P1-v3, based on b55f401): v3 QUEUED

* The job is rerun as `marscom-modem/p1-ring84-hour99-arm64-v3` with `peak_ram_mib` 448 (v2: 320), on the owner's ruling of
  2026-12-28 in Tyr's dialog ("Raise limit, rerun"). The reason is `proofs/p1/ring84-hour99/findings-75L-memory.md`. Nothing
  else changed: modes, segments, steps and the other limits are as in v2. The README and the code comment state the limit by
  the measurements only, because the cluster review refuses text that claims an approval.
* Cluster PR #94 (https://github.com/Alex-Pennington/greybeard-pi-cluster/pull/94), MERGED, head `17c02cf234bd`. Build run
  52341893107: measured 252.2 MiB and 55.4 s. Review of 3e1ced55: CHANGES NEEDED (approval claim in README and gen_job.py
  comment; tree peak figure not in the findings table). Fixed, review of 17c02cf2: APPROVED.
* **JOB: QUEUED**, request `1798477692502301797-c925a4172938`, Pi lane, no request ahead of it.
* P0 against the v2 bundle pins and the v3 clone: `proofs/p0/receipts/p0-ring84-hour99-20261228T171412Z.json`, SHA-256
  `0f1525889b771147df1f4bebc080aa092e0d2b18c5cbb5aff13a2a5454f310e3`. An earlier run from this branch, `...T163336Z.json`, ran before the README fix.
  `qualify/cases.json` carries no limit, so make_cases.py was not rerun.
* The v2 receipt in `proofs/ledger/ring84-hour99.json` stays (status `incomplete`). The v3 receipt is not written yet.

## Steps left for JOB: ENDED (v3 job)

1. The request runs by itself; its end is posted as a comment on PR #94.
2. At `JOB: ENDED`, comment `Question for Tyr:` asking for `summarize.py` output and its SHA-256, as the job README says.
3. Write the v3 receipt into `proofs/ledger/ring84-hour99.json` `receipts[]` (kind P1, status, PR #94, job commit, bundle
   SHA-256, summary SHA-256, per-mode verdicts, missing, differing and failed segments), then open the harness PR.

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

## State on 2026-12-28 (work/P1-failed-verdict, based on 104bd21)

* Review of 104bd21 found a labelling defect: verify.py rejected every result with `failed` set, and every stream over
  segment_bytes+4096, so a candidate-only crash read "incomplete" instead of "differs". Fixed here, per Tyr's ruling:
  a failed arm is a measurement. `hour99.segment_verdict` is the one verdict (identical / differs / failed), recomputed in
  verify.py and summarize.py, never from the task's `identical` flag. One arm failed: differs. Both failed: `failed`. A mode
  with any `failed` segment ends `failed`. The summary counts failed segments per arm with their messages (400 characters
  as task.py caps them). The stream cap is 4 x segment_bytes + 64 KiB; `refused` entries carry a `reason`.
* Qualify cases: 17 (the 11 earlier, `stream-over-cap`, `stream-over-cap-measurement`, `failed-cand-only`,
  `failed-base-only`, `failed-both`, `overlong-under-cap`), rebuilt by make_cases.py from the real arm64 smoke attempt.
  The four `failed-*`/`overlong` cases are the smoke attempt moved to seg/2400S/01 (synthetic records).
* P0 receipt against the bundle pins and a fresh clone: `proofs/p0/receipts/p0-ring84-hour99-20261228T125704Z.json`.
  The earlier two receipts belong to earlier workers and are kept.
* Offline tests (`python3 -I proofs/p0/test_preflight.py`) are NOT run by this worker (Saga bans suites). Tyr runs them
  on Gangleri.
* Review limits: Alex ruled 2026-12-28: "What I said was those rules don't apply to the work that that I instantiate."
  So the cluster's limit of 4 reviews per 24 h does not apply to this job, because Alex started this work. It is not a
  general exemption.
* Cancel and resubmit are BLOCKED on Tyr: the only documented cancel is the operator command
  `./fleet stop --job 1798462248805693016-e04942f64318` (MANAGEMENT.md:407), and a queued job's name is closed, so a
  resubmit needs a new job name. Fresh clone of the cluster: `proofs/.work/greybeard-pi-cluster` (ignored).

## State on 2026-12-28 (work/P1-v2-submit, based on b828f29)

* The cluster job is renamed `marscom-modem/p1-ring84-hour99-arm64-v2`, because a queued job's name is closed (the first
  job, request `1798462248805693016-e04942f64318`, keeps `p1-ring84-hour99-arm64`; Tyr owns stopping it). The harness folder
  `proofs/p1/ring84-hour99/` keeps its path. gen_job.py, README.md, build.sh and job.yaml carry the new name. Modes,
  segments and steps are unchanged. The older entries in this file keep the old name: they describe the first job.
* Three tests in `proofs/p0/test_preflight.py` called set_arms() before any attempt existed; each now writes its own attempt first.
* make_cases.py rerun on the real arm64 smoke attempt: 17 cases, no change. P0 against the bundle pins and a fresh cluster
  clone: `proofs/p0/receipts/p0-ring84-hour99-20261228T130019Z.json`.
* Submit waits for Tyr's "submit". Then, in the clone `proofs/.work/greybeard-pi-cluster`: `python3 -B provision/submit.py
  marscom-modem/p1-ring84-hour99-arm64-v2`. The review limits of the cluster do not apply to this job (Alex: "What I said was
  those rules don't apply to the work that that I instantiate.").

## State on 2026-12-28 (work/P1-v2-submit, submitted)

* Cluster PR #93 (https://github.com/Alex-Pennington/greybeard-pi-cluster/pull/93), job `marscom-modem/p1-ring84-hour99-arm64-v2`,
  reviewed commit d752183de2d4. Build run 52300609974: measured 253.9 MiB and 55.8 s. Review verdict on the first review:
  APPROVED (no CHANGES NEEDED). **JOB: QUEUED**, request `1798463773434984090-0d7b7549ac85`, Pi lane, no request ahead of it.
  The lane was held by the operator at queue time, so nothing starts until the hold ends.
* No change was made to the harness job folder for this submission.

## State on 2026-12-28 (work/P1-v2-receipt): JOB CLOSED

* The v2 job ENDED `completed`: 5936 of 5940 tasks accepted, 17 failed attempts. Cluster PR #93, request
  `1798463773434984090-0d7b7549ac85`. Detailed end report (the answer to the timer's question):
  https://github.com/Alex-Pennington/greybeard-pi-cluster/pull/93#issuecomment-8156262540
* summarize.py output is `proofs/ledger/ring84-hour99-v2-summary.json`, SHA-256 `4e6e2899...c309573`. Verdicts: identical 97,
  differs 0, failed 0, incomplete 2 (`75L` missing 11, 27, 30; `75S` missing 43). Every accepted segment was exact and
  identical in both arms.
* Receipt written into `proofs/ledger/ring84-hour99.json` `receipts[]`, status `incomplete` (not `complete`, so P0 does not
  reuse it as a one-hour result). It links P0 receipt `p0-ring84-hour99-20261228T130019Z.json` with its hash.
* The four missing segments failed all 3 attempts with the controller's generic "Wrong boot, assignment or exit"
  (general_job.py:681-684). The receipts say `Resident memory` (general_worker.py:521): the task tree went over
  `peak_ram_mib` 320 at about 33 s, on three different boards each. A task-side finding. Which arm, and the peak, are NOT
  DETERMINABLE; a rerun with a higher limit would settle it. Not run: the segments are open for Tyr and the owner.
* Steps left: open the harness PR for this branch; the owner decides whether to rerun the four segments.

## Steps left for JOB: ENDED (v2 job) (done, see above)

1. The operator releases the Pi lane hold; the request runs by itself. Its end is posted as a comment on PR #93.
2. At `JOB: ENDED`, comment `Question for Tyr:` asking for `summarize.py` output and its SHA-256, as the job README says.
3. Write the receipt into `proofs/ledger/ring84-hour99.json` `receipts[]` (see the list in "Steps left" above), then open the harness PR.

## Steps left for JOB: ENDED

1. Tyr: tests pass on Gangleri; the stop is run on the controller; the new job name is agreed.
2. In the clone, the job folder is `marscom-modem/p1-ring84-hour99-arm64-v2`; run `python3 -B provision/submit.py marscom-modem/p1-ring84-hour99-arm64-v2`
   and follow it to QUEUED (builds, reviews, merge).
3. At `JOB: ENDED`, comment `Question for Tyr:` asking for `summarize.py` output and its SHA-256, as the job README says.
4. Write the receipt into `proofs/ledger/ring84-hour99.json` `receipts[]`: kind P1, status, the cluster PR, job commit,
   bundle SHA-256, summary SHA-256, per-mode verdicts (identical, differs, failed, incomplete), missing, differing and
   failed segments. Then open the harness PR.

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

## State on 2026-12-28 (work/P1-v3): JOB CLOSED

* The v3 job ENDED `completed`: 5940 of 5940 tasks accepted, 7 failed attempts, all retried and accepted. Cluster PR #94,
  request `1798477692502301797-c925a4172938`, job commit 17c02cf. Detailed end report:
  https://github.com/Alex-Pennington/greybeard-pi-cluster/pull/94#issuecomment-8162045488
* summarize.py output is `proofs/ledger/ring84-hour99-v3-summary.json`, SHA-256 `c8909626f35514e7c8873d320a9f8e41554de788191dc61984714f66822b8f9a`.
  Verdicts: identical 99, differs 0, failed 0, incomplete 0. No segment differs or is missing; the four v2 gaps (75L 11, 27, 30; 75S 43)
  are accepted and identical. Peak RSS of those four: 325.5 to 335.1 MiB against the limit of 448 MiB.
* The 7 failed attempts were `Health` (power fault of one board), unrelated to the task.
* Receipt written into `proofs/ledger/ring84-hour99.json` `receipts[]`, status `complete`, linking P0 receipt
  `p0-ring84-hour99-20261228T171412Z.json` with its hash. The v2 receipt is unchanged.
* The P1 job is closed. Harness PR #40 waits for Tyr to merge.
