#!/usr/bin/env python3
"""ktest.py NAME BOOT.img [--wait N] : automated RAM-boot test of a kernel/ramdisk image on the bitra phone.

Flow (phone must be in the Alpine fallback, hostname 'bitra', or in fastboot):
  stage -> to-fastboot -> ramboot -> poll for the debug shell (hostname '(none)') -> snapshots (dmesg/mounts/ps/getprop)
  -> reboot to the bootloader (or let the watchdog / dead-man do it) -> `fastboot continue` back into Alpine
  -> load tools/xnulog/xnulog.ko (/root/xnulog.ko on the phone) and fetch the RAM ring at 0xf0000000 (bitra-ramlog console, 8 MiB)
Results: releases/ktest/NAME/{live-N.txt,ring.txt,result.json}.   NEVER use images that write to userdata (android-dbg1/2).
"""
import hashlib, json, os, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT.parent / "android/releases/ktest"
RING_PA, RING_SIZE = "0xf0000000", "0x800000"


def agent(args, stdin=None, timeout=120):
    try:
        r = subprocess.run(["ssh", "-o", "ConnectTimeout=15", "mac", "bitra-agent " + args], stdin=stdin, capture_output=True, timeout=timeout)
        return r.returncode, r.stdout.decode(errors="replace"), r.stderr.decode(errors="replace")
    except subprocess.TimeoutExpired:
        return 124, "", "timeout"


def state():
    """Probe our phone only (another phone with adb on the Mac masks `bitra-agent state`): Alpine/debug shell, else fastboot."""
    for _ in range(3):
        rc, o, _ = agent("sh 'hostname'", timeout=40)
        if rc == 0 and o.strip() and '"ok": false' not in o:
            return {"mode": "linux", "phone": {"host": o.strip().splitlines()[-1]}}
        rc, o, _ = agent("fastboot -- devices", timeout=40)
        if "e71c1ddc" in o:
            return {"mode": "fastboot"}
        time.sleep(4)
    return {"mode": "absent"}


def sh(cmd, timeout=60):
    rc, o, e = agent("sh '" + cmd.replace("'", "'\\''") + "'", timeout=timeout)
    return rc, o


def wait_mode(pred, secs, step=5):
    t0 = time.time()
    while time.time() - t0 < secs:
        st = state()
        if pred(st):
            return st
        time.sleep(step)
    return None


def host_of(st):
    return (st.get("phone") or {}).get("host", "")


def main():
    name, img = sys.argv[1], Path(sys.argv[2])
    wait = int(sys.argv[sys.argv.index("--wait") + 1]) if "--wait" in sys.argv else 120
    out = OUT / name
    out.mkdir(parents=True, exist_ok=True)
    res = {"name": name, "image": str(img), "sha256": hashlib.sha256(img.read_bytes()).hexdigest(), "t0": time.strftime("%F %T")}
    rc, o, e = agent(f"stage --sha256 {res['sha256']} {img.name}", stdin=open(img, "rb"), timeout=600)
    assert '"verified": true' in o, o + e
    st = state()
    if st["mode"] == "linux":
        rc, o, e = agent("to-fastboot", timeout=120)
    elif st["mode"] != "fastboot":
        sys.exit("phone is neither in Alpine nor fastboot: %s" % st["mode"])
    rc, o, e = agent(f"ramboot {img.name}", timeout=120)
    res["ramboot_ok"] = '"ok": true' in o
    t0 = time.time()
    snaps, up = 0, None
    cmds = "uname -r; uptime; echo ---MOUNTS; cat /proc/mounts; echo ---PS; ps; echo ---DMESG; dmesg; echo ---PROPS; getprop 2>/dev/null | head -80"
    while time.time() - t0 < wait:
        rc, o = sh(cmds, timeout=60)
        if rc == 0 and "---DMESG" in o and o.lstrip().startswith("6."):
            if up is None:
                up = round(time.time() - t0)
            snaps += 1
            (out / f"live-{snaps}.txt").write_text(o)
            pass
            if snaps >= 3:
                break
            time.sleep(15)
        else:
            time.sleep(6)
    res["shell_up_after_s"] = up
    res["snapshots"] = snaps
    # leave the test image: ask it to reboot to the bootloader; otherwise wait for the watchdog / dead-man
    if snaps:
        sh("/bin/rebootarg bootloader", timeout=15)
    st = wait_mode(lambda s: s["mode"] in ("fastboot", "linux") and host_of(s) != "(none)", 200)
    res["after"] = st["mode"] if st else "stuck"
    if st and st["mode"] == "fastboot":
        agent("fastboot -- continue", timeout=90)
        st = wait_mode(lambda s: s["mode"] == "linux" and host_of(s) == "bitra", 150)
    if not st or st["mode"] != "linux":
        res["alpine_back"] = False
        (out / "result.json").write_text(json.dumps(res, indent=1))
        sys.exit("phone did not return to Alpine: needs keys (fastboot) %s" % json.dumps(res))
    res["alpine_back"] = True
    sh("rmmod xnulog 2>/dev/null; insmod /root/xnulog.ko pa=%s size=%s" % (RING_PA, RING_SIZE), timeout=60)
    # no `get` (a hung transfer keeps the agent's device lock): print the ring through the shell
    rc, o = sh("od -A n -t u4 -N 16 /proc/xnulog; head -c 4000000 /proc/xnulog | tail -c +65 | tr -d '\\000'", timeout=120)
    (out / "ring.txt").write_text(o)
    res["ring_bytes"] = len(o)
    (out / "result.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))


main()
