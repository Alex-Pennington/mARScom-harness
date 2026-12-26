# mARScom harness simplification

26 December 2026 · Coding agent handoff · Alex-Pennington/mARScom-harness

## Start here

Work from the current effective local suite. This branch contains planning documents only. Begin with M1.1 (issue 6). Return a source map, reproducible local assembly instructions and any missing inputs before altering the runner. The first patch must leave execution unchanged.

The milestone trackers are issues 20 through 23. Issue numbers and links are for coordination only. Copy this file to a local work area and maintain the checklist even when GitHub is unavailable. Ignore the earlier draft importer now that the issues exist.

## Mission

Catch a regression the author missed. Give the next agent one command, one explainable result and a definite stopping point. Preserve the operator's actual screen, keys, output and end-to-end effects. Reduce redundant work while retaining every required check, threshold, ordering constraint and environment.

Review baseline [46d1d02](https://github.com/Alex-Pennington/mARScom-harness/tree/46d1d0230d66ce63617ae7cd36007425500bb09b). Record any newer heads and the actual index pins before coding. Read [WHY.md](https://github.com/Alex-Pennington/mARScom-harness/blob/main/WHY.md), [RULES.md](https://github.com/Alex-Pennington/mARScom-harness/blob/main/RULES.md), docs/harness.md and harness/docs/test-procedure.md. The reference is the assembled suite plus the pre-split two-station procedure. A standalone clone is insufficient for qualification.

## Evidence behind the work

- [Index run 51923251319](https://github.com/Alex-Pennington/mARScom/actions/runs/51923251319) took about 22 minutes across 18 execution jobs. All jobs appeared green despite seven nonzero CASE records. Two of 40 named T0/T1 cases failed. Compare [51878137935](https://github.com/Alex-Pennington/mARScom/actions/runs/51878137935). Distinguish diagnostic comparisons from release proof.
- The manifest has 103 targets, 164 unit file entries, 168 run_everything patterns and 22 Choice 6 steps. A .gitignore edit currently requests 30 targets or 52 with stations. These counts are audit starting points. Nested assertions, actual state transitions and mode/direction coverage matter.
- At review time the index assembles from child pins. Station owns the menu and still carries a runner. Verify effective sources before choosing where each fix belongs.

## Operating contract

GitHub is for issue and milestone tracking. No GitHub CI, hosted runners, status checks, Actions logs, GitHub tokens or external service may be required to build, run, prove, resume or recover a test. The local network, Munin and operator-controlled bench remain available where required. Store the plan, backlog status and evidence locally. Never upload station data. Historical URLs below are optional references.

Read Harness PR 5 and Station PR 108 as a coordinated change if available. Their recorded intent is to move the same T0 and T1 checks to Munin using the existing runner, with local table verification against the corresponding core. All must pass before station access. Check local sources for what actually landed. Do not restore a hosted proof dependency.

## Coding agent instructions

1. Begin with M1.1 in a separate worktree. Make the first patch inventory and characterization only. Keep one reviewable change per task. Record local revision, commands, failed and missing checks, elapsed time and next task in a local work log.
2. Preserve the old execution path while measuring the new one. Run the planner in shadow mode using the same immutable snapshots. Avoid doubling live or expensive workloads for comparison. Use recorded evidence and controlled simulations first.
3. Every baseline obligation must have a matching successor with the same semantics, threshold, environment, ordering, frequency and evidence. Compare IDs, behavior and counts. A partial run cannot certify the full suite. Never use cache or scheduling to waive fresh checks. Keep required full runs at their existing triggers unless the owner approves a change.
4. Follow RULES.md. Flag changes to step meaning, limits, list, order, skips or strictness on the first line of the review request. Obtain real owner approval before merging. Do not self-certify. Preserve interlocks, dummy-load confirmation, cleanup and manual first-send. This plan authorizes no station operations.
5. For each patch include before/after plans, negative tests, coverage delta, local reproduction and reversal steps. Stop rollout at the first missing obligation, false pass, unexpected station action or unverified cleanup. Restore the previous paired revision, invalidate affected evidence and rerun the affected offline scope.

## First local checks

From the assembled station directory with local prerequisites present, capture these existing read-only commands. Record the selected targets and compare them with the effective source revisions.

```sh
python3 -I tools/harness.py list
python3 -I tools/harness.py plan --paths scripts/station_scan.sh
python3 -I tools/harness.py plan --paths .gitignore
python3 -I tools/harness.py plan --paths tools/harness.py
python3 -I tools/harness.py plan --paths apps/gale-web/e2e-roundtrip/voice.spec.ts
```

## Measurement and completion

Use matched hardware and inputs. Record cold and warm wall time, total worker time, duplicate executions, wait time, time to first failure and peak concurrency. Report sample sizes and medians over at least three representative offline repetitions. Separate setup and test duration. Prioritize eliminating duplicated work and unbounded waits. No speed goal can change a pass limit.

Maintain one row per obligation with stable ID, scenario, assertion, expected result, source, inputs, environment, parameter set, repetition, prerequisite, safety cleanup, baseline outcome, candidate outcome, evidence and reviewer. Preserve raw logs locally. Record milestones in order with independent parity review at M4. A known failure can show equivalent detection while continuing to block qualification.

## Local backlog

### [Tracker #20](https://github.com/Alex-Pennington/mARScom-harness/issues/20) · M1 • Establish the coverage baseline

Reproduce the existing suite locally and account for every check, prerequisite and known failure before changing execution.

- [ ] [#6](https://github.com/Alex-Pennington/mARScom-harness/issues/6) M1.1 • Freeze the effective suite and reconcile the Munin changes
- [ ] [#7](https://github.com/Alex-Pennington/mARScom-harness/issues/7) M1.2 • Map every assertion and station obligation to its execution path
- [ ] [#8](https://github.com/Alex-Pennington/mARScom-harness/issues/8) M1.3 • Capture timing, repeat work and known failures

### [Tracker #21](https://github.com/Alex-Pennington/mARScom-harness/issues/21) · M2 • Make local results authoritative

One command returns a trustworthy verdict without GitHub CI. Every wait ends with evidence and safe cleanup.

- [ ] [#9](https://github.com/Alex-Pennington/mARScom-harness/issues/9) M2.1 • Run the assembled suite independently of GitHub CI
- [ ] [#10](https://github.com/Alex-Pennington/mARScom-harness/issues/10) M2.2 • Produce one verdict from the complete expected case list
- [ ] [#11](https://github.com/Alex-Pennington/mARScom-harness/issues/11) M2.3 • Bound waits and preserve safe cleanup on cancellation
- [ ] [#12](https://github.com/Alex-Pennington/mARScom-harness/issues/12) M2.4 • Give agents a single local change-check command

### [Tracker #22](https://github.com/Alex-Pennington/mARScom-harness/issues/22) · M3 • Remove redundant work

Prove equivalent coverage while eliminating duplicate builds, repeated deterministic work and unintended soak runs.

- [ ] [#13](https://github.com/Alex-Pennington/mARScom-harness/issues/13) M3.1 • Audit broad triggers and prove safe selection in shadow mode
- [ ] [#14](https://github.com/Alex-Pennington/mARScom-harness/issues/14) M3.2 • Share identical builds and coalesce concurrent requests
- [ ] [#15](https://github.com/Alex-Pennington/mARScom-harness/issues/15) M3.3 • Reuse only proven deterministic results and resume safely
- [ ] [#16](https://github.com/Alex-Pennington/mARScom-harness/issues/16) M3.4 • Separate empty queues from deliberate soak testing

### [Tracker #23](https://github.com/Alex-Pennington/mARScom-harness/issues/23) · M4 • Prove parity and hand off

Verify the old and new paths against identical inputs, demonstrate rollback and switch only after independent review.

- [ ] [#17](https://github.com/Alex-Pennington/mARScom-harness/issues/17) M4.1 • Consolidate ownership without changing the assembled program
- [ ] [#18](https://github.com/Alex-Pennington/mARScom-harness/issues/18) M4.2 • Challenge the candidate with representative regressions
- [ ] [#19](https://github.com/Alex-Pennington/mARScom-harness/issues/19) M4.3 • Switch defaults only after parity and publish the recovery procedure

## M1.1 • Freeze the effective suite and reconcile the Munin changes

**Prerequisites**  Start here

### Work

Trace tools/harness.py, tools/station_read.py, scripts/test-menu.sh, tools/agent_walk.py, station-tree.py, station-pins.txt, station-files.txt and the web driver to actual sources. Check the current status of Harness PR 5 and Station PR 108 together. Record source and core tree IDs, dependency versions, build inputs, fixture identities, local mirrors and environment requirements. Preserve paired changes.

### Acceptance

From clean local sources assemble twice with GitHub blocked. Compare effective file manifests and explain any differences. Document which tests need the test host, operator or bench. Report missing material as REFUSED. No behavior change.

### Review evidence

Attach sanitized before/after plans, negative tests, timing, local reproduction and rollback steps. Follow WHY.md and RULES.md. Preserve every required check and owner decision. No GitHub CI dependency. No live station operations under this task.

## M1.2 • Map every assertion and station obligation to its execution path

**Prerequisites**  1.1

### Work

Generate a reviewable inventory from harness_targets.json, nested discovery, menu steps, browser cases, test-procedure.md, prior hosted job definitions and the pre-split T6 reference. Include manual first-send, parameter sets, mode × direction, trial counts, thresholds, ordering, cleanup, expected key/tag/API effects, hardware and simulated environments. Include layer, owner-review and syntax checks formerly performed in CI.

### Acceptance

Diff two inventories offline. Demonstrate detection of a missing assertion, changed limit, lost direction, reordered prerequisite, skipped manual step and unregistered case. Record opaque dynamic checks for human review. Every obligation needs a successor and an owner.

### Review evidence

Attach sanitized before/after plans, negative tests, timing, local reproduction and rollback steps. Follow WHY.md and RULES.md. Preserve every required check and owner decision. No GitHub CI dependency. No live station operations under this task.

## M1.3 • Capture timing, repeat work and known failures

**Prerequisites**  1.1, 1.2

### Work

Instrument the existing path without changing verdicts. Split assembly, build, queue, setup, execution, cleanup and retry time. Capture cold and warm runs for docs, scanner, UI, shared code, new files and mixed changes. Triage service names, payload tables, both decoder checks, summary page, browser pair and radio unit failures from the historical run.

### Acceptance

Provide a sanitized local evidence set with reproducible inputs and per-case status. Distinguish product, environment, intentional negative control and unresolved. Preserve all seven browser failures individually. Never grandfather a required failure into a pass.

### Review evidence

Attach sanitized before/after plans, negative tests, timing, local reproduction and rollback steps. Follow WHY.md and RULES.md. Preserve every required check and owner decision. No GitHub CI dependency. No live station operations under this task.

## M2.1 • Run the assembled suite independently of GitHub CI

**Prerequisites**  1.1, 1.2

### Work

Extend the existing runner. Use local checkouts or verified bundles and preloaded dependencies. Reproduce all unique hosted checks locally. Use the approved Munin path for T6 T0/T1 and retain local station-table verification against the matching built core. Eliminate runtime reads of Actions logs, hosted receipts, GitHub APIs and remote GitHub refs. Keep issue tracking separate.

### Acceptance

Test with GitHub DNS and outbound Internet blocked, no credentials, no gh and no hosted artifacts. Allow the local test network. Demonstrate offline assembly, planning, execution, verdict and evidence retrieval. Missing Munin, wrong core, dirty remote tree and dropped connections block T6 before station access. Never substitute another environment silently.

### Review evidence

Attach sanitized before/after plans, negative tests, timing, local reproduction and rollback steps. Follow WHY.md and RULES.md. Preserve every required check and owner decision. No GitHub CI dependency. No live station operations under this task.

## M2.2 • Produce one verdict from the complete expected case list

**Prerequisites**  1.2, 2.1

### Work

Build a versioned local plan and result file from the same source. Bind scope, run ID, tree pair, case IDs, attempts, input fingerprints, durations, outcome, reason and evidence path. Reconcile remote and local reports. Keep PASS, FAIL, HARNESS, REFUSED and NOT RUN with existing exit precedence. Distinguish an empty selection from qualification.

### Acceptance

Replay failed cases under a successful wrapper, missing rows, duplicate/conflicting results, truncated output, stale IDs, skipped phases, nonzero child exit and cancellation. No false green. T0/T1 failure blocks station setup. An intentional negative test must assert the expected failure explicitly.

### Review evidence

Attach sanitized before/after plans, negative tests, timing, local reproduction and rollback steps. Follow WHY.md and RULES.md. Preserve every required check and owner decision. No GitHub CI dependency. No live station operations under this task.

## M2.3 • Bound waits and preserve safe cleanup on cancellation

**Prerequisites**  1.3, 2.2

### Work

Audit Runner.call, load guard, slots, SSH, remote workers and menu waits. Check prerequisites before expensive setup. Use monotonic deadlines, progress with owner and elapsed time, and a separate cleanup allowance. Derive bounds from observed workloads. Retain protocol timing and all safety limits. Retry only identified transient infrastructure faults within a finite budget.

### Acceptance

Inject stuck load, held lock, dead child, unavailable host, lost worker and SIGINT using fakes. Verify bounded exit, retained logs, no orphaned work and no stealing a live lock. Test cleanup and hand-back with simulated equipment. Failed cleanup stays visible and blocks further station work.

### Review evidence

Attach sanitized before/after plans, negative tests, timing, local reproduction and rollback steps. Follow WHY.md and RULES.md. Preserve every required check and owner decision. No GitHub CI dependency. No live station operations under this task.

## M2.4 • Give agents a single local change-check command

**Prerequisites**  2.1, 2.2, 2.3

### Work

Document one entry point using existing plan and gate commands. Compute the change set independently from the local integration base including renames, deletions and untracked inputs. Explain each inclusion, reuse decision, remaining obligation and next action. Keep development feedback, independent regression, full simulation and operator-approved T6 scopes distinct.

### Acceptance

A fresh agent can preview, run and locate a failure without contacting GitHub or manually composing test lists. Missing base falls back conservatively or refuses. A scoped green result cannot satisfy full qualification. A completed request exits without polling for new work.

### Review evidence

Attach sanitized before/after plans, negative tests, timing, local reproduction and rollback steps. Follow WHY.md and RULES.md. Preserve every required check and owner decision. No GitHub CI dependency. No live station operations under this task.

## M3.1 • Audit broad triggers and prove safe selection in shadow mode

**Prerequisites**  1.2, 1.3, 2.4

### Work

Review all run_everything entries and transitive dependencies including generated files, schemas, build inputs, test helpers and cross-repository pins. Compare old and proposed plans on the same snapshots. Keep the existing gate authoritative until parity review. Do not narrow mandatory checks through a path-only heuristic.

### Acceptance

Cover .gitignore, scripts/station_scan.sh, tools/ale_leg.py, voice.spec.ts, harness.py, deleted, renamed, unknown and mixed paths. Unknown impact must expand conservatively. Each difference has evidence or remains full. No loss of ordered station checks or automatic hardware launch.

### Review evidence

Attach sanitized before/after plans, negative tests, timing, local reproduction and rollback steps. Follow WHY.md and RULES.md. Preserve every required check and owner decision. No GitHub CI dependency. No live station operations under this task.

## M3.2 • Share identical builds and coalesce concurrent requests

**Prerequisites**  1.3, 2.2

### Work

Measure first. Share immutable assembly and build outputs only where inputs and environment match. Keep isolated test state. Use a local lock and atomic result publication for identical work. Preserve clean-install tests and independent builds whose purpose is reproducibility.

### Acceptance

Two concurrent requests for an eligible identical build produce one build and two traceable consumers. Different flags, toolchain, core, target architecture or fixture produce separate outputs. Corrupt artifacts and interrupted producers cause safe rebuild or refusal. Prove no state leakage.

### Review evidence

Attach sanitized before/after plans, negative tests, timing, local reproduction and rollback steps. Follow WHY.md and RULES.md. Preserve every required check and owner decision. No GitHub CI dependency. No live station operations under this task.

## M3.3 • Reuse only proven deterministic results and resume safely

**Prerequisites**  3.1, 3.2

### Work

Use an explicit allowlist backed by complete input closure, including tests, fixtures, dependencies, environment, parameters, seeds, tool versions and policy. Default to fresh work if uncertain. Restrict reuse to trusted local evidence. Preserve --no-reuse. Never reuse live, time-sensitive, soak, performance, clean-install or required fresh qualification evidence.

### Acceptance

Mutate each dependency independently and verify a miss. Unrelated changes may reuse only proven independent work. Reject dirty, incomplete, conflicting, expired or incompatible evidence. Recheck prerequisites after interruption. Never resume mid-radio sequence or replace required repetitions with one sample.

### Review evidence

Attach sanitized before/after plans, negative tests, timing, local reproduction and rollback steps. Follow WHY.md and RULES.md. Preserve every required check and owner decision. No GitHub CI dependency. No live station operations under this task.

## M3.4 • Separate empty queues from deliberate soak testing

**Prerequisites**  1.2, 2.4

### Work

Trace mode-matrix and mode-steps through Station. Prepare an explicit bounded soak invocation retaining the same coverage, directions and reporting. Document how every required soak is requested and recorded. Preserve the original path until owner review of the change to menu behavior.

### Acceptance

Empty ordinary queues terminate with a no-work result before setup. Pending mandatory work blocks qualification. Explicit soak honors its bound, cleanup and evidence requirements. No implicit transmission, lost soak obligations or weakened safety checks.

### Review evidence

Attach sanitized before/after plans, negative tests, timing, local reproduction and rollback steps. Follow WHY.md and RULES.md. Preserve every required check and owner decision. No GitHub CI dependency. No live station operations under this task.

## M4.1 • Consolidate ownership without changing the assembled program

**Prerequisites**  2.4, 3.1, 3.4

### Work

Map duplicate runners, manifests, menu, setup and driver to one maintained source per file. Coordinate Station, Web, Contracts and index changes. Reconcile manifest differences before switching local pins. Keep existing entry points as thin adapters where needed.

### Acceptance

Compare effective trees, executable modes, command compatibility and test discovery before and after. Show local assembly from a clean workspace with no GitHub access. Rehearse restoring the prior paired pins. Retire obsolete copies only after parity and coordinated review.

### Review evidence

Attach sanitized before/after plans, negative tests, timing, local reproduction and rollback steps. Follow WHY.md and RULES.md. Preserve every required check and owner decision. No GitHub CI dependency. No live station operations under this task.

## M4.2 • Challenge the candidate with representative regressions

**Prerequisites**  3.3, 3.4, 4.1

### Work

Compare old and new on the same snapshots and environments. Seed reversible defects in isolated fixtures for missing key action, incorrect screen state, dropped message, wrong direction, wrong core, changed service name, stale evidence and lost worker. Exercise both cold and warm paths. Keep physical qualification separate and operator-controlled.

### Acceptance

Every baseline-detectable defect must still fail. Account for every obligation and status delta. Verify matched trial counts and limits, and no false passes. Obtain authorized two-station proof for affected live paths or leave those paths unqualified. No automatic live reruns.

### Review evidence

Attach sanitized before/after plans, negative tests, timing, local reproduction and rollback steps. Follow WHY.md and RULES.md. Preserve every required check and owner decision. No GitHub CI dependency. No live station operations under this task.

## M4.3 • Switch defaults only after parity and publish the recovery procedure

**Prerequisites**  4.2

### Work

Deliver a short local runbook, troubleshooting table, evidence locations, timing report and rollback commands. Explain who owns product failures versus harness faults. Keep the previous implementation selectable until acceptance. Document GitHub as optional project tracking only.

### Acceptance

Independent reviewer reproduces offline operation, verifies the coverage ledger, confirms bounded waits and measures saved work. Rehearse rollback on false green, missing case, unexpected reuse or safety regression. Keep unresolved product failures visible. Record owner decisions before any protected change lands.

### Review evidence

Attach sanitized before/after plans, negative tests, timing, local reproduction and rollback steps. Follow WHY.md and RULES.md. Preserve every required check and owner decision. No GitHub CI dependency. No live station operations under this task.