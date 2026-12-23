#!/usr/bin/env python3
"""Wrap an Android boot ramdisk with the bitra debug shell and a persistent kernel-log capture.

/init of the Android ramdisk is renamed /init.android; the new /init (busybox sh) mounts proc/sys/dev, starts
  * a dead-man timer (reboot to the bootloader --deadman seconds after boot),
  * the USB NCM gadget (192.168.2.15, DHCP server for the host, telnet-style shell on :23),
then execs /init.android. Also installs /fstab.bitra at the ramdisk root (the device build puts it in /system/).
Usage: build_android_debug_boot.py SRC_BOOT.img OUT.img [--kernel Image.gz] [--dtb dtb] [--cmdline-extra STR]
"""
import argparse, gzip, os, struct, subprocess, sys, stat, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_debug_initramfs as d

UNPACK = d.MKBOOTIMG.parent / "unpack_bootimg.py"

WRAP = r"""#!/bin/busybox sh
export PATH=/bin:/sbin:/usr/bin:/usr/sbin
/bin/busybox --install -s /bin 2>/dev/null
mount -t proc proc /proc; mount -t sysfs sysfs /sys; mount -t devtmpfs devtmpfs /dev 2>/dev/null
mkdir -p /config /tmp /etc /dev/pts; mount -t configfs none /config; mount -t tmpfs tmpfs /tmp
log() { echo "bitra-wrap: $*" > /dev/kmsg; }
log "wrapper start"
# --- dead-man: reboot to the bootloader DEADMAN seconds after boot (bounds every test; the kernel watchdog covers kernel hangs)
( sleep @DEADMAN@; /bin/rebootarg bootloader ) &
# --- NCM gadget + shell
G=/config/usb_gadget/g1; mkdir -p $G; cd $G
echo 0x1d6b > idVendor; echo 0x0104 > idProduct
mkdir -p strings/0x409; echo bitra > strings/0x409/manufacturer; echo android-debug > strings/0x409/product; echo bitra0002 > strings/0x409/serialnumber
mkdir -p configs/c.1/strings/0x409; echo NCM > configs/c.1/strings/0x409/configuration
mkdir -p functions/ncm.usb0; echo 02:b1:7a:00:00:01 > functions/ncm.usb0/host_addr; echo 02:b1:7a:00:00:02 > functions/ncm.usb0/dev_addr; ln -s $G/functions/ncm.usb0 configs/c.1/ncm.usb0
i=0; while [ -z "$(ls /sys/class/udc 2>/dev/null)" ] && [ $i -lt 30 ]; do sleep 1; i=$((i+1)); done
echo "$(ls /sys/class/udc | head -n1)" > $G/UDC
sleep 2
IF=$(ls /sys/class/net | grep -E '^(usb|ncm)' | head -n1)
if [ -n "$IF" ]; then
  ifconfig $IF 192.168.2.15 netmask 255.255.255.0 up
  : > /tmp/udhcpd.leases
  printf 'start 192.168.2.2\nend 192.168.2.2\ninterface %s\nlease_file /tmp/udhcpd.leases\nopt subnet 255.255.255.0\nopt lease 3600\nmin_lease 60\n' "$IF" > /etc/udhcpd.conf
  udhcpd -f /etc/udhcpd.conf >/dev/null 2>&1 &
  nc -ll -p 23 -e /bin/sh &
fi
cd /
log "handing over to /init.android"
# Android's first stage mounts its own /proc /sys /dev: leave a clean ramdisk (the gadget lives in the kernel, running daemons keep going)
umount -l /dev/pts 2>/dev/null; umount -l /tmp 2>/dev/null; umount -l /config 2>/dev/null; umount -l /sys 2>/dev/null; umount -l /proc 2>/dev/null; umount -l /dev 2>/dev/null
exec /init.android "$@"
"""


def read_newc(data):
    ents, pos = [], 0
    while True:
        h = data[pos:pos + 110]
        if h[:6] != b"070701":
            raise SystemExit("bad cpio magic at %d" % pos)
        f = [int(h[6 + 8 * i:14 + 8 * i], 16) for i in range(13)]
        mode, size, rmaj, rmin, nsize = f[1], f[6], f[9], f[10], f[11]
        name = data[pos + 110:pos + 110 + nsize - 1].decode()
        pos = (pos + 110 + nsize + 3) & ~3
        body = data[pos:pos + size]
        pos = (pos + size + 3) & ~3
        if name == "TRAILER!!!":
            return ents
        ents.append((name, mode, body, (rmaj, rmin) if stat.S_ISCHR(mode) or stat.S_ISBLK(mode) else None))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src"); ap.add_argument("out")
    ap.add_argument("--kernel", required=True)
    ap.add_argument("--dtb", default=str(d.DTB_DEFAULT))
    ap.add_argument("--cmdline-extra", default="")
    ap.add_argument("--fstab", default="")
    ap.add_argument("--deadman", default="420")
    ap.add_argument("--data-tmpfs", action="store_true", help="replace the userdata fstab line by a tmpfs /data (never touches userdata)")
    a = ap.parse_args()
    with tempfile.TemporaryDirectory() as t:
        subprocess.run([sys.executable, str(UNPACK), "--boot_img", a.src, "--out", t], check=True, stdout=subprocess.DEVNULL)
        info = subprocess.run([sys.executable, str(UNPACK), "--boot_img", a.src], check=True, capture_output=True, text=True).stdout
        cmd = [l.split(": ", 1)[1] for l in info.splitlines() if l.startswith("command line args: ")][0]
        raw = Path(t, "ramdisk").read_bytes()
        if raw[:2] == b"\x1f\x8b":
            cpio = gzip.decompress(raw)
        else:
            cpio = subprocess.run(["lz4", "-dc"], input=raw, check=True, capture_output=True).stdout
    ents = read_newc(cpio)
    names = {e[0] for e in ents}
    out = []
    for n, m, b, r in ents:
        if n == "init":
            n = "init.android"
        out.append((n, m, b, r))
    rb = Path(os.environ.get("REBOOTARG", ""))
    X = stat.S_IFREG | 0o755
    add = [("bin", stat.S_IFDIR | 0o755, None, None), ("etc", stat.S_IFDIR | 0o755, None, None), ("config", stat.S_IFDIR | 0o755, None, None),
           ("tmp", stat.S_IFDIR | 0o755, None, None), ("bin/busybox", X, d.BUSYBOX.read_bytes(), None), ("init", X, WRAP.replace("@DEADMAN@", a.deadman).encode(), None)]
    if rb.is_file():
        add += [("bin/rebootarg", X, rb.read_bytes(), None), ("bin/bash", X, b"#!/bin/busybox sh\nexec /bin/busybox sh\n", None),
                ("bin/reboot", X, b"#!/bin/busybox sh\nexec /bin/rebootarg \"$1\"\n", None),
                ("bin/systemctl", X, b"#!/bin/busybox sh\ncase \"$*\" in *bootloader*) exec /bin/rebootarg bootloader;; *recovery*) exec /bin/rebootarg recovery;; *reboot*) exec /bin/rebootarg \"\";; esac\nexit 1\n", None)]
    if a.fstab:
        ft = Path(a.fstab).read_text()
        if a.data_tmpfs:
            ft = "".join(("tmpfs /data tmpfs nodev,noatime,nosuid,mode=0771,size=3G latemount,wait\n" if l.split()[:1] == ["/dev/block/by-name/userdata"] else l)
                         for l in ft.splitlines(True))
        add.append(("fstab.bitra", stat.S_IFREG | 0o644, ft.encode(), None))
    have = {e[0] for e in out}
    out += [e for e in add if e[0] not in have or e[0] in ("init",)]
    with tempfile.TemporaryDirectory() as t:
        rd = Path(t, "ramdisk.cpio.gz")
        with gzip.GzipFile(rd, "wb", mtime=0) as g:
            g.write(d.cpio_newc(out))
        subprocess.run([sys.executable, str(d.MKBOOTIMG), "--header_version", "2", "--kernel", a.kernel, "--ramdisk", str(rd), "--dtb", a.dtb,
                        "--base", "0x0", "--kernel_offset", "0x8000", "--ramdisk_offset", "0x1000000", "--dtb_offset", "0x1f00000",
                        "--tags_offset", "0x100", "--pagesize", "4096", "--os_version", "13.0.0", "--os_patch_level", "2024-10",
                        "--cmdline", ("console=ttyMSM0,115200n8 earlycon=msm_geni_serial,0xa90000 androidboot.console=ttyMSM0 " + cmd + " " + a.cmdline_extra).strip(),
                        "-o", a.out], check=True)
    print("wrote", a.out, "from", a.src)


main()
