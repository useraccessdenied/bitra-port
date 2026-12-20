#!/usr/bin/env python3
"""hakios-run.py IMAGE [options]: boot a HakiOS image on the phone, wait for the loader's reset, read the
RAM log ring back from Linux as text, and check it for the lines the run must print.

No screenshots: the loader mirrors its log and the kernel mirrors its console into RAM (arch/arm64/boot/src/ramlog.c,
osfmk/console/serial_console.c: loader ring XNULDLOG at PA 0xf4000000, kernel ring XNUPMLOG at 0xf4100000, 1 MiB each);
RAM survives the reset, Linux boots, and `insmod xnulog.ko` shows it as /proc/xnulog (tools/xnulog).

Two routes: fastboot (staging, `fastboot boot`) goes through the Mac the phone's USB cable is plugged into
(ssh mac "bitra-agent <cmd>", agent/README.md); everything in Linux goes straight to the phone over Tailscale
(ssh bitra, passwordless sudo). The ring needs xnulog.ko built for the running kernel (tools/xnulog/README.md); it is
copied to the phone's home directory once (/tmp is lost at every reboot).

Safety (project rules, CLAUDE.md):
  * Nothing is sent to the phone without --go: without it the script only prints the plan and checks what it can
    (the image's sha256, the agent, the phone's state). The owner's "go" for the image is what --go stands for.
  * The image is staged with its sha256 and the agent verifies it; the phone must be seen in fastboot in at least
    3 of 4 steady checks before the boot.
  * Writes nothing to the phone's flash (ramboot = `fastboot boot`); never touches firmware LUNs.
  * Everything is bounded by a timeout. A phone that hangs and never resets is only reported (it needs the power key).

Exit status: 0 all expectations met, 1 an expectation failed, 2 the run itself failed (no image, no fastboot, no
return of the phone, no ring).
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
READRING = os.path.join(HERE, 'xnulog', 'readring.py')
SERIAL = 'e71c1ddc'          # the phone's fastboot serial (docs/27)
LOADER_RING, KERNEL_RING, RING_SIZE = 0xf4000000, 0xf4100000, 0x100000


def say(msg):
    print('[%s] %s' % (time.strftime('%H:%M:%S'), msg), flush=True)


def agent(mac, args, stdin=None, timeout=120, binary=False):
    """ssh MAC "bitra-agent ARGS": returns (rc, stdout, stderr)."""
    cmd = ['ssh', '-o', 'ConnectTimeout=20', mac, 'bitra-agent ' + args]
    try:
        r = subprocess.run(cmd, stdin=stdin, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return 124, b'' if binary else '', 'timeout after %d s' % timeout
    if binary:
        return r.returncode, r.stdout, r.stderr.decode('utf-8', 'replace')
    return r.returncode, r.stdout.decode('utf-8', 'replace'), r.stderr.decode('utf-8', 'replace')


def jparse(text):
    try:
        return json.loads(text)
    except ValueError:
        return {}


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def phone_ssh(host, command, timeout=60, binary=False):
    """ssh HOST COMMAND to the phone's Linux: (rc, stdout, stderr)."""
    cmd = ['ssh', '-o', 'ConnectTimeout=10', '-o', 'BatchMode=yes', host, command]
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return 124, b'' if binary else '', 'timeout after %d s' % timeout
    if binary:
        return r.returncode, r.stdout, r.stderr.decode('utf-8', 'replace')
    return r.returncode, r.stdout.decode('utf-8', 'replace'), r.stderr.decode('utf-8', 'replace')


def phone_state(mac, host):
    """'linux' (ssh answers), 'fastboot' (the Mac sees the serial), else 'absent'."""
    rc, out, _e = phone_ssh(host, 'uname -r', timeout=20)
    if rc == 0 and out.strip():
        return 'linux'
    rc, out, _e = agent(mac, 'fastboot -- devices', timeout=60)
    return 'fastboot' if SERIAL in out else 'absent'


def ring_text(host, pa, size, module):
    """The text of one ring: sudo insmod xnulog.ko pa= size=, stream /proc/xnulog, decode with readring.py."""
    rc, out, err = phone_ssh(host, "sudo -n rmmod xnulog 2>/dev/null; sudo -n insmod %s pa=%#x size=%#x && echo loaded" % (module, pa, size))
    if 'loaded' not in out:
        return None, 'insmod failed: %s %s' % (out.strip()[:120], err.strip()[:120])
    rc, data, err = phone_ssh(host, 'sudo -n cat /proc/xnulog', timeout=120, binary=True)
    phone_ssh(host, 'sudo -n rmmod xnulog', timeout=30)
    if rc != 0 or len(data) < 64:
        return None, 'cat /proc/xnulog failed: rc %d, %d bytes %s' % (rc, len(data), err.strip()[:100])
    tmp = '/tmp/hakios-run-ring-%d-%x.bin' % (os.getpid(), pa)
    with open(tmp, 'wb') as f:
        f.write(data)
    r = subprocess.run([sys.executable, READRING, tmp], capture_output=True, text=True)
    os.unlink(tmp)
    if r.returncode != 0:
        return None, 'readring: ' + (r.stderr or r.stdout).strip()[:160]
    return r.stdout, ''


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    ap.add_argument('image')
    ap.add_argument('--go', action='store_true', help="the owner said go for THIS image: really boot it (default: print the plan only)")
    ap.add_argument('--mac', default='mac', help='ssh name of the machine the phone is plugged into (fastboot)')
    ap.add_argument('--phone', default='bitra', help="ssh name of the phone's Linux (Tailscale)")
    ap.add_argument('--expect', action='append', default=[], metavar='TEXT', help='text the log must contain (repeatable; literal, or a regex with --regex)')
    ap.add_argument('--forbid', action='append', default=[], metavar='TEXT', help='text the log must NOT contain (repeatable; literal, or a regex with --regex)')
    ap.add_argument('--regex', action='store_true', help='read --expect/--forbid as regular expressions (default: literal text)')
    ap.add_argument('--module-src', default=None, help='a xnulog.ko built for the phone\'s running kernel: copied to ~/xnulog.ko when the phone has none or another vermagic')
    ap.add_argument('--module', default='xnulog.ko', help='xnulog.ko on the phone (relative to its home directory)')
    ap.add_argument('--return-timeout', type=int, default=600, help='seconds to wait for the phone to come back in Linux')
    ap.add_argument('--log-dir', default=os.path.join(HERE, '..', 'logs'), help='where the text of the run is kept')
    ap.add_argument('--rings-only', action='store_true', help='boot nothing: only read the rings now in RAM (the last run) and check them')
    ap.add_argument('--no-reboot-to-fastboot', action='store_true', help='the phone is already in fastboot')
    a = ap.parse_args()

    if not os.path.isfile(a.image):
        sys.exit('no such image: ' + a.image)
    name = os.path.basename(a.image)
    digest = sha256(a.image)
    say('image %s sha256 %s (%d bytes)' % (name, digest, os.path.getsize(a.image)))
    state = phone_state(a.mac, a.phone)
    say('phone state: %s' % state)
    plan = ['stage %s with its sha256 on the Mac' % name]
    if state == 'linux' and not a.no_reboot_to_fastboot:
        plan.append('to-fastboot (from the phone\'s Linux)')
    plan += ['3 of 4 steady fastboot checks for %s' % SERIAL, 'ramboot %s (fastboot boot: writes nothing)' % name,
             'wait for the loader\'s reset and for Linux (up to %d s)' % a.return_timeout,
             'read the loader ring %#x and the kernel ring %#x (%#x bytes each) as text' % (LOADER_RING, KERNEL_RING, RING_SIZE),
             'check %d expected and %d forbidden pattern(s)' % (len(a.expect), len(a.forbid))]
    if a.rings_only:
        plan = ['read the loader ring and the kernel ring now in RAM', 'check the patterns']
    for i, p in enumerate(plan, 1):
        say('plan %d: %s' % (i, p))
    if a.rings_only:
        if state != 'linux':
            say('the phone is not in Linux: cannot read the rings')
            return 2
        return finish(a, name, digest)
    if not a.go:
        say('dry run (no --go): nothing was sent to the phone')
        return 0

    rc, out, err = agent(a.mac, 'stage --sha256 %s %s' % (digest, name), stdin=open(a.image, 'rb'), timeout=600)
    if rc != 0 or not jparse(out).get('verified'):
        say('STAGING FAILED: rc %d %s %s' % (rc, out.strip()[:200], err.strip()[:200]))
        return 2
    say('staged and verified on the Mac')

    if state == 'linux' and not a.no_reboot_to_fastboot:
        if a.module_src:
            rc, out, err = phone_ssh(a.phone, 'test -f %s && echo have' % a.module)
            if 'have' not in out:
                r = subprocess.run(['scp', '-q', '-o', 'BatchMode=yes', a.module_src, '%s:%s' % (a.phone, a.module)])
                say('module copied to the phone: rc %d' % r.returncode)
        say('rebooting the phone into the bootloader (sudo systemctl reboot --reboot-argument=bootloader)')
        phone_ssh(a.phone, 'sudo -n systemctl reboot --reboot-argument=bootloader', timeout=30)
        for _ in range(30):
            time.sleep(4)
            if phone_state(a.mac, a.phone) == 'fastboot':
                break
        else:
            say('the phone did not reach fastboot')
            return 2
    elif state not in ('fastboot', 'linux'):
        say('the phone is neither in fastboot nor in Linux (%s): not booting' % state)
        return 2
    seen = 0
    for _ in range(4):
        rc, out, _e = agent(a.mac, 'fastboot -- devices', timeout=60)
        seen += SERIAL in out
        time.sleep(3)
    say('steady fastboot checks: %d/4' % seen)
    if seen < 3:
        say('the phone is not steady in fastboot: not booting')
        return 2

    t0 = time.time()
    rc, out, err = agent(a.mac, 'ramboot %s' % name, timeout=180)
    if rc != 0 or not jparse(out).get('ok'):
        say('RAMBOOT FAILED: %s %s' % (out.strip()[:300], err.strip()[:200]))
        return 2
    say('booted: %s' % jparse(out).get('sha256', '?'))

    # the phone leaves fastboot, runs HakiOS, the loader resets it, Linux boots
    deadline = t0 + a.return_timeout
    back = False
    time.sleep(30)
    while time.time() < deadline:
        s = phone_state(a.mac, a.phone)
        if s == 'linux':
            back = True
            break
        time.sleep(10)
    if not back:
        say('THE PHONE DID NOT COME BACK in Linux within %d s (last state: %s): it may be hung and need the power key; '
            'nothing more is done' % (a.return_timeout, s))
        return 2
    say('Linux is back after %d s' % (time.time() - t0))

    return finish(a, name, digest)


def finish(a, name, digest):
    """Read both rings, keep the text, check the patterns."""
    if a.module_src and phone_ssh(a.phone, 'test -f %s && echo have' % a.module)[1].strip() != 'have':
        subprocess.run(['scp', '-q', '-o', 'BatchMode=yes', a.module_src, '%s:%s' % (a.phone, a.module)])
    log = []
    for title, pa in (('LOADER RING', LOADER_RING), ('KERNEL RING', KERNEL_RING)):
        text, why = ring_text(a.phone, pa, RING_SIZE, a.module)
        if text is None:
            say('%s: %s' % (title, why))
            log.append('== %s: NOT READ (%s) ==\n' % (title, why))
        else:
            log.append('== %s ==\n%s\n' % (title, text))
    full = '\n'.join(log)
    os.makedirs(a.log_dir, exist_ok=True)
    path = os.path.join(a.log_dir, '%s-%s.log' % (time.strftime('%Y%m%d-%H%M%S'), os.path.splitext(name)[0]))
    with open(path, 'w', encoding='utf-8') as f:
        f.write('image %s sha256 %s\n' % (name, digest))
        f.write(full)
    say('the text of the run: %s (%d lines)' % (os.path.abspath(path), full.count('\n')))
    if 'NOT READ' in full and 'KERNEL RING ==\n' not in full:
        say('the kernel ring could not be read')
    bad = 0
    for pat in a.expect:
        ok = re.search(pat if a.regex else re.escape(pat), full, re.M) is not None
        say('%s expected: %s' % ('ok  ' if ok else 'MISSING', pat))
        bad += not ok
    for pat in a.forbid:
        hit = re.search(pat if a.regex else re.escape(pat), full, re.M)
        say('%s forbidden: %s' % ('FOUND' if hit else 'ok   ', pat))
        bad += bool(hit)
    if not log or all('NOT READ' in x for x in log):
        return 2
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
