#!/usr/bin/env python3
"""build_rescue.py : RAM-only rescue image (busybox + USB NCM shell) for when userdata holds Android.

Kernel, DTB, header and command line come from the Android test image that is known to boot; only the ramdisk
is replaced, so nothing on storage is needed or touched.  It makes /dev/disk/by-partlabel/ and calls itself
"bitra", so super_update.py and ktest's state checks work against it as they did against Alpine.
  python3 scripts/build_rescue.py [REFERENCE.img]
"""
import gzip, hashlib, runpy, stat, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
A = ROOT.parent / "android"
REF = Path(sys.argv[1]) if len(sys.argv) > 1 else A / "releases/a17-ncm-debug/android-t15.img"
OUT = A / "releases/a17-ncm-debug/rescue.img"
dbg = runpy.run_path(str(ROOT / "scripts/build_debug_initramfs.py"))
mb = {"__file__": str(A / "stride/install/make_boot.py")}
exec((A / "stride/install/make_boot.py").read_text().rsplit("\nmain()", 1)[0], mb)

EXTRA = r"""
hostname bitra
mkdir -p /dev/disk/by-partlabel
# the agent's file copy runs busybox under this name
mkdir -p /usr/local/sbin && ln -sf /bin/busybox /usr/local/sbin/busybox-bitra
sleep 3
for u in /sys/class/block/*/uevent; do
  n=$(sed -n 's/^PARTNAME=//p' $u); d=$(sed -n 's/^DEVNAME=//p' $u)
  [ -n "$n" ] && ln -sf /dev/$d /dev/disk/by-partlabel/$n
done
"""
init = dbg["INIT"].replace('log "init started', EXTRA + 'log "init started', 1)
assert init != dbg["INIT"]
D, F, X = stat.S_IFDIR | 0o755, stat.S_IFREG | 0o644, stat.S_IFREG | 0o755
entries = [(d, D, None, None) for d in ("bin", "sbin", "dev", "proc", "sys", "tmp", "config", "pstore", "etc", "dev/pts", "root", "mnt")]
entries += [("bin/busybox", X, dbg["BUSYBOX"].read_bytes(), None), ("init", X, init.encode(), None),
            ("etc/passwd", F, b"root::0:0:root:/root:/bin/sh\n", None),
            ("dev/console", stat.S_IFCHR | 0o600, None, (5, 1)), ("dev/null", stat.S_IFCHR | 0o666, None, (1, 3))]
sh = lambda body: b"#!/bin/busybox sh\n" + body.encode() + b"\n"
entries += [("bin/rebootarg", X, (A / "releases/a17-ncm-debug/rebootarg").read_bytes(), None),
            ("bin/bash", X, sh("exec /bin/busybox sh"), None), ("bin/reboot", X, sh('exec /bin/rebootarg "$1"'), None),
            ("bin/systemctl", X, sh('case "$*" in *bootloader*) exec /bin/rebootarg bootloader;; *reboot*) exec /bin/rebootarg "";; esac; exit 1'), None)]
ramdisk = gzip.compress(dbg["cpio_newc"](entries), 9, mtime=0)
h = mb["parse"](REF)
img = mb["assemble"](h, ramdisk, h["cmdline"])
OUT.write_bytes(img)
assert mb["parse"](OUT)["ramdisk"] == ramdisk
print(OUT, len(img), hashlib.sha256(img).hexdigest())
