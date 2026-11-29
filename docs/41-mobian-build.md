# 41 - Mobian image (Debian forky + Mobian repo, Phosh), build and status (2026-11-29)

Decision (owner, 2026-11-29): standard solutions first (ModemManager etc.), our own daemon only when no standard one exists; systemd distro now; "all or most of the Alpine patchwork" replaced by the standard way; all mobile apps needed for testing included; a Plasma Mobile image later. Handoff background: docs/37.

## Build
`python3 scripts/build_mobian_rootfs.py [--suite forky] [--release] [--extra-package P] [--extra-app P]` (stdlib Python, no sudo, no containers).
- Runs itself under `unshare --map-root-user --map-auto --mount --pid --fork`; arm64 binaries run through the host's qemu-user binfmt (flag F). Needs no root, no installed debootstrap/mkosi.
- Stage 1 `base`: Debian's own `debootstrap` (1.0.145 .deb, sha256 pinned in the script) in foreign mode + second stage in the chroot (`/dev` is a tmpfs with the six standard nodes bound in and a private devpts, so the host's devices never enter the tree). Cached `build/mobian/base-<suite>.tar` (about 320 MiB).
- Stage 2 `packages`: apt in the chroot with Debian `<suite>` (main + non-free-firmware, security) and the Mobian repository (`https://repo.mobian.org`, key pinned by sha256, fingerprints in the script), Mobian preferred for its own packages, `--no-install-recommends`, daemons not started (`policy-rc.d`). Core list `PACKAGES` (hardware + `mobian-phosh-phone` + `qcom-support-common`). Cached as `pkgs-*.tar` (3.2 GiB). Takes about 25 min under qemu; downloads are cached in `build/mobian/apt-cache`.
- Stage 3 `apps`: second cached apt layer, `APPS` list (see below); changing it does not redo stage 2.
- Stage 4 `finish`: kernel modules (from the kernel build, as in the Alpine builder), overlay (`rootfs-overlay-mobian/`), tools, firmware and the SLPI sensor tree, accounts, services, then `mke2fs -d` into an ext4 image `releases/mobian-rootfs.ext4` labelled `bitra-root` (the boot image's initramfs switch_roots into the partition with that label, docs/37) plus a sha256 file. A `--release` image carries nothing per unit (docs/38).
- Suite choice: **forky** (Debian testing) because its `iio-sensor-proxy` 3.9 depends on `libssc2` (Qualcomm sensors natively, replaces our udev/restart workarounds), Phosh 0.59, Mesa 26.1, systemd 262, hexagonrpcd 0.4, bluez 5.88. `--suite trixie` (stable) is possible but has Phosh 0.46, iio-sensor-proxy 3.7 without SSC and no `phrog` change; `phrog` exists only in trixie.

## Alpine workaround -> standard replacement
| Alpine piece (docs/37) | In the Mobian image | Status |
|---|---|---|
| OpenRC, `systemctl` shim, elogind, polkit-elogind | systemd, logind, polkitd | in packages |
| `bitra-net` + telnetd + udhcpd (USB-NCM link, agent shell) | (`mobile-usb-gadget` and `mobile-usb-network-setup` from Mobian are masked in test images: the boot image's initramfs already owns the UDC) NetworkManager profile `bitra-usb` (`ipv4.method=shared`, 192.168.2.15/24, NM's own dnsmasq as the host's DHCP server) + `openssh-server`, key-only root login | profile written; **the agent still speaks telnet, needs an ssh transport** (see below) |
| `bitra-time` (RTC offset, NTP) | `systemd-timesyncd` (saves the clock at shutdown, build time as lower bound) | unverified with the read-only PMIC RTC |
| `bitra-pstore` | `systemd-pstore.service` (systemd's own) | unverified |
| `bitra-growfs` | `x-systemd.growfs` in `/etc/fstab` (`systemd-growfs@-`) | unverified |
| `bitra-diag`, `bitra-watch` | persistent journald (`journald.conf.d/bitra.conf`), `journalctl -b -1` | in overlay |
| `bitra-wifi-mac`, `bitra-bt-addr` | `bootmac` from `qcom-phone-utils` (udev rule on `wlan0`, `bootmac-bluetooth.service`; unique ID from `serialno` on the kernel command line, else machine-id) + NM `cloned-mac-address=preserve` | **to verify**: our scheme used the SoC serial; bootmac uses the cmdline serial or machine-id (stable per install). If the firmware does not accept the address set at udev `add` time, fall back to the old oneshot (kept in git history of this overlay, see Alpine scripts) |
| `bitra-vendor`, `bitra-persist` (bind the vendor image, copy the sensor registry from persist) | `droid-juicer` (first-boot extraction of firmware and the sensor registry from the phone's own partitions, per-device `/usr/share/droid-juicer/configs/realme,bitra.toml`) + `make-dynpart-mappings` for the logical partitions in `super` | **not done**: needs the `realme,bitra.toml` (partition names, file list from docs/38 and `tools/bitra-firmware.py`); test images bake the files, `droid-juicer.service` is masked there because it reboots |
| `hexagonrpcd-sdsp` OpenRC unit + conf.d | Debian `hexagonrpcd.service` (user `fastrpc`, hardened) with a drop-in `hexagonrpcd.service.d/bitra.conf` (variables `hexagonrpcd_device/dsp/fw_dir`, writable registry path) | drop-in written; unverified on the phone |
| `bitra-sensors` (wait for SLPI, restart proxy and Phosh) | `iio-sensor-proxy` 3.9 with libssc built in, plus our udev rule `81-bitra-iio-sensor-proxy.rules` (accel and proximity types, mount matrix); `libssc-bin` for `ssccli` | **to verify** that 3.9 waits for the SLPI; the restart workaround is not carried over |
| tinydm autologin + sway scripts | `greetd` with `initial_session` running `phosh-session` for user `bitra`; `agreety` text greeter as fallback | written; unverified |
| PulseAudio `bitra-mic.pa` | PipeWire loopback `pipewire.conf.d/50-bitra-mic.conf` (left channel of the mono mic on both channels) | unverified |
| ALSA UCM profile | same files under `/usr/share/alsa/ucm2` (Mobian's `alsa-ucm-conf` 1.2.16.1 as base) | copied |
| BlueZ `main.conf` (name, class) | `/etc/machine-info` (`PRETTY_HOSTNAME`, `CHASSIS=handset`): BlueZ's hostname plugin and Phosh's device name | written |
| NM `bitra-wifi-mac.conf` | same file | copied |
| modem stack (ModemManager, rmtfs, tqftpserv, qrtr) | Debian packages and their systemd units (`rmtfs`, `tqftpserv`, `pd-mapper`, `qcom-modem-setup`, `ModemManager`) via `qcom-support-common` and `phosh-phone` | in packages; the modem itself is still offline (docs/39) |
| zram | `systemd-zram-generator` (qcom-support-common) | in packages |

## Apps in the test image (layer `APPS`, plus what `mobian-phosh-phone` already brings)
- Telephony: Calls, Chatty (SMS, MMS through mmsd-tng), Contacts, cell broadcast. Maps (GNSS through geoclue and ModemManager).
- Camera: Megapixels, GNOME Snapshot, `libcamera-tools` (`cam`), `v4l-utils`, GStreamer and PipeWire libcamera plugins.
- Audio and video: Sound Recorder, Amberol, Livi, pavucontrol; `alsa-utils`.
- NFC: `neard`, `neard-tools`, `libnfc-bin`. Sensors: `iio-sensor-proxy` (`monitor-sensor`), `libssc-bin` (`ssccli`). Power: `powertop`, `upower`, `power-profiles-daemon`, `lm-sensors`.
- Everyday: Firefox ESR, Epiphany, Portfolio (files), Papers, Loupe, Text Editor, Console, Calculator, Calendar, Clocks, Weather, Characters, Font Viewer, Software.
- Settings and system: Settings (gnome-control-center), Phosh Mobile Settings, System Monitor, Disks, Logs, Usage, Phosh Tour, the Stevia on-screen keyboard.
- Test tools: `stress-ng`, `iperf3`, `glmark2-es2-wayland`, `vulkan-tools`, `mesa-utils`, `i2c-tools`, `evtest`, `strace`, `tcpdump`, `htop`, `pciutils`, `usbutils`.

## Plasma Mobile image (later)
Forky has `plasma-mobile`, `plasma-mobile-phone`, `plasma-dialer`, `spacebar` (SMS), `plasma-camera`, `plasma-settings`, `kclock`, `kalk`, `koko`, `angelfish`, `qmlkonsole`; Mobian has `mobian-plasma-mobile-phone`. Plan: a `plasma` entry in `VARIANTS`/`APPS` with the same hardware list, `sddm` (or its autologin) instead of greetd, `plasma-nm`. Same kernel, boot image, firmware and overlay.

## Open points
1. **bitra-agent ssh transport** (agent/bitra_agent.py talks to an unauthenticated telnetd on 192.168.2.15:23): add an ssh transport (`ssh root@192.168.2.15`, key from the Mac) and use `busybox nc` (package `busybox`, installed by `mobian-base`) for file transfer.
2. `droid-juicer` config for bitra; release profile.
3. First boot test (needs the owner's explicit "go" for `userdata`, docs/38 and AGENTS.md): flash the ext4 image to `userdata` (erase first, flash last), boot, then run the checks of docs/37 "definition of done".
4. ModemManager test of the stock-reference findings (docs/lineage-reference/audio-media-sms-live.md): `mmcli` SMS with the IMS flag, IMS PDN bring-up, GNSS.

## First boot, test image `mobian-test-2` (2026-11-29)
Flashed (erase `userdata`, `boot`, then `userdata` last; both verified by readback from the flashing environment, `userdata` sha256 `228f8125...db39` of the raw image) and booted on the first try.
- **Works out of the box:** kernel 7.2.0-bitra; systemd `degraded` only through the modem units; greetd autologin starts Phosh (phoc, phosh, Stevia OSK, lock screen on the panel at 1080x2400); `x-systemd.growfs` grew `/` to 222 GB; USB link at 192.168.2.15 through NetworkManager's `bitra-usb` profile and the test-only socat shell (the agent works unchanged); GPU nodes; Bluetooth controller with its own address and the name "realme GT Neo 2" (bootmac + `machine-info`); PipeWire/WirePlumber with the TFA9874 speaker sink and the bottom microphone from our UCM; `iio-sensor-proxy` 3.9 finds accelerometer, light and proximity by itself after the SLPI comes up (no restart workaround), compass not yet.
- **Wi-Fi MAC: bootmac failed at first, fixed:** with predictable names udev renamed `wlan0` to `wlp1s0` while bootmac ran; the MAC stayed 00:00:00:00:00:00 and wpa_supplicant could not take the interface. Fix: `/etc/systemd/network/10-bitra-wlan.link` (`Driver=ath11k_pci`, `Name=wlan0`). Setting a MAC by hand made scans work (Kapil-5G at 65 %). Verify after the next reboot that bootmac now applies its MAC.
- **Clock:** the RTC is not readable (1970), timesyncd fell back to the systemd build date (Nov 5). Builder now seeds `/var/lib/systemd/timesync/clock` with the build time; NTP corrects it once Wi-Fi is up.
- **Expected failures while the modem is offline:** `pd-mapper` (start limit), `qcom-modem-setup`, `tqftpserv-populate-readwrite` (no `/mnt/persist/rfs/msm/mpss`), `rmtfs` (no `/dev/qcom_rmtfs_mem1`).
- **Noise worth checking later:** hexagonrpcd "Tried to open .../temp.json for writing" (registry write attempts), soundwire "dout-ports mismatch", `dpu_crtc_get_vblank_counter: no encoder found for crtc 0`, MultiMedia1 "no backend DAIs enabled" until a UCM-routed stream runs, bluetoothd RFCOMM (HFP) servers fail (`CONFIG_BT_RFCOMM` missing in the kernel).
- **bitra-agent:** `screenshot` was hard-coded for the old Droidian user; now `runuser -u bitra` with `/run/user/1000/bus` (repo fixed; the copy on the Mac needs updating, until then run the gdbus call by hand and `get` the PNG).
