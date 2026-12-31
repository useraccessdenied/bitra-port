#!/usr/bin/env python3
"""super_update.py OLD.raw NEW.raw [--dry-run] : update `super` from the Alpine fallback, writing only the changed blocks.

OLD.raw is the unsparsed image (simg2img) of what is on the phone now, NEW.raw the wanted one.  Changed 4 KiB block runs are
packed into one blob, staged on the Mac, copied to the phone, written with dd and read back.  Avoids the large fastboot flash of
`super` (it left the bootloader unresponsive once, 2026-12-30).  Only the partition labelled `super` is written.
"""
import hashlib, subprocess, sys, time

BS, GAP, CHUNK = 4096, 256, 1 << 22


def agent(args, stdin=None, timeout=900):
    r = subprocess.run(["ssh", "-o", "ConnectTimeout=15", "mac", "bitra-agent " + args], stdin=stdin, capture_output=True, timeout=timeout)
    out = r.stdout.decode(errors="replace")
    if r.returncode or '"ok": false' in out:
        sys.exit("agent failed: %s\n%s%s" % (args[:80], out, r.stderr.decode(errors="replace")))
    return out


def sh(cmd, timeout=600):
    return agent("sh --timeout %d '%s'" % (timeout, cmd), timeout=timeout + 60)


def changed_runs(old, new):
    runs, block = [], 0
    with open(old, "rb") as a, open(new, "rb") as b:
        while True:
            x, y = a.read(CHUNK), b.read(CHUNK)
            if not y:
                return runs
            if x != y:
                for i in range(0, len(y), BS):
                    if x[i:i + BS] != y[i:i + BS]:
                        n = block + i // BS
                        if runs and n - (runs[-1][0] + runs[-1][1]) <= GAP:
                            runs[-1][1] = n - runs[-1][0] + 1
                        else:
                            runs.append([n, 1])
            block += len(y) // BS


def wait_for_phone(hours=8):
    """Wait until the Mac answers and the phone is in the Alpine fallback (the Mac may be rebooting)."""
    end = time.time() + hours * 3600
    while time.time() < end:
        try:
            r = subprocess.run(["ssh", "-o", "ConnectTimeout=15", "mac", "bitra-agent state"], capture_output=True, timeout=60)
            if b'"mode": "linux"' in r.stdout and b'"host": "bitra"' in r.stdout:
                return
        except subprocess.TimeoutExpired:
            pass
        print("waiting for the Mac and the phone (Alpine)", flush=True)
        time.sleep(30)
    sys.exit("phone not reachable")


def apply(new, runs, label):
    blob = new + ".delta"
    digest = hashlib.sha256()
    with open(new, "rb") as src, open(blob, "wb") as dst:
        for start, n in runs:
            src.seek(start * BS)
            data = src.read(n * BS)
            digest.update(data)
            dst.write(data)
    want = digest.hexdigest()
    with open(blob, "rb") as f:
        agent("stage --sha256 %s super.delta" % want, stdin=f)
    print("batch %s staged; copying to the phone" % label)
    agent("put super.delta /root/super.delta", timeout=180)
    writes, reads, off = [], [], 0
    for start, n in runs:
        writes.append("dd if=/root/super.delta of=$D bs=4096 skip=%d seek=%d count=%d conv=notrunc 2>/dev/null" % (off, start, n))
        reads.append("dd if=$D bs=4096 skip=%d count=%d 2>/dev/null" % (start, n))
        off += n
    script = ("set -e\nD=/dev/disk/by-partlabel/super\ngrep -qx PARTNAME=super /sys/class/block/$(basename $(readlink -f $D))/uevent\n"
              + "\n".join(writes) + "\nsync\necho 3 > /proc/sys/vm/drop_caches\n(\n" + "\n".join(reads) + "\n) | sha256sum\n")
    local = blob + ".sh"
    with open(local, "w") as f:
        f.write(script)
    with open(local, "rb") as f:
        agent("stage --sha256 %s super-update.sh" % hashlib.sha256(script.encode()).hexdigest(), stdin=f)
    agent("put super-update.sh /root/super-update.sh")
    got = sh("sh /root/super-update.sh")
    if want not in got:
        sys.exit("readback mismatch: want %s got %s" % (want, got))
    sh("rm -f /root/super.delta /root/super-update.sh")
    print("written and read back OK", want)


def main():
    old, new = sys.argv[1], sys.argv[2]
    runs = changed_runs(old, new)
    print("%d runs, %.1f MiB to write" % (len(runs), sum(n for _, n in runs) * BS / 2**20))
    if "--dry-run" in sys.argv or not runs:
        return
    wait_for_phone()
    # small batches with retries: the USB network drops large transfers (and the Mac cannot read 2 GiB files)
    limit, batches, size = (32 << 20) // BS, [[]], 0
    for start, n in runs:
        while n:
            take = min(n, limit - size)
            batches[-1].append((start, take))
            start, n, size = start + take, n - take, size + take
            if size == limit:
                batches.append([])
                size = 0
    batches = [b for b in batches if b]
    for i, batch in enumerate(batches, 1):
        for attempt in range(1, 6):
            try:
                apply(new, batch, "%d/%d" % (i, len(batches)))
                break
            except (SystemExit, subprocess.TimeoutExpired) as e:
                print("batch %d attempt %d failed: %s" % (i, attempt, str(e)[:200]), flush=True)
                if attempt == 5:
                    raise
                time.sleep(30)
                wait_for_phone()


main()
