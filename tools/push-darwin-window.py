#!/usr/bin/env python3
"""push-darwin-window.py IMAGE [--offset 0x4000000] [--chunk-mib 1024] [--go]

Write a Darwin root image into `super` at OFFSET (>= 64 MiB) through the Mac agent, in chunks under 2 GiB (the agent's
`put` fails on a file of 2 GiB or more: macOS read() EINVAL). Per chunk: sha256 here -> `stage` on the Mac -> `put` to the
phone's /root (sha256 checked by the agent) -> dd into the partition at the offset (direct, fsync) -> chunk removed.
At the end every chunk's range is read back from the partition and compared. Without --go only the plan is printed.
Guards: the partition behind /dev/disk/by-partlabel/super is used, must not be mounted, must hold offset+size; offset below
64 MiB or not a multiple of 4096 refused. Nothing else on the phone is written (the chunks go to /root on userdata)."""
import argparse, hashlib, json, subprocess, sys, time
from pathlib import Path

def say(m): print('[%s] %s' % (time.strftime('%H:%M:%S'), m), flush=True)

def agent(args, stdin=None, timeout=3600):
    r = subprocess.run(['ssh', '-o', 'ConnectTimeout=20', 'mac', 'bitra-agent ' + args], stdin=stdin, capture_output=True, timeout=timeout)
    out = r.stdout.decode(errors='replace')
    try:
        return json.loads(out) if out.strip().startswith('{') else out
    except ValueError:
        return out

def sh(cmd, timeout=3600):
    r = agent("sh '%s' --timeout %d" % (cmd, timeout), timeout=timeout + 60)
    return r if isinstance(r, str) else (r.get('stdout') or json.dumps(r))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('image'); ap.add_argument('--offset', default='0x4000000'); ap.add_argument('--chunk-mib', type=int, default=1024)
    ap.add_argument('--go', action='store_true')
    a = ap.parse_args()
    img = Path(a.image); size = img.stat().st_size; off = int(a.offset, 0); chunk = a.chunk_mib << 20
    assert off >= 64 << 20 and off % 4096 == 0 and size % 4096 == 0 and chunk % 4096 == 0 and chunk < 2 << 30
    chunks = [(i, i * chunk, min(chunk, size - i * chunk)) for i in range((size + chunk - 1) // chunk)]
    say('image %s, %d bytes, %d chunks, into super at %#x' % (img, size, len(chunks), off))
    if not a.go:
        say('plan only (no --go)'); return 0
    part = sh('readlink -f /dev/disk/by-partlabel/super').strip().splitlines()[-1]
    mounted = sh('grep -c "^%s" /proc/mounts || true' % part).strip().splitlines()[-1]
    psize = int(sh('blockdev --getsize64 %s' % part).strip().splitlines()[-1])
    say('partition %s, %d bytes, mounted lines %s' % (part, psize, mounted))
    if not part.startswith('/dev/sd') or mounted != '0' or psize < off + size:
        sys.exit('refused: partition checks failed')
    shas = {}
    for i, start, n in chunks:
        h = hashlib.sha256()
        with open(img, 'rb') as f:
            f.seek(start); left = n
            while left:
                b = f.read(min(left, 4 << 20)); h.update(b); left -= len(b)
        shas[i] = h.hexdigest()
        name = 'd7chunk%d' % i
        say('chunk %d: stage %d bytes sha %s' % (i, n, shas[i][:12]))
        p = subprocess.Popen(['ssh', 'mac', 'bitra-agent stage --sha256 %s %s' % (shas[i], name)], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        with open(img, 'rb') as f:
            f.seek(start); left = n
            while left:
                b = f.read(min(left, 4 << 20)); p.stdin.write(b); left -= len(b)
        p.stdin.close(); out = p.stdout.read(); p.wait()
        if b'"verified": true' not in out: sys.exit('stage failed: %r' % out)
        say('chunk %d: put' % i)
        r = agent('put %s /root/%s' % (name, name), timeout=1500)
        if not (isinstance(r, dict) and r.get('ok') and shas[i] in json.dumps(r)): sys.exit('put failed: %r' % (r,))
        say('chunk %d: dd into %s at %#x' % (i, part, off + start))
        out = sh('dd if=/root/%s of=%s bs=4096 seek=%d oflag=direct conv=fsync 2>&1 | tail -1; rm -f /root/%s' % (name, part, (off + start) // 4096, name))
        say(out.strip())
    say('readback')
    for i, start, n in chunks:
        got = sh('dd if=%s bs=4096 skip=%d count=%d iflag=direct 2>/dev/null | sha256sum' % (part, (off + start) // 4096, n // 4096)).split()[0]
        say('chunk %d readback %s' % (i, 'OK' if got == shas[i] else 'MISMATCH %s' % got))
        if got != shas[i]: sys.exit(1)
    say('ALL MATCH: root_apfs_size=%#x' % size)
    return 0

sys.exit(main())
