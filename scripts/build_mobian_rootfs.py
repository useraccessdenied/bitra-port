#!/usr/bin/env python3
"""Build a Mobian (Debian + the Mobian repository) aarch64 root filesystem image for the bitra mainline port. Stdlib only, no sudo, no containers.

  python3 scripts/build_mobian_rootfs.py [--suite forky] [--size-mb 6144] [--out releases/mobian-rootfs.ext4] [--release]

This replaces the Alpine/OpenRC image (docs/37): systemd, ModemManager and the Mobian/Debian packaging instead of our own init scripts.
Stages (each cached under build/mobian, a stage is rebuilt only when its inputs change):
  1. base      Debian's own `debootstrap` (pinned .deb, sha256-checked, run from the build dir), foreign two-stage, inside a user namespace
               (`unshare --map-root-user --map-auto`); the second stage runs through the host's qemu-user binfmt.
  2. packages  apt inside the chroot: Debian `suite` + the Mobian repository (same suite), Mobian metas (mobian-phosh-phone, qcom-support-common)
               plus the bitra hardware extras. Cached as a tar, keyed by the package list and the repository setup.
  3. finish    kernel modules, firmware, per-device trees (sensors, GPU zap), units and config from rootfs-overlay-mobian/, users, enabled services.
Output: an ext4 image labelled bitra-root (the initramfs switch_roots into it, docs/37) plus its sha256. Nothing in a --release image is per unit
(no firmware generated from the phone, no sensor registry, no ssh keys): the first-boot units fetch them from the phone's own partitions.
"""
import argparse, contextlib, hashlib, json, lzma, os, re, shutil, subprocess, sys, tarfile, time, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import build_alpine_rootfs as alp   # reuse: compile_tool, install_modules, firmware paths (no side effects on import)

ROOT = alp.ROOT
BUILD = ROOT / "build/mobian"
OVERLAY = ROOT / "rootfs-overlay-mobian"
DEB = "https://deb.debian.org/debian"
SEC = "https://security.debian.org/debian-security"
MOB = "https://repo.mobian.org"
# bootstrap tools: Debian's debootstrap and its keyring. Pinned by sha256 (trust on first use: the hashes below were taken from deb.debian.org over TLS).
TOOLS = {
    "debootstrap_1.0.145_all.deb": ("https://deb.debian.org/debian/pool/main/d/debootstrap/debootstrap_1.0.145_all.deb",
                                    "2f044d9eac26e91bdee55e2d5907216c62c094ef21a88b4482cfa154b3c70c03"),
    "debian-archive-keyring_2025.1_all.deb": ("https://deb.debian.org/debian/pool/main/d/debian-archive-keyring/debian-archive-keyring_2025.1_all.deb",
                                              "9ea7778e443144ca490668737a8ab22dd3e748bb99e805e22ec055abeb3c7fac"),
}
# Mobian archive keys (https://repo.mobian.org/mobian.gpg): D569 936C 7E32 F193 CBAA EC48 393F 924A 855F B27D (Mobian Project) and
# 3206 6010 1B99 0C00 9FC0 DC5A ACB9 BCCB ED53 C8BC (Mobian Staging Archive). The package mobian-archive-keyring replaces this file once installed.
MOBIAN_KEY = ("https://repo.mobian.org/mobian.gpg", "076e26f2dd5f86ba09158e509529820fd53757ec2460735c30e58dcbca09a5ff")

BASE_INCLUDE = ["systemd", "systemd-sysv", "dbus", "udev", "ca-certificates", "debian-archive-keyring", "apt-utils", "kmod", "iproute2", "procps",
                "locales", "gnupg"]

# What goes into the image. Standard Mobian/Debian packages wherever one exists; the comment says which Alpine workaround each one replaces.
PACKAGES = [
    # (the variant's Mobian phone metapackage comes first, see VARIANTS)
    # Qualcomm support set: rmtfs, tqftpserv, protection-domain-mapper (pd-mapper), qrtr-tools, libqmi-utils, droid-juicer (first-boot firmware extraction),
    # firmware-atheros (ath11k/QCA6390 + Bluetooth), firmware-qcom-soc (Adreno, venus), systemd-zram-generator, mobile-usb-networking
    "qcom-support-common",
    # session start: greetd with autologin for the bitra user running phosh-session (configured in finish). Mobian trixie uses phrog as greeter, but phrog is
    # not in forky; greetd's own text greeter (agreety) is the fallback login.
    "greetd",
    # SLPI sensors: FastRPC daemon + Qualcomm Sensor Core client (libssc is built into iio-sensor-proxy 3.9+, replaces our SSC udev rule and bitra-sensors)
    "hexagonrpcd", "libssc-bin", "iio-sensor-proxy",
    # modem / GNSS tooling
    "libqmi-utils", "libmbim-utils", "geoclue-2.0", "qrtr-tools", "rmtfs", "tqftpserv", "protection-domain-mapper",
    # GPU / graphics (freedreno + turnip)
    "mesa-vulkan-drivers", "libgl1-mesa-dri", "libdrm-freedreno1", "vulkan-tools", "mesa-utils",
    # audio
    "alsa-utils", "alsa-ucm-conf", "pipewire-audio",
    # remote access and the bitra-agent link (sshd replaces telnetd, docs/37)
    "openssh-server", "sudo", "python3", "dnsmasq-base",
    # growfs, pstore and the journal are systemd's own units
    "e2fsprogs", "systemd-timesyncd", "systemd-resolved",
    # bring-up tools
    "i2c-tools", "evtest", "htop", "nano", "strace", "tcpdump", "curl", "wget", "pciutils", "usbutils", "less", "iputils-ping", "bash-completion",
    "bluez-tools", "iw", "rfkill", "wireless-regdb", "kbd", "ethtool",
]
VARIANTS = {
    # the Mobian phone stack: Phosh session, feedbackd, ModemManager + Calls + Chatty (SMS), NetworkManager, PipeWire/WirePlumber, iio-sensor-proxy,
    # time (systemd-timesyncd), bluez, wpa_supplicant; mobian-tweaks add the phone defaults (docs/37 table)
    "phosh": ["mobian-phosh-phone"] + PACKAGES,
    # Plasma Mobile 6 (Mobian's metapackage: plasma-mobile-core + plasma-dialer, spacebar, PIM; same ModemManager/NetworkManager/PipeWire base)
    "plasma": ["mobian-plasma-mobile-phone"] + PACKAGES,
}

# Apps needed to test every hardware block from the touch screen (a separate cached apt layer: changing this list does not redo the core install).
APPS = {"phosh": [
    # telephony: calls (Calls), SMS/MMS (Chatty + mmsd-tng), contacts, cell broadcast
    "gnome-calls", "chatty", "gnome-contacts", "mmsd-tng", "cellbroadcastd",
    # camera: Megapixels and GNOME Snapshot (libcamera/PipeWire), libcamera and V4L2 command line tools
    "megapixels", "gnome-snapshot", "libcamera-tools", "v4l-utils", "gstreamer1.0-libcamera", "pipewire-libcamera",
    # GNSS: Maps through geoclue/ModemManager
    "gnome-maps",
    # audio and video: recorder, music, video player, mixer
    "gnome-sound-recorder", "amberol", "livi", "pavucontrol",
    # NFC (kernel NFC subsystem + neard), sensors, power and battery
    "neard", "neard-tools", "libnfc-bin", "powertop", "upower", "power-profiles-daemon", "lm-sensors",
    # everyday apps
    "firefox-esr", "epiphany-browser", "portfolio-filemanager", "papers", "loupe", "gnome-text-editor", "gnome-console", "gnome-calculator", "gnome-calendar",
    "gnome-clocks", "gnome-weather", "gnome-characters", "gnome-font-viewer", "gnome-software",
    # settings, system and on-screen keyboard
    "gnome-control-center", "phosh-mobile-settings", "gnome-system-monitor", "gnome-disk-utility", "gnome-logs", "gnome-usage", "phosh-tour",
    "phosh-osk-stevia-uim", "gnome-bluetooth-sendto", "wl-clipboard", "wlr-randr",
    # load and GPU tests
    "stress-ng", "iperf3", "glmark2-es2-wayland",
    # Recommends of the Mobian/Phosh metapackages that --no-install-recommends dropped (audit 2026-11-30 §3.1): lockscreen plugins, the Phosh sound
    # theme, the touch-friendly Firefox defaults, the userspace OOM killer (with zram), and the ssh/rsync clients
    "phosh-plugins", "sound-theme-phosh", "firefox-esr-mobile-config", "systemd-oomd", "openssh-client", "rsync",
], "plasma": [
    # the Plasma Mobile app set (Dolphin, Kalk, Clock, Weather, Koko, Okular, Qrca, Kasts, Alligator, Marknote, Plasma Camera, PIM) plus the
    # Recommends that --no-install-recommends drops: haptics bridge for feedback (hfd-service), tweaks, wallpapers
    "plasma-mobile-full", "plasma-mobile-tweaks", "plasma-workspace-wallpapers", "hfd-service",
    # telephony contacts, camera tools (same as the Phosh image), maps, audio/video
    "plasma-phonebook", "megapixels", "libcamera-tools", "v4l-utils", "gstreamer1.0-libcamera", "pipewire-libcamera", "marble-maps",
    "elisa", "haruna", "pavucontrol-qt",
    # NFC, sensors, power and battery (same as the Phosh image)
    "neard", "neard-tools", "libnfc-bin", "powertop", "upower", "power-profiles-daemon", "lm-sensors",
    # everyday and system
    "angelfish", "firefox-esr", "firefox-esr-mobile-config", "qmlkonsole", "discover", "plasma-systemmonitor", "kinfocenter", "wl-clipboard",
    # load and GPU tests
    "stress-ng", "iperf3", "glmark2-es2-wayland",
    "systemd-oomd", "openssh-client", "rsync",
]}


def get(url):
    with urllib.request.urlopen(url, timeout=300) as r:
        return r.read()


def sh(*cmd, **kw):
    return subprocess.run(list(map(str, cmd)), check=True, **kw)


def fetch(url, name, sha256):
    BUILD.mkdir(parents=True, exist_ok=True)
    p = BUILD / "tools" / name
    p.parent.mkdir(exist_ok=True)
    if not p.exists():
        p.write_bytes(get(url))
    if hashlib.sha256(p.read_bytes()).hexdigest() != sha256:
        p.unlink()
        sys.exit(f"sha256 mismatch for {name}")
    return p


def debootstrap_tools():
    t = BUILD / "tools"
    for name, (url, h) in TOOLS.items():
        d = t / ("x_" + name.split("_")[0])
        if not d.exists():
            deb = fetch(url, name, h)
            d.mkdir()
            with contextlib.chdir(d):
                sh("ar", "x", deb)
                sh("tar", "xf", next(Path(".").glob("data.tar.*")))
    return t / "x_debootstrap", t / "x_debian-archive-keyring"


@contextlib.contextmanager
def chroot_mounts(root):
    """/dev (tmpfs with only the standard device nodes bound in, plus a private devpts), /proc, and fresh /run + /tmp for the chroot. We are in our own
    mount namespace, so nothing leaks to the host; the unmounts below only keep the tar of the finished tree clean."""
    for sub in ("dev", "proc", "run", "tmp", "sys"):
        (root / sub).mkdir(exist_ok=True)
    dev = root / "dev"
    sh("mount", "-t", "tmpfs", "-o", "mode=755", "tmpfs", dev)
    for n in ("null", "zero", "full", "random", "urandom", "tty"):
        (dev / n).touch()
        sh("mount", "--bind", f"/dev/{n}", dev / n)
    (dev / "pts").mkdir()
    sh("mount", "-t", "devpts", "-o", "newinstance,ptmxmode=0666,mode=0620", "devpts", dev / "pts")
    (dev / "ptmx").symlink_to("pts/ptmx")
    for link, tgt in (("fd", "/proc/self/fd"), ("stdin", "/proc/self/fd/0"), ("stdout", "/proc/self/fd/1"), ("stderr", "/proc/self/fd/2")):
        (dev / link).symlink_to(tgt)
    sh("mount", "-t", "proc", "proc", root / "proc")
    sh("mount", "-t", "tmpfs", "tmpfs", root / "run")
    sh("mount", "-t", "tmpfs", "tmpfs", root / "tmp")
    (root / "etc/resolv.conf").unlink(missing_ok=True)
    shutil.copy("/etc/resolv.conf", root / "etc/resolv.conf")
    try:
        yield
    finally:
        for m in ("tmp", "run", "proc", "dev/pts", "dev/null", "dev/zero", "dev/full", "dev/random", "dev/urandom", "dev/tty", "dev"):
            subprocess.run(["umount", "-l", str(root / m)], stderr=subprocess.DEVNULL)
        for sub in ("dev", "tmp", "run"):   # tmpfs mount points are empty again; the stage tar must not carry the host's nodes
            for f in list((root / sub).iterdir()):
                if f.is_symlink() or f.is_file():
                    f.unlink()
                elif f.is_dir():
                    shutil.rmtree(f, ignore_errors=True)


ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "HOME": "/root", "LC_ALL": "C", "LANG": "C", "DEBIAN_FRONTEND": "noninteractive", "TERM": "dumb"}


def cr(root, *cmd, inp=None, check=True):
    """run a command inside the chroot (arm64 binaries run through the host's qemu-user binfmt)"""
    return subprocess.run(["chroot", str(root), "/usr/bin/env", "-i", *[f"{k}={v}" for k, v in ENV.items()], *map(str, cmd)], check=check, input=inp)


def tar_root(root, out):
    tmp = Path(str(out) + ".part")
    sh("tar", "--numeric-owner", "--xattrs", "-C", root, "-cf", tmp, ".")
    tmp.rename(out)


def untar_root(tarball, root):
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True)
    sh("tar", "--numeric-owner", "--xattrs", "-C", root, "-xf", tarball)


def stage_base(a):
    arch = getattr(a, "arch", "arm64")
    out = BUILD / (f"base-{a.suite}.tar" if arch == "arm64" else f"base-{a.suite}-{arch}.tar")
    if out.exists() and not a.rebuild_base:
        return out
    dbs, kr = debootstrap_tools()
    root = BUILD / "base-rootfs"
    if root.exists():
        shutil.rmtree(root)
    env = dict(os.environ, DEBOOTSTRAP_DIR=str(dbs / "usr/share/debootstrap"), PATH=f"{dbs}/usr/sbin:{os.environ['PATH']}")
    sh("debootstrap", "--foreign", f"--arch={arch}", "--variant=minbase", f"--include={','.join(BASE_INCLUDE)}", "--components=main,non-free-firmware",
       f"--keyring={kr}/usr/share/keyrings/debian-archive-keyring.gpg", a.suite, root, DEB, env=env)
    with chroot_mounts(root):
        cr(root, "/debootstrap/debootstrap", "--second-stage")
    cr_clean(root)
    tar_root(root, out)
    shutil.rmtree(root, ignore_errors=True)
    print("base:", out, out.stat().st_size >> 20, "MiB")
    return out


def cr_clean(root):
    shutil.rmtree(root / "var/cache/apt/archives", ignore_errors=True)
    (root / "var/cache/apt/archives/partial").mkdir(parents=True, exist_ok=True)


def apt_config(a, root):
    """Debian + Mobian repositories (deb822), Mobian preferred for its own packages, no services started while building"""
    suites = [a.suite] + ([f"{a.suite}-updates"] if a.suite not in ("forky", "sid") else [])
    (root / "etc/apt/sources.list").unlink(missing_ok=True)
    s = root / "etc/apt/sources.list.d"
    s.mkdir(parents=True, exist_ok=True)
    (s / "debian.sources").write_text(
        f"Types: deb\nURIs: {DEB}\nSuites: {' '.join(suites)}\nComponents: main non-free-firmware\nSigned-By: /usr/share/keyrings/debian-archive-keyring.gpg\n\n"
        f"Types: deb\nURIs: {SEC}\nSuites: {a.suite}-security\nComponents: main non-free-firmware\nSigned-By: /usr/share/keyrings/debian-archive-keyring.gpg\n")
    (s / "mobian.sources").write_text(
        f"Types: deb\nURIs: {MOB}/\nSuites: {a.suite}\nComponents: main non-free-firmware\nSigned-By: /usr/share/keyrings/mobian.gpg\n")
    key = fetch(*MOBIAN_KEY[:1], "mobian.gpg", MOBIAN_KEY[1])
    kd = root / "usr/share/keyrings"
    kd.mkdir(parents=True, exist_ok=True)
    shutil.copy(key, kd / "mobian.gpg")
    (root / "etc/apt/preferences.d").mkdir(parents=True, exist_ok=True)
    (root / "etc/apt/preferences.d/mobian.pref").write_text("Package: *\nPin: origin repo.mobian.org\nPin-Priority: 700\n")
    (root / "etc/apt/apt.conf.d/99bitra").write_text('APT::Install-Recommends "false";\nAcquire::Languages "none";\nDpkg::Options { "--force-unsafe-io"; "--force-confnew"; };\n')
    p = root / "usr/sbin/policy-rc.d"
    p.write_text("#!/bin/sh\nexit 101\n")   # never start daemons inside the build chroot
    p.chmod(0o755)
    (root / "etc/initramfs-tools").mkdir(parents=True, exist_ok=True)
    (root / "etc/initramfs-tools/update-initramfs.conf").write_text("update_initramfs=no\n")   # droid-juicer pulls initramfs-tools in; our boot image has its own initramfs


def stage_packages(a):
    pk = VARIANTS[a.variant] + a.extra_package
    key = hashlib.sha256(json.dumps([a.suite, pk, "v1"]).encode()).hexdigest()[:12]
    out = BUILD / f"pkgs-{a.suite}-{a.variant}-{key}.tar"
    if out.exists():
        return out
    root = BUILD / "rootfs"
    untar_root(stage_base(a), root)
    apt_config(a, root)
    cache = BUILD / "apt-cache"          # downloaded .debs survive between runs (a failed install does not refetch ~1.5 GB)
    (cache / "partial").mkdir(parents=True, exist_ok=True)
    arch = root / "var/cache/apt/archives"
    arch.mkdir(parents=True, exist_ok=True)
    with chroot_mounts(root):
        sh("mount", "--bind", cache, arch)
        try:
            cr(root, "apt-get", "update")
            cr(root, "apt-get", "-y", "dist-upgrade")
            cr(root, "apt-get", "-y", "install", *pk)
        finally:
            subprocess.run(["umount", "-l", str(arch)], stderr=subprocess.DEVNULL)
    (root / "usr/sbin/policy-rc.d").unlink(missing_ok=True)
    cr_clean(root)
    tar_root(root, out)
    print("packages:", out, out.stat().st_size >> 20, "MiB")
    return out


def stage_apps(a):
    apps = APPS.get(a.variant, []) + a.extra_app
    base = stage_packages(a)
    key = hashlib.sha256(json.dumps([base.name, apps]).encode()).hexdigest()[:12]
    out = BUILD / f"apps-{a.suite}-{a.variant}-{key}.tar"
    if out.exists() or not apps:
        return out if apps else base
    root = BUILD / "rootfs"
    untar_root(base, root)
    apt_config(a, root)
    cache = BUILD / "apt-cache"
    (cache / "partial").mkdir(parents=True, exist_ok=True)
    arch = root / "var/cache/apt/archives"
    arch.mkdir(parents=True, exist_ok=True)
    with chroot_mounts(root):
        sh("mount", "--bind", cache, arch)
        try:
            cr(root, "apt-get", "update")
            cr(root, "apt-get", "-y", "install", *apps)
        finally:
            subprocess.run(["umount", "-l", str(arch)], stderr=subprocess.DEVNULL)
    (root / "usr/sbin/policy-rc.d").unlink(missing_ok=True)
    cr_clean(root)
    tar_root(root, out)
    print("apps:", out, out.stat().st_size >> 20, "MiB")
    return out


def put(root, rel, data, mode=0o644):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.unlink(missing_ok=True)
    p.write_text(data) if isinstance(data, str) else p.write_bytes(data)
    p.chmod(mode)


# a display manager exports XDG_CURRENT_DESKTOP from the session file (DesktopNames); without it apps restricted by OnlyShowIn are hidden
SESSIONS = {
    "phosh": "env XDG_CURRENT_DESKTOP=Phosh:GNOME XDG_SESSION_DESKTOP=phosh XDG_SESSION_TYPE=wayland DESKTOP_SESSION=phosh phosh-session",
    # Exec= of /usr/share/wayland-sessions/plasma-mobile.desktop, checked in finish()
    "plasma": "env XDG_CURRENT_DESKTOP=KDE XDG_SESSION_DESKTOP=KDE XDG_SESSION_TYPE=wayland DESKTOP_SESSION=plasma-mobile @PLASMA_EXEC@",
}
GREETD = """[terminal]
vt = 7

# Autologin straight into the phone session for the bitra user (docs/37; Mobian trixie uses the phrog greeter, which is not in forky). If the session ends
# greetd falls back to the text greeter below.
[initial_session]
command = "@SESSION@"
user = "bitra"

[default_session]
command = "/usr/sbin/agreety --cmd /bin/bash"
user = "_greetd"
"""


TEST_SHELL_UNIT = """[Unit]
Description=Test image only: unauthenticated root shell on the USB link (192.168.2.15:23) for the bitra-agent
After=bitra-usb-cleanup.service NetworkManager.service
Wants=NetworkManager.service

[Service]
# retries until NetworkManager has put 192.168.2.15 on usb0
ExecStart=/usr/bin/socat TCP-LISTEN:23,bind=192.168.2.15,reuseaddr,fork EXEC:/bin/bash,pty,setsid,stderr,sane
Restart=always
RestartSec=2

[Install]
WantedBy=multi-user.target
"""
# the agent moves files with `busybox-bitra nc HOST PORT` (Debian's busybox has no nc): wrapper around netcat-openbsd, -N = shut down the write side at EOF
BUSYBOX_WRAPPER = """#!/bin/sh
[ "$1" = nc ] || exec /usr/bin/busybox "$@"
shift
exec /usr/bin/nc -N "$@"
"""


RUST_HX = ROOT.parent / "hexagonrpc-rs"
RUST_ISP = ROOT.parent / "iio-sensor-proxy-rs"


def install_rust_daemons(root, qroot_rel, rel):
    """Replace the two sensor daemons by our Rust rewrites (hexagonrpc-rs, iio-sensor-proxy-rs; arm64 builds in <repo>/.arm64, see their READMEs).
    The Debian packages stay installed (dependencies, D-Bus policy, polkit action) but the binaries live in /usr/local so an apt upgrade cannot put the C ones back."""
    bins = {"usr/local/bin/hexagonrpcd": RUST_HX / ".arm64/hexagonrpcd",
            "usr/local/libexec/iio-sensor-proxy": RUST_ISP / ".arm64/iio-sensor-proxy",
            "usr/local/bin/monitor-sensor": RUST_ISP / ".arm64/monitor-sensor"}
    for dst, src in bins.items():
        if not src.is_file():
            sys.exit(f"--rust-daemons: {src} missing (build it in the arm64 devroot, see the repo README) or pass --no-rust-daemons")
        put(root, dst, src.read_bytes(), 0o755)
        print(f"rust daemon {dst}: sha256 {hashlib.sha256(src.read_bytes()).hexdigest()}")
    # hexagonrpcd: -w lets the SLPI write sns_reg_version/temp.json (docs/41), so the sensors are up ~3 s after the daemon starts instead of ~50 s
    unit = (root / "etc/systemd/system/hexagonrpcd.service").read_text().splitlines(keepends=True)
    out = []
    for line in unit:
        if line.startswith("Environment=hexagonrpcd_") or line.startswith("# Debian's wrapper script"):
            continue
        if line.startswith("ReadWritePaths="):
            line = f"ReadWritePaths=/{qroot_rel}/sensors\n"
        elif line.startswith("ExecStart="):
            line = f"ExecStart=/usr/local/bin/hexagonrpcd -f /dev/fastrpc-sdsp -d sdsp -s -w -R /{qroot_rel}\n"
        out.append(line)
    put(root, "etc/systemd/system/hexagonrpcd.service", "".join(out))
    d = "etc/systemd/system/iio-sensor-proxy.service.d"
    put(root, f"{d}/rust.conf", "# our Rust rewrite (iio-sensor-proxy-rs); same bus name and API\n[Service]\nExecStart=\nExecStart=/usr/local/libexec/iio-sensor-proxy\n")
    # the SSC magnetometer's hard-iron offset of THIS phone (uT; refined online by the daemon). Per-unit calibration: never in a release image (docs/38),
    # where the daemon starts from zero and estimates the offset itself
    if not rel:
        put(root, "etc/udev/rules.d/82-bitra-ssc-mag.rules",
            'SUBSYSTEM=="misc", KERNEL=="fastrpc-sdsp*", ENV{SSC_MAG_BIAS}="-41,97,-123"\n')


# The Rust ports of 2026-12-01 (sibling repos, AI-written, tested on mocks only; each repo's README says what is unverified). Binaries go to
# /usr/local so apt cannot put the C ones back; units and drop-ins are copied from each repo's data/ with their /usr/{bin,libexec} paths rewritten.
# enable: True = enable the unit, False = install only, None = leave the package's own enable state (drop-ins over Debian units).
RUST_PORTS = [
    # flashless SDX55M supervisor (Sahara, EFS sync, TFTP over QRTR instance 3): needs per-unit images seeded in /var/lib/bitra-modem, and the
    # modem is not started at boot yet: installed, not enabled
    {"repo": "sdx55d", "bins": {"usr/local/libexec/sdx55d": ".arm64/release/sdx55d"},
     "units": {"etc/systemd/system/sdx55d.service": "data/sdx55d.service"}, "files": {"etc/sdx55d.conf": "data/sdx55d.conf"},
     "enable": {"sdx55d.service": False}},
    # qrtr-ns / pd-mapper replace Debian's units of the same name; both no-op on bitra (the kernel has the name service and CONFIG_QCOM_PD_MAPPER);
    # pd-mapper-supplement stays off (the kernel's PDR client drops its locator when any locator goes away)
    {"repo": "qrtr-tools-rs", "bins": {f"usr/local/bin/{b}": f".arm64/{b}" for b in ("qrtr-ns", "qrtr-lookup", "qrtr-cfg", "pd-mapper")},
     "units": {"etc/systemd/system/qrtr-ns.service": "data/qrtr-ns.service", "etc/systemd/system/pd-mapper.service": "data/pd-mapper.service",
               "etc/systemd/system/pd-mapper-supplement.service": "data/pd-mapper-supplement.service"},
     "enable": {"qrtr-ns.service": True, "pd-mapper.service": True, "pd-mapper-supplement.service": False}},
    # neard: drop-in over Debian's neard.service (same bus name and policy); not started at boot until a supervised first run on the phone
    {"repo": "neard-rs", "bins": {"usr/local/libexec/neard-rs/neard": ".arm64/neard"},
     "units": {"etc/systemd/system/neard.service.d/neard-rs.conf": "data/neard.service.d/neard-rs.conf"},
     "files": {"etc/neard/main.conf": "data/main.conf"}, "enable": {"neard.service": False}},
    # AP-side IMS data service: the unit has ConditionPathExists=/etc/ims-pdn.conf, which is not shipped (the QMI service id is still unknown)
    {"repo": "ims-pdn-rs", "bins": {"usr/local/libexec/ims-pdn": ".arm64/ims-pdn"},
     "units": {"etc/systemd/system/ims-pdn.service": "data/ims-pdn.service"},
     "files": {"usr/share/doc/ims-pdn/ims-pdn.conf.example": "data/ims-pdn.conf.example"}, "enable": {"ims-pdn.service": True}},
    # q6voiced: drop-in over Debian's unit; idles without a voice PCM (no q6voice/voice_mhi kernel driver yet)
    {"repo": "q6voiced-rs", "bins": {"usr/local/libexec/q6voiced-rs": ".arm64/q6voiced"},
     "units": {"etc/systemd/system/q6voiced.service.d/q6voiced-rs.conf": "data/q6voiced.service.d/q6voiced-rs.conf"},
     "files": {"etc/q6voiced.conf": "data/q6voiced.conf"}, "enable": {"q6voiced.service": None},
     # the top TFA9874 is also the earpiece: no call audio at loudspeaker gain next to the ear until tfa987x has a receiver gain control
     "edit": {"etc/q6voiced.conf": ("earpiece_fallback = speaker", "earpiece_fallback = refuse")}},
    # QMI LOC time + XTRA injector: waits on epoll for the LOC service, downloads nothing until it exists and a default route is up
    {"repo": "qmi-gnss-xtra-rs", "bins": {"usr/local/libexec/qmi-gnss-xtra": ".arm64/release/qmi-gnss-xtra",
                                          "usr/local/bin/gnss-status": ".arm64/release/gnss-status"},
     "units": {"etc/systemd/system/qmi-gnss-xtra.service": "data/qmi-gnss-xtra.service"}, "files": {"etc/qmi-gnss-xtra.conf": "data/qmi-gnss-xtra.conf"},
     "enable": {"qmi-gnss-xtra.service": True}},
    # thermal/power supervisor: read-only on the charger by construction; installed, not enabled until checked on the phone
    {"repo": "bitra-powerd", "bins": {"usr/local/libexec/bitra-powerd": ".arm64/bitra-powerd", "usr/local/bin/bitra-powerctl": ".arm64/bitra-powerctl"},
     "units": {"etc/systemd/system/bitra-powerd.service": "data/bitra-powerd.service"},
     "files": {"etc/bitra-powerd.conf": "data/bitra-powerd.conf", "usr/share/dbus-1/system.d/org.bitra.PowerD.conf": "data/org.bitra.PowerD.conf"},
     "enable": {"bitra-powerd.service": False}},
    # bootmac: same MACs as Debian's script (56 vectors), race-free (.link file before udev, BT via the mgmt socket). Installed, NOT active: Debian's
    # bootmac stays in charge until the owner compares `bootmac -g -w/-b` on the phone. To switch: copy the rule from /usr/share/bootmac-rs to
    # /etc/udev/rules.d, enable bootmac-rs-wlan-link.service, and link 90-bootmac-{wifi,bluetooth}.rules and bootmac-bluetooth.service to /dev/null
    {"repo": "bootmac-rs", "bins": {"usr/local/libexec/bootmac-rs/bootmac": ".arm64/release/bootmac"},
     "units": {"etc/systemd/system/bootmac-rs-wlan-link.service": "data/bootmac-rs-wlan-link.service",
               "etc/systemd/system/bootmac-rs-bluetooth.service": "data/bootmac-rs-bluetooth.service",
               "usr/share/bootmac-rs/91-bootmac-rs-bluetooth.rules": "data/91-bootmac-rs-bluetooth.rules",
               "usr/share/bootmac-rs/91-bootmac-rs-wlan.rules": "data/alternatives/91-bootmac-rs-wlan.rules"},
     "enable": {"bootmac-rs-wlan-link.service": False, "bootmac-rs-bluetooth.service": False}},
]


def install_rust_ports(root):
    """install the RUST_PORTS table; every source must exist (build the arm64 binaries in each repo first)"""
    manifest = []
    for port in RUST_PORTS:
        repo = ROOT.parent / port["repo"]
        rev = subprocess.run(["git", "-C", str(repo), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip() or "?"
        for dst, src in port["bins"].items():
            p = repo / src
            if not p.is_file():
                sys.exit(f"--rust-ports: {p} missing (arm64 build of {port['repo']}, see its README) or pass --no-rust-ports")
            data = p.read_bytes()
            put(root, dst, data, 0o755)
            manifest.append(f"{hashlib.sha256(data).hexdigest()}  /{dst}  ({port['repo']} {rev})")
        for dst, src in port.get("units", {}).items():
            text = (repo / src).read_text()
            text = re.sub(r"(?m)^(ExecStart(?:Pre|Post)?=-?)/usr/(bin|libexec)/", r"\1/usr/local/\2/", text)
            text = re.sub(r'(RUN\+="|ExecStart=\S*?)/usr/libexec/', r"\1/usr/local/libexec/", text)   # udev RUN and leftovers
            put(root, dst, text)
        for dst, src in port.get("files", {}).items():
            put(root, dst, (repo / src).read_bytes())
        for dst, (old, new) in port.get("edit", {}).items():
            text = (root / dst).read_text()
            if old not in text:
                sys.exit(f"{port['repo']}: '{old}' not found in {dst}")
            put(root, dst, text.replace(old, new))
        for unit, on in port.get("enable", {}).items():
            if on is True:
                cr(root, "systemctl", "enable", unit)
            elif on is False:
                cr(root, "systemctl", "disable", unit, check=False)
    put(root, "usr/share/doc/bitra/rust-ports.sha256", "\n".join(manifest) + "\n")
    print("rust ports:\n  " + "\n  ".join(manifest))


def finish(a, root):
    """everything device specific on top of the package layers"""
    rel = a.release
    if not rel:
        # test profile: the bitra-agent's shell (socat) and file transfer (netcat); installed here so the cached package layers stay unchanged
        cache = BUILD / "apt-cache"
        arch = root / "var/cache/apt/archives"
        arch.mkdir(parents=True, exist_ok=True)
        sh("mount", "--bind", cache, arch)
        try:
            cr(root, "apt-get", "update")
            cr(root, "apt-get", "-y", "install", "socat", "netcat-openbsd")
        finally:
            subprocess.run(["umount", "-l", str(arch)], stderr=subprocess.DEVNULL)
        put(root, "etc/systemd/system/bitra-shell.service", TEST_SHELL_UNIT)
        put(root, "usr/local/sbin/busybox-bitra", BUSYBOX_WRAPPER, 0o755)
    alp.install_modules(root)
    put(root, "etc/hostname", "bitra\n")
    # hostnamed: Phosh's device name and BlueZ's name/class come from the pretty hostname and the chassis
    put(root, "etc/machine-info", 'PRETTY_HOSTNAME="realme GT Neo 2"\nCHASSIS=handset\nICON_NAME=phone\nDEPLOYMENT=development\n')
    put(root, "etc/hosts", "127.0.0.1 localhost\n127.0.1.1 bitra\n::1 localhost ip6-localhost ip6-loopback\n")
    put(root, "etc/fstab", "# <fs> <mountpoint> <type> <opts> <dump> <pass>\nLABEL=bitra-root / ext4 rw,noatime,x-systemd.growfs 0 1\n")
    put(root, "etc/machine-id", "")            # empty: systemd generates it on the first boot
    put(root, "etc/default/locale", "LANG=en_US.UTF-8\n")
    put(root, "etc/bitra-build-time", str(int(time.time())) + "\n")
    # no readable RTC (the PMIC RTC is read-only, docs/37): systemd-timesyncd's lower bound for the clock is the mtime of its saved clock file; start at build time
    put(root, "var/lib/systemd/timesync/clock", "")
    os.utime(root / "var/lib/systemd/timesync/clock", (time.time(), time.time()))
    put(root, "etc/motd", "bitra (realme GT Neo 2) - Mobian %s (Debian %s) on mainline Linux\n" % ("Plasma Mobile" if a.variant == "plasma" else "Phosh", a.suite))
    (root / "etc/resolv.conf").unlink(missing_ok=True)
    (root / "etc/resolv.conf").symlink_to("../run/systemd/resolve/stub-resolv.conf")
    session = SESSIONS[a.variant]
    if "@PLASMA_EXEC@" in session:
        desk = (root / "usr/share/wayland-sessions/plasma-mobile.desktop").read_text()
        exe = re.search(r"^Exec=(\S.*)$", desk, re.M)
        if exe is None:
            sys.exit("plasma-mobile.desktop has no Exec= line")
        session = session.replace("@PLASMA_EXEC@", exe.group(1).strip())
        print("plasma session:", session)
    put(root, "etc/greetd/config.toml", GREETD.replace("@SESSION@", session))
    # the overlay (units, NetworkManager, sshd, journald, PipeWire, udev, ALSA UCM) is copied as is
    for src in sorted(OVERLAY.rglob("*")):
        if src.is_file():
            r = str(src.relative_to(OVERLAY))
            put(root, r, src.read_bytes(), 0o600 if "system-connections" in r else 0o755 if r.startswith("usr/local/") else 0o644)
    if a.rust_daemons:
        install_rust_daemons(root, qroot_rel="usr/share/qcom/sm8250/realme/bitra", rel=rel)
    # bring-up tools (the same static helpers the initramfs carries) and the python tools
    for name, hdr in alp.TOOLS:
        put(root, f"usr/local/bin/{name}", alp.compile_tool(name, hdr).read_bytes(), 0o755)
    for py in sorted((ROOT / "tools").glob("*.py")):
        put(root, f"usr/local/bin/{py.name}", py.read_bytes(), 0o755)
    if (ROOT / "tools/soak.sh").exists():
        put(root, "usr/local/bin/soak.sh", (ROOT / "tools/soak.sh").read_bytes(), 0o755)
    # firmware: generic files from the host (the per-unit ath11k board data generated for this phone wins in a test image, never in a release)
    for f in alp.FW_FILES:
        own = Path("/nonexistent") if rel else ROOT / "third_party/firmware" / f
        xz = alp.FW_ROOT / (f + ".xz")
        src = own.read_bytes() if own.exists() else lzma.open(xz).read() if xz.exists() else (alp.FW_ROOT / f).read_bytes()
        put(root, "lib/firmware/" + f, src)
    keys = [] if rel else [p.read_text() for p in sorted(Path.home().glob(".ssh/*.pub"))]
    if keys:
        put(root, "root/.ssh/authorized_keys", "".join(keys), 0o600)
        (root / "root/.ssh").chmod(0o700)
    qcom_trees(root, rel)
    # accounts: root keeps the dev password `bitra` (owner policy 2026-11-27, docs/38); the user bitra is uid 1000 and autologs into Phosh
    have = {l.split(":")[0] for l in (root / "etc/group").read_text().splitlines()}
    groups = ",".join(g for g in ("sudo", "video", "input", "render", "audio", "plugdev", "dialout", "netdev", "bluetooth", "fastrpc") if g in have)
    cr(root, "/usr/sbin/useradd", "-m", "-u", "1000", "-s", "/bin/bash", "-G", groups, "bitra")
    cr(root, "/usr/sbin/chpasswd", inp=b"root:bitra\nbitra:bitra\n")
    cr(root, "/bin/chown", "-R", "1000:1000", "/home/bitra")
    # services
    if not rel:
        cr(root, "systemctl", "enable", "bitra-usb-cleanup.service", "bitra-shell.service")
    for unit in ("greetd.service", "ssh.service", "NetworkManager.service", "ModemManager.service", "bluetooth.service", "systemd-timesyncd.service", "systemd-resolved.service"):
        cr(root, "systemctl", "enable", unit, check=False)
    cr(root, "systemctl", "set-default", "graphical.target")
    if a.rust_ports:
        install_rust_ports(root)   # after the package enables above, so its enable/disable decisions win
    if not rel:
        cr(root, "systemctl", "mask", "droid-juicer.service")   # first-boot firmware extraction (reboots); dev images carry the firmware, see docs/41
        # Mobian's userspace USB gadget (configfs) would fight with the NCM gadget the boot image's initramfs already holds on the UDC (the agent link, 192.168.2.15);
        # the NetworkManager profile bitra-usb manages usb0 instead. A release image without the initramfs gadget can unmask both and drop bitra-usb.
        cr(root, "systemctl", "mask", "mobile-usb-gadget.service", "mobile-usb-network-setup.service")
    shutil.rmtree(root / "var/lib/apt/lists", ignore_errors=True)
    (root / "var/lib/apt/lists/partial").mkdir(parents=True, exist_ok=True)
    (root / "root/.bash_history").unlink(missing_ok=True)


def qcom_trees(root, rel):
    """GPU zap shader, DSP firmware and the sensor tree served to the SLPI (docs/32); same content as the Alpine image (alp.inner)"""
    qroot = "usr/share/qcom/sm8250/realme/bitra"
    stock = alp.BITRA / "firmware/stock-a13"
    fw = "lib/firmware/qcom/sm8250/realme/bitra"
    (root / fw).mkdir(parents=True, exist_ok=True)
    if not rel:
        dsp = ROOT / "third_party/firmware/qcom/sm8250/realme/bitra"
        for pat in ("adsp.*", "cdsp.*", "slpi.*", "venus.*", "*.jsn"):   # *.jsn: protection-domain maps for pd-mapper
            for f in sorted(dsp.glob(pat)):
                put(root, f"{fw}/{f.name}", f.read_bytes())
        zap = stock / "v-extract/vendor/firmware"
        for n in ("a650_zap.mdt", "a650_zap.b00", "a650_zap.b01", "a650_zap.b02"):
            if (zap / n).exists():
                put(root, f"{fw}/{n}", (zap / n).read_bytes())
    drop = re.compile(r"^(sxr2130_.*|wigig_sensing_0|pah_813x_0_reg|kona_bu52053nvx_0|bmi160|kona_qrd_bmi160|bmi26x_0|kona_qrd_bmi26x_0|kona_qrd_lsm6dsm|kona_qrd_lsm6dso|"
                      r"kona_sx932x_0|sx932x_0|kona_qrd_sx933x_0|kona_qrd_lps22hh_0|lps22hh_0|kona_qrd_tmd2725_0|stk3x5x_0|tcs3701|sns_heart_rate|sns_wrist_pedo|"
                      r"kona_qrd_cct|kona_qrd_cct_rear|kona_qrd_tcs3408_rear|tcs3408|kona_hdk_ak991x_0|kona_qrd_ak991x_0)\.json$")
    (root / qroot / "sensors/config").mkdir(parents=True, exist_ok=True)
    if not rel:
        for src in (stock / "v-extract/vendor/etc/sensors/config", stock / "o-extract/odm/etc/sensor/config"):
            if src.is_dir():
                for f in sorted(src.iterdir()):
                    if not drop.match(f.name):
                        put(root, f"{qroot}/sensors/config/{f.name}", f.read_bytes())
        reg_conf = stock / "v-extract/vendor/etc/sensors/sns_reg_config"
        if reg_conf.exists():
            put(root, f"{qroot}/sensors/sns_reg.conf", reg_conf.read_bytes())
    (root / qroot / "sensors/registry/registry").mkdir(parents=True, exist_ok=True)
    for name, val in (("hw_platform", "MTP"), ("platform_subtype", "Unknown"), ("platform_subtype_id", "0"), ("platform_version", "65536"),
                      ("soc_id", "356"), ("revision", "2.1")):
        put(root, f"{qroot}/socinfo/{name}", val + "\n")
    reg = ROOT / "third_party/sensors/registry"
    if not rel and reg.is_dir():
        for f in sorted((reg / "registry").iterdir()):
            put(root, f"{qroot}/sensors/registry/registry/{f.name}", f.read_bytes())
        put(root, f"{qroot}/sensors/registry/sns_reg_version", (reg / "sns_reg_version").read_bytes())
    elif not rel:
        print("WARNING: third_party/sensors/registry missing: run tools/extract-sensor-registry.py, otherwise no sensor is enumerated (docs/32)")
    (root / "odm/etc/sensor").mkdir(parents=True, exist_ok=True)       # the DSP opens /odm/etc/sensor/config literally
    if not (root / "odm/etc/sensor/config").is_symlink():
        (root / "odm/etc/sensor/config").symlink_to("/" + qroot + "/sensors/config")
    cr(root, "/bin/chown", "-R", "fastrpc:fastrpc", "/" + qroot)


def make_image(a, root):
    img = Path(a.out)
    img.parent.mkdir(parents=True, exist_ok=True)
    img.unlink(missing_ok=True)
    used = int(subprocess.run(["du", "-sk", "--apparent-size", str(root)], capture_output=True, text=True, check=True).stdout.split()[0]) >> 10
    size = a.size_mb or int(used * 1.2) + 768
    # -b 4096 always: the UFS has 4 KiB logical sectors, and mke2fs would pick 1 KiB blocks for an image under 512 MiB
    sh("mke2fs", "-q", "-t", "ext4", "-b", "4096", "-L", "bitra-root", "-d", root, "-E", "lazy_itable_init=1", img, f"{size}M")
    sh("e2fsck", "-fn", img)
    h = hashlib.sha256()
    with open(img, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 24), b""):
            h.update(chunk)
    Path(str(img) + ".sha256").write_text(f"{h.hexdigest()}  {img.name}\n")
    print(f"image: {img} ({size} MiB, {used} MiB of files)  sha256 {h.hexdigest()}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--suite", default="forky", help="Debian suite (and Mobian suite): forky (testing, newer Mesa/Phosh/iio-sensor-proxy with libssc) or trixie (stable)")
    ap.add_argument("--variant", default="phosh", choices=sorted(VARIANTS))
    ap.add_argument("--size-mb", type=int, default=0, help="image size in MiB (default: files + 20%% + 768 MiB; the first boot grows it to the partition)")
    ap.add_argument("--out", default=str(ROOT / "releases/mobian-rootfs.ext4"))
    ap.add_argument("--release", action="store_true", help="production profile: no per-unit data, no baked ssh keys")
    ap.add_argument("--rust-daemons", action=argparse.BooleanOptionalAction, default=True, help="install hexagonrpc-rs and iio-sensor-proxy-rs (arm64 builds in their .arm64 dirs) instead of the C daemons (default on; --no-rust-daemons: Debian's hexagonrpcd 0.4 + iio-sensor-proxy 3.9)")
    ap.add_argument("--rust-ports", action=argparse.BooleanOptionalAction, default=True, help="install the Rust ports of RUST_PORTS (sdx55d, qrtr tools, "
                    "neard, ims-pdn, q6voiced, qmi-gnss-xtra, bitra-powerd, bootmac; arm64 builds in each repo) (default on)")
    ap.add_argument("--rebuild-base", action="store_true", help="redo the debootstrap stage")
    ap.add_argument("--extra-package", action="append", default=[], help="additional Debian/Mobian package (repeatable)")
    ap.add_argument("--extra-app", action="append", default=[], help="additional app package for the apps layer (repeatable)")
    ap.add_argument("--stop-after", choices=["base", "packages", "apps"], help="build only the cached stages")
    ap.add_argument("--inner", action="store_true", help=argparse.SUPPRESS)
    a = ap.parse_args()
    if not a.inner:
        os.execvp("unshare", ["unshare", "--map-root-user", "--map-auto", "--mount", "--pid", "--fork", sys.executable, *sys.argv, "--inner"])
    BUILD.mkdir(parents=True, exist_ok=True)
    if a.stop_after == "base":
        stage_base(a)
        return
    if a.stop_after == "packages":
        stage_packages(a)
        return
    if a.stop_after == "apps":
        stage_apps(a)
        return
    root = BUILD / "rootfs"
    untar_root(stage_apps(a), root)
    with chroot_mounts(root):
        finish(a, root)
    make_image(a, root)


if __name__ == "__main__":
    main()
