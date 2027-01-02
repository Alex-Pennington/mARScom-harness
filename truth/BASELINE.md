# Inventory and baseline for issues 6–8

## Current offline input

The review uses the unmodified index `98b9e4af3b9232cc4c8df9ad9d37b78d3bdec612` with Harness `108ba2c`, Apps `7ed132f`, Station `54a4280` and Web `f12f132`. See [the 18 exact source revisions](sources.json). Supply each in its own clean directory named for the repository. The checks also need local mirrors of the children and bases. With the objects already present, the mirror command below only creates local pin references. A missing object needs separate provisioning before offline review. No review overlay, gate or pin is installed.

The detached index, exact pin digests, paired receipt and base-file removal list are checked before assembly. Both independent builds run the unchanged index procedure with external networking disabled. Station `951201253a4437b12921463e4489d60d1cb787f2` (2,878 files) and core `637017c07a5432c77846fdc124ae89999e46cd9a` (760 files) matched on both runs. The corresponding trees are `cd513b3e6f46918a73dfbb8b70fbfa8cde721787` and `38c3b824234ce4bfd9a8be95d4d0403eea2424eb`. Independent builds took 63.6 and 46.9 seconds. Both passed the index checks, including seven negative cases. A missing input returns REFUSED.

Harness #5 and Station #108 closed unmerged. Neither a two-station run nor a remote-host run can be inferred from these assemblies. The whole test-host tiers, operator console, station-local tables, manual boot and first send remain unqualified. Keep all 22 station steps in order and retain both directions. The private source manifest includes blobs, modes and ownership. Static and loaded rows may intersect. Count a discovered method as evidence of discovery only.

```sh
unshare -rn python3 -IB truth/freeze.py mirror ../sources/mARScom ../mirrors
bash truth/baseline.sh ../sources ../mirrors ../evidence
python3 -IB truth/test_freeze.py
python3 -IB truth/test_inventory.py
python3 -IB truth/test_catalog.py
```

Run on Linux with Python, Bash, Git, Node, a C++17 compiler and user network namespaces. Supply the two bases in freeze.py and one bare mirror per child at the stated revision. Keep all 18 source paths separate from the review branch. The source tree, clean builds, manifests, human review lists and cold and repeat planning samples stay in the private evidence directory. Delete these disposable copies to roll back. Do not install a review checkout.

## Prior measurement at the published pins

The following counts, planner timings and original commands are historical evidence only. Use the procedure above for this revision.

These measurements concern the published pair from index `56583c1`. They do not qualify a release. The release pins Harness `7c1b916`, which has exactly the same tree as Harness main `c66edc2`. [PR 24](https://github.com/Alex-Pennington/mARScom-harness/pull/24) supplied the freeze and assertion tools at `d73e843`. Commit `709b8d4` carries the original tools. The next revision recognizes the new real-core target, separates operator service methods from tests and traces file prerequisites.

## Effective sources

| Role | Source at the indexed pins |
| --- | --- |
| Pins, overlays, assembly, paired receipt | Index station-pins.txt, station-files.txt, station-removed.txt, station-tree.py and station-candidate.json |
| Runner, path rules, targets, station reader and roundtrip driver | Harness tools and apps/gale-web/e2e-roundtrip |
| Menu and written procedure | Station scripts/test-menu.sh and docs/test-procedure.md |
| Walk, tag checks and real-core browser cases | Web operator/tools/agent_walk.py and e2e-real |
| Core | Apps assemble.py with Network and Contracts over the preserved base |
| Layer and interface checks | Contracts v1/H.layers.json and the index contract invocation |

Harness PR 5 and Station PR 108 closed unmerged. The assembled menu's suite path runs both tiers on the executing computer with the paired core. A separate Munin deployment cannot be inferred from that path. The approved host run, station-local tables, manual reboot, first send and all hardware checks remain **NOT RUN**. Never allow station setup from a partial bench result.

The local manifest has per-file blob, mode, owner and the six read-only planner outputs. Both builds matched the receipt and each other. Station tree `6da2e54fe44d84e0592b800eeced3797412ff2bd` has 2,975 files. Core tree `e388846da2e21b73714802ba3ddcbf1cdec24e4b` has 760. The elapsed assembly times were 38.4 and 41.3 seconds. Both read-only lists and all plan commands exited zero. Scanner selects unit:install-gaps. The UI example leaves T3 for stations. The full station preview has T0, T1 and the same 22 ordered steps. First-send-live remains manual.

## What starts, what can skip and what is simulated

The two assertion inventories agree. They include 105 targets, 8,744 case rows, 33,334 in-case assertion sites, 254 CTest declarations, 97 hosted rows, 29 procedure sections and 84 layer rows. The loader resolved 7,236 Python cases with a route. Never add static and loaded counts. One case can appear in both. A loaded ID supplies no execution evidence.

| Private output in the evidence directory | Interpretation |
| --- | --- |
| `loaded.json` | Cases, assertion counts, limits, starter, filters, dependencies, layer, opaque checks, ordering and selected paths. Dynamic CMake names and subtests require execution receipts. |
| `review/catalog.json` | Per-source owner, revision, blob, installed path, byte match, tests, starter, dependencies and evidence state. Search both pins and heads before retiring duplicate files. |
| `review/never_started.json` | 416 candidates without a mapped direct start for those bytes. These include legacy copies and manual tools. A generated or indirect path can resolve an entry only with evidence. |
| `review/skip_sites.json` | 318 possible skip sites by file, line and environment guard. Some are conditional or deliberate. The legacy unit summary tolerates a nonzero skip count. |
| `baseline.json` in this checkout | Public counts by repo, planner sample times and output digests. The catalog covers 1,291 source files without a parse failure. |

Only the two manual timing cases in tests/ale_key_timing.py lack a mapped or nested route among assembled case rows. Separately 216 CTest declarations have no proven local route and 21 hosted obligations lack a same-name target. The browser target now exists, contrary to the December plan. A missing controller spec and a real tuner conditional skip still need resolution. File names and source routing cannot prove that a particular case actually ran. Private tester archives and the separate map project are outside the 18-checkout source set. Their results are not claimed. The negative suite covers lost assertions, changed limits, a missing direction, reordered steps, skipped manual work, missing inputs, lost cleanup, nested discovery and an unregistered case. All 34 checks passed.

## Timing and historical failures

Three first/repeat pairs per change used identical planner arguments with no test reuse. Each pair starts separate processes, alternating between assemblies. The first sample is not a forced cold OS cache. Medians in seconds follow.

| Input | First | Repeat |
| --- | ---: | ---: |
| Docs | 1.7001 | 1.1533 |
| Scanner | 1.2983 | 1.1713 |
| UI | 1.1567 | 0.8232 |
| Shared runner | 0.8978 | 1.0083 |
| New file | 1.0099 | 1.3191 |
| Mixed | 1.0431 | 1.0235 |

All 36 plans exited zero. Every repeated input produced equal output. The planner ran serially. These samples do not measure a full build, slot wait, setup, execution, cleanup or retry. Those durations are unknown, never zero. No full-suite speedup is claimed.

`observations.json` holds all seven nonzero CASE records and seven browser failures within one of those records. Historical job IDs are provenance only. Inspect [the fault log](../docs/found-faults.md) before interpreting a green wrapper. On this pinned station, `python3 -IB tests/test_no_service_names.py` passed 13 tests and `python3 -IB tests/test_slot_boundaries.py` passed two. A direct run does not exercise the descriptor alias of the historical unit wrapper. Unsetting GREYBEARD_PI_CLUSTER still refuses the summary-page check with exit 1. Neither comparison deletes a historical failure.
