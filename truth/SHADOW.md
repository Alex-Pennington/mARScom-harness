# Shadow review for issues 13 through 16

The old gate and Station menu still decide what runs. This comparison never calls a runner, publishes a result, touches hardware or grants qualification. It reads the two trees built by `freeze.py`. Keep the output private, since it includes file names and mode rows. From this repository, point `suite` at an assembled checkout and give the cache its own private scratch directory outside both trees.

```sh
suite=../evidence/double/assembly1/station
cache=$(mktemp -d)
python3 -IB truth/test_shadow.py --suite "$suite"
python3 -IB truth/shadow.py --suite "$suite" audit --cache "$cache" >"$cache/plans.json"
python3 -IB truth/shadow.py --suite "$suite" audit --cache "$cache" --structural --paths scripts/station_scan.sh scripts/scan_replacement.sh
python3 -IB truth/shadow.py --suite "$suite" syntax --cache "$cache"
python3 -IB truth/shadow.py --suite "$suite" syntax --no-reuse
```

On station commit `951201253a4437b12921463e4489d60d1cb787f2` and core tree `38c3b824234ce4bfd9a8be95d4d0403eea2424eb`, the 12 tests passed. Eight exercise the cache. Four exercise the assembled selector, mode picker and Station summaries. Running the cache unit tests alone leaves the integration checks outstanding.

## Selection, issue 13

The audit lists all 167 broad patterns, their tracked matches and the transitive local Python importers of those matches. Nineteen patterns had no tracked file. All 167 keep their full scope. Dynamic imports, other languages, generated files and external inputs can add dependencies. The import graph provides review leads only. Nobody has proved a safe reduction.

Each baseline was checked against `harness.main` with the real `plan` command. Thirteen changes each have two previews, one with station obligations and one without. All 26 preserve the original targets in order. The explicit manual first-send stays separate. In this assembly a full comparison includes T0, 25 unit groups and T1. The station preview adds the 22 ordered Choice 6 steps.

| Input | Baseline offline | Shadow offline |
| --- | ---: | ---: |
| Ignore file, harness, test fixture | 27 each | 27 each |
| Scanner script | 1 | 1 |
| ALE leg | 6 | 6 |
| Voice spec | 8 | 8 |
| Deletion, rename, mixed | 1, 3, 3 | 27 each |
| Unknown path, index pins and map | 2 each | 27 each |
| API schema | 2 | 29 |
| CMake build input | 3 | 3 plus a separate full plan |

Unmapped paths, structural changes, schemas, generated and build inputs and cross-tree pins retain full comparisons. Supply both names for a rename and the old name for deletion with `--structural`. When inserting the full plan would reorder existing work, `additional_full` records the whole outstanding comparison. This never triggers a second run.

## Sharing and resume, issues 14 and 15

Only two feedback tasks can be shared. The first builds the static Python dependency index. The second compiles the same source bytes for syntax, without executing them. Both read the tracked Python files under tools and tests, 410 files here. Every caller rechecks the source digests, fixture and manifest, AST implementation, core tree, architecture, interpreter, flags, environment, parameters, seed policy and helper version. An unrelated committed document can change independently. Dirty work, disabled reuse, repeated checks and any scope outside feedback bypass the cache. No release, performance, hardware, clean-install, independent build or soak result can enter it.

The per-key local lock waits at most 60 seconds. The producer publishes a read-only JSON artifact by atomic replacement after a second prerequisite check. Each consumer gets a separate receipt with the original producer ID. An interrupted producer releases its lock and leaves no partial published artifact. Resume means submitting a new request from the beginning. Corrupt, conflicting, incomplete, incompatible and hour-old entries require fresh work. An untrusted cache location is refused. The cache assumes the local account is trusted.

Two concurrent syntax requests in a fresh private cache had separate consumer IDs and one producer, `6918bc6bf65a4a999fd52d17f1b71e79`. The elapsed times including input checks and waiting were 8.166 and 8.373 seconds. The independent no-reuse request took 7.541 seconds. All three returned digest `8f1dce7edb2bc3924bdd7c9276faad7e3b14431235a63550e44cea54fc95fa06`. One duplicate compilation was avoided. The sample does not establish a wall-clock gain.

To repeat, run `audit` twice with the same fresh `--cache`, then `syntax` twice. Repeat in two more fresh folders. Read `receipt.seconds`, `mode`, `producer`, `consumer` and `output_sha256`. Start two identical invocations concurrently in another fresh folder to check coalescing. Full assembly, CMake and product test reuse remain disabled because their inputs and isolation have not been proven.

## Bounded soak, issue 16

Station's `scripts/test-menu.sh` calls `tools/mode_table.py pick` in `run_choice`. After Gate and Later drain, `pick` offers passed directions for soak. Matrix uses payload and ARQ. Named steps use their registered step. The menu preserves the direction list and labels its logs. Station's `menu_results` reports changes without replacing pinned rows. The shadow command uses Station's own table validator, picker, runner map and deferrals. It treats any unresolved failure as potentially affected, so an unknown comparison cannot clear the queue.

```sh
python3 -IB truth/shadow.py --suite "$suite" queue matrix
python3 -IB truth/shadow.py --suite "$suite" queue steps --required 2 --soak 2
```

On the pinned input the first command returned NOT RUN and the second REFUSED, both exit 2. One Gate and two Later directions still need work. With the passing test fixture, either ordinary queue reports NO WORK and does no setup. No-work and unexecuted plans still exit 2. Use one explicit request per required group. Keep the required count set on later previews. A pending row in either group or a missing runner blocks soak. The requested positive count must cover the required rounds, each including every eligible direction exactly once.

For offline replay use the same arguments plus `--request ID --receipt PATH` with the request ID from the first plan. The local JSON receipt contains `plan` matching `plan_id` and a list named `rounds`. Each row has a consecutive `round` starting at 1, unique `run` ID, `order` matching the planned rows, and explicit true `preflight` and `cleanup` fields. Beside it, each `RUN.json` must pass Station's own summary validator, match the commit and group, and report the full set of attempts. Surplus, missing, reordered or duplicated coverage and failed cleanup are refused. Changed outcomes or nonzero menu exits return 1. Exit 0 verifies only this replay. The real menu collects no such sidecar yet. Physical cleanup and hand-back are NOT RUN and require a separately approved bench exercise.

Rollback consists of omitting these shadow commands and setting aside the private cache. There is no production state to restore. Keep every mandatory gate and soak on its existing path until owner review.
