# Table of Hardware: Realme GT Neo 2 "bitra" (SM8250-AC)

> **2026-12-31:** LineageOS 24 is installed permanently; mainline Alpine was removed (backup kept).

Status date: **2026-12-31**. Compiled from the docs only; nothing was run on the phone for this file.

**Legend:** **Working** = a repo doc says it was verified on the phone. **Partial** = works with gaps. **Broken** = tried or understood, does not work. **Untested** = present or enabled, function not verified. **Not started** = no work recorded. `nd` = no doc mentions it for that OS. "Owner report" = told by the owner on 2026-12-31, not (yet) in a doc.

**What could not be checked.** Only `/var/home/kapil/projects/bitra/port` was readable in this session. The Android kernel tree (`/var/home/kapil/projects/bitra/android/roms/mainline-android/ack-6.18`), the mainline fork, the vendor kernels and `/var/home/kapil/projects/bitra/android/*.md` were **not opened**. Claims about them are second-hand from the docs cited; items marked † are inferred and need a look in the tree.

**Sources.** `[NN]` is the file starting with that number in `/var/home/kapil/projects/bitra/port/docs/`:
[18] mainline-bringup, [19] hardware-map, [20] research, [22] touchscreen, [24] upstream-candidates, [26] battery-charger, [27] hardware-status, [28] suspend-resume, [29] graphics-gpu, [31] audio, [32] sensors, [34] uefi-xnu, [40] lineage-reference, [41] mobian-build, [42] modem-research, [46] android17-6.18-bringup, [47] hakios-d31.
`[LR/x]` is `/var/home/kapil/projects/bitra/port/docs/lineage-reference/x.md`. `[FW]` is `/var/home/kapil/projects/bitra/port/docs/FIRMWARE.md`.

## Part 1: status per OS

- **(a) Mainline**: Linux 7.2, Alpine/Phosh, plus the Mobian and Plasma images. Modem results come from a RAM-booted kernel, not the flashed one.
- **(b) Android 17**: LineageOS 24 on android17-6.18. Test phase: `/data` on tmpfs, a wake lock and a dead-man reboot are still in place [46].
- **(c) HakiOS**: iOS userland on XNU, paused. Started on 16.5 [34], now on 27.2 [47].
- **(d) UEFI**: Mu-Silicium, RAM-boot only. It only has to reach a boot manager, so most blocks do not apply (`n/a`).
- **(e) Downstream**: LineageOS A16 on the 4.19 vendor kernel, used as the reference system. Droidian is not rated: its docs were not readable.

### Display, GPU, input

| Block | (a) Mainline | (b) Android 17 | (c) HakiOS | (d) UEFI | (e) Downstream A16 |
|---|---|---|---|---|---|
| Display panel (AMS662ZS01, DSI cmd, DSC) | Working; PLL warnings at boot, no ESD check [27] | Working: boot animation and welcome screen seen [46] | Partial: visible with CPU copy; dark with direct scanout [47] | Working: framebuffer [34] | Working [LR/display-live] |
| Refresh rate, 120 Hz | Working: ~121 fps [29] | Partial: render range now 0-120 (2026-12-31); actual frame rate not measured [46] | Partial: 120 fps counted but panel dark; ~37 fps when visible [47] | n/a | Working: 120 and 60 Hz, no 90 Hz mode [LR/display-live] |
| Backlight | Working: 0..2047 [27] | Working: minimum level 16, 0 no longer blanks (measured 2027-01-01) | Not started `nd` | n/a | Working [LR/display-live] |
| Pixelworks Iris5 | Not started: bypassed on purpose [27] | Not started `nd` | Not started `nd` | n/a | Not started: no driver bound on stock [LR/dt-gap] |
| GPU Adreno 650 | Working: GLES and Vulkan, hang recovery; hours-long soak open [29] | Partial: Mesa 26.1 composes the UI [46]; browser content black (owner report) | Partial: draws the UI, slow [47] | n/a | Working: used as reference [40] |
| Touch (Synaptics S3908) | Partial: works incl. double-tap wake; gesture setup and pressure missing [22][27] | Working: fixed in t15 [46] | Working [34] | Not started `nd` | Working [LR/standby-live] |
| Power and volume keys | Working [27] | Untested `nd` | Untested `nd` | Partial: Vol-up used at the boot menu [34] | Untested: no key test in [LR/dt-gap] |
| Vibrator / haptics (AW8697) | Working: basic rumble [27] | Untested `nd` | Not started `nd` | n/a | Untested `nd` |
| Fingerprint (Jiiov, under display) | Not started: needs the TrustZone app, not feasible [LR/dt-gap] | Not started `nd` | Not started `nd` | n/a | Untested: no events captured [LR/sensors-live] |

### Audio

| Block | (a) Mainline | (b) Android 17 | (c) HakiOS | (d) UEFI | (e) Downstream A16 |
|---|---|---|---|---|---|
| Sound card / ADSP audio | Working [27][31] | Partial: card registers, frames reach the PCM (2026-12-31); once missing on a first boot [46] | Not started `nd` | n/a | Working [LR/audio-media-sms-live] |
| Speakers (2x TFA9874) | Working; NXP protection modules loaded in the ADSP, effect not verified; -6 dB cap kept [46] | Partial: plays, NXP protection and feedback set up on each playback (2027-01-01); effect and loudness not verified | Not started `nd` | n/a | Working [LR/audio-media-sms-live] |
| Earpiece (top TFA9874, receiver profile) | Not started: needs per-amp control [LR/audio] | Not started `nd` | Not started `nd` | n/a | Working: used in calls [LR/audio-calls] |
| Microphones | Partial: bottom works, stereo/top details open [27] | Working: both mics record in stereo through Recorder, speaker playing at the same time (2027-01-01); sound quality not judged | Not started `nd` | n/a | Working: stereo record [LR/audio-media-sms-live] |
| Headset / USB-C audio (FSA4480) | Untested: mux probes only [27] | Untested; USB audio link removed from the DT [46] | Not started `nd` | n/a | Untested [LR/audio-media-sms-live] |
| FM radio (RTC6226) | Not started: skipped [27] | Not started `nd` | Not started `nd` | n/a | Untested [LR/audio] |

### Connectivity

| Block | (a) Mainline | (b) Android 17 | (c) HakiOS | (d) UEFI | (e) Downstream A16 |
|---|---|---|---|---|---|
| Wi-Fi (QCA6390) | Working: "solid" at 5 GHz; roaming and WoWLAN untested [27] | Working: scan, connect, internet [46] | Untested: a `wifi=1` option exists, no result found [27][47] | n/a | Working [LR/standby-live] |
| Bluetooth (QCA6390) | Partial: pairs; A2DP/HFP details open [27] | Untested: reports ON, 0 crashes [46] | Not started `nd` | n/a | Partial: call audio over Bluetooth captured [LR/audio-calls]; music not exercised [LR/audio-media-sms-live] |
| Modem: data | Partial: LTE data works, needs an APN profile [42] | Not started `nd` | Not started [34] | n/a | Partial: bearers come up; traffic was dropped without a data pack [LR/mobile-data] |
| Modem: SMS | Working, RAM-boot kernel [42] | Not started `nd` | Not started `nd` | n/a | Working, over IMS [LR/audio-media-sms-live] |
| Modem: voice calls | Broken: calls connect, no audio [42] | Not started `nd` | Not started `nd` | n/a | Working: four calls captured [LR/audio-calls] |
| SIM | Partial: one SIM ready on LTE; dual SIM not shown [42] | Not started `nd` | Not started `nd` | n/a | Working [LR/audio-media-sms-live] |
| GNSS (inside the SDX55M) | Partial: live NMEA, 2D fix indoors; no app wiring [42] | Not started `nd` | Not started `nd` | n/a | Working: fix in 29 s, median 11 m [LR/gnss-live] |
| NFC (NXP SN100, NCI) | Partial: detects a tag; NDEF and HCE untested [27] | Partial: service on with discovery running (2027-01-01); no tag test; HCE untested; chip firmware writes blocked | Not started `nd` | n/a | Working: tag read [LR/nfc-live] |

### Cameras and media

| Block | (a) Mainline | (b) Android 17 | (c) HakiOS | (d) UEFI | (e) Downstream A16 |
|---|---|---|---|---|---|
| Main camera, S5KGW1 64 MP | Not started: no driver [LR/camera] | Not started `nd` | Not started `nd` | n/a | Working [LR/camera-live] |
| Ultra-wide, Hi-846 8 MP | Not started: driver needs 19.2 MHz clock tables [LR/camera] | Not started `nd` | Not started `nd` | n/a | Working [LR/camera-live] |
| Front, IMX471 16 MP | Not started: driver in fork, DT missing [LR/camera] | Not started `nd` | Not started `nd` | n/a | Working [LR/camera-live] |
| Macro, OV02B10 2 MP | Not started: no driver [LR/camera] | Not started `nd` | Not started `nd` | n/a | Working [LR/camera-live] |
| Main lens focus motor (0x0c) | Not started: chip not identified [LR/camera-live] | Not started `nd` | Not started `nd` | n/a | Working [LR/camera-live] |
| Flash / torch (PM8150L) | Working [27][41] | Untested `nd` | Not started `nd` | n/a | Working [LR/camera-live] |
| Video codec (Venus) | Untested: `/dev/video0` and `video1` appear [27] | Not started `nd` | Not started `nd` | n/a | Untested: video played, hardware path not recorded |

### Sensors (all behind the SLPI)

| Block | (a) Mainline | (b) Android 17 | (c) HakiOS | (d) UEFI | (e) Downstream A16 |
|---|---|---|---|---|---|
| Accelerometer (ICM-4x6xx) | Working; ready ~2 min after boot [27][32] | Working: SSC over QRTR, gravity reads correctly (2027-01-01) | Not started `nd` | n/a | Working [LR/sensors-live] |
| Gyroscope (same chip) | Working through `ssccli` [27] | Untested: listed by the SSC HAL, no readings taken yet | Not started `nd` | n/a | Working [LR/sensors-live] |
| Proximity (MN78911) | Partial: FAR read, NEAR not checked [27] | Partial: reports FAR; NEAR not checked | Not started `nd` | n/a | Working [LR/sensors-live] |
| Ambient light, front (MN78911) | Working [27] | Working: ~97 lux in a lit room, dark reads ~0 (2027-01-01); auto-brightness not judged | Not started `nd` | n/a | Working [LR/sensors-live] |
| Ambient light, rear (MN29005) | Not started: libssc lacks the type [LR/sensors] | Untested: listed by the SSC HAL (2027-01-01) | Not started `nd` | n/a | Working [LR/sensors-live] |
| Magnetometer (MMC5603) | Partial: readings, large offset [27][LR/sensors] | Untested: listed, no readings taken yet | Not started `nd` | n/a | Working [LR/sensors-live] |
| Compass heading | Partial: value appears, accuracy unchecked [27] | Untested: rotation vectors listed (2027-01-01), heading not checked | Not started `nd` | n/a | Untested: magnetometer checked, no heading test found |
| Rotation (auto-rotate) | Working: owner-verified [27] | Untested: accelerometer feeds it, not tried by hand | Not started `nd` | n/a | Working: orientation codes match [LR/sensors-live] |
| Step / motion triggers | Not started: not in libssc [LR/sensors] | Untested: step, motion, pickup and glance sensors listed (2027-01-01) | Not started `nd` | n/a | Working [LR/sensors-live] |
| Barometer, SAR, hall | Not fitted on this phone [LR/sensors] | Not fitted | Not fitted | n/a | Not fitted |

### Power and thermal

| Block | (a) Mainline | (b) Android 17 | (c) HakiOS | (d) UEFI | (e) Downstream A16 |
|---|---|---|---|---|---|
| Battery gauge (BQ28Z610) | Partial: reads well, but a false 0 % after long suspend [26] | Untested `nd` | Not started `nd` | n/a | Working [LR/charging-pd-vooc] |
| Charging (MP2650) | Partial: 300 mA left by the bootloader, no driver [26] | Untested `nd` | Not started `nd` | n/a | Working [LR/charging-pd-vooc] |
| Fast charge (VOOC / PD) | Not started: VOOC is proprietary; PD 9 V planned [LR/charging-pd-vooc] | Not started `nd` | Not started `nd` | n/a | Partial: PD at 5 V/3 A seen; no VOOC adapter tried [LR/charging-pd-vooc] |
| Thermal sensors | Partial: SoC zones read; CPU trips unverified, board thermistors missing [27][LR/dt-gap] | Untested `nd` | Untested: `thermal=2` printed nothing [34] | n/a | Untested: zones listed in [LR/dt-gap], throttling not tested |
| CPU / cpufreq | Working [27] | Untested: boots, no frequency check in [46] | Partial: clocks rise, eight cores run [34] | n/a | Working: 3187 MHz table [LR/dt-gap] |
| Suspend / standby | Partial: s2idle resumes, ~62 mA, no deep SoC sleep [28] | Broken: loops in s2idle, held off by a wake lock [46] | Not started `nd` | n/a | Working: 0.3 %/h, 98 % asleep [LR/standby-live] |
| RTC | Partial: counts, not settable [26] | Untested `nd` | Not started `nd` | n/a | Partial: also not settable, offset kept in userspace [26] |
| Watchdog | Working [27] | Untested: resets hung RAM-boot tests [46] | Working: found already disabled by the bootloader [34] | n/a | Untested `nd` |

### USB, storage, boot, processors

| Block | (a) Mainline | (b) Android 17 | (c) HakiOS | (d) UEFI | (e) Downstream A16 |
|---|---|---|---|---|---|
| USB device / gadget | Partial: NCM works, lost after suspend with runtime PM on [27] | Working: adb [46] | Not started: no gadget driver [27] | Broken: no USB device mode [34] | Working: adb [40] |
| USB host / OTG | Untested: no adapter [27] | Untested `nd` | Untested: idle host mode only [27] | Untested: finds no USB devices [34] | Untested `nd` |
| USB-C port control / PD | Partial: sink works, role swap untested [27] | Untested `nd` | Not started `nd` | n/a | Working as sink [LR/charging-pd-vooc] |
| DisplayPort over USB-C | Not started: disabled, wiring unproven [27][LR/dt-gap] | Not started `nd` | Not started `nd` | n/a | Untested [LR/dt-gap] |
| UFS storage | Working [27] | Partial: `super` mounts; `/data` still tmpfs [46] | Partial: native reads; root mounted from UFS [34] | Partial: driver loads, exposes no block device [34] | Working: boots from it [40] |
| Boot reliability | Working from flashed `boot` [27] | Partial: boots in 21 s; three hard hangs at ~11 s, cause unknown [46] | Partial: RAM boot [34] | Partial: reaches the boot manager and starts the loader [34] | Working [40] |
| Hardware RNG | Untested [27] | Partial: `/dev/hw_random` is a symlink hack [46] | Not started `nd` | n/a | Untested `nd` |
| ADSP | Working [31] | Partial: sound card registers [46] | Not started `nd` | n/a | Working [LR/standby-live] |
| CDSP | Partial: boots, no workload tested [27] | Not started `nd` | Not started `nd` | n/a | Working: runs and sleeps [LR/standby-live] |
| SLPI | Partial: works; crashes and restarts on every resume [28] | Working: serves sensors through hexagonrpcd | Not started `nd` | n/a | Working [LR/standby-live] |
| MDSP / MPSS | Not fitted in the SoC role: the modem is an external SDX55M [27] | same | same | n/a | same |
| Notification LED | Not fitted: no evidence of one [LR/dt-gap] | Not fitted | Not fitted | n/a | Not fitted |

## Part 2: driver inventory

**Vendor source** lists what the docs say is on disk. Base paths, not re-checked:
- `A16K` = `/var/home/kapil/projects/bitra/android/roms/lineageos/a16/kernel/realme/sm8250`
- `DRK` = `/var/home/kapil/projects/bitra/android/roms/droidian/kernel`

"Not confirmed" means no doc names a file. It does **not** mean absent: both trees are full vendor kernels, so run `grep -ril` there first.

**Android 17 driver.** [46] says that kernel is Google's ACK plus this project's sm8250 patches, so † means "assumed to be the same driver as mainline". Drivers without † are named in [46].

**Firmware** is under `/var/home/kapil/projects/bitra/port/third_party/firmware/` (`FWD`). All of it is closed.

| Block | (a) Mainline driver | (b) Android 17 driver | Origin | Vendor source | Closed parts |
|---|---|---|---|---|---|
| Panel | `panel-samsung-ams662zs01.c` | same † | **This project** (patches 0003, 0004, 0007) | Not confirmed (stock DT used) | none |
| Display engine, backlight | `drivers/gpu/drm/msm` (DPU, DSI) | same † | Upstream + local fixes [24] | Not confirmed | none |
| GPU | `drm/msm` Adreno; Mesa in userspace | `drm/msm` †; Mesa 26.1 (freedreno, turnip) | Upstream | Not confirmed | `FWD/qcom/a650_sqe.fw`, `a650_gmu.bin`, signed `a650_zap.*` |
| Touch | `synaptics_tcm_i2c.c` | same, plus a zero-pressure fix | **Imported** from an unmerged 2026 posting, hardened here [22] | Present: `drivers/input/touchscreen/synaptics_tcm`, `oplus_touchscreen` [22] | Firmware inside the touch chip |
| Keys | `gpio-keys`, `pm8941-pwrkey` | same † | Upstream | Not needed | none |
| Haptics | `aw8695-haptics.c` | same † | In our fork; [19] lists it as upstream | Not confirmed | none |
| Fingerprint | none | none | - | Not confirmed | TrustZone app; no route without it |
| ADSP audio | `sound/soc/qcom/qdsp6/*`, `sm8250.c` | same family † | Upstream + local `q6afe.c` fix (patch 0027) | Present: `A16K/techpack/audio` [LR/audio] | `adsp.*`; ACDB calibration |
| Audio macros, codec | LPASS macros, `wcd938x.c`, SoundWire | LPASS pinctrl and va/rx/tx macros, patched to defer probing; codec † | Upstream + **local probe-order patches** | Present: `A16K/techpack/audio` | none |
| Speaker amps | `tfa987x.c` | same † | In our fork; [19] called it out of tree | Present: `A16K/techpack/audio/asoc/codecs/tfa98xx-v6` | `tfa98xx.cnt`; protection algorithm in the ADSP |
| Call audio | none | none | Must be written | Present: `A16K/techpack/audio/dsp/{q6voice,voice_mhi}.c` | ADSP voice stack, modem |
| USB-C audio mux | `fsa4480.c`; `wcd938x` lacks the Type-C hook | same † | Upstream; hook missing | Not confirmed | none |
| Wi-Fi | `ath11k_pci` | `ath11k` | Upstream | Not confirmed | `FWD/ath11k/QCA6390/hw2.0/{amss,m3,board-2}.bin` |
| Bluetooth | `hci_uart_qca` | same † | Upstream | Not confirmed | `FWD/qca/{htbtfw20.tlv,htnv20.bin}` |
| Modem link | `mhi_pci_generic`, `mhi_net`, `rmnet`, `qcom-ext-sdx55m.c` | none recorded | MHI upstream; Sahara loader from the omnipha fork; **`qcom-ext-sdx55m.c` in our fork**; stall and recovery patches here, untested | Partly: `DRK/arch/arm64/boot/dts/vendor/qcom/kona-pcie.dtsi` [42] | Whole SDX55M image set, from the phone's `modem.img` |
| GNSS, SIM | none needed; QMI through ModemManager and `sdx55d` | none | Userspace (project + patched ModemManager) | n/a | Modem firmware |
| NFC | `nxp-nci_i2c` | same † | Upstream | Not confirmed | `sn100u.bin`; vendor RF tuning not sent by mainline |
| Main and macro cameras | none | none | Must be written | Kernel source will not hold the register tables [LR/camera] | `com.qti.sensor*.so`, `sensormodule*.bin`, tuning |
| Ultra-wide camera | `hi846.c` | none recorded | Upstream, needs work | as above | as above |
| Front camera | `imx471.c` | none recorded | Fork only, not upstream [LR/camera] | as above | as above |
| Camera pipe | `qcom-camss`, `i2c-qcom-cci`, PM8008 | none recorded | Upstream; raw capture only | Not confirmed | ISP firmware, CamX HAL |
| Flash | `leds-qcom-flash` | same † | Upstream; DT set here | Not confirmed | none |
| Video codec | `qcom/venus` | none recorded | Upstream | Not confirmed | `venus.*` |
| Sensors, kernel | `oplus-sensor-devinfo.c`, `fastrpc`, `qcom_q6v5_pas` | same † | **`oplus-sensor-devinfo.c` ported here** from GPL source (patch 0033); rest upstream | Present: `drivers/soc/oplus/sensor/oplus_sensor_devinfo.c` [32] | `slpi.*` |
| Sensors, userspace | `hexagonrpcd`, `libssc`, `iio-sensor-proxy` | **HAL missing** | Open source; untested Rust versions of two exist [41] | n/a | Stock `sensors.ssc.so`; registry files |
| Battery gauge | `bq27xxx_battery_i2c` | same † | Upstream; DT here (patch 0022) | Present: `oplus_bq27541.c` under `A16K/drivers/power/oplus` | Gauge chip firmware |
| Charger | none; read-only `mp2650-status.py` | none recorded | Must be written | Present: `DRK/drivers/power/oplus/charger_ic/oplus_mp2650.[ch]` | none for MP2650 |
| Fast charge | none | none recorded | - | Present: `A16K/drivers/power/oplus/vooc_ic/oplus_rk826.c`, `oplus_vooc_fw.c` | RK826 firmware and protocol |
| Thermal | `qcom-tsens`, `qcom-spmi-temp-alarm`; `adc-tm5` unused | same † | Upstream | Not confirmed | none |
| Suspend, power votes | `rpmh-rsc`, `cpuidle-psci`, `qcom_stats` | same † | Upstream | Not confirmed | AOP, TrustZone and hypervisor |
| RTC | `rtc-pm8xxx` | same † | Upstream | Not needed | none |
| Watchdog | `qcom-wdt.c` | same † | Upstream + local fix (patch 0014) | Not needed | none |
| USB | `dwc3`, `dwc3-qcom-legacy` | `dwc3-qcom-legacy` | Upstream | Not confirmed | none |
| USB-C / PD | `qcom_pmic_typec`, `tcpm` | same † | Upstream + local fix (patch 0012) | Present: `A16K/drivers/usb/pd` | none |
| UFS | `ufs-qcom` | same † | Upstream | Not confirmed | Drive firmware |
| CDSP | `qcom_q6v5_pas` | none recorded | Upstream | Not confirmed | `cdsp.*` |
| Debug log ring | none | `bitra-ramlog.c` | **This project** | n/a | none |
| Vendor HALs | n/a | audio, Bluetooth, graphics and others; Wi-Fi needs no vendor HAL [46] | ROM tree, not readable here | n/a | Not checked |

`adsp.*`, `cdsp.*`, `slpi.*`, `venus.*` and `a650_zap.*` are in `FWD/qcom/sm8250/realme/bitra/`.

**HakiOS and UEFI code of this project:** `/var/home/kapil/projects/bitra/port/uefi/hakios-main-bitra/` (UFS and touch patches), `/var/home/kapil/projects/bitra/port/uefi/hakios-bitra/` (D31-D35 display patches) and `/var/home/kapil/projects/bitra/port/uefi/mu-silicium-bitra/mu-silicium-bitra.patch` (UFS setting, loader boot entry).

## Part 3: what to rewrite in Rust, what to fix in place

**Firmware cannot be rewritten.** The DSP, modem, Wi-Fi, Bluetooth and GPU blobs are closed, and several are signed. A Rust rewrite can only cover our side: kernel drivers, HALs and daemons.

**A rewrite is rarely the stability fix here.** The faults recorded in [46] are probe order, a wrong pressure value, missing files, suspend and an unexplained hang. No doc traces one to memory corruption in a driver of ours. [20] also found the kernel's Rust support missing for input, panels and force feedback (checked 2026-11-21; re-check first).

Highest priority first, by effect on daily stability:

| # | Block | Verdict | Reason |
|---|---|---|---|
| 1 | Android boot hangs (~11 s) | **Fix in place** | Worst daily fault and the cause is unknown; no driver can be blamed yet, so capture logs first |
| 2 | Android suspend and USB (`dwc3-qcom-legacy`, power votes) | **Fix in place** | Upstream drivers; without suspend the phone is held awake by a wake lock |
| 3 | Android sensors HAL | **Write in Rust** | Nothing exists to fix, it is pure userspace, and the open `libssc` path shows the interface |
| 4 | Android audio (macros, `q6afe`, `tfa987x`, mixer route) | **Fix in place** | The same chain plays on mainline, so compare routes and probe order |
| 5 | GPU: black browser, 60 Hz | **Fix in place** | Mesa and `drm/msm` are upstream, and mainline reaches 120 Hz on this panel |
| 6 | Charger (MP2650) | **New driver; Rust if bindings allow** | No driver exists and the GPL register map does; charge-current writes need the owner's approval |
| 7 | Modem lifecycle (`sdx55d`) and MHI stalls | **Keep Rust daemon; fix kernel C** | The daemon is already Rust; the stall patches await a phone test |
| 8 | Call audio (`q6voice`, `voice_mhi`) | **New driver, in C first** | GPL source exists and it plugs into the C sound framework; large job |
| 9 | Touch (`synaptics_tcm_i2c`) | **Fix in place** | Works, upstreaming is in progress, and [22] advises against Rust for now |
| 10 | `oplus-sensor-devinfo` | **Rust candidate, low urgency** | Small, self-contained and ours, but it already works |
| 11 | Wi-Fi, Bluetooth, UFS, NFC, gauge | **Leave alone** | Upstream drivers that work or need only testing |
| 12 | Fingerprint, VOOC | **Do not start** | Closed TrustZone app and proprietary charger protocol |
