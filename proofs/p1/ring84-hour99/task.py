"""One segment of the P1 ring comparison: 60 s of the 2047 pattern in one mode, sent once, through the bench cable, and
received by the baseline and the candidate live receiver from the same file.

    python3 -I task.py --mode 600S --segment 7 --seed 840607 --attempt-dir OUT --work-dir WORK

The signal is made as greybeard-radioberry tools/bench_set.py makes an hour (the transmitter of the baseline build at
9,600 Hz, trimmed, brought to 48 kHz, padded to whole packets of the player), the cable is tools/bench_sim.py hour (the
player's own filter, 20 Hz offset, 50 ppm clock error, 40 dB in 3 kHz) with the noise seeded by the task, and each
receiver is fed by the modem's conformance/stream_rx.py as tools/hours_decode.py feeds it.

Exit 0: both receivers were run and result.json says what they delivered, right or wrong. Exit 3: the stream path could
not set itself up (ports, the Appendix A DTE); the attempt holds no measurement and is tried again.
"""
import argparse
import json
import math
import os
import resource
import sys
import time
import wave
import zlib
from pathlib import Path

HERE = Path(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [str(HERE), str(HERE / "conformance"), str(HERE / "pylib"), str(HERE / "rb")]
sys.dont_write_bytecode = True

import hour99 as H  # noqa: E402

FS = 9600                  # bench_set.FS
SETUP_FAULTS = ("would not start", "did not come up")


def make_signal(R, np, bench_set, mode, data, work):
    """bench_set.py main(), for one payload: transmit, trim the silence, 48 kHz, whole packets of the player."""
    kind, (n, il) = H.receiver(mode), H.split(mode)
    tools = R.Tools(HERE / "build-base")
    raw, low, high, out = (work / x for x in ("tx.wav", "low.wav", "high.wav", "signal.wav"))
    (work / "in.bin").write_bytes(data)
    cmd = {"serial": ["modem_tx_wav", "--mode", mode, work / "in.bin", raw],
           "appc": ["appc_tx", "--mode", H.tool_name(mode), "--out-rate", FS, "--in", work / "in.bin", "--out", raw],
           "appd": ["m110d_tx", "--wid", n, "--interleaver", dict(U="us", S="s", M="m", L="l").get(il), "--rate", FS,
                    "--in", work / "in.bin", "-o", raw]}[kind]
    r = R._run([tools.require(cmd[0]), *cmd[1:]])
    if r.returncode:
        raise SystemExit(f"{mode}: {cmd[0]} exit {r.returncode}: {r.stderr[-300:]}")
    R.convert_wav(raw, low, FS, remove_src=True)
    w = R.Wav(low)
    x = w.read(0, w.n)
    on = np.flatnonzero(x)
    trimmed = R.WavWriter(low, FS)
    trimmed.write(x[on[0]:on[-1] + 1])
    trimmed.close()
    samples = R.convert_wav(low, high, 48000)
    w, o = R.Wav(high), R.WavWriter(out, 48000)
    for at in range(0, w.n, 1 << 20):
        o.write(w.read(at, at + (1 << 20)))
    o.write(np.zeros(-samples % bench_set.PACKET, "<i2"))
    o.close()
    high.unlink()
    low.unlink()
    return out


def cable(np, S, source, dest, seed):
    """bench_sim.py hour(), line for line, with the noise generator seeded by the task instead of the fixed 7."""
    rate, pad, step = 1 + S.CLOCK_PPM * 1e-6, 4800, 10 * S.FS
    rng, noise, done, held, first = np.random.default_rng(seed), None, 0, np.zeros(pad, complex), -pad
    pieces = S.pieces(source)
    with wave.open(str(dest), "wb") as w:
        w.setparams((1, 2, S.FS, 0, "NONE", ""))

        def out(x):
            x = x + noise * rng.normal(size=len(x))
            w.writeframes(np.rint(np.clip(x * 5, -1, 1) * 32767).astype("<i2").tobytes())
        ended = False
        while not ended:
            new = [held]
            while not ended and first + sum(map(len, new)) < (done + step) * rate + pad:
                z = next(pieces, None)
                ended = z is None
                new.append(np.zeros(pad, complex) if ended else z)
            held = np.concatenate(new)
            if noise is None:
                x = held[pad:pad + 20 * S.FS]
                noise = math.sqrt(float(np.vdot(x, x).real) / len(x) / 2 / 10 ** (H.SNR_DB / 10) * 8)
                out(np.zeros(5 * S.FS))
            count = int((first + len(held) - pad) / rate) - done if ended else step
            for n in np.array_split(np.arange(done, done + count), max(1, -(-count // step))):
                out((S.at_times(held, n * rate - first) * np.exp(2j * np.pi * S.OFFSET_HZ * n / S.FS)).real)
            done += count
            drop = int(done * rate) - pad - first
            held, first = held[drop:].copy(), first + drop
        out(np.zeros(5 * S.FS))


def receive(R, stream_rx, mode, arm, audio, work, sent):
    tools = R.Tools(HERE / f"build-{arm}")
    before, began = resource.getrusage(resource.RUSAGE_CHILDREN), time.monotonic()
    rec = dict(binary=H.sha256(tools.require(dict(serial="m110_lan", appc="appc_rx", appd="m110d_rx")[H.receiver(mode)])
                               .read_bytes()), failed=None)
    got = b""
    (work / arm).mkdir(parents=True)
    try:
        path, status, _ = stream_rx.receive_stream(dict(family=H.receiver(mode)), tools, audio, work / arm, {})
        got = Path(path).read_bytes()
        rec.update(found=H.found_mode(H.receiver(mode), status.get("mode_decoded")), messages=status["messages"],
                   eom=bool(status["eom"]))
    except R.RunError as e:
        if any(f in str(e) for f in SETUP_FAULTS):
            raise SystemExit(3)
        rec.update(failed=str(e)[-400:], found="none", messages=0, eom=False)
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    rec.update(H.errors(sent, got), got_sha256=H.sha256(got), got_bytes=len(got),
               cpu_s=round(after.ru_utime + after.ru_stime - before.ru_utime - before.ru_stime, 3),
               wall_s=round(time.monotonic() - began, 3), maxrss_kib=after.ru_maxrss)
    rec["exact"] = H.exact(mode, rec)
    return rec, got


def main():
    p = argparse.ArgumentParser()
    for name in ("--mode", "--segment", "--seed", "--attempt-dir", "--work-dir"):
        p.add_argument(name, required=True)
    a = p.parse_args()
    mode, segment, seed = a.mode, int(a.segment), int(a.seed)
    if mode not in H.MODES or not 0 <= segment < H.SEGMENTS or seed != H.seed(mode, segment):
        sys.exit(f"not a task of this job: {mode} {segment} {seed}")
    attempt, work = Path(a.attempt_dir), Path(a.work_dir)
    attempt.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    import runner_lib as R
    import stream_rx
    import bench_set
    import bench_sim as S
    np = R.np
    data = H.payload(mode, segment)
    start = H.phase(mode, segment)
    assert data == bench_set.pattern_bytes(np, start + len(data), H.order(mode))[start:], "pattern differs from bench_set"
    t0 = time.monotonic()
    signal = make_signal(R, np, bench_set, mode, data, work)
    audio = work / "cable.wav"
    cable(np, S, str(signal), audio, seed)
    made_s = round(time.monotonic() - t0, 3)
    result = dict(schema="p1-ring84-segment/1", mode=mode, segment=segment, seed=seed, phase=start, bytes=len(data),
                  segment_s=H.SEGMENT_S, payload_sha256=H.sha256(data), signal_sha256=H.sha256(signal.read_bytes()),
                  input_sha256=H.sha256(audio.read_bytes()), input_bytes=audio.stat().st_size, make_s=made_s,
                  order=list(H.ARMS) if seed % 2 == 0 else list(H.ARMS[::-1]), arms={})
    signal.unlink()
    for arm in result["order"]:
        rec, got = receive(R, stream_rx, mode, arm, audio, work, data)
        result["arms"][arm] = rec
        (attempt / f"got-{arm}.z").write_bytes(zlib.compress(got, 9))
    b, c = result["arms"]["base"], result["arms"]["cand"]
    keys = ("got_sha256", "found", "messages", "eom", "failed")
    result["identical"] = all(b[k] == c[k] for k in keys)
    with open(HERE / "pins.json") as f:
        result["pins"] = json.load(f)["commits"]
    (attempt / "result.json").write_text(json.dumps(result, indent=1, sort_keys=True) + "\n")
    print(json.dumps(dict(mode=mode, segment=segment, identical=result["identical"],
                          exact={k: v["exact"] for k, v in result["arms"].items()})))
    return 0


if __name__ == "__main__":
    sys.exit(main())
