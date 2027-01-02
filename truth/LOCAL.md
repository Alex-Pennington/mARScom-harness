# One local verdict

## Check changes from one repository

Start in the component checkout. Set `H` to the absolute path of the harness review checkout, `A` to one clean [offline assembly](BASELINE.md), `INDEX` to the detached review index and `OUT` to a private directory outside the checkouts. Use an existing local base ref at the exact component revision in [sources.json](sources.json). Use HEAD for a working change against that revision. For a branch with committed edits give the integration base instead. No network or tracking branch is required.

```sh
python3 -IB "$H/tools/harness.py" change --component mARScom-station --root "$A/station" --index "$INDEX" --base HEAD --output "$OUT" --preview
python3 -IB "$H/tools/harness.py" change --component mARScom-station --root "$A/station" --index "$INDEX" --base HEAD --output "$OUT"
```

The command validates the source pin and path map, projects changes into a temporary clone and selects work from the assembled manifest. The caller's sources stay in place. It refuses an unknown base, altered map, link or unmapped addition. Reassemble such changes before using the assembly command below. In the review probe, editing Station's `tools/gale_rx.py` selected `unit:rx` and its controller tests. An inverted assertion in a disposable Harness checkout selected `unit:standing`, failed and returned 1. Use the printed run directory to read `inputs.json`, `result.json` and `unit-1.log`. A missing case remains unproved. The command stops after this request.


This review path leaves the existing gate, station menu, thresholds and deployment pins in place. It cannot qualify a release. Use Python 3.11 or later, Git, util-linux with user and network namespaces, and an expendable **copy** of the M1 assembly on a Linux filesystem outside temporary system directories. Keep the pinned station and core beside each other. Use a local integration commit available in the assembled station repository.

## Run a change check

Set `A` to that copied assembly, `INDEX` to the local index checkout and `BASE` to the integration ref. Run from the harness checkout.

```sh
python3 -IB tools/harness.py change --root "$A/station" --base "$BASE"
```

Add `--preview` for a plan without a run. For uncommitted edits on top of the assembled release use `--base HEAD`. The merge base, both sides of renames, deletions, modified files and nonignored untracked inputs are calculated locally. A missing base or a dirty or mismatched core refuses. The installed selector still decides the targets. Unknown paths retain the conservative fallback.

The command prints the private run directory under `station/local/truth/`. Use `--output DIR` for a different parent outside the input trees. Read `inputs.json` for selection reasons, blocked work, tree and change fingerprints, and fresh-work policy. Read `plan.json` for the ordered expected list and `result.json` for every outcome and evidence path. Raw logs stay local. Never commit them. Review the first failing case, repair the program or missing prerequisite and run again. A new attempt always gets a new ID.

| Scope | Work and boundary |
| --- | --- |
| `development` | Selected local work. Empty means NOT RUN, exit 2. Preview is never a test. |
| `--scope regression` | T0, units and T1. Whole T1 requires the installed tables and remains NOT RUN here. |
| `--scope simulation --index "$INDEX"` | Adds distinct cases from local `ci/jobs.json`, syntax, contract layers and owner marking. The separate index walk without station tables cannot satisfy whole T1. |
| `--scope t6` | Records missing bench and operator work, including manual first send. It has no setup, SSH, menu or radio launcher. |

The runner invokes installed selection, preflight, build, load, slot and execution code through a Runner subclass. The worker captures nested observations. The candidate `tools/harness.py` applies the [skip rule](PROOF.md#one-authority-and-the-skip-rule) before the installed runner writes its target summary. It also writes the decision fields used by the proof readers. Pass reuse is off and summaries and pass state are private. Test workers start inside their own network namespaces. Only loopback can be brought up. Git transport is limited to files, npm is offline, result publication is off and the environment drops station variables. Preload web dependencies, browser, toolchains and fixtures before testing. Missing inputs must stay visible. Aggregate browser and CTest success without a verified per-spec or registration plan stays NOT RUN. The index screenshot experiment remains NOT RUN under WHY rule 3. The missing-cluster control requires the exact expected message and exit 1.

## Read the result

FAIL exits 1 before HARNESS 5, then REFUSED or NOT RUN 2, then PASS 0. A child success cannot replace a lost case, missing walk phase, empty discovery, unapproved skip, failed nested assertion, duplicate receipt or stale input fingerprint. Static Python method names form a lower bound on dynamic discovery. Dynamic methods that cannot be reconciled need review. Files, methods, targets and index jobs are different levels in the same ledger. Never sum them as independent tests. `qualified` stays false. The baseline's unconditional lint skip remains visible even on an otherwise successful T0 walk.

The default eight-hour outer ceiling follows the menu lock ceiling and accommodates the six-hour channel measurement. Use `--timeout SECONDS` to bound a diagnostic. Individual unit and walk budgets remain intact. A monotonic clock covers load, lock, build and worker waits. Progress identifies the supervisor every minute. Cancellation signals the owned group, then the Linux subreaper collects detached descendants. The outer gate allows a separate 160 seconds for cleanup. Unconfirmed cleanup blocks further work. No live lock is taken over. No automatic retry is made for an unclassified fault.

## Reproduce the evidence

```sh
env -i PATH="$PATH" HOME="$HOME" unshare -rn python3 -IB truth/test_verdict.py -v
python3 -IB tools/harness.py change --root "$A/station" --scope simulation --index "$INDEX" --preview
python3 -IB tools/harness.py change --root "$A/station" --scope t6
```

The offline controls cover nonzero CASE lines under a zero wrapper, stale and truncated evidence, mismatched bench reports, held locks, failed simulated hand-back, detached and dead workers, SIGINT and empty selections. Rejected requests exit without dispatch. A timed-out request retains its log. See the component checkout example above for a failing real unit probe.

## What remains outside the cloud

NOT RUN. On an approved clean Munin assembly and a matching local controller, the separate whole-tier and installed-table checks still need operator-controlled evidence. These are the source commands for those operators only.

```sh
# Munin, in the paired station checkout
python3 -IB tools/harness.py run t0 --no-reuse --no-table --slot choice6 &&
python3 -IB tools/agent_walk.py t1 --skip-station-tables --slot gate
# Controller, only against the same verified executable
python3 -IB tools/station_tables.py --core "$MATCHING_CORE"
```

`tools/harness.py` function `bench_receipts` is a read-only check of normalized reports in tests. It rejects missing workers, dirty trees, reordered phases, mismatched binaries, incomplete cleanup, failed cases and stale tree pairs. A real transport and a verified binding from those commands to signed-off evidence are still unproved. No component here authorizes station access. To reverse the experiment, discard the copy and use the unchanged original gate. Never reuse receipts from a failed or interrupted experiment.

The independent review also reproduced a truncated unit report, a T1 phase without steps and a pair-only real-core summary. The first two now report HARNESS. A build-based T1 or browser phase without individual spec receipts remains NOT RUN, even if an aggregate report says it passed.
