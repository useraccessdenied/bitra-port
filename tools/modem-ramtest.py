#!/usr/bin/env python3
"""Automated modem RAM-boot test (docs/39). Phone must be reachable as `ssh bitra` (running any image) and the image staged on the Mac.
usage: modem-ramtest.py IMAGE.img [LOGFILE]
Steps: bitra-reboot bootloader -> bitra-agent ramboot IMAGE -> wait for ssh -> stream `dmesg -w` to LOGFILE (survives a phone crash)
-> run /tmp/modem-try.sh on the phone -> wait. Nothing is flashed."""
import subprocess, sys, time

img = sys.argv[1]
log = sys.argv[2] if len(sys.argv) > 2 else "/tmp/modem-ramtest.log"
SSH = ["ssh", "-o", "ConnectTimeout=4", "-o", "BatchMode=yes", "-o", "ServerAliveInterval=3", "bitra"]

def run(*a, **k):
    return subprocess.run(list(a), capture_output=True, text=True, **k)

def mac(cmd):
    return run("ssh", "mac", "bitra-agent " + cmd).stdout

def up():
    return run(*SSH, "uptime", timeout=15).returncode == 0

if up():
    subprocess.Popen(SSH + ["sudo sh -c 'nohup bitra-reboot bootloader >/dev/null 2>&1 &'"])
for _ in range(40):
    if '"mode": "fastboot"' in mac("state"):
        break
    time.sleep(4)
else:
    sys.exit("phone never reached fastboot")
print(mac("ramboot " + img)[:300])
time.sleep(20)
for _ in range(60):
    try:
        if up():
            break
    except subprocess.TimeoutExpired:
        pass
    time.sleep(5)
else:
    sys.exit("phone never came up over ssh")
ver = run(*SSH, "grep -o '#[0-9]* SMP.*' /proc/version").stdout.strip()
print("up:", ver)
f = open(log, "w")
dm = subprocess.Popen(SSH + ["sudo dmesg -w"], stdout=f, stderr=subprocess.STDOUT)
time.sleep(1)
run(*SSH, "sudo sh -c 'rm -f /tmp/modem-try.log; nohup sh /tmp/modem-try.sh >/dev/null 2>&1 &'")
t0 = time.time()
while time.time() - t0 < 200 and dm.poll() is None:
    time.sleep(2)
print("dmesg stream ended" if dm.poll() is not None else "phone still alive after 200 s")
dm.terminate(); f.close()
