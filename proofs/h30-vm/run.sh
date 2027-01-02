#!/usr/bin/env bash
# linkstop vm30: red/green run of frontend_leg.check_keyers() against a VM. Start: nice -n 19 bash run.sh
set -u
W=/home/rayven/skuld-agents/linkstop/vm30
SRC=/home/rayven/marscom-old/clean-install-next/vm/next.qcow2
cd "$W" || exit 1
mkdir -p tmp logs; export TMPDIR=$W/tmp
[ -e qemu.pid ] && kill -0 "$(cat qemu.pid)" 2>/dev/null && { echo "our qemu already runs"; exit 1; }
ss -ltn | grep -q ':22130 ' && { echo "port 22130 is in use"; exit 1; }
rm -f serial.sock mon.sock known_hosts qemu.pid; : > known_hosts
sha256sum -c next.sha256 >/dev/null || { echo "next.qcow2 differs from the recorded sha256 before the run"; exit 1; }
# host conditions: sudo without a password (the fixture step and nothing else uses it), and the other job's qemu
sudo -n true 2>/dev/null || { echo "CANNOT RUN: sudo -n true fails on this host (the overlay fixture needs it)"; exit 3; }
other=$(ps -eo pid=,args= | grep -E '^ *[0-9]+ +[^ ]*qemu-system' | grep 'skuld-agents/lateproof')
[ -z "$other" ] || { echo "CANNOT RUN: a qemu-system of the lateproof job runs; not starting:"; echo "$other"; exit 3; }
# the fixture: guest sudo without a password, written into our overlay only, via /dev/nbd9; undone on every exit path
cleanup() { python3 -I "$W/fixture.py" release || echo "WARNING: fixture release did not finish: check /dev/nbd9 and $W/mnt"; }
trap cleanup EXIT
trap 'exit 130' INT TERM HUP
python3 -I "$W/fixture.py" attach-write || { echo "CANNOT RUN: the overlay fixture failed (see above); nothing booted"; exit 3; }
# the f1 station files the guest installs from: a copy made here, read through the 9p share (the tree itself is not shared)
F1=/home/rayven/skuld-agents/linkstop/f1/station
nice -n 19 tar -C "$F1" -cf share/station-tree.tar tools scripts examples/scripts/units/gale-appa-tx.service || { echo "tree copy failed"; exit 1; }
cp render-appa.sh share/render-appa.sh || exit 1
LD_PRELOAD=$W/nolan.so NOLAN_LOG=$W/logs/denied.log nice -n 19 qemu-system-x86_64 -enable-kvm -cpu host -smp 2 -m 4096 \
  -display none -vga std \
  -drive file=$W/overlay.qcow2,if=virtio,format=qcow2 \
  -virtfs local,path=$W/share,mount_tag=hostshare,security_model=none \
  -netdev user,id=n0,ipv6=off,restrict=on,hostfwd=tcp:127.0.0.1:22130-:22 -device virtio-net-pci,netdev=n0 \
  -serial unix:$W/serial.sock,server=on,wait=off -monitor unix:$W/mon.sock,server=on,wait=off \
  -pidfile $W/qemu.pid -daemonize || exit 1
nice -n 19 python3 -I "$W/drive.py"; rc=$?
# power off inside the VM was tried by drive.py; fall back to our own qemu pid only
pid=$(cat qemu.pid 2>/dev/null)
for i in $(seq 60); do kill -0 "$pid" 2>/dev/null || break; sleep 1; done
kill -0 "$pid" 2>/dev/null && { echo "VM still up; stopping our qemu pid $pid"; kill "$pid"; sleep 3; }
kill -0 "$pid" 2>/dev/null && { echo "qemu pid $pid still alive"; rc=1; } || echo "qemu gone"
( cd "$(dirname "$SRC")" && nice -n 19 ionice -c3 sha256sum next.qcow2 ) | cut -d' ' -f1 > tmp/after.sha
[ "$(cut -d' ' -f1 next.sha256)" = "$(cat tmp/after.sha)" ] && echo "next.qcow2 sha256 unchanged" || { echo "next.qcow2 sha256 CHANGED"; rc=1; }
echo "run.sh exit $rc"; exit $rc
