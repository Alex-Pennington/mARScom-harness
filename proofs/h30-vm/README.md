# Proof for issue #30: choice 6 stops and names a transmit service that is not active

This proof is evidence for the issue, not a new step of T6, and it changes no test. It runs on Munin in one virtual computer. No station is reached: the names `gangleri` and `har` resolve to the virtual computer through `ssh_config` and the `bin/ssh` wrapper, and every log shows `ssh -G` for both names.

What runs for real:

- The check: `tools/frontend_leg.py` `check_keyers()` with `tools/station_read.py`, from the assembled set (station 30f1ea1, harness 2ef2228), with real ssh and the real `systemctl show`.
- The three units, installed in the virtual computer at run time by the set's own installers:
  - `gale-key` and `gale-key-approver` by `scripts/install_gale_key.sh`, with a made-up SCU-17 serial, so that no PTT port matches.
  - `gale-appa-tx` by `install_modems.sh` `appa_unit`, from two made-up input files: a radio table with the invented radio `vm30radio`, and the guest's `gale-rx.conf` with only its radio line changed, used for the render only. No line of an installer is changed.

The image is an overlay on `~/marscom-old/clean-install-next/vm/next.qcow2`, whose sha256 is checked before and after the run. The guest gets no radio, no sound device and no USB device. Its user-mode network is restricted (`restrict=on`) and forwards only 127.0.0.1:22130 to the guest's ssh. Guest sudo comes from a NOPASSWD drop-in that `fixture.py` writes into the overlay with qemu-nbd before the boot.

Cases and their logs in `logs/`:

| Case | Expected | Log |
|---|---|---|
| green | all three units loaded and active, then exit 0 | `h30-green.log` |
| red, one unit at a time (3 cases) | unit stopped; exit 2, and the refusal names that unit and its state; after a restart, exit 0 | `h30-red-<unit>.log` |
| dead-har | har mapped to a closed port; exit 2, "har cannot be asked" | `h30-dead-har.log` |
| not-installed | gale-appa-tx removed (LoadState not-found); exit 0; then reinstalled | `h30-not-installed.log` |

Because both station names reach the one virtual computer, each refusal names the unit once per station.

Limits:

- It shows that the check reads the unit state correctly and stops with the unit named. It does not show that the services can key a radio.
- It runs `check_keyers()` directly. The gating to choice 6 (`under_t6`) and the order of the choice 6 steps (`scripts/test-menu.sh`: T2, then the front end with this check, then EMCON, then T3) come from reading the code, not from this run.

Before the repair: harness 46030bb^ (7c1b916) has no `check_keyers` and no `KEYERS`, so a run of choice 6 went on to T3. That comes from reading the code and is not a red run.

Run: `nice -n 19 bash run.sh` in a folder that holds the job key `id_job`, which is not in this repo, and a copy of the set at the paths written in the scripts.
