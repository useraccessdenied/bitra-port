# 40 - LineageOS as the reference system (2026-11-28)

The phone runs a working LineageOS A16 debug build (`android/`: `ro.debuggable=1`, adb root through the bitra-agent, debugfs, MHI/ESOC debug, SELinux permissive). It is used as ground truth for everything we did by trial and error on mainline. Method: `tools/lineage-survey.py` (device tree, dumpsys, vendor configs, boot-time `strace` of the HAL and modem daemons through init rc wrappers, kernel logs; the debugfs `gpio` file resets this phone: never read it), then one static analysis per block. Raw data (device tree, traces, camera libraries, per-unit calibration and serial files) stays on the workstation only; the reports below contain the derived facts. Modem findings are in docs/39.

| block | report | headline |
|---|---|---|
| sensors | `lineage-reference/sensors.md` | no barometer/SAR/hall on this phone; sensor start 3.4 s on Android vs 47-118 s on mainline: registry mismatch (sns_reg.conf `version=10`, config mtimes 1230768000, vendor/odm in two dirs); magnetometer bias risk |
| sensors (live) | `lineage-reference/sensors-live.md` | live capture of every sensor: values, axes (Android frame), proximity/ALS thresholds, all triggers fire, rear ALS mn29005, large magnetometer offset |
| NFC (live) | `lineage-reference/nfc-live.md` | SN100U on I2C 0x28, GPIOs ven 83 irq 111 firm 110 clkreq 7, vendor RF tuning frames the mainline driver does not send, poll set, card tapped |
| display (live) | `lineage-reference/display-live.md` | runtime check: 4 DSI modes (2 dynamic-clock variants per rate), transfer times, backlight 0..2047 linear map |
| audio (non-call) + SMS (live) | `lineage-reference/audio-media-sms-live.md` | speaker = Tertiary MI2S + V/I feedback, MM5/MM1 playback, stereo DMIC record; SMS goes over IMS, one failed send, rerun needed |
| GNSS (live) | `lineage-reference/gnss-live.md` | engine in the SDX55M (QMI LOC over QRTR); outdoor run: fix in 29 s, median 11 m, 75-81 sats, L1+L5, 7 constellations; GnssDump needs uid 1000 |
| standby (live) | `lineage-reference/standby-live.md` | screen off, Wi-Fi+BT on, airplane: 0.3 %/h (13.6 mAh/h), APSS asleep 98 %, cxsd/ddr entered; PCIe clocks stay on |
| audio | `lineage-reference/audio.md` | top mic AMIC5 uses MIC BIAS3 (we had BIAS4); bias 2.7 V; TX port map `<2 3 4 5>`; earpiece = top TFA9874 receiver profile; calls go through the ADSP voice session + `voice_mhi` (MHI channel 80, mailbox memory) |
| camera | `lineage-reference/camera.md` | S5KGW1 64 MP (CCI0 0x2d), IMX471 front (driver in our fork), Hi-846 UW, OV02B10 macro; PM8008 rails; camss = raw capture only, libcamera soft ISP; draft DT (untested) |
| camera (live) | `lineage-reference/camera-live.md` | live capture: per-sensor CCI master, I2C address, CSIPHY index, C-PHY/D-PHY lanes, reset/MCLK GPIOs, power order, EEPROM addresses, VCM 0x0c (unidentified IC) |
| calls (audio) | `lineage-reference/audio-calls.md` | live-call capture: voice session VoiceMMode1 (vsid 0x11C05000) through the ADSP; earpiece = TFA selector 2 + receiver profile, speaker = selector 3 + swapped mics + mic gain 8, Bluetooth via SLIM_7 16 kHz; mixer sequences and a draft UCM verb; kernel work: q6voice, voice front end, `voice_mhi` (MHI ch 80 offload + mailbox, 0x1333B) |
| charging / PD / VOOC | `lineage-reference/charging-pd-vooc.md` | first capture (no VOOC adapter, battery full): PD 3.0 chargers, stock always requests 5 V/3 A and never PPS; the MP2650 (MP2762A) does all charging, PM8150B charging stage is permanently disabled; the chip at 0x68 is a MAX77932 2:1 divider; RK826 VOOC MCU idle on I2C; plan: DT 2S battery, minimal MP2650 driver (approval per write), PD 9 V/2 A later, skip VOOC |
| mobile data | `lineage-reference/mobile-data.md` | data bearers come up even without a pack (traffic dropped by the operator); one MHI channel pair ch 100/101 `IP_HW0` -> `rmnet_mhi0` -> rmnet (QMAPv5), mux id = rmnet_dataN+1; IPA unused (only tethering offload); QMI entirely over QRTR node 3; mainline: rename ch 100/101 to `IP_HW0` (binds `mhi_net`), `MHI_NET`+`RMNET`, own QRTR bring-up tool (WDA set data format, WDS bind mux/start network), ModemManager QRTR plugin needs a patch |
| everything else | `lineage-reference/dt-gap.md` | haptics irq gpio 47 (not 118), panel vout gpio 125, prime core OPP 3187200, board thermistors/ADC-TM missing, PM8009 absent (delete), flash on two PM8150L channels, GNSS lives in the SDX55M modem (QMI LOC) |

## First experiments (all DT/config level unless noted; RAM boots only)
1. Audio: AMIC5 -> MIC BIAS3, micbias1/3 2.7 V, `qcom,tx-port-mapping = <2 3 4 5>` (docs/31 had tested the port map with the wrong bias).
2. Sensors: serve `sns_reg.conf` `version=10`, config mtimes 1230768000, vendor and odm configs in separate trees; time with `tools/sensor-timeline.sh`.
3. DT fixes: haptics irq gpio47, panel `vout-gpios` gpio125 (confirm it is an output/high first; gpio debugfs is not usable), prime OPP 3187200 kHz, remove the PM8009 regulators and `/qca639x`, flash `led-sources = <1>, <2>`, remove the TFA `reset-gpios`.
4. Modem: `tools/modem-tftp.py` (TFTP instance 3), docs/39.
5. Camera: PM8008 + CCI + IMX471 probe (camera.md bring-up order); lane counts, addresses and GPIOs are now captured in camera-live.md.

6. Tools used for the captures: `tools/alsa-watch.c` (freestanding ALSA mixer watcher, aarch64 static; build recipe in its header and docs/40), `tools/lineage-survey.py`. Caveat from the call capture: write-only voice controls (`Voice Tx Mute`, `Voice Rx Gain`) cannot be read back, a follow-up with dynamic debug on q6voice would show them.

7. Correction to docs/26: the "300 mA left by the bootloader" may simply be the last Android state; stock leaves MP2650 REG02 = 0x06 (300 mA) with charging disabled when full or unplugged. Round 2 of the charging capture (VOOC adapter, battery 30-50 %, trace_marker at every plug, kprobes on the VOOC functions, one long-lived reader instead of per-file `cat`) is listed at the end of the charging report.

## Pitfalls on the reference phone (read before touching processes)
- The Lineage image's `/vendor/etc/init/*.rc` launch about 15 daemons **under `strace`** (survey leftover): audio HAL, camera provider, GNSS, sensors HAL (multihal and qti), `loc_launcher`, `lowi`, `adsprpcd` x2, `qrtr-ns`, `pd-mapper`, `pm-service`, `pm-proxy`, `mdm_helper`, `tftp_server`. Output goes to `/data/local/tmp/tr/`.
- **Never kill these `strace` processes.** `strace` is the parent: killing it kills the daemon. Killing the one around `mdm_helper` makes the esoc driver panic the phone (`mdm-4x esoc0: booting failed` -> `Kernel panic - not syncing: Panic requested on external modem boot failure`), and the phone lands in recovery (2026-11-29, pstore `dmesg-ramoops-0`).
- `pidof strace` shows them even after `kill`; a plain `kill` does nothing, `kill -9` is the dangerous one. `TracerPid:` in `/proc/PID/status` tells whether a process is traced; your own captures attach with `strace -p` and are safe to kill.
- Measurements that depend on idle power (standby) are not representative while these wrappers run; remove them from the rc files first (needs a vendor write, owner approval).

