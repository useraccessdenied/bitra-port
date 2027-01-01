# 46 Android 17 + android17-6.18 bring-up (2026-12-23)

Phone: Realme GT Neo 2 (bitra). ROM: LineageOS 24 (Android 17) product `lineage_bitra_ml`; kernel: Google's android17-6.18 ACK plus our sm8250 patches (branch `bitra-android-6.18` in `android/roms/mainline-android/ack-6.18`). Build/packaging notes: `android/docs/19-mainline-android-plan.md`.

## Set-up that makes testing automatic
- **Fallback OS**: Alpine on `userdata` (`port/releases/alpine-rootfs-debug.ext4`, from `alpine-rootfs-release.ext4` + `scripts/fix_alpine_release.py`: root password `bitra`, setuid busybox so `su -` works, `bitra-net`/`bitra-telnetd`/`bitra-udhcpd` enabled) and the old Alpine `boot` image (`boot.bak.img`, kernel 7.2.0-bitra-modem). A RAM-booted test that hangs or crashes is reset by the SoC watchdog (~35-45 s) and falls back to Alpine; `to-fastboot` then `ramboot` works from Alpine through the agent shell on 192.168.2.15:23.
- **Never RAM-boot `android-dbg1/2.img`** (staged on the Mac): they record the kernel log to raw `userdata` and would wipe Alpine. Use `android-t*.img` built by `scripts/build_android_debug_boot.py` (no userdata access; dead-man timer reboots to the bootloader after N s).
- **RAM log ring**: `drivers/misc/bitra-ramlog.c` (`CONFIG_BITRA_RAMLOG`, DT node `compatible = "bitra,ramlog"` at PA `0xf0000000`, 8 MiB, no-map in `sm8250-realme-bitra.dts`) mirrors the kernel log into a ring (format of tools/xnulog: magic `XNUPMLOG`, u32 total at +8, u32 size at +12, text from +64). It survives the watchdog reset. Read it from Alpine: `insmod /root/xnulog.ko pa=0xf0000000 size=0x800000; head -c 4194304 /proc/xnulog | tail -c +65 | tr -d '\000'` (the module on the phone is `tools/xnulog/xnulog-modem.ko`, vermagic patched to 7.2.0-bitra-modem with `llvm-objcopy --update-section .modinfo`). Read soon after the boot: Alpine does not reserve the region. Do not use `bitra-agent get` for big files (a hung transfer keeps the agent's device lock for ~15 min).
- **Runner**: `scripts/ktest.py NAME IMG` (stage, to-fastboot, ramboot, poll the debug shell, `fastboot continue`, read the ring) -> `android/releases/ktest/NAME/{ring.txt,live-N.txt,result.json}`. It probes the phone itself because another phone's adb device on the Mac masks `bitra-agent state`.
- **Host address**: the agent needs passwordless `sudo ifconfig` on the Mac (sudoers rule added by the owner); gadget MACs are fixed (`02:b1:7a:00:00:01/02`) so the Mac keeps one interface; the debug images run a DHCP server for the host.

## Findings (from the ring logs)
1. The bootloader rejected every image ("Load Error") after a hardware-key fastboot entry; entering fastboot from a running OS (or any later key entry) works. Header v2, `Image.gz` and the Droidian base DTB are required (docs/18).
2. t1: first Android ramdisk reached `init` and died because my wrapper had mounted /sys; wrapper now unmounts /proc /sys /dev before `exec /init.android`.
3. t2: **Android 17 first-stage init works**: maps `super`, creates `dm-0..3` (system, system_ext, product, vendor), mounts them, switches root, loads SELinux policy, second stage starts, ~100 services parsed.
4. t2: second-stage `mount_all --late` read **/vendor/etc/fstab.bitra** (not the ramdisk one) and tried f2fs on `userdata` (`invalid magic`); `/data` stayed read-only, so apexd/keystore2/derive_classpath/odsign failed, then `bpfloader` exited 1 in 20 ms with `reboot_on_failure` -> `reboot,netbpfload-missing`. The BPF kernel config is complete (BPF, JIT, CGROUP_BPF, NET_CLS_BPF, ...), so this is most likely the missing /data (apex/logd not ready); re-test after /data works.
5. Fix in progress: the vendor `fstab.bitra` now mounts `tmpfs /data` (test phase; the real f2fs line is `device/realme/bitra-mainline/init/fstab.bitra.userdata-f2fs`); new `super` built with `android/scripts/mksuper.py` (`android/releases/a17-super-test/super.img`, sha256 `39ee4aef…db48`) and flashed 2026-12-23 23:47; the later `fastboot continue` timed out (known wedge) and the phone needed a key-combination reset.

## Open
`/data` on tmpfs only for testing; re-test bpfloader; ramdisk `fstab.bitra` ended up at `/system/fstab.bitra` in the boot ramdisk (Android.bp `prebuilt_root`) - harmless for now, fix in the ROM tree; adb/USB gadget under Android is not tested yet; dead-man default 300-420 s.

## 2026-12-30: Android 17 reaches zygote / SurfaceFlinger
Log ring per run: `android/releases/ktest/{t3-tmpfs-data,t4-data-nowait,...}/ring.txt`.
- The bootloader stopped answering (`fastboot getvar` timeout) after the 2 GB `fastboot flash super`; needed the keys. Later updates go from Alpine with `scripts/super_update.py OLD.raw NEW.raw` (changed blocks only, read back).
- t3: `/data` still read-only. `mount_all` logged `Skipping 'tmpfs'` after 20 s: the `wait` fs_mgr flag waits for a device file called `tmpfs`. Fixed by dropping `wait`.
- t4: `/data` mounted, `bpfloader` exit 0, zygote, SurfaceFlinger, bootanim started. SurfaceFlinger SIGABRT every ~5 s. `a650_sqe.fw` failed to load: staged as `.zst` and the Android kernel has no `FW_LOADER_COMPRESS`; a650_zap, ath11k amss/m3, qca BT and regulatory.db were not staged at all. Added to `third_party/firmware` (from the phone's Alpine).
- The ramdisk dead-man does not fire once Android init runs (phone needed the keys); `init.bitra.rc` now has `bitra-deadman` (240 s, remove before release) and `bitra-logcat` (warnings+crashes into the kernel log).
- adb did not come up: `write .../g1/UDC` EBUSY (the debug ramdisk's gadget still holds the UDC).
- t6: logcat now reaches the kernel log (`/vendor/bin/bitra-logcat.sh`, one record per line). SurfaceFlinger abort on ANGLE+SwiftShader: `Could not create EGL image (0x300c)`.
- t7: Mesa 26.1 (freedreno + turnip, `android/scripts/build_mesa.py`, NDK r29, static libdrm) replaces the software stack: SurfaceFlinger stays up, boot animation visible on the panel (owner). `system_server` died: no `/dev/ashmem`; fixed with `setprop sys.use_memfd true` (policy has no `memfd_class`).
- t8: `system_server` reaches AudioService and blocks: the example effect HAL exits without `audio_effects_config.xml`, restarting `audioserver` every 5 s; `installd` fails on tmpfs `/data` (no `TMPFS_XATTR`).
- t9 (testing): effects config added; kernel gets `TMPFS_XATTR`, `TMPFS_POSIX_ACL`, `CRYPTO_DEV_QCOM_RNG`.
- Test loop: build vendor -> `mksuper.py` -> `simg2img` -> `scripts/super_update.py prev.raw new.raw` -> `scripts/ktest.py NAME IMG` (the in-Android dead-man returns the phone by itself).
- **t11 (2026-12-30): boot completed.** `sys.boot_completed=1` at 21 s, LineageOS welcome screen, touch works (owner). Audio policy lists the bluetooth module; `/dev/hw_random` -> urandom is a bring-up hack. `/data` is still tmpfs and the 100 s dead-man is still in `init.bitra.rc`.

## 2026-12-31: adb works; suspend, Wi-Fi, sound card (t12-t14)

- **t12** (Mesa/BT/policy build): boot_completed at 21 s, adb works, no Java crashes or watchdog.
- **Suspend (t13):** about a minute after boot the phone left USB; Android was still running. The ring shows repeated `PM: suspend entry (s2idle)` / `exit` with `dwc3-qcom-legacy ... HS-PHY not in L2`. Bring-up fix: `write /sys/power/wake_lock bitra-no-suspend` in `init.bitra.rc`. Suspend itself is still unfixed.
- **Sound card:** registers as `sm8250 - realme GT Neo 2` after (a) deleting `usb-dai-link` from the DT (codec q6usb is not built) and (b) `-EINVAL` -> `-EPROBE_DEFER` in the LPASS pinctrl and va/rx/tx macro probes. Speaker route set by `bitra-mixer` (tinymix). Playback not yet heard.
- **Wi-Fi:** no vendor HAL needed; `wlan0` MAC (firmware reports all zeros) set from the SoC serial by `bitra-wifi-mac`. Wi-Fi enables; scan results not yet checked.
- **t14 adb suite** (`android/stride/test/adb_suite.py`): 17 pass, 3 fail: `foreground_apps` (setup wizard holds focus), `bluetooth` (suite misread; `dumpsys` shows ON, 0 crashes), `sensors` (none, no sensor HAL).
- **USB cable:** a faulty cable caused stalled transfers; `super_update.py` now writes in retried 32 MiB batches.
- Still test-only: `/data` on tmpfs, dead-man reboot (900 s), wake lock, `/dev/hw_random` symlink, SELinux permissive, insecure adb.
- New scripts: `android/scripts/a17_deploy.py`, `ring_pull.py`, `swap_kernel.py`.

## 2026-12-31 (day): first hands-on session
- **Touch (fixed, t15):** every real touch arrived as `HOVER_MOVE`: nothing clicked or scrolled, only highlighted. `synaptics_tcm_i2c.c` declares `ABS_MT_PRESSURE` but this firmware's `z` is 0, and Android treats zero pressure as hovering. Now reports 128 when `z` is 0. Injected taps do not exercise this, so the adb suite missed it.
- **Hard boot hangs:** three boots in a row (t15 twice, then the previous t13 image) hung at about 11 s (once with CPU0 workqueue lockup, once silent). A full power-off cleared it. Cause unknown; state surviving warm reboots between Alpine and Android is only a guess.
- **Setup wizard restarts at the end:** a Home gesture on `FinishActivity` sends HOME, which is still the wizard while unprovisioned. Worked around with `settings put global device_provisioned 1`, `secure user_setup_complete 1`, disabling the wizard. Not fixed.
- **Wi-Fi works** (scan, connect, internet ping).

## 2026-12-31: permanent install

LineageOS 24 is installed (boot + super + userdata f2fs); Alpine removed, backed up in android/releases/backup-pre-install/.
Plan and recovery: android/stride/install/PLAN.md. Rescue system: port/scripts/build_rescue.py (RAM boot, NCM shell).

Found on the way:
- First-stage init reads `/fstab.bitra`; the ROM boot ramdisk only has `system/fstab.bitra` (panic "failed to read default
  fstab"). make_boot.py now adds the top-level copy. Fix in the device tree too.
- `media.c2.hal.selection=aidl` was missing: no codecs, so nothing played. With it, audio frames reach the speaker PCM.
- 120 Hz needed `config_defaultRefreshRate=0` + peak 120 (overlay).
- On the first boot after formatting, ADSP/CDSP/SLPI stayed offline (no sound card); they ran on later boots. Cause not
  confirmed. Candidate fix: `write /sys/class/remoteproc/remoteprocN/state start` in init.
- The agent's put/get needs /usr/local/sbin/busybox-bitra on the phone.
- Unused space in `super` holds old data; verify per partition extent, not the whole partition.

## 2026-12-31 (later): browser, coprocessors, sound restart

- **Black WebView: fixed.** The sandboxed renderer may not readlink /proc/self/fd, so libcutils `is_memfd_fd()` failed
  and fell back to the missing /dev/ashmem. Fix in system/core (android/stride/fix3/0001): let F_GET_SEALS decide.
- `debug.hwui.renderer=skiavk` crashes system_server (HWUI wants two queues, turnip has one). Keep skiagl.
- Init writes `start` to all remoteprocs (CDSP or all three were seen offline on some boots; cause unknown).
- bitra-logcat removed. Deploy: android/scripts/a17_update.py (keeps userdata, verifies every super extent).
- q6asm restart fix built, not yet installed (android/stride/fix3/q6asm.md).
- Suspend test (`setprop debug.bitra.suspend 1`): phone left USB and did not come back by itself; result pending.

## Choppy speaker playback (2026-12-31)

Three causes, all in the playback path; fixed, owner-verified smooth with item 4.

1. `external/tinyalsa_new` set start/stop thresholds and buffer size from the requested period size (4096 frames), not the
   refined one (5760, q6asm needs multiples of 480). Playback hit XRUN with audio still queued (93 restarts in one ringtone).
   Patch: `bitra-android `patches/a17-mainline/external_tinyalsa_new.patch``. Upstream candidate (AOSP).
2. `ro.hardware.audio.tinyalsa.period_count=8` (960 x 8) for more lead.
3. The AIDL example HAL paces writes itself and drops a buffer when late (an emulator workaround). Now off for output with
   `ro.vendor.audio.hw_paced_output=true`. Patch: `bitra-android `patches/a17-mainline/hardware_interfaces.patch``.
   Turning pacing off alone made it worse: the output MonoPipe is non-blocking, so the faster writer overflowed it
   (68 drops of 4096 frames in 8 s). The same property now makes that pipe blocking; 0 drops in logcat since.

Measured with temporary driver counters (since removed): no dropped buffers; long streams ran the DSP queue empty 0-1 times
in 160-327 periods. Speakers still have no volume cap or protection.

4. **What fixed it:** still choppy after 1-3, at low volume too. A tone from `tinyplay` straight to the PCM was smooth, so
   the kernel, I2S link and amplifiers were not the cause. With `hw_paced_output` the HAL now calls `proxy_write` from
   `transfer()`: no MonoPipe, no I/O thread (same patch 0003, superseding the blocking-pipe variant in 3). Measured 48030
   frames/s, DSP queue empty 1 time in 472 periods; owner: smooth.

### Amplifier settings and attenuation (2026-12-31)

`tfa987x.c` now writes, on TFA9874 0x0c74: the vendor's factory trims; on `realme,bitra` the boost/current settings
of the `tfa98xx.cnt` speaker profile, and INPLEV (6 dB attenuation in the amplifier). Boost voltages are only lowered
from reset (second boost code 63 -> 51 top / 55 bottom; first stays 30); coil current 15 -> 12. DCVOS now goes to
register 0x76, not 0x70. All registers read back as intended on both amplifiers; playback without errors. Loudness
and quality not yet judged by the owner. Reviewed by claude-max and agy.

Superseded by the next section (protection modules in the DSP, 24-bit link).

### NXP speaker protection in the ADSP (2027-01-01)

The stock ADSP firmware, which this ROM already boots, contains NXP's `tfadsp 08.06.03` capi modules. So the
original algorithm runs, nothing is reimplemented. What stock did, and where it now lives:

| Stock | Here |
|---|---|
| AFE topologies `0x1000B910` (RX, module `0x1000B911`) and `0x1000B909` (TX, module `0x1000B912`) | `q6afe.c`, set on the Tertiary MI2S ports |
| Settings of ACDB device 15 (speaker, 48 kHz) and 102 (feedback), `Speaker_cal.acdb` | `android/scripts/extract_tfadsp.py` -> `qcom/sm8250/realme/bitra/tfadsp-speaker.bin` (untracked) |
| Feedback port started by the HAL | `q6afe.c` starts `TERTIARY_MI2S_TX` (SD0) with the RX port |
| Per-unit resistance (message `0x008105`) from the amplifier's MTP | `tfa987x.c` reads register 0xf5, `q6afe.c` sends it |
| 24 bit in 32-bit slots, TDM slots of `tfa98xx.cnt` | `sm8250.c` fixup and bit clock, `tfa987x.c` |

- The tuning is in the ACDB, not in `tfa98xx.cnt`: the container's speaker profile has only amplifier registers.
- The DSP refuses to start the TX port when its module is enabled first: start the port, then send the enable.
- No custom topology registration was needed.
- Shown: the RX module reads back enabled (`0x1000B920` = 1); it rejects unknown parameters, so the stock
  records were checked. A `set` for an unknown *module* is accepted: a plain OK proves nothing.
- **Not shown:** that the algorithm processes the audio or uses the feedback. `GET_RESULT` (`0x1000B922`) answers
  with 40 zero bytes for every NXP query, also during playback. The 6 dB attenuation therefore stays.
- Protection is all or nothing: without calibration, feedback or a complete table the RX module is disabled.
- Stock's Android-side sound effects, the `receiver` (earpiece) profile and volume-dependent ADM calibration are
  not covered.

Backlight: `drm_hwcomposer` and the light HAL keep level 16 of 2047 or more while the display is on (0.0 used to
black out the screen); screen off still goes through `bl_power`.

### Sensors, NFC, updater (2027-01-01)

- Sensors: `bitra-hals/sensors` talks to the SLPI's Sensor Core over QRTR; `hexagonrpcd-bitra` serves its files.
  `stage_ssc.py` puts this phone's registry outside git. Accelerometer verified; the others only listed or idle.
- NFC: `nxp-nci-cdev` (raw `/dev/nxp-nci`) replaces `nxp-nci_i2c`; firmware download needs two explicit opt-ins.
  An install that first booted without the NFC feature keeps `com.android.nfc` disabled in `/data`.
- `a17_update.py` missed blocks when a partition grew: space outside the old partitions is zero in the image files
  but not on the phone. It now always writes newly claimed blocks.
- Pending: the DPU vblank fix (`android/work/suspend/0002`) is applied to the kernel tree but needs a new boot image.
- Installed 2027-01-01: boot image `releases/a17-install/android-install3.img` (kernel #8, DPU vblank fix; previous
  `android-install2.img`), flashed with `scripts/a17_flash_boot.py` (readback checked), and 24 SSC sensors listed
  (motion, orientation, step, gesture and rear-light ones await a physical test).
- Builds need a unique `BUILD_NUMBER` (`scripts/a17_build.py`): with a fixed `eng.<user>` the fingerprint never
  changes, Android keeps manifests parsed by earlier builds, and `com.android.nfc` lost `persistent`.
- Audio routes (`android/work/audio-routes` 01, 02, 04, 05, with review changes): the audio HAL sets the mixer
  routes itself, capture is MM2 at 48 kHz stereo from ADC1 and ADC4. Verified: 3 playbacks, a 25 s stereo
  recording with the ringtone audible in it. Not shipped: earpiece (no policy port) and headset (patch 03 could
  stop the sound card from registering; needs rework).
- Power cut during `a17_update.py`: the phone stayed in the rescue system; `a17_update.py --resume` finished it.
- Held back: `android/work/thermal-power` (review found that every new ADC zone would fail to read).
