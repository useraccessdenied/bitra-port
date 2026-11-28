# Sensors: LineageOS A16 (stock vendor stack) as the reference for mainline

Static analysis only (no phone access). Sources:
- survey: `/tmp/claude-1000/-var-home-kapil-projects-bitra/d7d8a6b4-d27e-459d-8ca0-90ca78a1aea5/scratchpad/survey/` (dumpsys_sensorservice, logcat, dmesg, stock.dts, getprop, etc/, tr/tr/*.txt)
- mainline: `port/docs/32-sensors.md`, `port/docs/27-hardware-status.md`, `port/scripts/build_alpine_rootfs.py`, `port/rootfs-overlay/etc/udev/rules.d/81-bitra-iio-sensor-proxy.rules`, kernel `drivers/soc/qcom/oplus-sensor-devinfo.c` + `sm8250-realme-bitra.dts`
- the owner's registry extract `port/third_party/sensors/registry/` and persist backup `android/backups/20261116-213951/parts/persist.img` (read with debugfs, read-only)
- stock A13 extracts `android/firmware/stock-a13/{v,o}-extract`
- helper scripts (kept outside the data dir): `.../scratchpad/work/avc.py`, `.../scratchpad/work/qmi.py`

**One gap in the capture:** `tr/tr/sscrpcd-lowi.txt` is the **LOWI** instance (`/vendor/bin/sscrpcd` with no arguments, service `vendor.lowi` in `init.target.rc`), **not** the sensors daemon. The sensors daemon `vendor.sensors` = `/vendor/bin/sscrpcd sensorspd` (pid 769) was **not** straced. What it read is partly recovered from SELinux avc lines in logcat (only the files with an `unlabeled` context are logged) and from its own `apps_std_imp.c` log lines.

---

## 1. Inventory: what Android sees

`dumpsys sensorservice`: 34 HAL sensors (33 from `sensors.ssc.so` and Oplus/SSC, 1 Lineage UDFPS) + 8 AOSP virtual (fusion) sensors. A16's dumpsys does **not** print range, resolution or power, so those are not in the capture (see section 6).

Physical chips (from dumpsys names, the SUID/attribute replies in the HAL strace, the registry and the stock DT `oplus_sensor` node):

| Chip | Bus (SSC) | What it provides | Registry platform entry |
|---|---|---|---|
| TDK ICM-4x6xa (devinfo `gsensor@0` name 0x40 "icm42607") | SPI, bus_instance 3, IRQ 123 | accel + gyro (+ temp, md, freefall) | `icm4x6xa_0_platform` (accel bias -0.121/0.076/0.039, gyro bias, identity corr_mat, orient +x+y+z) |
| memsic MMC5603 (devinfo `msensor@1` name 2) | I2C bus 1, addr 0x30 (48) | mag | `mmc5603x_0_platform` (fac_cal bias 0, identity, orient +x+y+z) |
| MN78911 ALS+proximity (devinfo `lsensor@0`/`psensor@0` name 0x10) | I2C bus 5, addr 0x46 (70), registry IRQ 122 / devinfo IRQ 129 | ambient_light, proximity | `alsps_platform` (als scale 1477.4 bias 5000; prox offset 296, 3cm_threshold 797, delta 747, dynamic_cali_offset 1541) |
| eminent MN29005 rear ALS (devinfo `cctrsensor@0`, name 1 = "tcs3408" slot) | I2C bus 4, addr 0x49 (73) | ambient_light_rear (Android type qti.sensor.light_rear) | `mn29xxx_0_platform` (scale 862 bias 1000) via `cct_rear` config |

Not fitted on this unit (the Android HAL asked the SSC for these data types and got **zero SUIDs**): `sar`, `sars`, `op_sar`, `hall`, `pressure`, `rgb` (front), `humidity`, `heart_rate`/`heart_beat`, `ultra_violet`, `thermopile`, `ambient_temperature`, `pose_6dof`, `flicker_rear`, `double_tap`, `offbody_detect`. So **no barometer, no SAR, no hall sensor** exist on this phone: remove them from the mainline to-do list.

### Sensor list with mainline mapping

"Events on Lineage" = present in "Recent Sensor events" of dumpsys (only sensors that were active since boot appear there). "Reg." = registered/listed but not exercised in this capture (not proof they work, but the SSC published a SUID).

| Android sensor (handle) | Vendor | Android type | Rate / mode | Wake | SSC data type | Physical / virtual | Events on Lineage | Mainline today |
|---|---|---|---|---|---|---|---|---|
| icm4x6xa Accelerometer (0x0b) | TDK | accelerometer | 1-400 Hz cont., FIFO 10000/3000 | no | `accel` | ICM-4x6xa | **yes**, 50 events, flat = (0.18, -0.05, 9.76) m/s2 at 5 Hz (FaceDownDetector) | **works** (libssc accel, iio-sensor-proxy `ssc-accel`; flat Z +9.72) |
| icm4x6xa Accelerometer-Uncalibrated (0x15f) | TDK | accel_uncal | 1-400 Hz | no | `accel` (uncal stream) | same | reg. | not exposed (libssc streams calibrated accel only) |
| icm4x6xa Gyroscope (0x29) | TDK | gyroscope | 1-400 Hz | no | `gyro` + `gyro_cal` | ICM-4x6xa | reg. | libssc has `ssc_sensor_gyroscope` (ssccli works); iio-sensor-proxy has no gyro |
| icm4x6xa Gyroscope-Uncalibrated (0xa1) | TDK | gyro_uncal | 1-400 Hz | no | `gyro` | same | reg. | not exposed |
| mmc5603x Magnetometer (0x15) | memsic | magnetic_field | 1-100 Hz | no | `mag` + `mag_cal` (HAL subtracts the mag_cal bias) | MMC5603 | reg. | libssc `ssc_sensor_magnetometer` streams `mag` **without the mag_cal bias** |
| mmc5603x Magnetometer-Uncalibrated (0x8d) | memsic | mag_uncal | 1-100 Hz | no | `mag` | same | reg. | = what libssc gives |
| Rotation Vector (0x1f, type orientation) | qualcomm | orientation (legacy) | 5-200 Hz | no | `rotv` | virtual (SSC) | reg. | none |
| mn78911 Ambient Light Sensor (0x33) | oplus | light | on-change (~5 Hz when requested at 200 ms) | no | `ambient_light` | MN78911 | **yes**, 50 events, 322-327 lux (indoor, bright) | **works** (libssc light, `ssc-light`; 9-18 lux measured at other times) |
| mn78911 Proximity Sensor (0x52) | oplus | proximity | on-change | **yes** | `proximity` (1 SUID) | MN78911 | **yes**, 1 event: 5.0 (= FAR; NEAR is 0) | **works** for FAR (libssc proximity, `ssc-proximity`); NEAR not yet verified |
| Infrared_Proximity (0x520) | oplus | oneplus.sensor.infrared.proximity | on-change | yes | Oplus HAL view of `proximity` | virtual (same chip) | reg. | n/a |
| gravity (0x5b) | qualcomm | gravity | 5-200 Hz | no | `gravity` | virtual (SSC) | reg. | none |
| linear_acceleration (0x65) | qualcomm | linear_acceleration | 5-200 Hz | no | (gravity/accel) | virtual (SSC) | reg. | none |
| Rotation Vector (0x6f) | qualcomm | rotation_vector | 5-200 Hz | no | `rotv` | virtual (SSC) | reg. | none |
| Game Rotation Vector (0x97) | qualcomm | game_rotation_vector | 5-200 Hz | no | `game_rv` | virtual (SSC) | reg. | none |
| sns_geomag_rv (0xc9) | qualcomm | geomagnetic_rotation_vector | 5-100 Hz | no | `geomag_rv` | virtual (SSC) | reg. | none |
| sns_smd (0xac) | qualcomm | significant_motion | one-shot | yes | `sig_motion` | virtual (SSC) | reg. | none (libssc has no sig_motion) |
| pedometer (0xb5 / 0xbf) | oplus | step_detector / step_counter | special / on-change | no | `pedometer` | virtual (SSC, Oplus) | reg. | none |
| pick_up_motion (0xde) | oplus | pick_up_gesture | one-shot | yes | `pick_up_motion` | virtual (SSC, Oplus; uses prox) | registered and **active** (SystemUI doze), no event | none |
| device_orient (0x10f / 0x110) | oplus | device_orientation | on-change | no / yes | `device_orient` | virtual (SSC) | **yes**, 1 event, value 4.00 (phone flat; Android's 0-3 are the rotations, 4 is Oplus "flat/unknown") | iio-sensor-proxy computes orientation from accel instead |
| stationary_detect (0x123) / motion_detect (0x12d) | qualcomm | stationary/motion detect | one-shot | no | `psmd`/`amd`/`rmd` | virtual (SSC) | reg. | none |
| amd_oplus (0x4ee) | oplus | glance_gesture | one-shot | yes | `amd_oplus` | virtual | reg. | none |
| sensor_logger, lux_aod, pedometer_minute, cmc_oplus, elevator_detect, oplus_activity_recognition, context_aware, oca_detect (0x4d9-0x64c) | oplus | vendor types | on-change | mostly yes | same names | virtual (Oplus SLPI algorithms) | reg. | none (not needed) |
| mn29005 Ambient Light Sensor Rear (0x60f) | eminent | qti.sensor.light_rear | on-change | no | `ambient_light_rear` | MN29005 rear | reg. | **not available**: configs pruned, and libssc only knows `ambient_light` |
| UDFPS Sensor (0x01000001) | LineageOS | org.lineageos.sensor.udfps | one-shot | yes | none (`sensors.oplus.so`, reads `/sys/kernel/oplus_display/fp_state`) | virtual (kernel display driver) | reg. | n/a (no fingerprint stack) |
| 8 AOSP sensors (0x5f...) | AOSP | corrected gyro, game RV, gyro bias, geomag RV, gravity, linear acc, RV, orientation | up to 400 Hz | no | none | virtual (Android framework fusion) | not running | n/a |

## 2. Mainline versus Android

| Block | Android (reference) | Mainline (docs/32, docs/27) | Verdict / action |
|---|---|---|---|
| SMEM sensor inventory (item 130) | stock `oplus_sensor` DT node (survey `stock.dts` line 2168) | `oplus-sensor` node in `sm8250-realme-bitra.dts` | **Identical values**: gsensor@0 0x40 dir 3, gsensor@1 0x04 dir 3, msensor@0 AKM dir 5 + soft-mag params, msensor@1 MMC5603 dir 5 + soft-mag params, lsensor/psensor MN78911 bus 5 IRQ 129, all 22 psensor thresholds, cctrsensor bus 4, virtual nodes, `als-row-coe = 110`. Nothing to change. |
| Accelerometer | flat (0.18, -0.05, 9.76) | flat Z +9.72 after devinfo | Same frame on both (Android frame: X right, Y to top, Z out of the screen; the SLPI applies `sensor-direction` itself). |
| Mount matrix (accel) | none needed (Android frame) | `ACCEL_MOUNT_MATRIX="-1, 0, 0; 0, -1, 0; 0, 0, 1"` | Consistent: the matrix only converts the Android-frame SSC output to iio-sensor-proxy's convention (owner-verified). Keep. |
| Gyroscope | listed, has gyro_cal (temperature tables in registry, written back at runtime) | ssccli works | OK; gyro_cal tables need a writable registry (see 3). Axes: same IMU and direction as accel, but no sign check done yet. |
| Magnetometer | `mag` + `mag_cal` bias (persisted `sns_mag_fusion.bias` = (-1.92, 0.86, -1.14) uT, accuracy 3); `persist.vendor.sensors.enable.mag_filter=true` (HAL filter) | ssccli/iio: ~135 uT total, compass ~285 deg | 135 uT is 2-3x the Earth field: either a local magnet at the test spot or an uncalibrated offset. libssc reads raw `mag` (no `mag_cal`), and iio-sensor-proxy 3.9 has **no compass mount-matrix knob** (the only matrix string in the binary is `ACCEL_MOUNT_MATRIX`). Needs a side-by-side test (section 5). |
| Compass heading | Android derives azimuth from the rotation matrix (accel + calibrated mag; flat phone: azimuth = atan2(-Mx, My)) | libssc compass = atan2 of the mag X/Y (not tilt-compensated, no hard-iron bias) | Unverified. libssc's exact formula and sign convention are not visible in the binary; check with the four-direction test. |
| Proximity | MN78911, FAR = 5.0, NEAR = 0; calibration in registry (offset 296, 3 cm threshold 797) applied in the SLPI | FAR works | Thresholds and calibration live in the SLPI (registry + devinfo); no IIO `PROXIMITY_NEAR_LEVEL` needed for `ssc-proximity`. NEAR still to be tested by hand. |
| Ambient light | MN78911, 200 ms polling, 322-327 lux under the capture's lighting | 9-18 lux at other times | Calibration (scale 1477.4) is in the registry and applied by the SLPI on both. Values are only comparable under the same light: test side by side. The Android kernel also has `ssc_interactive` (`/dev/ssc_interactive`, "Does not support low light mode") which sends display state to the SLPI; with `als-type = 1` (normal, not under-display) it should not matter. |
| Rear ALS (MN29005) | present (`ambient_light_rear`) | dropped by the prune list (`kona_qrd_cct`, `kona_qrd_cct_rear`, `tcs3408`) | Real hardware. Only useful with a custom libssc/ssccli data type; low priority. docs/32 "rear colour sensor never enumerated" is wrong for this unit as far as Android is concerned. |
| SAR / barometer / hall | absent (0 SUIDs on Android) | listed as "still open" in docs/32 | **Not fitted.** Close these items. |
| Step / significant motion / pick-up / device_orient | SSC virtual sensors (Qualcomm/Oplus algorithms) | none | libssc 0.4 exposes only accel, gyro, mag, compass, light, proximity. Not needed for Phosh; possible later via a custom QMI client (data types `pedometer`, `sig_motion`, `pick_up_motion`, `device_orient`). |
| Start-up time | SLPI out of reset at 5.99 s uptime; daemon already waiting (started 4.29 s); registry being read at 6.2 s; HAL has all SUIDs at ~9.4 s: **about 3.4 s** | 47-56 s after hexagonrpcd starts (pruned), 109-118 s (all configs) | 15x slower; very likely explained by section 3 (the registry thinks every config changed). |

## 3. Files, order and FastRPC start-up

### Android start-up sequence (from dmesg, getprop, init rc, logcat)
1. `init.vendor.sensors.rc` `on early-boot`: `write /sys/kernel/boot_slpi/boot 1` (downstream PIL trigger), `/odm/bin/sensor_recover.sh` (only creates `/mnt/vendor/persist/sensors/registry/registry` if missing), chown of the persist sensor files to `system`, `/dev/ssc_interactive` 0664.
2. 4.29 s: `vendor.sensors` = **`/vendor/bin/sscrpcd sensorspd`** (class `early_hal`, user `system`, `BLOCK_SUSPEND`). It starts **before** the SLPI is up and waits.
3. 5.87-5.99 s: SLPI loaded (`slpi.mdt`, b02-b21 via sysfs fallback) and out of reset; 6.05 s `fastrpc_restart_notifier_cb: slpi subsystem is up`, 6.07 s rpmsg channel open; 7.08 s SSCTL QMI up. pd-mapper serves `slpir.jsn` (msm/slpi/root_pd) and `slpius.jsn` (msm/slpi/sensor_pd, instance 90).
4. 6.03 s `vendor.sensors-hal-multihal` (`android.hardware.sensors-service.oplus-multihal`): reads `/vendor/etc/sensors/hals.conf` (`sensors.ssc.so`, `sensors.oplus.so`), `/mnt/vendor/persist/sensors/sensors_settings` ("disable_wakeup_sensors"), QRTR lookup of service 400 (SNS client), queries `registry`, then ~50 SUID lookups by data type (list in section 1), reads and appends `/mnt/vendor/persist/sensors/sensors_list.txt`, reads `/proc/oplusVersion/prjName` (= `2169A`), `engVersion`, `/sys/kernel/oplus_display/fp_state`.
5. 6.17-8.05 s (15:58:48.99-50.87): sscrpcd 769 reads registry files `/mnt/vendor/persist/sensors/registry/registry/sns_gyro_cal_table_s0*`, `sns_gyro_cal_persist_s0*`, `sns_mag_fusion.bias` (the only ones logged, because they were written at runtime and are `unlabeled`; the rest of the registry is labeled and not logged).
6. ~9.2-9.4 s: HAL receives `registry` SUID (51.1), SUIDs (52.1-52.2), attributes (53.3). Sensor service ready.
7. Runtime: 15:59:16 (screen off) sscrpcd logs `Successfully opened file /mnt/vendor/persist/sensors/registry/registry/../temp.json` twice: the SLPI writes calibration back into the registry (gyro temperature tables, mag fusion bias) on Android too.
- `vendor.lowi` = `/vendor/bin/sscrpcd` (no argument; the traced one): opens `/dev/adsprpc-smd-secure`, FastRPC INIT (ioctl 0x52/6), and only asks for `lowi/lowi_lp.conf` in `./lowi`, `/vendor/lib/rfsa/adsp/sdsp`, `/vendor/lib/rfsa/adsp`, `/vendor/lib/rfsa/dsp/sdsp`, `/vendor/lib/rfsa/dsp`, `/vendor/dsp/sdsp`, `/vendor/dsp` (all ENOENT). This is the SDSP root-PD listener for Wi-Fi location (LOWI). **Not needed for sensors.**
- `vendor.sensors.qti` (`sensors.qti`): diag logging client only (`/dev/diag`, `/data/vendor/sensors/file1`, `sns_diag_flush`). Not needed. `sensorscalibrate` HAL, `vendor.oplusSensor`, `oplus_sensor_fb`: not needed.
- `adsprpcd` / `adsprpcd audiopd`: ADSP, audio only (`custom_*_ecns*.so` searches). Unrelated to sensors.
- Platform identity read by the stack (from gnss/loc traces): `/sys/devices/soc0/hw_platform` = `MTP`, `soc_id` = `356`; DT `qcom,board-id = <0x10008 0>` (MTP, version 1.0 = 65536, subtype 0 = "Unknown"), `qcom,msm-id = <0x164 0x20001>` (356, rev 2.1). **Mainline's served socinfo files match exactly.**

### Key difference found: the registry's per-config timestamps and version

The registry entry `sns_reg_config` (in `third_party/sensors/registry/registry/sns_reg_config`) stores, for every config JSON, the path it was parsed from and its **mtime**:
- 84 keys `/vendor/etc/sensors/config/<name>.json` and 7 keys `/odm/etc/sensor/config/<name>.json`, all with value **1230768000** (= 2009-01-01 00:00:00 UTC, the fixed timestamp of files in Android images).

The SLPI registry compares these with the files it is served; a mismatch means "config changed: re-parse it and rewrite the registry". On Android the vendor/odm files keep mtime 1230768000, so nothing is re-parsed and SSC is up in ~3 s. On mainline:
- the builder writes the configs with `put()` (build-time mtime); the stock extracts themselves have mtime 1728900831 (Oct 2024); the release `super.img` path uses `fsck.erofs --extract --no-preserve` (`tools/build-super-img.py` line 45), which also drops the 2009 mtime;
- all 91 files sit in **one** directory that is reached both as the vendor config path and through the `/odm/etc/sensor/config` symlink, so the DSP also sees 84 "new" `/odm/...` files and 7 "new" `/vendor/...` files that are not in the registry;
- `sns_reg.conf` is served from the stock A13 vendor: **`version=9`**, while the registry the owner extracted has **`sns_reg_version` = `version=10`** (and Lineage's vendor `sns_reg_config` is `version=10`). A version mismatch is the other trigger for a full rebuild.
- the rebuild then has to write `/mnt/vendor/persist/sensors/registry/registry/../temp.json` and `sns_reg_version` (the `output=` path of `sns_reg_config`), which hexagonrpcd does not map: these are the "thousands of failed DSP writes" in docs/32. The rebuild never completes, so it repeats on every boot.

This matches the mainline timeline exactly (27-35 s registry phase with ~6000 opens, then every JSON re-parsed one by one, stalls on absent chips). It is a strong hypothesis, not yet proven: hexagonrpcd implements `fstat` (string present), but whether it passes `st_mtime` to the DSP unchanged needs a source check or a test.

### hexagonrpcd recipe vs Android
| | Android | Mainline |
|---|---|---|
| daemon | `sscrpcd sensorspd`, started before the SLPI, waits | `hexagonrpcd -f /dev/fastrpc-sdsp -d sdsp -s -R /usr/share/qcom/sm8250/realme/bitra` started after the SLPI is up (`/dev/fastrpc-sdsp` only exists then) |
| root-PD listener | `sscrpcd` (LOWI only) | none (not needed) |
| sns_reg config | `/vendor/etc/sensors/sns_reg_config`, version=10 | served `sensors/sns_reg.conf` from stock A13, **version=9** |
| configs | `/vendor/etc/sensors/config` (84) + `/odm/etc/sensor/config` (7), separate, mtime 2009-01-01 | one merged dir (91, or 45 pruned) behind both paths, new mtimes |
| registry | `/mnt/vendor/persist/sensors/registry/registry` (read + written at runtime) + `sns_reg_version` | served `sensors/registry/registry`, copied from persist at first boot; DSP writes to the literal `/mnt/vendor/persist/...` path fail |
| socinfo | real sysfs (MTP, 356, 2.1, 65536, Unknown, 0) | served files with the same values |
| SMEM 130 | downstream `oplus_devinfo` | `oplus-sensor-devinfo` (same values) |

## 4. Orientation data in the vendor configs

- Every `.orient` entry in the configs that can apply (MTP/QRD, soc 356) is the identity `+x +y +z` (`kona_qrd_icm4x6xx`, `kona_qrd_mmc5603nj`, `kona_qrd_ak991x_0` MTP, `kona_qrd_lsm6ds3c`, ...); only HDK `ak991x` (-x -y +z) and `bmi160` (+x -y -z) differ, neither fitted. The registry copies (`icm4x6xa_0_platform.orient`, `mmc5603x_0_platform.orient`) are identity, and `.placement` is all zeros (so libssc's "firmware mount matrix" falls back to identity).
- The real axis remapping comes **only** from the SMEM inventory: accel/gyro `sensor-direction = 3`, magnetometer `sensor-direction = 5`, applied inside the SLPI. Both mainline and Android use the same values, so the SSC output is in the Android device frame on both systems (confirmed for the accelerometer: Lineage flat (0.18, -0.05, 9.76), mainline flat Z +9.72).
- Mainline udev (`81-bitra-iio-sensor-proxy.rules`): `ACCEL_MOUNT_MATRIX="-1, 0, 0; 0, -1, 0; 0, 0, 1"` on `fastrpc-sdsp`. Consistent with the Android-frame input; owner-verified for portrait/landscape. Keep.
- Magnetometer/compass: no orientation knob exists in iio-sensor-proxy 3.9 for `ssc-compass`; if the heading is wrong it has to be fixed in libssc (or by a different `sensor-direction` for the magnetometer only, which would also change the raw mag frame; not recommended before a test).
- Soft-iron matrices: `soft-mag-parameter` (MMC5603: 0.9998/0.0002/-0.0104 ...; signs in every second cell) are passed through SMEM identically on both systems.

## 5. Prioritized list for mainline

1. **Make the registry match the served configs (start-up time; also stops the failed writes).** Test on a RAM-booted image, one change at a time, with `tools/sensor-timeline.sh`:
   a. serve an `sns_reg.conf` with `version=10` (Lineage's vendor file, or edit the A13 one; it must equal `sns_reg_version` in the served registry);
   b. set the mtime of every served config to 1230768000 (`os.utime(path, (1230768000, 1230768000))` in `build_alpine_rootfs.py` and `tools/build-super-img.py`; `mke2fs -d` keeps the tree's mtimes);
   c. serve vendor and odm configs from **two** directories (the 84 vendor files at the path the DSP asks for as `/vendor/etc/sensors/config`, the 7 odm files at `/odm/etc/sensor/config`), as on Android, and serve **all** of them (pruning changes the file set the registry recorded; once nothing is re-parsed the prune list should not be needed);
   d. check in the hexagonrpcd source that `apps_std_stat`/`fstat` returns `st_mtime`.
   Expected: sensors ~5 s after the daemon attaches instead of ~50 s. That makes the `bitra-sensors` Phosh-restart workaround unnecessary.
2. **Registry write-back.** Android writes calibration into the registry at runtime (`temp.json`, gyro temperature tables, `sns_mag_fusion.bias`). Map the literal `/mnt/vendor/persist/sensors/registry/registry` path (or change `output=` in the served `sns_reg.conf` to the path hexagonrpcd maps) and keep it writable by `fastrpc`; otherwise gyro/mag calibration resets every boot. Never write the real persist partition.
3. **Magnetometer / compass check (side by side, same spot, away from the Mac):** Lineage: a sensor app logging `mmc5603x Magnetometer` and `-Uncalibrated` (gives the bias) plus Android's compass azimuth; mainline: `ssccli --sensor magnetometer` and `--sensor compass`, with the top pointed N, E, S, W. Decide from that whether libssc needs the `mag_cal` bias or a sign/axis fix. 135 uT total suggests a bias problem or interference.
4. **Proximity NEAR and ALS** side by side: cover the top bezel (expect NEAR on both); same lamp/same position for lux (Lineage reported ~325 lux under the capture lighting).
5. **Gyro sign check** with `ssccli --sensor gyroscope` (rotate about each axis; should match Lineage's Android-frame signs).
6. Update docs: remove SAR, barometer and hall from "still open" (not fitted); rear ALS exists (MN29005, `ambient_light_rear`) but needs libssc work (low priority); log the registry-mtime/version finding in docs/32 and, if it is a hexagonrpcd behaviour, upstream there (not a kernel fix, so not docs/24).
7. Optional later: step counter / significant motion / pick-up via a QMI client for the SSC data types `pedometer`, `sig_motion`, `pick_up_motion`.

## 6. What cannot be determined from this data

- Range, resolution, power (mA) and minDelay per sensor: A16's `dumpsys sensorservice` does not print them. To collect: a small app or `dumpsys sensorservice --proto` (if it contains them), or the attribute replies of the HAL with a larger strace `-s` (they were truncated at 200 bytes).
- What the sensors daemon (`sscrpcd sensorspd`) read and in what order: it was not straced (the trace file is the LOWI instance). Re-capture with `vendor.sensors` wrapped in strace (`-f -tt -s 4096`), which would also show whether the DSP stats the config files.
- Whether hexagonrpcd forwards the real mtime (needs its source).
- Whether the 9-vs-10 version mismatch alone triggers a full rebuild (test 1a separately from 1b).
- Magnetometer, gyroscope, step and motion sensors: no events in the capture, so their Android-side values are unknown.
- libssc's compass formula (only `atan2` is visible in the binary).
- Whether `ssc_interactive` (display state to the SLPI) changes ALS readings on this panel.
