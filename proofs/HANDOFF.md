# Handoff: ring84-hour99 (P0/P1 of mARScom-modem PR #90)

State on 2026-12-28, branch `work/P0-1-worker`.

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

## Review findings on PR #92 (all open)

1. The modem source is not in the review: add `submission.json` with `also_read` for mARScom-modem at 8441166b and at
   10108a14 (workloads/README.md, "The build").
2. `verify.py`: bound the decompression of got-*.z (decompressobj, max_length a little above segment_bytes) and the read
   of result.json.
3. `verify.py`/`summarize.py`: a non-smoke result with both arms failed, zero bytes and identical=true is accepted and
   counted identical. Reject results with `failed` set in either arm, or never count them identical.
4. `task.py`: kill and wait for every child in a finally path. Set the parent-death signal for appc_rx and m110d_rx as
   for m110_lan (runner_lib._run_to and stream_rx.receive_appd leave children when feeding raises).
5. README: state that `--bind 127.0.0.1` covers m110_lan's data, rci and UDP ports, and that the review's source (item
   1) shows it.
6. README: declare the NumPy wheel, numpy-2.1.3-cp313-cp313-manylinux_2_17_aarch64.manylinux2014_aarch64.whl, with
   SHA-256 c181ba05ce8299c7aa3125c27b9c2167bca4a4445b7ce73d5febc411ca692e43.

## Next, in order

1. Correct the six findings in `proofs/p1/ring84-hour99/`, rerun the local probes (`proofs/.work/runseg.sh MODE SEG` with
   the local bundle in `proofs/.work/bl/`), and rerun P0 with `--pins`. Copy the job into the clone (keep submit.py's
   pins) and run `python3 -B provision/submit.py marscom-modem/p1-ring84-hour99-arm64`. That makes the new commit on PR
   #92.
2. If the measurement moves, set `expected_seconds` to at least 4 x 55.2 s, scaled for the Pi, and `timeout_seconds` to
   at least twice that, in `gen_job.py`.
3. From `JOB: QUEUED` to `JOB: ENDED`, then the `Question for Tyr:` end report, the ledger receipt and the harness PR,
   as below.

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
