#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Seed the SDX55M's device-unique images for the in-kernel Sahara loader (docs/42).

The kernel (MHI_BUS_SAHARA) asks for qcom/sdx55m/{efs1.bin,efs2.bin,efs3.bin,mdmddr.mbn} (Sahara ids 16/17/20/34). In modem.img these are
placeholders; the real ones are this phone's own partitions mdm1m9kefs1, mdm1m9kefs2, mdm1oemnvbktmp and mdmddr (docs/39 phase 3).
This copies them into /var/lib/bitra-modem/images and links them from /lib/firmware/updates/qcom/sdx55m/, which the firmware loader
searches before /lib/firmware.

Sources (never written):
  --from-dir DIR      the verified backups (NAME.img + NAME.img.sha256, android/backups/<date>/parts/), copied to the phone first
  --from-partitions   read the UFS partitions by PARTLABEL, opened O_RDONLY

Run on the phone as root. Existing copies are kept unless --force. Prints a sha256 manifest.
"""
import argparse
import hashlib
import os
import sys

STATE = "/var/lib/bitra-modem/images"
FWDIR = "/lib/firmware/updates/qcom/sdx55m"
# partition -> (firmware name asked by the kernel, expected first LE word = MBN image id, or None)
IMAGES = {
    "mdm1m9kefs1": ("efs1.bin", 0x10),
    "mdm1m9kefs2": ("efs2.bin", 0x11),
    "mdm1oemnvbktmp": ("efs3.bin", 0x14),
    "mdmddr": ("mdmddr.mbn", 0x22),  # 1 MiB DDR training data; same first word as the 40-byte stub in modem.img
}


def by_partlabel(name):
    for blk in sorted(os.listdir("/sys/class/block")):
        try:
            with open(f"/sys/class/block/{blk}/uevent") as f:
                if f"PARTNAME={name}\n" in f.read():
                    return f"/dev/{blk}"
        except OSError:
            continue
    sys.exit(f"partition {name} not found")


def read_source(args, name):
    if args.from_partitions:
        fd = os.open(by_partlabel(name), os.O_RDONLY)
        try:
            with os.fdopen(fd, "rb", closefd=False) as f:
                return f.read()
        finally:
            os.close(fd)
    path = os.path.join(args.from_dir, f"{name}.img")
    with open(path, "rb") as f:
        data = f.read()
    with open(path + ".sha256") as f:
        want = f.read().split()[0]
    got = hashlib.sha256(data).hexdigest()
    if got != want:
        sys.exit(f"{path}: sha256 {got} != {want}")
    return data


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--from-dir")
    src.add_argument("--from-partitions", action="store_true")
    ap.add_argument("--force", action="store_true", help="replace existing copies")
    args = ap.parse_args()

    os.makedirs(STATE, mode=0o700, exist_ok=True)
    os.makedirs(FWDIR, mode=0o755, exist_ok=True)
    for name, (fw, magic) in IMAGES.items():
        dst = os.path.join(STATE, name)
        if os.path.exists(dst) and not args.force:
            with open(dst, "rb") as f:
                data = f.read()
            print(f"keep  {name}")
        else:
            data = read_source(args, name)
            if magic is not None and int.from_bytes(data[:4], "little") != magic:
                sys.exit(f"{name}: first word {data[:4].hex()} is not the MBN id {magic:#x}")
            tmp = dst + ".tmp"
            with open(tmp, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.chmod(tmp, 0o600)
            os.replace(tmp, dst)
            print(f"seed  {name}")
        link = os.path.join(FWDIR, fw)
        if os.path.islink(link) or os.path.exists(link):
            os.unlink(link)
        os.symlink(dst, link)
        print(f"{hashlib.sha256(data).hexdigest()}  {name} ({len(data)} bytes) <- {link}")


if __name__ == "__main__":
    main()
