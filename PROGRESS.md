# Progress

## 2026-12-28 — marscom-harness-chat-handoff

**What changed**
- `tools/run_record.py` writes one JSON record per run and sends it to the `mARScom-results.git` bare repo on Saga (or `MARSCOM_RESULTS`). Each record ties to the exact release at start and end, the nine pins, and a checksum of the local evidence list. `show`, `verify`, `send` and `where` read it back.
- The lead corrected the first version (recordings are never opened or hashed; one row per step; stronger signal handling) and added `rows_added` to `verify`. Both are merged on main.
- Contracts lists `run_record.py` in `H.layers.json`. Station installs it; its menu test sets `MARSCOM_RESULTS=off`.
- Index PR 82 is closed, not merged.

**What was verified**
- `python3 tests/test_run_record.py` on host munin, revision 6865079, tree b42884b: 32 tests OK, exit 0.
- Controller-layer failure on candidate 2: cause is the missing Python module `serial` in the cloud container. After installing it, baseline and changed code both pass 4/4. The run record change did not cause it.
- Saga runs at 2026-12-28 04:08 to 08:40 UTC show "exact release".

**What is next**
- The lead (tyr-marscom-orchestrator-1227-1635) sets `MARSCOM_AGENT` on Saga and runs `python3 -I tools/run_record.py verify RUN` for the final T0, T1 and T6 of candidate 5. No issue filed; the lead owns it.
- Saga runs carry no agent name yet.
- Evidence archive stays private in an unsent Gmail draft; raw logs are not published.
