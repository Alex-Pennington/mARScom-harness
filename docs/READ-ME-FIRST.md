# Offline harness review

Read [the January 2 results and commands](../truth/REVIEW.md) first. All work remains in drafts. The unchanged Index at `98b9e4a` pins Harness `108ba2c`, including #65 and the current path rule. The earlier overlays are unnecessary. Main and deployed stations stay unchanged. The only accepted skip policy for #56 is [the owner decision](https://github.com/Alex-Pennington/mARScom-harness/issues/56#issuecomment-8296679421). Its exception list is empty.

## Reproduce

For a component worktree use [the single-repository command](../truth/LOCAL.md#check-changes-from-one-repository). Follow [the input procedure](../truth/BASELINE.md) first. Use disposable Linux workspaces with local dependencies. Keep generated receipts, file names, logs and input data private. Pinned source copies are distinct from the review checkout where these commands run.

```sh
umask 077
bash truth/baseline.sh ../sources ../mirrors ../evidence
A=$(realpath ../evidence/double/assembly1)
INDEX=$(realpath ../evidence/index)
python3 -IB tools/harness.py change --root "$A/station" --base HEAD --preview
python3 -IB tools/harness.py change --root "$A/station" --base HEAD
python3 -IB tools/harness.py change --root "$A/station" --scope simulation --index "$INDEX" --preview
python3 -IB tools/harness.py change --root "$A/station" --scope t6
```

For a real change check, make a disposable copy of the pair, edit that copy and set `A` accordingly. Use the local integration ref for committed changes. A clean diff or incomplete run never counts as qualification. T6 is a refusal check with no station access. A separate UI audit reference at `84aa5dd3e3d3a89eb6201117f5a8654857bf80e2` belongs in the local audit checkout. No command needs a hosted result.

| Evidence or symptom | Next action |
| --- | --- |
| REFUSED or missing source | Check the paired index, exact Git revisions and mirrors. Rebuild in a new directory. |
| HARNESS, timeout, ambiguous receipts or lost worker | Inspect the retained supervisor and child logs. Confirm cleanup. Block station work and return the fault to the harness owner. |
| FAIL | Keep the failing child log and send the reproduction to the program owner. Rerun the same check on the repair. |
| NOT RUN | Read the missing prerequisite or skip reason. Supply the exact input and repeat. No blanket exceptions. |
| Uncertain reuse | Use the fresh path and invalidate the private feedback cache. Never import a live or timed result. |
| Unexplained difference or missing obligation | Stop the cutover. Keep all original checks, directions and order. Reapply the last approved matching pair. |

Exit 1 takes precedence over 5, then 2, then 0. Each command prints the run location. `inputs.json` explains selection and exclusions. `plan.json` identifies expected work. `result.json` carries the harness decision and links to local evidence. Use [the local runner](../truth/LOCAL.md), [real process panel](../truth/ACTIVATE.md), [shadow comparisons](../truth/SHADOW.md), [ownership rehearsal](../truth/OWNERSHIP.md), [historical challenge](../truth/PROOF.md) and [fault register](found-faults.md). Earlier measurements on other pairs are historical only.

## Decision texts for Alex

**#19 — Hold the current defaults.** Authorize a switch only after independent offline reproduction, a reviewed obligation-by-obligation comparison, measured work savings, confirmed cleanup, restoration of the previous pair and all required operator evidence. Keep the old command selectable. A false green, missing case, unexpected reuse or unsafe hand-back requires stopping new work, retaining the evidence, reverting the gate and restoring both approved pins together. The disposable rehearsal below exercises the rollback, never a deployed target.

**#23 — Keep qualification open.** Accept only the documented offline comparison and rollback scope after independent review. Require explicit acceptance of every residual difference and fresh two-station evidence for live paths before any broader approval. No hardware run, retirement, release switch or merge is authorized by this text.

```sh
unshare -rn python3 -IB truth/ownership.py "$INDEX" ../evidence/double >../ownership.json
```

Expect exit 2 with `rollback=verified` while retirement is withheld. A refusal without a complete report is a failed rehearsal. To reverse the local experiment, discard the disposable pair and review index, and use the last independently verified source set. Keep the existing installation untouched.
