#!/usr/bin/env python3
"""A rootless arm64 development chroot (Debian forky, same base as the Mobian image) to build and test our patched C projects against the phone's libraries.

  python3 scripts/mobian_devroot.py setup [--build-dep SRC_PACKAGE ...]   # untar the cached base stage, add deb-src, install the toolchain (once)
  python3 scripts/mobian_devroot.py run [--bind HOST_DIR:/src] -- COMMAND...   # run a command in the chroot (qemu-user), optional bind mounts (rw)

The root lives in build/mobian/devroot (gitignored). Runs under `unshare --map-root-user --map-auto --mount --pid --fork` like build_mobian_rootfs.py (imports its helpers).
"""
import argparse, os, shutil, subprocess, sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_mobian_rootfs as bm

DEVROOT = bm.BUILD / "devroot"


def devroot(arch):
    return bm.BUILD / ("devroot" if arch == "arm64" else f"devroot-{arch}")
TOOLCHAIN = ["build-essential", "meson", "ninja-build", "pkgconf", "git", "ca-certificates", "gdb", "valgrind", "python3", "strace"]


def setup(a):
    global DEVROOT
    DEVROOT = devroot(a.arch)
    ns = SimpleNamespace(suite=a.suite, rebuild_base=False, arch=a.arch)
    if not DEVROOT.exists() or a.fresh:
        bm.untar_root(bm.stage_base(ns), DEVROOT)
    bm.apt_config(ns, DEVROOT)
    # source packages for apt-get build-dep
    (DEVROOT / "etc/apt/sources.list.d/debian-src.sources").write_text(
        f"Types: deb-src\nURIs: {bm.DEB}\nSuites: {a.suite}\nComponents: main\nSigned-By: /usr/share/keyrings/debian-archive-keyring.gpg\n")
    cache = bm.BUILD / "apt-cache"
    (cache / "partial").mkdir(parents=True, exist_ok=True)
    arch = DEVROOT / "var/cache/apt/archives"
    arch.mkdir(parents=True, exist_ok=True)
    with bm.chroot_mounts(DEVROOT):
        bm.sh("mount", "--bind", cache, arch)
        try:
            bm.cr(DEVROOT, "apt-get", "update")
            bm.cr(DEVROOT, "apt-get", "-y", "install", *TOOLCHAIN)
            for src in a.build_dep:
                bm.cr(DEVROOT, "apt-get", "-y", "build-dep", src)
        finally:
            subprocess.run(["umount", "-l", str(arch)], stderr=subprocess.DEVNULL)
    print("devroot ready:", DEVROOT)


def run(a):
    global DEVROOT
    DEVROOT = devroot(a.arch)
    with bm.chroot_mounts(DEVROOT):
        mounted = []
        try:
            for spec in a.bind:
                host, tgt = spec.split(":", 1)
                dst = DEVROOT / tgt.lstrip("/")
                dst.mkdir(parents=True, exist_ok=True)
                bm.sh("mount", "--bind", host, dst)
                mounted.append(dst)
            env = dict(bm.ENV)
            r = subprocess.run(["chroot", str(DEVROOT), "/usr/bin/env", "-i", *[f"{k}={v}" for k, v in env.items()], "/bin/sh", "-c", "cd /src 2>/dev/null; " + " ".join(a.cmd)])
            sys.exit(r.returncode)
        finally:
            for m in reversed(mounted):
                subprocess.run(["umount", "-l", str(m)], stderr=subprocess.DEVNULL)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("setup"); s.add_argument("--suite", default="forky"); s.add_argument("--arch", default="arm64", choices=["arm64", "amd64"]); s.add_argument("--fresh", action="store_true"); s.add_argument("--build-dep", action="append", default=[])
    r = sub.add_parser("run"); r.add_argument("--arch", default="arm64", choices=["arm64", "amd64"]); r.add_argument("--bind", action="append", default=[]); r.add_argument("cmd", nargs=argparse.REMAINDER)
    inner = "--inner" in sys.argv
    argv = [x for x in sys.argv[1:] if x != "--inner"]
    a = ap.parse_args(argv)
    if not inner:
        os.execvp("unshare", ["unshare", "--map-root-user", "--map-auto", "--mount", "--pid", "--fork", sys.executable, *sys.argv, "--inner"])
    if a.cmd == "run" and a.cmd[:1] == ["--"]:
        a.cmd = a.cmd[1:]
    (setup if a.cmd == "setup" else run)(a)


if __name__ == "__main__":
    main()
