#!/usr/bin/env python3
"""linkstop vm30 fixture: guest sudo without a password, written into OUR overlay only, before the boot.
Method of the lateproof job's test_gale_key_late_controller_qemu.py (fixture step; read-only reference
tmp-lateproof-qemu.py). Started by run.sh only.

  fixture.py attach-write   attach vm30/overlay.qcow2 read-write with sudo -n qemu-nbd on /dev/nbd9 (refused when
                            busy), mount its root file system under vm30/mnt (nosuid,nodev,noexec), write
                            /etc/sudoers.d/90-linkstop-fixture "member ALL=(ALL) NOPASSWD: ALL" (0440, visudo -cf),
                            unmount, disconnect, prove the device free again. Everything is undone in finally.
  fixture.py release        the trap's backstop: unmount vm30/mnt if mounted, disconnect /dev/nbd9 only when its
                            server is our own qemu-nbd on our overlay, then check the device is free.

Exit 0 done; exit 3 CANNOT RUN (the reason is printed). Touches no file but the overlay: never next.qcow2.
A device that another job's server holds is never disconnected: nbd9 is disconnected only when its server's
command line is exactly ours.
"""
import os
import re
import signal
import stat
import subprocess
import sys
import time

W = "/home/rayven/skuld-agents/linkstop/vm30"
OVERLAY = W + "/overlay.qcow2"
MNT = W + "/mnt"
DEV = "/dev/nbd9"
NAME = "nbd9"
USER = "member"
DROP = "etc/sudoers.d/90-linkstop-fixture"
TEXT = ("# linkstop vm30 fixture, written into a throwaway overlay before its boot: not a change to a station.\n"
        f"{USER} ALL=(ALL) NOPASSWD: ALL\n")


class CannotRun(Exception):
    pass


def sh(cmd, check=True, timeout=120):
    r = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)
    if check and r.returncode != 0:
        raise CannotRun(f"{' '.join(cmd[:4])}: exit {r.returncode}: {r.stdout.decode(errors='replace')[-400:]}")
    return r


def is_free():
    try:
        size = open(f"/sys/block/{NAME}/size").read().strip()
    except OSError:
        return False
    return not os.path.exists(f"/sys/block/{NAME}/pid") and size == "0"


def server_argv():
    try:
        pid = int(open(f"/sys/block/{NAME}/pid").read())
        return [a.decode(errors="replace") for a in open(f"/proc/{pid}/cmdline", "rb").read().split(b"\0") if a]
    except (OSError, ValueError):
        return None


def server_is_ours():
    """The device's server is a qemu-nbd with exactly our command line: name, --connect, --format, our overlay."""
    a = server_argv()
    return bool(a) and len(a) == 4 and os.path.basename(a[0]) == "qemu-nbd" and \
        a[1:] == [f"--connect={DEV}", "--format=qcow2", os.path.realpath(OVERLAY)]


def wait_ours():
    t = time.monotonic()
    while time.monotonic() - t < 15:
        try:
            size = open(f"/sys/block/{NAME}/size").read().strip()
        except OSError:
            size = "0"
        if server_is_ours() and size != "0":
            return True
        time.sleep(0.5)
    return False


def is_mounted():
    return sh(["findmnt", "-n", "--mountpoint", MNT], check=False).returncode == 0


def release():
    if is_mounted():
        sh(["sudo", "-n", "umount", MNT], check=False)
        if is_mounted():
            raise CannotRun(f"{MNT} is still mounted after umount; not booting")
    if os.path.exists(f"/sys/block/{NAME}/pid") and not is_free():
        if not server_is_ours():
            raise CannotRun(f"{DEV} is served by something that is not our qemu-nbd: left alone, not booting")
        sh(["sudo", "-n", "qemu-nbd", "--disconnect", DEV], check=False)
    t = time.monotonic()
    while time.monotonic() - t < 15 and not is_free():
        time.sleep(0.5)
    if not is_free():
        raise CannotRun(f"{DEV} is not free after qemu-nbd --disconnect (pid file or size left); not booting")


def inside(*parts):
    """MNT/parts, refused when any component below the mountpoint is a symlink or the real path leaves MNT."""
    top = os.path.realpath(MNT)
    path = MNT
    for part in parts:
        for piece in part.split("/"):
            path = os.path.join(path, piece)
            try:
                st = os.lstat(path)
            except FileNotFoundError:
                continue
            if stat.S_ISLNK(st.st_mode):
                raise CannotRun(f"{path[len(MNT):]} in the mounted image is a symlink: not followed")
    real = os.path.realpath(path)
    if real != top and not real.startswith(top + os.sep):
        raise CannotRun(f"{path[len(MNT):]} in the mounted image leaves the mountpoint: refused")
    return path


# Run as root: each component opened O_NOFOLLOW from the mountpoint; the file created O_EXCL|O_NOFOLLOW.
HELPER = (
    "import os,sys\n"
    "mnt,rel,text=sys.argv[1:4]\n"
    "parts=rel.split('/')\n"
    "fd=os.open(mnt,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)\n"
    "for p in parts[:-1]:\n"
    "    nfd=os.open(p,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)\n"
    "    os.close(fd)\n"
    "    fd=nfd\n"
    "f=os.open(parts[-1],os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o440,dir_fd=fd)\n"
    "os.write(f,text.encode('ascii'))\n"
    "os.fchown(f,0,0)\n"
    "os.fchmod(f,0o440)\n"
    "os.fsync(f)\n"
    "os.close(f)\n")


def write_dropin():
    """True when the mounted file system is the root and the drop-in is in place."""
    for sub in ("", "@"):
        root = os.path.join(MNT, sub) if sub else MNT
        if not (os.path.isdir(root) and not os.path.islink(root) and os.path.isdir(os.path.join(root, "etc", "sudoers.d"))
                and os.path.isfile(os.path.join(root, "etc", "passwd"))):
            continue
        pre = [sub] if sub else []
        rel = "/".join(pre + [DROP])
        inside(*pre, "etc", "sudoers.d")
        pw = open(inside(*pre, "etc", "passwd"), encoding="utf-8", errors="replace").read()
        if not re.search(rf"^{USER}:[^:]*:\d+:\d+:[^:]*:/home/", pw, re.M):
            raise CannotRun(f"the image has no user {USER} with a home under /home")
        tmp = W + "/tmp/sudoers.fixture"
        with open(tmp, "w", encoding="ascii") as f:
            f.write(TEXT)
        sh(["visudo", "-c", "-q", "-f", tmp])
        target = inside(rel)
        if os.path.lexists(target):
            have = sh(["sudo", "-n", "cat", target]).stdout.decode(errors="replace")
            if have != TEXT:
                raise CannotRun(f"/{DROP} is in the overlay already with other text: refused")
            print("fixture: the drop-in was already in the overlay with our text (an earlier run)")
        else:
            sh(["sudo", "-n", "python3", "-I", "-c", HELPER, MNT, rel, TEXT])
            print(f"fixture: wrote /{DROP} (0440) into the overlay")
        return True
    return False


def attach_write():
    if not os.path.exists(f"/sys/block/{NAME}"):
        sh(["sudo", "-n", "modprobe", "nbd", "max_part=16"])
    if not is_free():
        raise CannotRun(f"{DEV} is busy: refused")
    os.makedirs(MNT, exist_ok=True)
    if is_mounted() or os.listdir(MNT):
        raise CannotRun(f"{MNT} is mounted or not empty: refused")
    try:
        sh(["sudo", "-n", "qemu-nbd", f"--connect={DEV}", "--format=qcow2", os.path.realpath(OVERLAY)])
        if not wait_ours():
            raise CannotRun(f"{DEV} is not served by our qemu-nbd on the overlay after connect (another job took it?)")
        t = time.monotonic()
        while time.monotonic() - t < 15 and not [p for p in os.listdir("/dev") if p.startswith(NAME + "p")]:
            time.sleep(0.5)
        parts = sorted(f"/dev/{p}" for p in os.listdir("/dev") if p.startswith(NAME + "p")) or [DEV]
        for part in parts:
            fs = sh(["sudo", "-n", "blkid", "-o", "value", "-s", "TYPE", part], check=False).stdout.decode().strip()
            if fs not in ("ext4", "btrfs", "xfs"):
                continue
            sh(["sudo", "-n", "mount", "-o", "nosuid,nodev,noexec", part, MNT])
            if write_dropin():
                return
            sh(["sudo", "-n", "umount", MNT])
        raise CannotRun(f"no root file system found on the overlay's partitions ({', '.join(parts)})")
    finally:
        old = signal.pthread_sigmask(signal.SIG_BLOCK, (signal.SIGTERM, signal.SIGHUP, signal.SIGINT))
        try:
            release()
        finally:
            signal.pthread_sigmask(signal.SIG_SETMASK, old)


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode not in ("attach-write", "release"):
        print("usage: fixture.py attach-write|release")
        return 2
    if os.path.islink(OVERLAY):
        print("CANNOT RUN: overlay.qcow2 is a link; refused")
        return 3

    def on_signal(signum, _f):
        raise CannotRun(f"ended by signal {signal.Signals(signum).name}")
    for s in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(s, on_signal)
    try:
        attach_write() if mode == "attach-write" else release()
    except CannotRun as e:
        print(f"CANNOT RUN: {e}")
        return 3
    print(f"fixture: {mode} done, {DEV} free")
    return 0


sys.exit(main())
