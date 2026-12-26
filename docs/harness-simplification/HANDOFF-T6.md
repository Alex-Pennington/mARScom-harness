# Handoff: put T6 back

26 December 2026. For the next agent or person. Read this before `HANDOFF.md`.

## What the owner decided

- T6 goes back to what it did in the old repository: T0, then T1, then the 22 station steps.
- The 2.5-hour mode test (`t1:110d-full`) was never approved as a part of T6. It is a separate test.
- Do not push to the Munin branches (Harness PR 5, Station PR 108).
- Which computer runs T0 and T1 is not the issue. What T6 does is.
- The owner is tired of audits. Make T6 work before any other simplification work.

## State

| Item | State |
|---|---|
| [Station PR 109](https://github.com/Alex-Pennington/mARScom-station/pull/109), commit `2c26298` | The fix. Draft, not merged. It changes a MENU file, so the owner must agree first |
| [Harness PR 24](https://github.com/Alex-Pennington/mARScom-harness/pull/24) | Issues 6 and 7: records and two read-only tools. Draft. Changes nothing that runs |
| [Harness PR 5](https://github.com/Alex-Pennington/mARScom-harness/pull/5) and [Station PR 108](https://github.com/Alex-Pennington/mARScom-station/pull/108) | Another session's drafts. As they are, they put 17 more T1 targets, with the 2.5-hour one, in each T6. Do not merge them as they are. PR 109 replaces their T6 part; the owner has not yet said to close them |

## What Station PR 109 does

- T0 and T1 run on the computer that runs the menu. A red one stops T6 before a station is touched.
- A tier that passed on the same station tree and the same core tree is not run again.
- `T6_NO_T0_T1=1` (the station part only) works in the suite again. It exits 2, because a step not run is not a pass.
- No GitHub test result is read. No station step, order or limit changes.

It does not remove the check that the checkout is the published pair. `tools/suite_release.py` and the pins in
`tools/station_read.py` still read the index on GitHub, so T6 still needs the internet to start.

## Tested, and not tested

Tested with fake stations and no network, on a suite assembled from the published pins with Station at `2c26298`:
242 of 242 menu tests pass. `test_harness` (2) and `test_no_service_names` (1) have failures that Station `main` has too
with that index.

Not tested: T0, T1 and T6 themselves. The work container cannot run them. T1 needs a systemd user session. T0 needs the
core commit below. T2, T3 and the station steps need Gangleri and Har.

## Next steps, in order

1. The owner reads and agrees to Station PR 109. Then merge it.
2. The published index still pins Station `652135c`, which is older than Station `main`. T6 gets the fix only when the index
   pins a Station commit that has it. Index PR 56 holds a newer set of pins, but its Station pin, `e0e15d6`, does not have the
   fix either.
3. On the test computer, before the first run, T0 needs `~/phoenix_nest_mars` with commit
   `84aa5dd3e3d3a89eb6201117f5a8654857bf80e2`. This command prints nothing and exits 0 when it is there:
   `git -C ~/phoenix_nest_mars cat-file -e 84aa5dd3e3d3a89eb6201117f5a8654857bf80e2`
4. In the assembled `station` folder, check the bench tiers first: `python3 -IB tools/harness.py run t0 t1 --slot choice6`.
   A pass here is reused by T6.
5. Run T6: `scripts/test-menu.sh 6`. It transmits into the dummy loads, so a person starts it. This run is the proof. Without
   it, the fix is not proven.
6. After T6 passes, the owner decides whether to close Harness PR 5 and Station PR 108, and whether issue 8 onward continues.

## Known traps

- The GitHub wait is in Station `main`, not in the published pin `652135c`. The published one runs both tiers again each time
  and refuses `T6_NO_T0_T1`.
- `harness.py run` without `--no-reuse` can still reuse a local result by station commit alone, which does not name the core.
  The menu passes `--no-reuse` and does its own check. Fix this in `harness.py` if that command is used as proof.
- `station_read.py --hosted-suite` is still there, but the menu does not call it. Remove it later with its tests.
