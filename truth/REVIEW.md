# Offline evidence for the January 2 review

**Hold qualification.** Both 557-case runs exited 1. The repeat comparison retained all eight non-passing rows. No live or hosted run is represented here. The existing gate and station menu remain authoritative. The [two decision texts](../docs/READ-ME-FIRST.md#decision-texts-for-alex) are proposals.

## Inputs and controls

The executed Harness changes end at `10b9f2cbcce32eaa47eee7f29fd4c2dce2ead8d9`. The stack starts from integration `108ba2c`, which contains #65. The [source checkouts](sources.json) include unchanged Index `98b9e4a`, Station `54a4280`, Web `f12f132` and Apps `7ed132f`. Use a separate Harness review checkout for these commands. Keep the 18 input directories clean. Prepare the local Git objects and dependencies in [BASELINE.md](BASELINE.md) and [ACTIVATE.md](ACTIVATE.md) before disconnecting. The activation panel requires working loopback. The namespace controls below require Linux user namespaces.

```bash
umask 077
export MARSCOM_RESULTS=off
bash truth/baseline.sh ../sources ../mirrors ../evidence
A=$(realpath ../evidence/double/assembly1)
B=$(realpath ../evidence/double/assembly2)
INDEX=$(realpath ../evidence/index)
H=$PWD
for name in catalog inventory freeze verdict skip_policy checkout authority gaps repeat_panel ownership activate shadow
do
    args=()
    case "$name" in
        authority) args+=(--assembly "$A") ;;
        shadow) args+=(--suite "$A/station") ;;
    esac
    env -i PATH="$PATH" HOME="$HOME" LANG=C.UTF-8 unshare -rn python3 -IB "truth/test_$name.py" -v "${args[@]}" || exit 1
done
```

Independent assembly times were 63.6 and 46.9 seconds. Station `951201253a4437b12921463e4489d60d1cb787f2` and core `637017c07a5432c77846fdc124ae89999e46cd9a` matched in both builds. Both receipts passed the index checks, seven negative cases and 47 guide and 47 STE checks. The control suites passed 4, 21, 9, 19, 8, 4, 15, 4, 8, 6, 8 and 12 tests respectively, 118 in total.

The two scans agree on 16,932 records with owners. There were 6,288 cases, 22,222 in-case checks, 101 targets, 29 manual sections, 84 layer rows and 2,466 opaque rows. Loaded discovery supplied 5,784 method records that may overlap. The catalog read all 1,191 files, found 309 possible skip sites and flagged 353 candidates without a direct starter. Review the 216 CTest and 26 hosted entries lacking a direct target. Equal inventories cannot resolve those gaps. See [the fault register](../docs/found-faults.md) for the three missing layer registrations, 28 departures and product failures.

## Execution and timings

Run the two builds in separate output directories. Preserve the two failures and the comparison exit. Here they ran concurrently with three build jobs each. Keep command logs and inputs private. The reader emits only hashes for individual cases. Locate a row by hashing the UTF-8 case ID without a trailing newline.

```bash
python3 -IB tools/harness.py panel "$A" ../sources ../panel-a --jobs 3 & first=$!
python3 -IB tools/harness.py panel "$B" ../sources ../panel-b --jobs 3 & second=$!
wait "$first" || echo "first exit $?"
wait "$second" || echo "second exit $?"
python3 -IB truth/repeat_panel.py ../panel-a ../panel-b >../repeat.json || echo "comparison exit $?"
python3 -IB truth/summary.py ../evidence ../panel-a ../panel-b ../sanitized
```

| Build | Setup s | Configure and build s | Execution s | Sum of command times s | PASS | FAIL | HARNESS | NOT RUN |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A | 36.81 | 308.27 | 165.10 | 510.19 | 549 | 2 | 3 | 3 |
| B | 32.72 | 267.33 | 203.39 | 503.43 | 549 | 2 | 3 | 3 |

The [repeat](evidence/repeat.json) has zero changed outcomes and one common binary digest. Each run recorded 100 commands and one attempt per case, with cleanup confirmed. [Command timings](evidence/commands.csv) exclude gaps. Do not add nested [case timings](evidence/cases.csv) to them. There was no queue dispatch or automatic retry. The inputs have no separate wall or cleanup durations. Unavailable times are null. The [summary](evidence/summary.json) records 36 planner invocations. First and repeat medians in seconds were docs 0.9792/0.5957, scanner 1.3968/1.1936, UI 0.9762/1.2733, shared 1.5958/2.2508, new 1.5083/2.1126 and mixed 1.0342/1.1934. Filesystem caches were not flushed. These measure planning only.

The [historical register](observations.json) retains all seven prior nonzero rows and the seven browser failures separately. Payload and both decoder attempts lacked environment inputs. Summary-page is an intentional negative only for the exact missing-checkout diagnostic at exit 1. Radio exposed a path-alias mismatch. The prior service and browser observations remain unresolved on their original revisions. See the [current isolated repairs](../docs/found-faults.md) for separate evidence.

## Development probes

Start from the [component command](LOCAL.md#check-changes-from-one-repository) in an expendable copy at the pinned revision. Append a blank line to Station's tools/gale_rx.py. Preview listed 1,285 records including unit:rx and test_gale_rx_controller.py. For Harness use an expendable copy of 108ba2c. In tests/test_standing_leg.py invert the first assertion of sl.is_test_message(body()). Run the following with OUT set to an external private directory.

```bash
unshare -rn python3 -IB "$H/tools/harness.py" change --root "$A/station" --index "$INDEX" --component mARScom-harness --base HEAD --output "$OUT" --timeout 240 --preview
unshare -rn python3 -IB "$H/tools/harness.py" change --root "$A/station" --index "$INDEX" --component mARScom-harness --base HEAD --output "$OUT" --timeout 240
```

Only unit:standing was selected. The first attempt with a 120-second budget timed out, exited 5 and confirmed cleanup. The separate 240-second request returned 1 and identified the failing TestMessages assertion in unit-1.log. Four missing LinkQuality receipts remained NOT RUN. In another clean copy use the restored script from [#70](https://github.com/Alex-Pennington/mARScom-harness/pull/70) at b331ae5 instead of the deliberate fault. The same command with a 300-second outer budget passed all 16 rows, including all four previously missing methods. Each request exited on completion. None qualified a release.

Back in the review checkout run the following with distinct private outputs.

```bash
python3 -IB tools/harness.py change --root "$A/station" --scope simulation --index "$INDEX" --preview
python3 -IB tools/harness.py change --root "$A/station" --scope t6
python3 -IB tools/harness.py change --root "$A/station" --base absent
python3 -IB tools/harness.py change --root "$A/station" --base HEAD
```

Simulation preview selected 5,392 rows. The live scope stopped at 57 planned rows with no launch, exit 2. Both missing base and clean tree returned 2. For the installed-runner check, clone the station into a disposable pair with the same sibling core, pins and receipt. Apply the three-file delta from the review checkout, provide offline Node dependencies matching the lockfile, CMake and Ninja, then work inside that station copy.

```bash
git -C "$H" diff 108ba2c 10b9f2c -- tools/harness.py tools/harness_targets.json tools/harness_preflight.py | git apply -
(cd apps/gale-web && unshare -rn npm run build)
unshare -rn python3 -IB tools/harness.py preflight t0 t1
unshare -rn python3 -IB tools/harness.py preflight units
unshare -rn python3 -IB tools/harness.py preflight unit:core-services
unshare -rn python3 -IB tools/harness.py preflight unit:keying-chain
unshare -rn python3 -IB tools/harness.py check-path-map
unshare -rn python3 -IB tests/test_harness.py PathMap Manifest
```

All exited 0. PathMap and Manifest passed 30/30 with two file-handle warnings. The [skip controls and challenges](PROOF.md) caught 30/30 defects on each independent assembly. The [shadow tests](SHADOW.md) preserved all 22 ordered steps. The [recovery rehearsal](OWNERSHIP.md) rejected all six mutations and restored both pins. Restore the original inputs by discarding disposable copies and caches. Never replace a deployed pair with this experiment.

**NOT RUN** includes full T0/T1, the remote test host, station tables, the two-station run, live soak, radio, boot and first send. No review approval, exception, retirement, installation or switch is implied.
