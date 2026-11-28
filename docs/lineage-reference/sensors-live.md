# Sensors: live capture on the LineageOS A16 debug build (2026-11-28)

Companion to `sensors.md` (static). Method: a small Java dumper run through `app_process` as root registers every sensor in the
Android sensor list and logs events (first 5 and every 20th event of continuous sensors, all events of on-change/trigger sensors)
for 280 s while the owner moved the phone through a scripted set of poses; the phone's own timing deviated from the script, so
conclusions below come from the data, not from the schedule. Raw logs stay on the workstation. Stock Android stack (SLPI +
Qualcomm HAL + oplus multi-hal); nothing here is tested on mainline.

## Every sensor works on stock, including the ones that had no events in the earlier capture
| sensor (Android name) | what it is | observed |
|---|---|---|
| icm4x6xa accelerometer | TDK ICM-4x6xx | ~50 Hz requested 50 Hz; range 156.99 m/s2 (+-16 g), resolution 0.00479; z = +9.7..9.8 face up, -9.8 face down; x = +10 in one landscape, -10 in the other; y = +9 upright portrait |
| icm4x6xa gyroscope | same chip | 0.0004..0.002 rad/s at rest, peaks 7.7 rad/s; range 34.9 rad/s; a bias is applied (uncalibrated variant carries -0.01 bias on x) |
| mmc5603x magnetometer | Memsic MMC5603 | 50 Hz; range 3000 uT, resolution 0.0976; **the 270 uT in the first run was a disturbance, see the redo section** (about 227, 71, -137 uT: strongly offset, the stock hard-iron bias is large: x about -190..-14, y 86..151, z -173..-114 in the uncalibrated stream); accuracy field moves 0..3 as the HAL calibrates, so mainline needs its own calibration |
| mn78911 ambient light (front) | oplus, on-change | 5 Hz stream: indoor 38..40 lux, 18..21 with a hand shading, 0 covered, up to 19153 under a lamp; range 65535, resolution 0.1 |
| mn78911 proximity | on-change, wakeup | values only 0.0 (NEAR) and 5.0 (FAR); 39 transitions in the run, covers and walking pocket-style swings both trigger; the matching "Infrared_Proximity" sensor delivers value + raw: far = 60..160, near = 1555..17670, so the NEAR threshold sits between about 160 and 1500 raw counts |
| mn29005 rear ambient light | eminent, vendor type `qti.sensor.light_rear` (33171055) | 2 channels per event: about 21 and 102 uncovered, 0 and 0 covered; this is a rear-facing (camera-side) light/IR sensor and is not in the sensor list of mainline's current files |
| pedometer step counter / detector | oplus | counter reached 121 steps for the 25-step walk plus other movement (the owner shook and carried it), so it also counts non-walking motion; detector fires one event per step |
| stationary_detect, motion_detect, significant_motion (sns_smd), pick_up_motion, glance gesture (amd_oplus) | Qualcomm/oplus virtual triggers | all five fired once each (stationary 5.9 s, glance 39.9 s with value 2, motion 63.9 s, significant motion 102.8 s, pick-up 104.5 s): they run in the SLPI, no host logic needed |
| device_orient | oplus virtual | 0 upright portrait, 1 one landscape (accel x = +10), 2 upside-down (accel y = -9), 3 the other landscape (accel x = -10), 4 flat. Matches Android's rotation codes: the HAL already presents accelerometer data in Android's standard device frame (x right, y up, z out of the screen) |
| gravity, linear acceleration, rotation vector, game rotation vector, geomagnetic rotation vector | Qualcomm SSC fusion | all stream at 50-100 Hz; run on the SLPI |
| oplus-specific: lux_aod, oca_detect, oplus_activity_recognition, sensor_logger, context_aware, elevator_detect, cmc_oplus, pedometer_minute | oplus virtual sensors | 6 to 14 events each; vendor-only, not needed |
| UDFPS sensor | LineageOS virtual (the phone has an in-display fingerprint) | no events |

## What it means for mainline
1. The SLPI and the SSC firmware deliver all of this on stock; our libssc path should too once the registry/FastRPC problem in `sensors.md` section 3 is fixed. The sensor set to expect in `libssc`/iio-sensor-proxy: accelerometer, gyroscope, magnetometer, front ALS, proximity, plus step/motion triggers (not consumed by iio-sensor-proxy today).
2. Axes: Android's frame is x right, y up, z out of the screen (flat face-up = +9.8 on z). Mainline `ACCEL_MOUNT_MATRIX` must make iio-sensor-proxy report the same signs; compare the raw libssc values for the same poses (face up, portrait, landscape with x = +10 meaning the orientation code 1) to confirm the matrix.
3. Magnetometer: expect an offset of several hundred uT in raw data; use a hard-iron correction (or the stock bias above as a starting guess) for any compass.
4. Proximity: NEAR/FAR threshold lives in the SSC proximity config; mainline will report whatever the SSC driver reports (stock = binary).
5. Rear ALS (mn29005) is an additional sensor: check whether the SSC reports it under the same registry without extra work.
6. Quality control: the stock numbers above are the reference for the next mainline sensor run (same phone, same poses).

## Redo captures (same day, 2 more runs): corrections and additions
The first run's 270 uT magnetometer reading and the loose gyro/rear-light data were redone. Run 2 (poses, gyro) was usable up to the 90-degree turns; run 3 covered the magnetometer and the rear light sensor. Pedometer, proximity thresholds and front ALS stay as in the table above (owner decision: not repeated).

### Gyroscope axes (run 2)
Integrating the gyro through poses whose rotation is known from the accelerometer: tipping the top edge towards the user from flat gives gyro x = +76 degrees (matches the gravity-derived axis +x), turning portrait to the landscape with accel x = +9.5 gives gyro z = +91 degrees (matches +z), the following 180-degree turn gives z = -179. So the stock frame is right-handed and shared with the accelerometer: +x right edge, +y top edge, +z out of the screen, positive rotation counter-clockwise as seen from the front for z. Accel x = +9.5 (right edge up) is the landscape with the top edge pointing left, device_orient 1. The y axis sign was not isolated cleanly (the flips that rotate about y were contaminated by other motion), but it is consistent where defined.

### Magnetometer (run 3)
- In the hand (portrait, not near anything, t = 80..120 s): calibrated field |B| = 53..55 uT and the angle between B and the gravity vector stays at 125..128 degrees (sd 1..4 degrees) over many different orientations. That is a constant dip angle (inclination about 35 degrees, matches the latitude) and proves the magnetometer axes have the same handedness and frame as the accelerometer.
- On the table the same phone read 63 uT (dip 38 degrees) at one spot and 94 uT (dip 23 degrees) at another, while flat and static: something under or near the table disturbs the field by tens of uT. The first run's 270 uT was this kind of disturbance or an uncalibrated sample. Use only the in-hand windows as reference.
- The uncalibrated stream carries a stable hard-iron bias of about (-41, +97, -123) uT (drift about 3 uT over the run). That is the offset the stock HAL removes and a good first guess for a mainline calibration (in Android's device frame).
- Accuracy flag: 3 in clean periods, drops to 0..2 during fast rotation and disturbance, as expected.
- Verdict: good enough as a reference for axes and expected raw magnitude (field 53..55 uT after a bias of about 140 uT), not for an absolute field strength at the owner's table.

### Rear light sensor mn29005 (run 3)
16 values per event, only the first two are non-zero. Face-down on the table (back to the table): 0, 0. Covered by hand: 0, 0. Room light with the back towards the room: about 8..25 and 33..118. Close lamp: 2761 / 12846, then 1125 / 5178 and 494 / 2249 as the lamp moved. Maximum seen: 3965 and 18444. The second value is about 4.7 times the first in steady states (median 4.69), so channel 0 is probably lux and channel 1 a raw count (inference). The front ALS (mn78911) reads 0..55 in the same run because it faces the user, not the light: the rear sensor is the brighter-scene sensor.
