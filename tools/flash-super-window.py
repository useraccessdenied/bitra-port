#!/usr/bin/env python3
"""Write a Darwin root image into the FREE TAIL of the phone's `super` partition, and prove it by readback.

    flash-super-window.py IMAGE [--offset 0x4000000] [--phone bitra] [--go]

The phone must be running Linux and reachable as `ssh bitra` (passwordless sudo). Without --go nothing is written: the plan and the
checks are printed. What it refuses, and why:
  * a partition that is not named `super`, is mounted, or is smaller than offset + image;
  * an offset below 64 MiB (the start of `super` holds the ~50 MiB vendor ext4: docs/38) or not a multiple of 1 MiB;
  * an image whose size is not a multiple of 4096, or that does not start with an APFS container (NXSB at +32).
What it does with --go: hash the image here; hash the first 64 MiB of the partition on the phone; stream the image into the partition
at the offset (dd, direct, fsync, no truncation); read the same range back and compare sha256; hash the first 64 MiB again and compare
(the vendor image must be unchanged); print the line that the kernel's boot-args need. Exit 0 only when every comparison matched.
The partition is only ever written at [offset, offset + size). Nothing else on the phone is touched.
"""
import argparse
import hashlib
import subprocess
import sys
import time
from pathlib import Path

FLOOR = 64 << 20          # the vendor image lives below this in `super`
CHUNK = 4 << 20
SEGMENT = 256 << 20   # one ssh/dd per segment: a stalled link costs one segment, not the whole image


def say(text):
    print('[%s] %s' % (time.strftime('%H:%M:%S'), text), flush=True)


def phone(host, command, stdin=None, timeout=3600):
    return subprocess.run(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=15', host, command], input=stdin,
                          capture_output=True, timeout=timeout)


def phone_text(host, command, timeout=600):
    r = phone(host, command, timeout=timeout)
    if r.returncode != 0:
        raise SystemExit('on the phone: %s: %s' % (command, r.stderr.decode(errors='replace').strip()))
    return r.stdout.decode().strip()


def local_sha256(path, length=None):
    h = hashlib.sha256()
    left = path.stat().st_size if length is None else length
    with open(path, 'rb') as f:
        while left > 0:
            block = f.read(min(CHUNK, left))
            if not block:
                break
            h.update(block)
            left -= len(block)
    return h.hexdigest()


def remote_range_sha256(host, device, offset, length):
    """sha256 of device[offset : offset + length], read on the phone (offset and length in bytes; offset a multiple of 1 MiB)."""
    assert offset % (1 << 20) == 0
    blocks = (length + (1 << 20) - 1) // (1 << 20)
    cmd = "sudo -n dd if=%s bs=1M skip=%d count=%d status=none | head -c %d | sha256sum" % (device, offset >> 20, blocks, length)
    return phone_text(host, cmd, timeout=3600).split()[0]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('image')
    ap.add_argument('--offset', default='0x4000000', help='byte offset inside super (default 64 MiB; never below 64 MiB)')
    ap.add_argument('--phone', default='bitra')
    ap.add_argument('--device', default='/dev/sda10', help="the phone's block device of `super` (checked by its partition label)")
    ap.add_argument('--go', action='store_true', help='really write (default: print the plan and run the read-only checks)')
    a = ap.parse_args()

    image = Path(a.image)
    offset = int(a.offset, 0)
    size = image.stat().st_size
    if offset < FLOOR or offset % (1 << 20):
        raise SystemExit('refused: offset %#x must be >= 64 MiB and a multiple of 1 MiB' % offset)
    if size == 0 or size % 4096:
        raise SystemExit('refused: image size %d is not a multiple of 4096' % size)
    with open(image, 'rb') as f:
        f.seek(32)
        if f.read(4) != b'NXSB':
            raise SystemExit('refused: no APFS container superblock (NXSB at +32) in %s' % image)

    say('image %s: %d bytes (%.2f GiB)' % (image.name, size, size / (1 << 30)))
    digest = local_sha256(image)
    say('image sha256 %s' % digest)

    host, dev = a.phone, a.device
    if phone_text(host, 'uname -r').find('bitra') < 0:
        raise SystemExit('refused: the phone does not answer as the Linux of bitra')
    label = phone_text(host, 'sudo -n blkid -s PARTLABEL -o value %s' % dev)
    total = int(phone_text(host, 'sudo -n blockdev --getsize64 %s' % dev))
    mounts = phone_text(host, "grep -c '^%s' /proc/mounts || true" % dev)
    swaps = phone_text(host, "grep -c '^%s' /proc/swaps || true" % dev)
    say('phone: %s is `%s`, %d bytes, %s mount(s), %s swap(s)' % (dev, label, total, mounts, swaps))
    if label != 'super':
        raise SystemExit('refused: %s is named %r, not super' % (dev, label))
    if mounts != '0' or swaps != '0':
        raise SystemExit('refused: %s is in use' % dev)
    if offset + size > total:
        raise SystemExit('refused: offset + image (%d) is beyond the partition (%d)' % (offset + size, total))
    before = remote_range_sha256(host, dev, 0, FLOOR)
    say('the first 64 MiB of super (the vendor image) sha256 %s' % before)
    say('plan: write %d bytes at super + %#x (dd on the phone, direct, fsync), read them back, compare sha256, re-check the first 64 MiB'
        % (size, offset))
    if not a.go:
        say('dry run (no --go): nothing was written')
        return 0

    say('writing (segments of %d MiB, each retried; a stalled link costs one segment)...' % (SEGMENT >> 20))
    started, done = time.time(), 0
    with open(image, 'rb') as f:
        while done < size:
            length = min(SEGMENT, size - done)
            f.seek(done)
            block = f.read(length)
            for attempt in range(1, 9):
                dd = subprocess.run(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=20', '-o', 'ServerAliveInterval=10',
                                     '-o', 'ServerAliveCountMax=6', host,
                                     'sudo -n dd of=%s bs=1M seek=%d iflag=fullblock oflag=direct conv=fsync,notrunc status=none'
                                     % (dev, (offset + done) >> 20)], input=block, capture_output=True)
                if dd.returncode == 0:
                    break
                say('  segment at %d MiB failed (try %d): %s' % (done >> 20, attempt, dd.stderr.decode(errors='replace').strip()[:120]))
                time.sleep(15 * attempt)
            else:
                raise SystemExit('FAILED: segment at %d MiB would not write after 8 tries' % (done >> 20))
            done += length
            say('  %d MiB of %d MiB (%.1f MiB/s)' % (done >> 20, size >> 20, done / (1 << 20) / max(time.time() - started, 1e-3)))
    sent = done
    say('wrote %d bytes in %.0f s; syncing' % (sent, time.time() - started))
    phone_text(host, 'sync; sudo -n blockdev --flushbufs %s' % dev)

    back = remote_range_sha256(host, dev, offset, size)
    after = remote_range_sha256(host, dev, 0, FLOOR)
    ok = True
    for what, got, want in (('the written range read back', back, digest), ('the first 64 MiB (vendor image)', after, before)):
        good = got == want
        ok &= good
        say('%s: %s %s' % ('ok    ' if good else 'FAILED', what, got))
    if not ok:
        return 1
    say('DONE: super + %#x holds %s (%d bytes). Boot-args: root_apfs_part=super root_apfs_off=%#x root_apfs_size=%#x root_apfs=ufs_darwin'
        % (offset, image.name, size, offset, size))
    return 0


if __name__ == '__main__':
    sys.exit(main())
