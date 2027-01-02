# Observed failures

## January 2 on Index 98b9e4a

The two [matched panels](../truth/REVIEW.md) both exited 1. Compare the case hashes, command numbers and timings in [the case table](../truth/evidence/cases.csv). A repeated failure is still a failure.

| Observation | Evidence and disposition |
| --- | --- |
| Audit parallel waiters and Apps transfer | Audit phase 21 log 093 shows a delivery assertion failure. Apps workflow log 094 timed out waiting for the first one-byte delivery and acknowledgement. Preserve both failures. This work leaves transmission decisions alone. |
| Environment and withheld inputs | Audit phase 16 log 026 needs cgroup v2 CPU counters. Log 073 needs xorriso. Three HARNESS. Audit phases 19, 26 and 40 require the private store and are NOT RUN. |
| Service scan | In the frozen station, `python3 -IB tests/test_no_service_names.py` fails one of 13 checks on two literals in simplecase.py. [Web #88](https://github.com/Alex-Pennington/mARScom-web/pull/88) reads the table instead. The separate repair passed 13/13 and 11/11 focused checks. |
| Missing unit methods | Explicitly running LinkQuality in the pinned script selects zero of its four tests because the launcher precedes the class. [Harness #70](https://github.com/Alex-Pennington/mARScom-harness/pull/70) selects all four. This separate fix is outside the frozen inputs. |
| Layer checks | `python3 -IB "$A/mARScom-contracts/check_harness.py" "$A/station"` exits 1 with 28 departures, including missing controller.spec.ts, screenshots.ts and screenshots.spec.ts. Do not remove a registration to get a clean report. |
| Remaining coverage | Keep the unresolved target and skip reviews open. A raw tier invocation can omit the guide lint step even if the change check blocks it. No result here proves the entire tiers. |

A prior diagnostic also observed a SQLite trigger creation failure in `bP/test_acp127`. The two final runs did not reproduce it. This is insufficient to assert that it has been fixed.

## Historical observations on earlier revisions

Use only the paired proof and actual commit named for each new decision. An earlier result cannot certify the current build.

Keep each failure red until the responsible program or test has been repaired and the same check passes. The local files below are generated under the evidence directory in the reproduction instructions. They contain no operator data in this repository.

| Test | Program | Observation | Proof |
| --- | --- | --- | --- |
| Message and terminal RealCore classes | Unit runner | `unit:core-services` names the files but does not arrange an executable `PNA_CORE_BIN`. Its normal skip counter does not prevent PASS. | The guards in `skip_sites.json`, the manifest and `tools/harness.py` agree. Web issue 45 records 13 skips and seven failures with a real core. That measurement belongs to the Web owner. |
| Layer coverage | Index overlay | The controller browser spec is present in Harness and in the layer contract, absent from the assembled station. | Inventory reports `missing:apps/gale-web/e2e-roundtrip/controller.spec.ts`. Check `station-files.txt` in index 56583c1. |
| Historical case verdicts | Bench wrappers | A green job concealed each nonzero row in the seven-case table. One browser result concealed seven distinct failures. | `truth/observations.json` records the command labels, return values, times, job numbers and separate browser locations from index run 51923251319. |
| T0 guide-coverage | Walk and local verdict | The existing walk returns zero while the separate lint step reports a skip. At `bc0556c` the offline harness target and result both report NOT RUN and exit 2. Standalone tier execution still needs separate owner review. | Repeat the development probe in [LOCAL.md](../truth/LOCAL.md) using tests/test_guide_coverage.py. Inspect the walk summary and result.json together. |
| ParallelUnits.test_worktree_scratch_keeps_unix_socket_paths_short | Cloud test environment | Creating an AF_UNIX socket raises PermissionError. With job-local scratch 162 of 163 harness tests passed and this check failed. The power and controller-layer tests also require local sockets. | Set TMPDIR to an existing job directory outside system temporary space and run `python3 -IB tests/test_harness.py -v` in the assembled station. Do not waive the socket test. |
| Views.test_parallel_waiters_only_get_their_own_committed_message | Audit pair | Message did not arrive within ten seconds. | Phase 21 reader, activation log 093. |
| verification/workflows.py | Apps pair | The first one-byte transfer timed out waiting for arrival and acknowledgement. | Activation log 094. A diagnostic pair reported ready with EMCON active, one queued and none sent. Readiness alone does not establish delivery. Cause unresolved. |
| Capacity tests and Adaptive.test_two_media_same_events | Audit and Log environments | Two cases need cgroup v2 cpu.stat. The media check needs xorriso. | Activation logs 026 and 073. Three HARNESS, no product conclusion. |
| test_bigbrain_queue.py | Station verification | The standalone wrapper exited zero with two skipped worker cases. | Separate diagnostic in [ACTIVATE.md](../truth/ACTIVATE.md). The reviewed runtime and worker binaries are missing. |
| Source ownership | Station mirror of harness_targets.json | Switching to the duplicate would silently lose t1:real-core, unit:keying-chain, four unit entries, two prerequisites and two setup triggers. | [Ownership rehearsal](../truth/OWNERSHIP.md) found 85 alternative files, 20 with different bytes. The canonical manifest survived rollback. |
| Real decoder qualification | Station and Modem inputs | The paired modem revision does not match the revision named by the qualification profile. The check stops before producing real decoder evidence. | Run the local simulation command and inspect the real-decoders log. The observed checkout was 72a898d and the expected profile was b2d7097. Keep the mismatch visible. |
| InstalledReads.test_the_view_starts_on_a_terminal_only_and_never_fails | Terminal view | The terminal result lacked the expected socket suffix. The wider menu test file hit a 660-second bound. No complete suite result. | In the disposable station, run `unshare -rn python3 -IB tests/test_test_menu.py InstalledReads.test_the_view_starts_on_a_terminal_only_and_never_fails -v`. Exit 1, line 3422. This worker also denies Unix sockets. Causation unconfirmed. |
| GapTest.test_explicit_turnaround and QueueTest.test_peer_emcon_holds_ack | Audit phase 9 with paired core | No acknowledgement in the first case, no peer message in the second. | [Queue diagnostic](../truth/ACTIVATE.md) failed at lines 111 and 59. |
| QueueTest.test_emcon_and_burst and QueueTest.test_hold_cancel_requeue | Audit phase 9 with paired core | Both still reported queued at the expected delivery check. Cause unresolved. | Same run, lines 51 and 71 calling the assertion at line 40. Four failures in 34.819 seconds. |
| review/layers | Paired Contracts layer check | Exit 1 with 17 findings. One unregistered file, one absent registered spec, 13 rule departures and two obsolete exceptions. This is distinct from the passing Contracts gate. | Run `python3 -IB "$A/mARScom-contracts/check_harness.py" "$A/station"` on the frozen assembly, including the menu, mode table, first-send and roundtrip paths. See the simulation's index-17-0.log. |
