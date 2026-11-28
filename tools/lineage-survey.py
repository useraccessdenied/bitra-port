#!/usr/bin/env python3
"""Hardware survey of the working LineageOS system through the bitra-agent (adb root). Stdlib only, runs on the build host.
Every item is a separate adb call written straight to OUTDIR (nothing is staged on the phone), safest items first, the debugfs dumps last. If the phone drops
off adb during an item (some reads crash this kernel) the script records the culprit, waits for the phone, re-roots and goes on.
  lineage-survey.py OUTDIR [--only NAME...]"""
import json, os, subprocess, sys, time

AGENT = ["ssh", "-o", "ConnectTimeout=15", "mac"]


def adb(cmd, timeout=180, pull=None):
    """Run an adb shell command through the agent; returns (ok, text). pull=remote path -> binary via adb-pull."""
    if pull:
        r = subprocess.run(AGENT + [f"bitra-agent adb-pull {pull}"], capture_output=True, timeout=timeout)
        return r.returncode == 0, r.stdout
    r = subprocess.run(AGENT + [f"bitra-agent adb --timeout {timeout} -- shell '{cmd}'"], capture_output=True, text=True, timeout=timeout + 60)
    try:
        d = json.loads(r.stdout)
    except ValueError:
        return False, r.stdout + r.stderr
    return d.get("ok", False) and "no devices" not in d.get("stderr", ""), (d.get("stdout", "") + d.get("stderr", "") + str(d.get("error", "")))


def up():
    r = subprocess.run(AGENT + ["bitra-agent state"], capture_output=True, text=True)
    return '"mode": "adb"' in r.stdout


def recover():
    for _ in range(120):
        if up():
            r = subprocess.run(AGENT + ["bitra-agent adb -- root"], capture_output=True, text=True)
            time.sleep(4)
            subprocess.run(AGENT + ["bitra-agent adb -- shell 'mount -t debugfs none /sys/kernel/debug'"], capture_output=True, text=True)
            return True
        time.sleep(10)
    return False


V = "/vendor/etc"
ITEMS = [  # name, shell command (text) or ("pull", remote after a tar command)
    ("uname", "uname -a; cat /proc/version; cat /proc/cmdline"),
    ("getprop", "getprop"),
    ("dmesg", "dmesg"),
    ("interrupts", "cat /proc/interrupts"),
    ("iomem", "cat /proc/iomem"),
    ("devices", "cat /proc/devices"),
    ("ps", "ps -A -o PID,PPID,USER,ARGS"),
    ("lshal", "lshal"),
    ("services", "service list"),
    ("features", "pm list features"),
    ("dumpsys_sensorservice", "dumpsys sensorservice"),
    ("dumpsys_audio_flinger", "dumpsys media.audio_flinger"),
    ("dumpsys_audio_policy", "dumpsys media.audio_policy"),
    ("dumpsys_location", "dumpsys location"),
    ("dumpsys_camera", "dumpsys media.camera"),
    ("dumpsys_telephony", "dumpsys telephony.registry"),
    ("bus_i2c", "for d in /sys/bus/i2c/devices/*; do echo $d $(cat $d/name 2>/dev/null) $(readlink $d/driver 2>/dev/null); done"),
    ("bus_spi", "for d in /sys/bus/spi/devices/*; do echo $d $(cat $d/modalias 2>/dev/null) $(readlink $d/driver 2>/dev/null); done"),
    ("bus_platform", "ls /sys/bus/platform/devices"),
    ("bus_misc", "for b in rpmsg glink slimbus soundwire pci usb mhi esoc msm_subsys; do echo == $b; ls /sys/bus/$b/devices 2>&1; done"),
    ("v4l", "for d in /sys/class/video4linux/*; do echo $d $(cat $d/name 2>/dev/null); done"),
    ("input", "for d in /sys/class/input/input*; do echo $d $(cat $d/name 2>/dev/null); done"),
    ("remoteproc", "for d in /sys/class/remoteproc/*; do echo $d $(cat $d/name) $(cat $d/state) $(cat $d/firmware 2>/dev/null); done"),
    ("classes", "ls /sys/class"),
    ("asound_cards", "timeout 5 cat /proc/asound/cards; timeout 5 cat /proc/asound/pcm; timeout 5 cat /proc/asound/devices"),
    ("vendor_listing", f"ls -laR {V}/sensors {V}/audio {V}/camera /odm/etc/camera /vendor/lib64/camera 2>&1 | head -600; ls -la {V} | head -300"),
    ("logcat", "logcat -b all -d"),
    ("dbg_ls", "ls /sys/kernel/debug"),
    ("config_gz", ("pull", "/proc/config.gz")),
    ("dt_tar", ("tar", "tar cf /data/local/tmp/dt.tar -C /sys/firmware/devicetree base 2>&1 | tail -2", "/data/local/tmp/dt.tar")),
    ("etc_tar", ("tar", f"cd /vendor/etc && tar cf /data/local/tmp/etc.tar sensors audio camera *.xml *.conf *.txt init 2>&1 | tail -2; cd /odm/etc && tar rf /data/local/tmp/etc.tar camera init 2>&1 | tail -1", "/data/local/tmp/etc.tar")),
    ("tr_tar", ("tar", "cd /data/local/tmp && tar cf /data/local/tmp/tr.tar tr 2>&1 | tail -2", "/data/local/tmp/tr.tar")),
    # debugfs last: the risky ones
    ("dbg_regulator", "cat /sys/kernel/debug/regulator/regulator_summary"),
    ("dbg_clk", "cat /sys/kernel/debug/clk/clk_summary"),
    ("dbg_gpio", "cat /sys/kernel/debug/gpio"),
    ("dbg_genpd", "cat /sys/kernel/debug/pm_genpd/pm_genpd_summary"),
    ("dbg_deferred", "cat /sys/kernel/debug/devices_deferred"),
    ("dbg_pinctrl", "for f in /sys/kernel/debug/pinctrl/*/pinmux-pins; do echo == $f; head -400 $f; done"),
]


def main():
    out = sys.argv[1]
    only = sys.argv[sys.argv.index("--only") + 1:] if "--only" in sys.argv else None
    os.makedirs(out, exist_ok=True)
    subprocess.run(AGENT + ["bitra-agent adb -- root"], capture_output=True, text=True)
    subprocess.run(AGENT + ["bitra-agent adb -- shell 'mount -t debugfs none /sys/kernel/debug'"], capture_output=True, text=True)
    crashed = []
    for name, what in ITEMS:
        if only and name not in only:
            continue
        for attempt in (1, 2):
            if isinstance(what, str):
                ok, txt = adb(what)
                data = txt.encode() if isinstance(txt, str) else txt
            elif what[0] == "pull":
                ok, data = adb("", pull=what[1])
            else:
                ok, _ = adb(what[1])
                ok2, data = adb("", pull=what[2]) if ok else (False, b"")
                ok = ok and ok2
            if ok or isinstance(what, str) and data and b"no devices" not in data:
                open(os.path.join(out, name + (".bin" if not isinstance(what, str) else ".txt")), "wb").write(data)
                print(f"ok   {name} ({len(data)} bytes)", flush=True)
                break
            if not up():
                print(f"DROP {name}: phone left adb, waiting", flush=True)
                crashed.append(name)
                if not recover():
                    print("phone did not come back"); return 1
                break          # do not retry the culprit
            print(f"fail {name} attempt {attempt}", flush=True)
    print("crashed items:", crashed)


main()
