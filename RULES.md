# Rules of the harness

T6 qualifies the suite. A change here can hide a fault in every other repo, so these rules apply to each change.

## Only the owner decides

- What a step proves, and its pass limit.
- The list and the order of the steps.
- A step or a check that is removed, skipped or made less strict.

A pull request that touches one of these says so in its first line, and is not merged before the owner agrees.

## Always

- When a test fails, repair the program. Do not change the test to make it pass.
- A step that cannot run is a failure. It is never a pass.
- A step finds an element by its tag, presses its key, and reads the output of a tag or the operator API. It does not read the words of one language.
- The same test runs against a simulated station and a real one. Only the address changes.
- A step uses only the interfaces in mARScom-contracts. It does not import a program, open its database or read its private files.
- No step imports another step. Common code is in one lower layer.
- No frequencies, station calls, keys, addresses or recordings are in this repo.

## Free to change

- Repairs, clearer messages, speed and structure, when the same checks give the same results.
