# Proof tiers P0 and P1

New tiers, separate from T0, T1 and T6. They prove one modem change against its baseline on the Pi cluster. Nothing here
touches the harness steps, modem code or live configuration.

| Tier | What it proves | Where it runs | Result |
|---|---|---|---|
| P0 | The comparison is set up right: live pins, a candidate that changes only what it should (behind its macro, or the ledger's exact file list when it is built as shipped), the build flags, the pinned upstream fixtures, the 99-mode manifest, existing receipts, and a verifier that rejects wrong results | Saga, reads GitHub | `p0/receipts/p0-JOB-TIME.json`, exit 0 or 1 |
| P1 | On identical synthetic input, candidate and baseline deliver the same bytes in each of the 99 modes, over 3,600 s of data per mode | The ARM64 boards of greybeard-pi-cluster, through its reviewed submission | `ledger/JOB.json`: pins, per-mode verdicts, receipt links and hashes |

## P0

```sh
python3 -I proofs/p0/preflight.py proofs/p1/ring84-hour99 --pins BUNDLE/pins.json --cluster CLUSTER_CLONE
```

It never asks anything. A check that cannot run fails. `--pins` is the `pins.json` of the built bundle. Without it, the
build checks and the verifier cases cannot run, and P0 fails. `--cluster` is a clone of greybeard-pi-cluster, searched for
existing receipts. Tests: `python3 -I proofs/p0/test_preflight.py`.

## P1

One job per comparison, in `p1/JOB/`. It is the canonical source of the cluster workload of the same name, and it is
copied unchanged into greybeard-pi-cluster `workloads/marscom-modem/` for submission. The terms P1 keeps apart:

* **Segmented duration, not continuous reception.** 3,600 s of data per mode is sent as 60 transmissions of 60 s. A
  continuous hour does not fit a board (greybeard-radioberry `docs/HOURS_99.md`).
* **Missing is not failed.** A segment with no accepted result is missing. A segment whose receiver delivered wrong data
  is a measured result.
* **Regression, not conformance.** The question is whether the candidate delivers what the baseline delivers on the same
  input. The bench cable is not a MIL-STD table channel. No table's BER line is applied, and no conformance is claimed.
* **Pass limits are not invented.** Regression means the arms are identical. Exactness is `hours_decode.py`'s rule from
  HOURS_99.md. Both are recorded for each segment and mode.

## Ledger

`ledger/JOB.json` holds the exact baseline and candidate, the protocol, prior evidence and why it does not answer the
question, the `arms` block (commit, flags, features on and what is NOT exercised for each side), and one receipt per run:
the P0 receipt hash, the cluster pull request, bundle SHA-256, job commit, summary SHA-256 and the per-mode verdicts.
`ledger/cores.json` lists the core commits of interest. [`RUNS.md`](RUNS.md) is the plain view of all of it.

A run is 99 modes x 60 separate transmissions of 60 s. It is NOT a continuous hour.

### Add a run

1. Add the receipt to `ledger/JOB.json` `receipts[]`, with its summary file from the job's `summarize.py`. A stopped run
   gets a receipt too, with status `stopped`.
2. Check it and add its measuring-file hashes, build, processor, memory limit and per-mode digests:

```sh
python3 -I proofs/ledger/record.py proofs/ledger/JOB.json REQUEST --job-dir JOBS/REQUEST-1 --bundle SHA256.zip --cluster CLUSTER_CLONE
```

`record.py` accepts only the result files that the summary lists by hash, and the controller's own dates. It writes nothing when the bundle, the accepted results, the figures recomputed from the delivered bytes, the
recomputed counts, the `arms` block, the status against the controller's job state (`JOBS/../requests/REQUEST/job`) or the
summary hash disagree with the receipt. It writes `ledger/RUN-detail.json`. It only reads the controller's files.

A `features_on` entry may carry `limit`, how far the run exercised it. A `not_exercised` entry is a string, or
`{name, pr, why}` with `pr` and `why` optional.

### Compare two runs

```sh
python3 -I proofs/ledger/compare.py ring84-hour99-v2 ring84-hour99-v3
```

Exit 0: all 99 modes compared, and the candidates delivered the same in each. Exit 1: they differ. Exit 2: NOT
COMPARABLE, with the reasons. Exit 3: the same in every mode compared, but some modes were not compared. An absent fact
is never taken as "same".

### Regenerate the view

```sh
python3 -I proofs/ledger/view.py
python3 -I proofs/ledger/view.py --check
```

`--check` exits 1 when `RUNS.md` is stale. Tests: `python3 -I proofs/ledger/test_ledger.py`.
