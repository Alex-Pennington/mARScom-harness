# Historical regression challenge

The review command needs a full local Git checkout with the ancestors of `c66edc2`. A shallow clone that cannot resolve an old object provides no proof. Run from this checkout after the [offline baseline](BASELINE.md). Use new directories on a private filesystem.

```sh
set -e
python3 -IB tools/harness.py challenge ../evidence/double/assembly1 ../evidence/challenge-a
python3 -IB tools/harness.py challenge ../evidence/double/assembly2 ../evidence/challenge-b
cmp ../evidence/challenge-a/results.json ../evidence/challenge-b/results.json
cmp truth/challenge-results.json ../evidence/challenge-b/results.json
```

Both assemblies detected **30 of 30** challenges. Results matched byte for byte. The [machine-readable record](challenge-results.json) lists every source revision or job, test identifier and observation. A missing object, changed installed module, unproven assertion, missing control or one missed defect prevents success. A successful challenge tests detection only. It cannot turn the application failures green.

| Count | Fault source | Injection and acceptance |
| ---: | --- | --- |
| 14 | Earlier harness target manifests | Read the parent and fixing commit to confirm the missing edge. Remove that one registration, input or trigger from an in-memory copy. Require the comparator to identify that specific target, prerequisite or selector. Then compare the unchanged copy again. |
| 7 | Historical index run 51923251319 | For each recorded nonzero child exit, replay just that one failure among six synthetic successes under a successful wrapper. Require exactly that case to fail, exit 1 and a green all-success control. This is diagnostic stream replay. The seven browser failures inside one row are not counted again. |
| 9 | Earlier versions of actual harness and ledger modules | In a fresh disposable tree run the current focused test, replace one module with its pre-fix Git blob, run again, restore the blob and rerun. Require PASS, an assertion failure in the named test, then PASS. An import error, fixture error or missing test cannot count. |

The module challenges cover shared evidence, overwritten logs, recording privacy, partial markers, wrong selection, service-manager ownership, build flags, unrecorded facts and mismatched dates. The exact 30 challenge IDs and controls are in the JSON record.

Separate negative controls remove each acknowledged delivery in turn, change the expected screen assertion and limit, lose one direction, alter service source, substitute the wrong core identifier, invalidate stale evidence and interrupt a worker. These check detection. A passing control does not provide an end-to-end result.

```sh
python3 -IB truth/test_activate.py
python3 -IB truth/test_inventory.py
unshare -rn python3 -IB truth/test_verdict.py
```

## One authority and the skip rule

The work branch implements the [owner decision](https://github.com/Alex-Pennington/mARScom-harness/issues/56#issuecomment-8296679421). The isolated runner change is [9c0d357](https://github.com/Alex-Pennington/mARScom-harness/commit/9c0d3576f9fe37db3305445aa84c83f5dee6fdb3). Before dispatch the launcher writes `expected.json` with all selected groups, files and known cases. The worker control reads this record before producing any output. A reasonless skip is NOT RUN. The first exception list needs owner approval. It is empty. This change does not delete the separately owned retired tests or authorize a deployment.

Run the four commands from the review checkout. Use the clean pair made by the baseline. Do not put the working directory under a system temporary directory.

```sh
unshare -rn python3 -IB truth/test_skip_policy.py
unshare -rn python3 -IB truth/test_authority.py --assembly ../evidence/double/assembly1
unshare -rn python3 -IB truth/test_gaps.py
unshare -rn python3 -IB truth/test_repeat_panel.py
```

The installed-runner control creates a temporary clone, adds a two-method fixture in a single-file target and checks the selection before launching it. No existing checkout is edited. One method passes. The other has a description, reports a missing input and skips. The unittest process exits zero. The control also overlays the candidate harness on the disposable copy and runs `python3 -IB tools/harness.py run --no-reuse --no-table unit:standing` there. Both paths agree on the group, skip count, reason and exit. These observations are from the fixture only.

| Evidence | Observation |
| --- | --- |
| Unit log | `OK (skipped=1)` |
| Unit target, file and missing method | NOT RUN |
| Sibling method | PASS |
| Runner summary, child and final exit codes | 2, 2, 2 |
| Cleanup | Confirmed |

The guide-coverage diagnostic shows how the shared exit code is interpreted. A named NOT RUN stays NOT RUN at the top level. An explicit refusal still reports REFUSED, as does exit 2 without a recorded incomplete observation. Both exit 2. An earlier draft reported a refusal for either condition. The correction at `bc0556c` distinguishes them.

The actual decision code lives in `tools/harness.py`. It declares the allowed unit exceptions, evaluates named observations, propagates incomplete children to their file and target, and sets the outcome and exit. Each possible exception binds target, file, method, reported skip reason and a nonblank approval rationale. A fixture with a temporary in-memory approval confirms the accepted skip remains individually visible. A changed field, a missing reason, a bare count, a skipped class or an empty discovery cannot use that exception. Failure and harness error retain their precedence.

The offline collector loads the candidate policy separately from the frozen installation. It uses the installed launcher and returns the candidate's target decisions to the runner before the summary is written. There is no dependency from the deployed runner on `truth/`. Version 2 plans bind the candidate harness digest. The completed report covers its case rows, file groups, raw observations, exit and cleanup. The two report readers check the evidence against these digests without rerunning any tests or recalculating outcomes. The digests detect accidental changes in local storage and do not authenticate an untrusted source.

The controls prevent a second call to the decision function while reading a report. They also detect edited observations, reject an older policy, retain a failure outside the selected catalog files and block a legacy remote success that contains unverifiable skips. Old results remain diagnostic only. Repeat both runs after a policy change. Never convert an earlier PASS to match a new plan.

## Retirement check

The Terminal class in `tests/test_gale_key.py` on assembled Station `dff84a6` had 27 test methods. No such test IDs remain in Station `54a4280` or its assembled copy `9512012`. This is a source comparison only. From a local archive of each assembled station, use its corresponding revision and count the method names without importing the module.

```sh
git show "$REV:tests/test_gale_key.py" | python3 -IB -c '
import ast, sys
tree = ast.parse(sys.stdin.read())
print(sum(isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)) and f.name.startswith("test")
          for c in tree.body if isinstance(c, ast.ClassDef) and c.name == "Terminal"
          for f in c.body))'
```
