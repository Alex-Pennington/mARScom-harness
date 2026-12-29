# 99-hour runs

Written by `ledger/view.py` from the ledger. Do not edit.

99 modes x 60 separate transmissions of 60 s. NOT a continuous hour.

"passed" means: all 99 modes identical between baseline and candidate, 5940 of 5940 segments accepted.
A pass belongs to the commit AND to what was switched on.

Limits of every run:

- not a continuous hour of reception: each mode is 60 separate transmissions of 60 s
- one simulated channel only, the bench cable (20 Hz offset, 50 ppm clock error, 40 dB in 3 kHz): no MIL-STD table channel
- no radio, real time, interoperability or speed

## Which core commit last passed

- 7277795f3b98a300d80f2be224141048cc38aed0
- run core1228-hour99-v1, ended 2026-12-29T03:44:24Z
- switched on: 75 bps excision repair (PR #93; by inference from an x86 model, only 4 of 120 segments at 75 bps reach the repaired path, and they were already exact without it; identical shows no harm there, not that the repair acted) (default build)
- passed means the candidate delivered the same as the baseline; exact segments: baseline 5940, candidate 5940, of 5940

## Runs, newest first

### core1228-hour99-v1: passed

- Date: 2026-12-29T01:21:44Z to 2026-12-29T03:44:24Z
- Processor: Raspberry Pi 4 Model B, aarch64, kernel 6.18.65+rpt-rpi-v8, Python 3.13.5
- Baseline: 8441166b4dd64f29d19ceba52734959649945981
  - flags: none
  - features on: none (default build)
  - NOT exercised: nothing listed
- Candidate: 7277795f3b98a300d80f2be224141048cc38aed0
  - flags: none
  - features on: 75 bps excision repair (PR #93; by inference from an x86 model, only 4 of 120 segments at 75 bps reach the repaired path, and they were already exact without it; identical shows no harm there, not that the repair acted) (default build)
  - NOT exercised:
    - Viterbi survivor ring (PR #90): macro M110A_RESEARCH_SURVIVOR_RING not set
    - Appendix C buffered probe recovery (PR #91): RxConfig::busy_recovery is off by default
- Segments accepted: 5940 of 5940
- Modes: 99 identical, 0 differs, 0 failed, 0 incomplete
- Exact segments: baseline 5940, candidate 5940
- Missing segments: none
- Evidence:
  - [cluster pull request](https://github.com/Alex-Pennington/greybeard-pi-cluster/pull/96)
  - [end report](https://github.com/Alex-Pennington/greybeard-pi-cluster/pull/96#issuecomment-8173528016)
  - [summary](ledger/core1228-hour99-summary.json)
  - [per-mode digests](ledger/core1228-hour99-v1-detail.json)
  - [P0 receipt](p0/receipts/p0-core1228-hour99-20261228T224707Z.json)
  - [ledger](ledger/core1228-hour99.json)

### ring84-hour99-v3: passed

- Date: 2026-12-28T17:08:40Z to 2026-12-28T19:31:04Z
- Processor: Raspberry Pi 4 Model B, aarch64, kernel 6.18.65+rpt-rpi-v8, Python 3.13.5
- Baseline: 8441166b4dd64f29d19ceba52734959649945981
  - flags: none
  - features on: none (default build)
  - NOT exercised: nothing listed
- Candidate: 10108a145847b6289dad0a79e87206e9a10f9016
  - flags: -DM110A_RESEARCH_SURVIVOR_RING
  - features on: Viterbi survivor ring (PR #90; 12 serial modes only)
  - NOT exercised:
    - the survivor ring in 87 modes (the 86 Appendix C and D modes: both arms ran a byte-identical receiver there; and 4800S: it is uncoded, so the decoder is not used). It is exercised in 12 serial modes
    - the candidate's default build, ring off
- Segments accepted: 5940 of 5940
- Modes: 99 identical, 0 differs, 0 failed, 0 incomplete
- Exact segments: baseline 5940, candidate 5940
- Missing segments: none
- Evidence:
  - [cluster pull request](https://github.com/Alex-Pennington/greybeard-pi-cluster/pull/94)
  - [end report](https://github.com/Alex-Pennington/greybeard-pi-cluster/pull/94#issuecomment-8162045488)
  - [summary](ledger/ring84-hour99-v3-summary.json)
  - [per-mode digests](ledger/ring84-hour99-v3-detail.json)
  - [P0 receipt](p0/receipts/p0-ring84-hour99-20261228T171412Z.json)
  - [ledger](ledger/ring84-hour99.json)

### ring84-hour99-v2: incomplete

- Date: 2026-12-28T13:17:24Z to 2026-12-28T15:51:02Z
- Processor: Raspberry Pi 4 Model B, aarch64, kernel 6.18.65+rpt-rpi-v8, Python 3.13.5
- Baseline: 8441166b4dd64f29d19ceba52734959649945981
  - flags: none
  - features on: none (default build)
  - NOT exercised: nothing listed
- Candidate: 10108a145847b6289dad0a79e87206e9a10f9016
  - flags: -DM110A_RESEARCH_SURVIVOR_RING
  - features on: Viterbi survivor ring (PR #90; 12 serial modes only)
  - NOT exercised:
    - the survivor ring in 87 modes (the 86 Appendix C and D modes: both arms ran a byte-identical receiver there; and 4800S: it is uncoded, so the decoder is not used). It is exercised in 12 serial modes
    - the candidate's default build, ring off
- Segments accepted: 5936 of 5940
- Modes: 97 identical, 0 differs, 0 failed, 2 incomplete
- Exact segments: baseline 5936, candidate 5936
- Missing segments: 4, in 2 modes
  - 75L: 11, 27, 30
  - 75S: 43
- Evidence:
  - [cluster pull request](https://github.com/Alex-Pennington/greybeard-pi-cluster/pull/93)
  - [end report](https://github.com/Alex-Pennington/greybeard-pi-cluster/pull/93#issuecomment-8156262540)
  - [summary](ledger/ring84-hour99-v2-summary.json)
  - [per-mode digests](ledger/ring84-hour99-v2-detail.json)
  - [P0 receipt](p0/receipts/p0-ring84-hour99-20261228T130019Z.json)
  - [ledger](ledger/ring84-hour99.json)

### ring84-hour99-v1: stopped, not a result

- Date: 2026-12-28T12:51:21Z to 2026-12-28T13:03:47Z
- Processor: Raspberry Pi 4 Model B, aarch64, kernel 6.18.65+rpt-rpi-v8, Python 3.13.5
- Baseline: 8441166b4dd64f29d19ceba52734959649945981
  - flags: none
  - features on: none (default build)
  - NOT exercised: nothing listed
- Candidate: 10108a145847b6289dad0a79e87206e9a10f9016
  - flags: -DM110A_RESEARCH_SURVIVOR_RING
  - features on: Viterbi survivor ring (PR #90; 12 serial modes only)
  - NOT exercised:
    - the survivor ring in 87 modes (the 86 Appendix C and D modes: both arms ran a byte-identical receiver there; and 4800S: it is uncoded, so the decoder is not used). It is exercised in 12 serial modes
    - the candidate's default build, ring off
- Segments accepted: 131 of 5940
- Modes: 0 identical, 0 differs, 0 failed, 99 incomplete
- Exact segments: baseline 131, candidate 131
- Missing segments: 5809, in 99 modes
  - no accepted segment at all: 86 modes
  - 75S: 43
  - 75L: 11, 27, 30
  - 150S: 2-59
  - 150L: 1-59
  - 300S: 2-59
  - 300L: 1-59
  - 600S: 2-59
  - 600L: 2-59
  - 1200S: 1-59
  - 1200L: 1-59
  - 2400S: 1-59
  - 2400L: 1-59
  - 4800S: 1-59
- Evidence:
  - [cluster pull request](https://github.com/Alex-Pennington/greybeard-pi-cluster/pull/92)
  - [end report](https://github.com/Alex-Pennington/greybeard-pi-cluster/pull/92#issuecomment-8151757384)
  - [summary](ledger/ring84-hour99-v1-summary.json)
  - [per-mode digests](ledger/ring84-hour99-v1-detail.json)
  - [ledger](ledger/ring84-hour99.json)
  - No P0 receipt is linked to this run.

## Core commits

### 8441166b: modem main before PR #93

- Commit: 8441166b4dd64f29d19ceba52734959649945981
- Only served as the baseline: exact in 5940 of 5940 accepted segments in core1228-hour99-v1. No passing run as candidate.

### 10108a14: PR #90 head

- Commit: 10108a145847b6289dad0a79e87206e9a10f9016
- Passed as candidate in ring84-hour99-v3, with this switched on: Viterbi survivor ring (PR #90; 12 serial modes only).
- Runs as candidate, newest first:
  - ring84-hour99-v3: passed; switched on: Viterbi survivor ring (PR #90; 12 serial modes only)
  - ring84-hour99-v2: incomplete; switched on: Viterbi survivor ring (PR #90; 12 serial modes only)
  - ring84-hour99-v1: stopped, not a result; switched on: Viterbi survivor ring (PR #90; 12 serial modes only)
- Its default build has no run.

### 95399150: PR #91 head

- Commit: 95399150d23827278cef861b7bb5316a81360720
- Has no run.

### e51e98ab: main after PR #93, the 75 bps repair

- Commit: e51e98abe527e99fb74af5f0545552edd6b6795a
- Has no run.

### 7277795f: PRs #90, #91 and #93 together, branch candidate/1228

- Commit: 7277795f3b98a300d80f2be224141048cc38aed0
- Passed as candidate in core1228-hour99-v1, with this switched on: 75 bps excision repair (PR #93; by inference from an x86 model, only 4 of 120 segments at 75 bps reach the repaired path, and they were already exact without it; identical shows no harm there, not that the repair acted) (default build).
- Runs as candidate, newest first:
  - core1228-hour99-v1: passed; switched on: 75 bps excision repair (PR #93; by inference from an x86 model, only 4 of 120 segments at 75 bps reach the repaired path, and they were already exact without it; identical shows no harm there, not that the repair acted) (default build)
