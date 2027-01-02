#!/usr/bin/env python3
"""linkstop vm30: guest sudo is sudo -n (fixture.py wrote its drop-in into the overlay); no password is typed anywhere.
Drive the VM over its serial console, then run the real frontend_leg.check_keyers() over the
job ssh for each case. Started by run.sh only. Exit 0 when every case gave the expected result."""
import datetime, hashlib, os, re, socket, subprocess, sys, time

W = "/home/rayven/skuld-agents/linkstop/vm30"
TREE = "/home/rayven/skuld-agents/linkstop/f1"
TOOLS = TREE + "/station/tools"
UNITS = ("gale-key-approver", "gale-key", "gale-appa-tx")
ANSI = re.compile(rb'\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07]*\x07|\x1b[=>()][0-9A-Za-z]?|\r')
NOTES = []
SETUP_NOTES = []
STATUS = {}


def fail(msg):
    print("FAIL:", msg)
    sys.exit(1)


class Con:
    def __init__(self):
        self.s = socket.socket(socket.AF_UNIX)
        for _ in range(60):
            try:
                self.s.connect(W + "/serial.sock")
                break
            except OSError:
                time.sleep(1)
        else:
            fail("no serial socket")
        self.s.settimeout(0.3)
        self.n = 0

    def read(self):
        try:
            return self.s.recv(65536)
        except socket.timeout:
            return b""

    def wait_shell(self, limit=420, grace=60):
        """Until the shell answers. agetty's autologin prints "HOST login: " and then "USER (automatic login)": while a
        login prompt shows, nothing is typed (it would be taken as a user name); no shell within grace s of it fails."""
        t, login_seen, buf = time.time(), None, b""
        while time.time() - t < limit:
            if login_seen is None:
                self.s.sendall(b"\x15echo RDY$((40+2))\r")
            u = time.time()
            while time.time() - u < 4:
                buf += self.read()
                if b"RDY42" in buf:
                    time.sleep(0.3)
                    self.read()
                    return
                if re.search(rb"(?i)password: ?$", buf):
                    fail("the console asks for a password; none is typed")
                if re.search(rb"(?i)automatic login", buf):
                    login_seen, buf = None, b""
                    time.sleep(3)
                elif re.search(rb"(?i)login: ?$", buf) and login_seen is None:
                    login_seen = time.time()
            if login_seen is not None and time.time() - login_seen >= grace:
                fail(f"the console asks for a login and no autologin came within {grace} s; none is typed")
            buf = buf[-4096:]
        fail("no shell on the console")

    def sh(self, cmd, limit=120):
        """(exit, text) of cmd on the console. A password prompt (sudo or login) is never answered: the run fails."""
        self.n += 1
        tag = f"E{self.n}"
        self.s.sendall(f'{cmd}; echo "__{tag}__ $?"\r'.encode())
        buf, t = b"", time.time()
        while time.time() - t < limit:
            buf += self.read()
            text = ANSI.sub(b"", buf).decode(errors="replace")
            m = re.search(rf"\n__{tag}__ (\d+)", text)
            if m:
                return int(m[1]), text[:m.start()]
            if re.search(r"\[sudo\][^\n]*: ?$", text) or re.search(r"(?i)password[^\n]*: ?$", text):
                fail(f"the guest asked for a password on: {cmd[:60]} (sudo -n should never ask)")
        fail(f"console timeout on: {cmd[:60]}")


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def run(cmd, env=None, timeout=90):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
    return p.returncode, (p.stdout + p.stderr)


SVC = [u + ".service" for u in UNITS]
SHOW = "systemctl show -p Id -p LoadState -p ActiveState " + " ".join(SVC)
RADIOS_JSON = '{"radios": [{"radio": "vm30radio", "driver": "gale-rx", "ptt": "gale-key", "transmit": true}]}'
APPA_INPUT = []      # the input file and state that the unit was rendered from, quoted in every log header


def parse_show(text):
    """{unit name: (LoadState, ActiveState)} from `systemctl show -p Id -p LoadState -p ActiveState`."""
    got, cur = {}, {}
    for line in text.splitlines():
        if "=" not in line:
            continue
        k, v = line.strip().split("=", 1)
        if k == "Id":
            cur = {"Id": v}
        elif k in ("LoadState", "ActiveState") and cur:
            cur[k] = v
            if len(cur) == 3:
                got[cur["Id"]] = (cur["LoadState"], cur["ActiveState"])
    return got


def show(c):
    _, t = c.sh(SHOW)
    return t.strip(), parse_show(t)


def start_all(c, units):
    """Start the units (the operator's systemctl start, in the guest) and wait until all are active."""
    c.sh("sudo -n systemctl start " + " ".join(u + ".service" for u in units))
    c.sh("for i in $(seq 40); do n=0; for u in " + " ".join(units) + "; do systemctl is-active --quiet $u.service && n=$((n+1)); done; "
         f"[ $n -eq {len(units)} ] && break; sleep 1; done")


def install_appa(c):
    """Install gale-appa-tx.service from the installer's own appa_unit. Input: a radio table with one made-up row and
    the radio-side.done mark, so appa_wanted is true with no line of the installer changed. (status, why)."""
    rc, _ = c.sh("test -x ~/.local/lib/greybeard-ale/rx-sched/bin/m110_lan")
    if rc != 0:
        return "not installed: m110_lan is not in the image at ~/.local/lib/greybeard-ale/rx-sched/bin (install_modems.sh RXLIB)"
    rc, _ = c.sh("sudo -n install -d -m 755 /etc/greybeard-ale && "
                 f"printf '%s\\n' '{RADIOS_JSON}' | sudo -n tee /etc/greybeard-ale/radios.json >/dev/null && "
                 "mkdir -p ~/.local/state/marscom-install && touch ~/.local/state/marscom-install/radio-side.done")
    if rc != 0:
        return "not installed: the made-up radio table could not be written in the VM"
    _, tab = c.sh("cat /etc/greybeard-ale/radios.json; ls ~/.local/state/marscom-install/radio-side.done")
    APPA_INPUT[:] = ["input /etc/greybeard-ale/radios.json: " + " ".join(tab.split()[:-1]),
                     "input state file: ~/.local/state/marscom-install/radio-side.done (exists)"]
    conf = "~/.local/share/greybeard-ale/private/rx-sched/gale-rx.conf"
    c.sh(f"sed -E 's/^([[:space:]]*[Rr][Aa][Dd][Ii][Oo][[:space:]]*=).*/\\1vm30radio/' {conf} > ~/vm30-render-rx.conf; "
         "grep -qiE '^[[:space:]]*radio[[:space:]]*=' ~/vm30-render-rx.conf || echo 'radio=vm30radio' >> ~/vm30-render-rx.conf")
    _, rl = c.sh(f"grep -iE '^[[:space:]]*radio[[:space:]]*=' {conf} ~/vm30-render-rx.conf")
    APPA_INPUT.append("input render conf ~/vm30-render-rx.conf: the VM's gale-rx.conf with only its radio line made up "
                      "(RX_CONF for the render only; gale-rx keeps its own conf): " + " ".join(rl.split()[-4:]))
    rc, txt = c.sh("RENDER_RX_CONF=~/vm30-render-rx.conf bash /mnt/share/render-appa.sh ~/linkstop-tree ~/appa.service 2>&1 && head -1 ~/appa.service "
                   "&& grep -c '^ExecStart=/usr/bin/python3 -I .*/tools/appa_tx.py serve ' ~/appa.service "
                   "&& sudo -n install -m 644 ~/appa.service /etc/systemd/system/gale-appa-tx.service "
                   "&& sudo -n systemctl daemon-reload")
    if rc != 0:
        return "not installed: render or install of the unit failed: " + txt.strip()[-200:].replace("\n", " | ")
    return "real, installed by scripts/install_modems.sh (appa_unit, appa_wanted true from the input file above) from f1"


def install_units(c):
    """{unit: status text} after installing each of the three units for real inside the overlay, from the f1 tree.
    gale-key and gale-key-approver: scripts/install_gale_key.sh (it writes both units), with a made-up SCU-17 serial,
    audio card and a PTT line, so no port matches and nothing can key. gale-appa-tx: install_modems.sh's own appa_unit,
    run unchanged on a made-up radio table (install_appa). Never a stand-in: what cannot be installed stays
    uninstalled, with the reason."""
    out = {u: "not installed: not attempted" for u in UNITS}
    rc, _ = c.sh("sudo -n true")
    if rc != 0:
        return {u: "not installed: sudo -n does not work in the VM (the overlay fixture is missing)" for u in UNITS}
    for u in UNITS:
        rc, _ = c.sh(f"systemctl cat {u}.service >/dev/null 2>&1")
        if rc == 0:
            SETUP_NOTES.append(f"{u}.service was already in the image before the install")
    rc, _ = c.sh("rm -rf ~/linkstop-tree && mkdir ~/linkstop-tree && tar -xf /mnt/share/station-tree.tar -C ~/linkstop-tree")
    if rc != 0:
        return {u: "not installed: the f1 tree copy (share/station-tree.tar) could not be unpacked in the VM" for u in UNITS}
    for rel in ("tools/gale_key.py", "scripts/install_gale_key.sh", "scripts/install_modems.sh", "scripts/install.sh", "tools/appa_tx.py"):
        _, g = c.sh(f"sha256sum ~/linkstop-tree/{rel} | cut -d' ' -f1")
        g = g.strip().splitlines()[-1] if g.strip() else ""
        if g != sha(TREE + "/station/" + rel):
            return {u: f"not installed: the tree copy in the VM differs from f1 at {rel}" for u in UNITS}
        SETUP_NOTES.append(f"f1 station/{rel} sha256 {g} (same on host and in the VM)")
    rc, txt = c.sh("bash ~/linkstop-tree/scripts/install_gale_key.sh --ptt-line rts --audio-card Vm30None --audio-group audio "
                   "--scu17-serial VMTHIRTY30X > ~/ig.log 2>&1; r=$?; tail -n 10 ~/ig.log; test $r -eq 0", 300)
    SETUP_NOTES.append(f"install_gale_key.sh exit {rc}; tail: " + " | ".join(l.strip() for l in txt.splitlines()[-6:] if l.strip()))
    if rc == 0:
        for u in ("gale-key", "gale-key-approver"):
            out[u] = "real, installed by scripts/install_gale_key.sh from f1"
    else:
        why = "install_gale_key.sh exit %d: " % rc + " | ".join(l.strip() for l in txt.splitlines()[-4:] if l.strip())
        out["gale-key"] = out["gale-key-approver"] = "not installed: " + why
    out["gale-appa-tx"] = install_appa(c)
    c.sh("sudo -n systemctl daemon-reload")
    return out


def write_log(name, ok, rc, wall, expected, code, pre, body):
    hdr = (f"date (UTC): {datetime.datetime.now(datetime.timezone.utc):%Y-%m-%d %H:%M:%SZ}\n"
           f"host: {socket.gethostname()}\ntree: {TREE}\n"
           f"sha256 frontend_leg.py: {sha(TOOLS + '/frontend_leg.py')}\nsha256 station_read.py: {sha(TOOLS + '/station_read.py')}\n"
           f"command: PATH={W}/bin:$PATH python3 -c {code!r}\n"
           f"exit code: {rc}\nwall time: {wall:.1f} s\nexpected: {expected}\nverdict: {'PASS' if ok else 'FAIL'}\n"
           "both station names (gangleri, har) reach the one VM, so each refusal names the unit once per station\n"
           "appa unit: rendered by install_modems.sh appa_unit unchanged, appa_wanted true from the input below; "
           "no line of the installer changed\n"
           + "".join(f"{l}\n" for l in APPA_INPUT)
           + "".join(f"unit {u}: {STATUS[u]}\n" for u in UNITS) + "".join(f"note: {n}\n" for n in SETUP_NOTES) + pre + "\n")
    open(f"{W}/logs/h30-{name}.log", "w").write(hdr + body)
    print(f"{name}: exit {rc} {'PASS' if ok else 'FAIL'}")


def main():
    os.makedirs(W + "/logs", exist_ok=True)
    c = Con()
    c.wait_shell()
    pub = open(W + "/id_job.pub").read().strip()
    # 1. the share, sshd, the job key, the host key
    c.sh("mountpoint -q /mnt/share || { sudo -n mkdir -p /mnt/share && sudo -n mount -t 9p -o trans=virtio,version=9p2000.L hostshare /mnt/share; }")
    rc, _ = c.sh("systemctl cat ssh.service >/dev/null 2>&1")
    if rc != 0:
        SETUP_NOTES.append("openssh-server was not in the image: installed from the share (dpkg -i of 5 local debs, no network)")
        rc, out = c.sh("sudo -n dpkg -i /mnt/share/debs/*.deb 2>&1 | tail -5", 180)
    _, st = c.sh("sudo -n dpkg -i /mnt/share/debs/*.deb 2>&1 | tail -8; dpkg -l openssh-server openssh-sftp-server openssh-client 2>&1 | tail -3", 240)
    SETUP_NOTES.append("sshd packages: " + " | ".join(l.strip() for l in st.splitlines()[-3:]))
    c.sh("getent passwd sshd >/dev/null || sudo -n useradd --system --no-create-home --home-dir /run/sshd --shell /usr/sbin/nologin sshd")
    c.sh("test -s /etc/ssh/sshd_config || sudo -n install -m 644 /usr/share/openssh/sshd_config /etc/ssh/sshd_config; "
         "sudo -n dpkg --configure -a 2>&1 | tail -3", 180)
    c.sh("sudo -n ssh-keygen -A; sudo -n mkdir -p /run/sshd; sudo -n systemctl reset-failed ssh.service")
    rc, out = c.sh("sudo -n systemctl enable --now ssh.service; sleep 2; systemctl is-active ssh.service")
    if "active" not in out.split():
        _, why = c.sh("sudo -n sshd -t 2>&1 | tail -5; sudo -n journalctl -u ssh.service -n 15 --no-pager 2>&1 | tail -15")
        fail("sshd is not active in the VM:\n" + out + "\n" + why)
    c.sh("mkdir -p ~/.ssh && chmod 700 ~/.ssh && touch ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys")
    c.sh(f"grep -qF '{pub.split()[1]}' ~/.ssh/authorized_keys || echo '{pub}' >> ~/.ssh/authorized_keys")
    rc, out = c.sh("echo HK; cat /etc/ssh/ssh_host_ed25519_key.pub; echo HKEND")
    m = re.search(r"HK\n(ssh-ed25519 \S+)", out)
    if not m:
        fail("host key not read:\n" + out[-300:])
    open(W + "/known_hosts", "w").write(f"[127.0.0.1]:22130 {m[1]}\n")
    # 2. the three units, each installed for real from the f1 tree; one that cannot be installed stays uninstalled, with the reason.
    STATUS.update(install_units(c))
    real = [u for u in UNITS if STATUS[u].startswith("real")]
    if real:
        start_all(c, real)

    path_env = {**os.environ, "PATH": W + "/bin:" + os.environ["PATH"]}
    code = ("import sys; sys.dont_write_bytecode = True; sys.path.insert(0, %r); import frontend_leg; "
            "sys.exit(frontend_leg.check_keyers())" % TOOLS)
    cmd = ["python3", "-c", code]
    bad = 0

    def resolve(env):
        return run(["bash", "-c", "command -v ssh; for h in gangleri har; do echo \"== ssh -G $h\"; ssh -G $h | "
                    "grep -E '^(hostname|port|user|userknownhostsfile|stricthostkeychecking) '; done"], env=env)[1]

    def precheck():
        """(show text, problem or ''): each of the three units must be loaded and active."""
        txt, got = show(c)
        bad_u = [f"{u}: {got.get(u + '.service', ('missing', 'missing'))}" for u in UNITS
                 if got.get(u + ".service") != ("loaded", "active")]
        return txt, ("SETUP FAIL, not loaded and active: " + "; ".join(bad_u)) if bad_u else ""

    def check(env=None):
        t0 = time.time()
        rc, out = run(cmd, env=env or path_env)
        return rc, out, time.time() - t0

    def refusal(out):
        return next((l for l in out.splitlines() if l.startswith("refused: transmit services:")), "")

    # B + green
    txt, prob = precheck()
    rc, out, wall = check()
    ok = not prob and rc == 0 and "refused" not in out
    write_log("green", ok, rc, wall, "exit 0, after every unit shown loaded and active",
              code, "--- systemctl show -p Id -p LoadState -p ActiveState (inside the VM)\n" + txt + ("\n" + prob if prob else ""),
              "--- name resolution\n" + resolve(path_env) + "--- the check's output\n" + out)
    bad += 0 if ok else 1
    # C: red, one unit at a time; start it again and show exit 0 before the next
    for u in UNITS:
        if not STATUS[u].startswith("real"):
            write_log(f"red-{u}", False, "-", 0.0, f"exit 2 naming {u}.service", code, "",
                      f"the unit is not installed ({STATUS[u]}): the case cannot run, so it fails\n")
            bad += 1
            continue
        start_all(c, real)
        _, prob = precheck()
        c.sh(f"sudo -n systemctl stop {u}.service")
        txt, got = show(c)
        state = got.get(u + ".service", ("?", "?"))[1]
        rc, out, wall = check()
        line = refusal(out)
        others = [x for x in UNITS if x != u and x + ".service" in line]
        ok = (not prob and state != "active" and rc == 2 and line != "" and not others
              and all(f"{st}: {u}.service is {state}" in line for st in ("gangleri", "har")) and "cannot be asked" not in line)
        start_all(c, real)
        txt2, prob2 = precheck()
        rc2, out2, _ = check()
        ok = ok and not prob2 and rc2 == 0 and "refused" not in out2
        write_log(f"red-{u}", ok, rc, wall, f"exit 2 and a refusal line naming exactly {u}.service is {state}, once per station; "
                  "then after starting it again exit 0", code,
                  ("" if not prob else prob + "\n") + "--- systemctl show after the stop\n" + txt,
                  "--- name resolution\n" + resolve(path_env) + "--- the check's output (unit stopped)\n" + out +
                  f"--- after starting {u}.service again: exit {rc2}\n" + txt2 + "\n" + out2)
        bad += 0 if ok else 1
    # D: har cannot be asked (a second job ssh config: har on a local port where nothing listens)
    start_all(c, real)
    s = socket.socket()
    s.settimeout(2)
    closed = s.connect_ex(("127.0.0.1", 22139)) != 0
    s.close()
    env_d = {**path_env, "LINKSTOP_SSH_CONFIG": W + "/ssh_config.deadhar"}
    if closed:
        rc, out, wall = check(env_d)
        line = refusal(out)
        ok = rc == 2 and "har cannot be asked" in line and "gangleri cannot be asked" not in line
    else:
        rc, out, wall, ok = "-", "local port 22139 is not closed: the case cannot run\n", 0.0, False
    write_log("dead-har", ok, rc, wall, "exit 2 and the refusal line names 'har cannot be asked'", code,
              "ssh config for this case only: ssh_config.deadhar (har on 127.0.0.1 port 22139, closed)",
              "--- name resolution\n" + resolve(env_d) + "--- the check's output\n" + out)
    bad += 0 if ok else 1
    # E: gale-appa-tx not installed (unit file removed in the VM), then reinstalled the same way
    if STATUS["gale-appa-tx"].startswith("real"):
        c.sh("sudo -n systemctl stop gale-appa-tx.service; sudo -n systemctl disable gale-appa-tx.service; "
             "sudo -n rm -f /etc/systemd/system/gale-appa-tx.service; sudo -n systemctl daemon-reload")
        txt, got = show(c)
        others_ok = all(got.get(u + ".service") == ("loaded", "active") for u in UNITS if u != "gale-appa-tx")
        rc, out, wall = check()
        ok = got.get("gale-appa-tx.service", ("", ""))[0] == "not-found" and others_ok and rc == 0 and "refused" not in out
        write_log("not-installed", ok, rc, wall, "exit 0 with gale-appa-tx.service LoadState not-found (the station has no such unit)",
                  code, "--- systemctl show (unit file removed, daemon-reload)\n" + txt,
                  "--- name resolution\n" + resolve(path_env) + "--- the check's output\n" + out)
        bad += 0 if ok else 1
        STATUS["gale-appa-tx"] = install_appa(c)
        start_all(c, real)
        txt, prob = precheck()
        rc, out, _ = check()
        print(f"reinstall of gale-appa-tx: {STATUS['gale-appa-tx'][:40]}; check exit {rc}; " + (prob or "all loaded and active"))
        if prob or rc != 0:
            bad += 1
    else:
        write_log("not-installed", False, "-", 0.0, "exit 0 with gale-appa-tx.service not-found", code, "",
                  "gale-appa-tx was never installed here, so the removal case cannot run: it fails\n")
        bad += 1
    c.s.sendall(b"sudo -n systemctl poweroff\r")
    t = time.time()
    while time.time() - t < 90:
        c.read()
        if not os.path.exists(W + "/qemu.pid") or not os.path.exists("/proc/" + open(W + "/qemu.pid").read().strip()):
            break
    sys.exit(1 if bad else 0)


main()
