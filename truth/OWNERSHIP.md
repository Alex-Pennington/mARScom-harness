# One source per assembled file, issue 17

The index pins at `98b9e4af3b9232cc4c8df9ad9d37b78d3bdec612` select a single source for each of 1,053 overlays. The comparison checked their Git blob IDs and executable modes against both frozen trees. It found 81 alternative copies outside the selected map in the tool, test, script, roundtrip and procedure paths. Of those, 64 matched and 17 differed. A path shipped elsewhere for a different role is excluded from that count. The local report lists each copy and the authoritative mapping for its target.

## Repeat the comparison

After [the baseline](BASELINE.md), from this review checkout, run the following with network access disabled. Keep the JSON local.

```sh
python3 -IB truth/test_ownership.py
unshare -rn python3 -IB truth/ownership.py ../evidence/index ../evidence/double >../evidence/ownership.json
```

Six unit checks passed. The second command reports `rollback: verified` and exits 2 with `retirement: NOT RUN`. An input refusal also exits 2 but does not produce a verified report. Check the actual output before accepting the rehearsal.

| Effective path or function | Source selected in the index |
| --- | --- |
| Harness runner, target manifest, path rules, preflight, station reader, run records | Harness under `tools/` |
| Menu, guided and station setup, fresh installer, mode picker, test slot, written test procedure | Station under `scripts/`, `tools/` and `docs/` |
| Agent walk | Web under `operator/tools/agent_walk.py` |
| Roundtrip driver and its browser steps | Harness under `apps/gale-web/e2e-roundtrip/`, with `logic.spec.ts` from Web |
| Test layer boundaries | Contracts under `v1/H.layers.json` |
| Paired versions, map, assembly entry point and wrapper | Index under `station-pins.txt`, `station-files.txt`, `prepare-suite.sh` and `suite-harness.sh` |

## What would be lost

Harness supplies the manifest. On this pair the Station and Harness manifests agree on targets, components, files, systems and all other fields. This resolves the manifest difference seen on the earlier pair. The other 17 differences still require owner review.

Removing only the unmapped alternatives from an in-memory copy of the source lists left every overlay intact. No repository file was retired. Station and Web must verify any independent consumers of those copies before replacing them with adapters. Keep the assembled entry points and all owner-controlled steps intact. Verify the layer registry in Contracts, freeze the resulting Index pins twice and compare the whole inventory before any switch. No cross-repository change, reviewer approval or production switch is claimed here.

## Rehearsed recovery

The command made temporary local clones of Station and the paired core with separate object stores. It independently changed one child pin, the receipt's core commit, the menu executable bit and the selected manifest, then moved each checkout to its previous base in turn. Each of the six changes failed the intended check. The manifest probe removes the idle CPU exception on a disposable copy. The resulting path plan differs from the original. It restored the saved pair after each intervention and ran the index's own read-only candidate check.

Both frozen pairs and the restored copy agreed on 2,878 station files with 128 executable and 760 core files with 19 executable. The runner listed 101 targets, 167 unit entries and 22 station steps. The two lists, scanner plan, ignore-file plan, harness plan, voice plan and full station preview all matched byte for byte. The digest of `list --json` was `d372dd9c06f3d46da4386cde11659af755302d62d5f59ec6072bf77c2c418e6a`. The scope is registered discovery. Actual execution requires its own case evidence.

If any map, receipt, file mode, selector or test changes unexpectedly, set the candidate evidence aside. Rebuild from the preserved Index checkout and matching local mirrors in an unused path. Keep the paired source versions together. For the reviewed baseline use the Index revision above.

```sh
python3 -IB truth/freeze.py assemble ../evidence/index ../mirrors ../restored-double
python3 -IB truth/freeze.py compare ../evidence/double/manifest.json ../restored-double/manifest.json
unshare -rn python3 -IB ../evidence/index/check-candidate.py ../restored-double/assembly1
```

Stop on any difference. Re-run the full offline case scope on the restored pair before accepting new evidence. Physical station recovery and qualification remain NOT RUN.
