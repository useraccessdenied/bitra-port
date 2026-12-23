#!/usr/bin/env python3
"""Make a debuggable copy of the Alpine release rootfs without root (debugfs -w):
root password (default 'bitra'), setuid busybox so `su -` works for user bitra, bitra in wheel,
and enable the USB debug services (bitra-net, bitra-telnetd, bitra-udhcpd) in the default runlevel.
Usage: fix_alpine_release.py SRC.ext4 OUT.ext4 [ROOT_PASSWORD]
"""
import hashlib, shutil, subprocess, sys, tempfile
from pathlib import Path

src, out = sys.argv[1], sys.argv[2]
pw = sys.argv[3] if len(sys.argv) > 3 else "bitra"
shutil.copyfile(src, out)

def dfs(cmd, write=False):
    r = subprocess.run(["debugfs"] + (["-w"] if write else []) + ["-R", cmd, out], capture_output=True, text=True)
    return r.stdout

shadow = dfs("cat /etc/shadow").splitlines()
group = dfs("cat /etc/group").splitlines()
h = subprocess.run(["openssl", "passwd", "-6", pw], capture_output=True, text=True, check=True).stdout.strip()
new_shadow = [("root:%s:20000:0:::::" % h) if l.startswith("root:") else l for l in shadow]
new_group = [(l + ",bitra") if l.startswith("wheel:") and "bitra" not in l else l for l in group]
assert any(l.startswith("root:$6$") for l in new_shadow) and any("wheel" in l and "bitra" in l for l in new_group)

with tempfile.TemporaryDirectory() as t:
    for name, lines, mode, gid in (("shadow", new_shadow, 0o100640, 42), ("group", new_group, 0o100644, 0)):
        p = Path(t, name); p.write_text("\n".join(lines) + "\n")
        dfs(f"rm /etc/{name}", True)
        dfs(f"write {p} /etc/{name}", True)
        dfs(f"sif /etc/{name} mode {mode}", True)
        dfs(f"sif /etc/{name} gid {gid}", True)
dfs("sif /bin/busybox mode 0104755", True)
for svc in ("bitra-net", "bitra-telnetd", "bitra-udhcpd"):
    dfs(f"symlink /etc/runlevels/default/{svc} /etc/init.d/{svc}", True)
print(dfs("ls -l /etc/runlevels/default"))
print(dfs("stat /bin/busybox").splitlines()[1])
print(subprocess.run(["e2fsck", "-fn", out], capture_output=True, text=True).stdout[-300:])
print(hashlib.sha256(Path(out).read_bytes()).hexdigest(), out)
