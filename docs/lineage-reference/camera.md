# bitra (Realme GT Neo 2, SM8250) camera hardware: static analysis for mainline bring-up

Status: STATIC analysis only (no phone access). Sources: survey from the LineageOS A16 debug build (stock CamX/CHI vendor
stack) in `.../scratchpad/survey/` (stock.dts, dmesg/logcat, dumpsys_camera, strace of the camera provider,
dbg_clk/dbg_regulator, interrupts, v4l), plus the kernel fork `android/roms/mainline/linux` (7.2-based) and
`port/configs/bitra_defconfig`. Anything marked **(unknown)** cannot be determined from this data; see section 6.

Legend for where a fact comes from: [DT] stock device tree, [dmesg] kernel probe log, [md] dumpsys static metadata,
[strace] camera-provider strace, [clk]/[reg] debugfs clock/regulator dump.

---

## 1. Inventory

### 1.1 Logical camera ids (Android) to physical modules

| Android id | Role | Sensor (chip id read at probe) | Module / tuning loaded [strace] | Exposed raw (binned) | Native | Lens [md] |
|---|---|---|---|---|---|---|
| 0 | rear main (AF) | **Samsung S5KGW1** (ISOCELL GW1, 64 MP Tetracell/QCFA), id **0x0971** | `com.qti.sensormodule.qtech_s5kgw1.bin`, `com.qti.tuned.sm8250_qtech_s5kgw1.bin`, `com.qti.sensor.s5kgw1.so` | 4608x3456 RAW10, GBRG | 9280x6944 (qcfa_dimension), 0.8 um (7.37x5.53 mm) | f=5.58 mm, f/1.8, min focus 10 dpt (10 cm), no OIS |
| 1 | front | **Sony IMX471** (16 MP), id **0x0471** | `truly_imx471_2169A` module/tuning, `com.qti.sensor.imx471.so` | 2304x1728 RAW10, BGGR | 4608x3456 (4656x3496 per mainline driver), 1.0 um | f=3.54 mm, f/2.5, fixed focus |
| 2 | rear ultra-wide | **SK hynix Hi-846** (8 MP), id **0x4608** | `truly_hi846` module/tuning, `com.qti.sensor.hi846.so` | 3264x2448 RAW10, GBRG | 3264x2448, 1.12 um | f=1.66 mm, f/2.3, fixed focus |
| 3 | rear macro | **OmniVision OV02B10** (2 MP), id **0x002b** | `shine_ov02b` module/tuning, `com.qti.sensor.ov02b.so` | 1600x1200 RAW10, RGGB | 1600x1200, 1.75 um | f=1.77 mm, f/2.4, fixed focus |
| 4 | logical multi-camera (SAT zoom: physical ids 2 + 0) | n/a | CHI SAT node | - | - | - |

All four have whiteLevel 1023, black level 64/64/64/64 (10-bit), hardware level FULL/3, RAW capability. Rear modules
report `flash.info.available = TRUE`. `lens.info.availableOpticalStabilization = [0]` everywhere, no `qcom,cam-ois` node
in DT, and the HAL's `faccessat(persist/camera/ois_SN.bin)` returns ENOENT: **there is no OIS**. No ToF/laser AF: the
only ToF trace is an unreferenced `vdd_tof` fixed regulator (3.6 V, PM8009 GPIO) in DT; no laser/ToF driver node.

Sensor modes advertised by the vendor (`org.quic.camera2.sensormode.info.SensorModeTable`, triples w,h,fps):
- GW1: 9280x6944@10 (full QCFA, needs remosaic), 4608x3456@30, 4608x2592@30, 4608x2592@60, 4608x3456@24, 2304x1296@120, 2304x1296@240, 1280x720@480, 2304x1728@30
- IMX471: 4608x3456@30, 2304x1728@30, 2304x1728@60, 1920x1080@120
- Hi846: 3264x2448@30, 4x 3264x1840@30, 2x 2304x1728@24
- OV02B10: 1600x1200@30

Other metadata worth keeping (from [md]): exposure ranges GW1 64.5 us-32.8 s, IMX471 71 us-0.48 s, Hi846 99 us-0.535 s,
OV02B up to 1.77 s; ISO 100-3200 (GW1), 100-1600 (IMX471, Hi846), 100-1500 (OV02B); `colorTransform1/2`,
`forwardMatrix1/2`, `calibrationTransform1/2` for D65 (illuminant1) and Standard A (illuminant2, code 17) per sensor;
lens intrinsics fx=fy 3487.5 (GW1), 1770 (IMX471), 1482.1 (Hi846), 1011.4 (OV02B); Android sensor orientation 90 for all
rear sensors and 270 for the front.

### 1.2 Per-sensor wiring (stock DT + probe log)

The stock driver picks the CCI controller with `cci-device` (default 0) and the bus with `cci-master`, independent of
which `qcom,cci@...` node the sensor node sits under. CamX prints 8-bit slave addresses; 7-bit given below.

| | GW1 (main) | Hi-846 (UW) | IMX471 (front) | OV02B10 (macro) |
|---|---|---|---|---|
| DT slot (`cell-index`) | cam-sensor0 | cam-sensor1 | cam-sensor2 | cam-sensor3 |
| CCI controller / master | CCI0 (`ac4f000`) / M0 | CCI0 / M1 | **CCI0 / M1** (`cci-device=<0>`, `cci-master=<1>`; node sits under CCI1, verify) | CCI1 (`ac50000`) / M0 |
| CCI pins | gpio101 SDA, gpio102 SCL | gpio103/104 | gpio103/104 | gpio105/106 |
| Mainline bus label | `&cci0_i2c0` | `&cci0_i2c1` | `&cci0_i2c1` | `&cci1_i2c0` |
| Slave addr [dmesg] 8-bit / **7-bit** | 0x5a / **0x2d** | 0x44 / **0x22** | 0x20 / **0x10** | 0x7a / **0x3d** |
| CSIPHY (`csiphy-sd-index`) | **2** | **0** | **4** | **3** |
| MCLK | MCLK0, gpio94 (`cam_mclk`), 19.2 MHz | MCLK1, gpio95, 19.2 MHz | MCLK2, gpio96, 19.2 MHz | MCLK3, gpio97, **24 MHz observed** ([clk]: `cam_cc_mclk3_clk` 24000000; DT default 19.2 MHz, the module bin overrides) |
| Reset GPIO (active low) | **gpio90** (CAM_RESET0) | **gpio78** (CAM_RESET1) | **gpio76** (CAM_RESET2) | **gpio130** (CAM_RESET5) |
| IOVDD (cam_vio) | L15A 1.8 V (pm8150_l15, RPMh) | L15A 1.8 V | L15A 1.8 V | L15A 1.8 V |
| AVDD (cam_vana) | **PM8008 L3** 2.8 V | **PM8008 L4** 2.8 V | **PM8008 L6** 2.9 V | **PM8008 L4** 2.8 V (shared with Hi846) |
| DVDD (cam_vdig) | **PM8008 L2** 1.05 V | **L3C** (pm8150l_l3) 1.2 V | **PM8008 L1** 1.1 V | none (internal LDO) |
| VAF | **L9C** (pm8150l_l9) 2.8 V | - | - | - |
| AF actuator | `qcom,actuator0` on CCI0 M0, VAF L9C, no GPIO; **IC model and address (unknown)** (in the module bin) | none | none | none |
| EEPROM [strace] | `eeprom0`, Puya **P24C128E** (16 KiB), 6537 B used | `eeprom1`, **P24P128ED4H** (16 KiB), 16383 B read | `eeprom2`, Puya **P24C64E** (8 KiB), 8192 B read | `eeprom4`, Giantec **GT24P64** (8 KiB), 7955 B read |
| EEPROM addr | (unknown) (same bus as sensor) | (unknown) | (unknown) | (unknown) |
| Flash | `camera-flash0` | `camera-flash1` (shared LED) | `camera-flash2` node exists, but the front has no flash | `camera-flash3` |
| Lanes / PHY type / link rate | **(unknown)**, see 1.4 | (unknown) | 4-lane D-PHY expected (mainline driver, same as OnePlus 8 Pro IMX471) | (unknown), very likely 1 lane |

Pinctrl from stock: MCLK pins `function = "cam_mclk"`, drive 6 mA, bias-disable (suspend: pull-down); reset pins
`function = "gpio"`, drive 2 mA (suspend: output-low, pull-down); CCI pins `function = "cci_i2c"`, drive 2 mA,
bias-disable (stock relies on external pull-ups; no pull-up regulator is listed for CCI).

Unused fifth slot in the stock DT: `qcom,eeprom3` + `qcom,actuator2` on CCI1 M0 with MCLK4 (gpio98), reset gpio92,
CSIPHY1, AVDD PM8008 L7 2.8 V, DVDD PM8008 L2, VAF L5C 2.8 V. It is never probed (no dmesg line, no HAL access) and no
cam-sensor node refers to it: a module position used by another SKU of the platform, not populated on this phone.
Likewise `camera_dvig0_ldo` (fixed 1.1 V, gpio125 "cam_sensor_vana1") is not referenced by any camera node.

### 1.3 Power: PM8008 camera PMIC

All sensor AVDDs and two DVDDs come from a **PM8008** on QUP **i2c2** (`i2c@988000`, gpio115 SDA / gpio116 SCL,
400 kHz in stock). Stock nodes: `qcom,pm8008@8` (chip/interrupt/GPIO block) and `qcom,pm8008@9` (regulators).
- interrupt: tlmm **gpio63**, edge rising (stock `interrupts = <63 1>`), pin input, bias-disable
- reset/enable: tlmm **gpio112** (stock pinctrl `pm8008_active`: output-high, pull-up, 2 mA) -> `reset-gpios = <&tlmm 112 GPIO_ACTIVE_LOW>`
- supplies: `vdd_l1_l2` = S8C (pm8150l_s8, 1.2-1.4 V; mainline `vreg_s8c_1p3`), `vdd_l3_l4` / `vdd_l6` / `vdd_l7` = BOB (`vreg_bob`), `vdd_l5` = S5A (`vreg_s5a_1p9`)
- PM8008 GPIO1 is configured as output `func1` in the stock regulator node pinctrl (purpose unknown)
- The same bus also carries the Pixelworks Iris5 (0x26), which mainline bypasses.

Stock regulator ranges (DT) and current settings ([reg], camera closed):
| LDO | DT range | consumer |
|---|---|---|
| L1 | 1.05-1.10 V | IMX471 DVDD (1.1 V) |
| L2 | 0.95-1.05 V | GW1 DVDD (1.05 V) (+ unused slot) |
| L3 | 2.70-2.80 V | GW1 AVDD (2.8 V) |
| L4 | 1.80-2.90 V | Hi846 + OV02B AVDD (2.8 V) |
| L5 | 1.80 V fixed | no camera consumer found |
| L6 | 1.50-2.90 V | IMX471 AVDD (2.9 V) |
| L7 | 1.50-2.90 V | unused slot AVDD (2.8 V) |

RPMh rails: L15A 1.8 V (all IOVDD), L3C 0.8-1.2 V (Hi846 DVDD at 1.2 V), L9C 2.70-2.96 V (main VCM 2.8 V), L5C
1.8-2.8 V (unused slot VCM). CSIPHY: `mipi-csi-vdd` = L9A 1.2 V (+ refgen), equal to mainline `vdda-pll` (L9A);
`vdda-phy` L5A 0.88 V as in mainline.

**Conflict with the current mainline tree:** `sm8250-oneplus-common.dtsi` pins `vreg_l3c_0p8` to 0.8 V fixed. The Hi846 needs
L3C at 1.2 V, so bitra must override L3C's range (check that nothing else on bitra uses L3C at 0.8 V; stock DT shows
only the Hi846 as an L3C consumer, range 0.8-1.2 V). The common dtsi also enables the PM8009 RPMh rails (`vreg_*f`),
which on bitra carry no camera load; do not copy OnePlus camera supplies (`vreg_l7f_1p8` etc.).

### 1.4 What is not in the data: lanes, PHY type, link frequency, actuator, EEPROM addresses

CamX keeps the lane assignment, PHY type (D-PHY vs C-PHY), MIPI rate, power sequence, I2C frequency mode, register
tables, actuator IC/address and EEPROM slave address/memory map in the compiled module XML
`/odm/lib64/camera/com.qti.sensormodule.*.bin` and in `com.qti.sensor.*.so`. The survey only shows that these files were
opened, not their contents, and no camera was streamed (no CSIPHY/CSID activity in dmesg; CamX userspace logs absent).
Educated guesses (verify before use):
- GW1: 4 data lanes D-PHY, or 3-trio C-PHY (this fork's camss supports C-PHY; OnePlus 8 Pro IMX689 uses it). 4608x3456@30 RAW10 needs >= ~5 Gbit/s.
- IMX471: 4 lanes D-PHY at 748.8 / 400 MHz link (mainline driver requirement, from the OnePlus 8 Pro module).
- Hi846: 2 or 4 lanes (driver accepts both); 3264x2448@30 RAW10 needs ~2.4 Gbit/s.
- OV02B10: 1 lane (part is commonly wired 1-lane; 1600x1200@30 RAW10 ~0.6 Gbit/s).
Get the truth with `strings`/a CamX XML decoder on the module bins (read-only copy from the LineageOS install), or from
the GPL kernel side of Oplus (cam_sensor power settings come from userspace, so the kernel source alone will not say).

### 1.5 EEPROM / OTP contents

Each module has an I2C EEPROM read at every stock boot; the HAL writes dumps to persist (it truncates and rewrites them
on every boot, `O_RDWR|O_CREAT|O_TRUNC`):
- `/mnt/vendor/persist/camera/eeprom_s5kgw1_p24c128e_sunny.bin` (6537 B), `eeprom_imx471_p24c64e_truly.bin` (8192 B),
  `eeprom_hi846_p24p128ed4h.bin` (16383 B), `eeprom_ov02b_gt24p64_holitech.bin` (7955 B)
- QR/serial strings: `*_qrcode_start_OTP.txt` (17 chars), `rear_*camera_SN.bin`, `DAC_code.bin` (8 B, AF DAC data)
- derived by the HAL into `/data/vendor/camera/`: `SPCCalibration_*`, `QSCCalibration_*` (QCFA crosstalk), `PDOffsetCalibration_*`,
  `PDAFQPDCalibration_*`, `PDAFDCCCalibration_*`, `PDAF2DCalibration_*`, `AFCalibration_*`, `AFCustomCalibration_*`, `cross_talk.bin`,
  `sony_imx471_dpc_tbl.bin` (IMX471 defect pixel table: 0 FD + 10 SG defects, read by the kernel `sensor_imx471_get_dpc_data`)
- dual-camera: `persist/camera/dual_calibration/stereoParams.bin`, `mtStereoParams*.bin`, `distortionParams.bin`, `/odm/etc/camera/dualcal_golden.bin`
The first bytes match the usual Qualcomm/Oplus layout: module id, date (`0x14 0x15` = 20/21), AWB golden/unit ratios,
then 17x13 LSC grids per channel, AF infinity/macro DAC (main only), PDAF tables. Note the module-bin vendor
(`qtech_s5kgw1`) and the dump file name (`..._sunny`) disagree; the file name is hard-coded, the module id byte (0x05) is
what identifies the maker.

### 1.6 Flash / torch

`qcom,qpnp-flash-led-v2` at PM8150L (SPMI SID 5) `0xd300` = mainline `&pm8150l_flash` (`qcom,pm8150l-flash-led`,
`leds-qcom-flash`). All four `qcom,camera-flash` nodes use the same hardware: flash sources `flash_0` + `flash_1`
(channels 0 and 1), torch sources `torch_0` + `torch_1`, switch `led_switch_2` (mask 0x03 = channels 0+1). So the rear
flash is driven on **two channels together** (two LEDs, or one dual-die LED; dual-tone cannot be told from DT).
Stock limits: flash_0 max 1500 mA (default 1100 mA), flash_1 max 1500 mA (default 1000 mA), flash duration 1280 ms;
torch_0/1 max 500 mA (default 300 mA); headroom 325 mV. Channel 2 (`flash_2`/`torch_2`, 750/500 mA) is enabled but not
used by any camera node. There is a `camera_flash_therm` ADC thermistor. In mainline bitra the flash node is currently
`status = "disabled"` (sm8250-realme-bitra.dts:191) and the inherited OnePlus `led-0` uses only `led-sources = <1>`.

### 1.7 SoC-side blocks in the stock DT (Spectra 480)

CCI0 `ac4f000` (SPI 460), CCI1 `ac50000` (SPI 271), CCI clock 37.5 MHz; CSIPHY0-5 `ac6a000..ac74000`; CSID0/1 + 2 lite;
IFE0/1 + 2 IFE-lite; ICP (A5, `CAMERA_ICP.elf`), BPS, IPE, JPEG enc/DMA, FD, LRME; CPAS. Mainline `sm8250.dtsi` already
describes CCI0/1, camss (CSIPHY0-5, CSID0-3, VFE0/1 + lite) and camcc; addresses and interrupts match the stock DT.

---

## 2. Mainline driver status (kernel fork, 7.2-based)

| Part | Mainline driver in the fork | Status | Missing |
|---|---|---|---|
| Sony IMX471 | `drivers/media/i2c/imx471.c` (`sony,imx471`), fork-local (commit b56ee7a86, not upstream; no binding yaml) | **DT node only**. Requires MCLK exactly 19.2 MHz (matches), 4 D-PHY lanes, link 748.8 + 400 MHz, supplies avdd/dvdd/dovdd, reset-gpios. Modes 4656x3496@30, 2328x1748@60. `CONFIG_VIDEO_IMX471=m` already in bitra_defconfig | lane count confirmation; DPC table not applied |
| SK hynix Hi-846 | `drivers/media/i2c/hi846.c` (`hynix,hi846`, upstream, Librem 5) | **Driver exists but needs work**: register/PLL tables assume **25 MHz MCLK** (driver only warns); SM8250 camcc MCLK offers 19.2/24/68.57 MHz, no 25 MHz; stock runs it at 19.2 MHz. Modes only 640x480, 1280x720, 1632x1224 (binned), no full 3264x2448. Link freqs 80/200 MHz | PLL settings for 19.2 MHz (from the vendor tables), full-res mode, `CONFIG_VIDEO_HI846` (not set) |
| Samsung S5KGW1 | none (no driver upstream or in the fork) | **New driver** | whole driver: register tables (vendor module bin/.so, or GPL MediaTek imgsensor sources of GW1 phones), gain/exposure, 2x2-binned modes; full 64 MP needs a remosaic (no HW for it in camss) |
| OV02B10 | none (fork has ov02a10/ov02c10/ov02e10, different chips) | **New driver** (small: 1600x1200 fixed-focus) | register tables (vendor or GPL MTK imgsensor `ov02b10`), 24 MHz MCLK |
| Main VCM actuator | unknown IC; fork has ak7375, dw9714, dw9719 (dw9718s/dw9719/dw9761/dw9800k), dw9768 (+gt9769), dw9807 | probably DT node if the IC is one of these | identify IC + address; `CONFIG_VIDEO_AK7375=m` is the only VCM in the defconfig |
| EEPROMs (P24C64E/P24C128E/GT24P64/P24P128) | `at24` (`atmel,24c64` / `atmel,24c128` fallbacks), `CONFIG_EEPROM_AT24=m` | **DT node only**, mark `read-only` | addresses; calibration parsing is a userspace job |
| PM8008 | `qcom,pm8008` MFD + regulator (`CONFIG_MFD_QCOM_PM8008=m`, `CONFIG_REGULATOR_QCOM_PM8008=m`) | **DT node only** (template: sm7225-fairphone-fp4.dts) | nothing |
| CCI0/1 | `i2c-qcom-cci` (`CONFIG_I2C_QCOM_CCI=m`) | enable in DT | nothing |
| camss | `qcom-camss` sm8250 (`CONFIG_VIDEO_QCOM_CAMSS=m`), C-PHY supported in this fork | enable in DT + ports | nothing for raw capture |
| Flash | `leds-qcom-flash` (`CONFIG_LEDS_QCOM_FLASH=y`, `LEDS_CLASS_FLASH=y`) | DT change: enable, `led-sources = <1 2>` | nothing |
| camcc | `CONFIG_SM_CAMCC_8250=y` | enabled by sm8250.dtsi | nothing |

---

## 3. What mainline camss can and cannot do; software path

**Can:** CSIPHY (D-PHY, and C-PHY in this fork) -> CSID (decode MIPI CSI-2, packed RAW8/10/12, YUV, test-pattern
generator) -> VFE **RDI** write masters only (the VFE 480 code programs only RDI0-2; there is no PIX path for sm8250).
Two full VFEs + two VFE-lite = up to four independent raw streams, one per CSID; IOMMU and interconnect votes are in
place. Output is MIPI-packed raw Bayer to memory (`V4L2_PIX_FMT_SGBRG10P` etc.).

**Cannot:** anything the Spectra ISP pipeline does: demosaic, black-level/LSC/BPC, 3A statistics (AEC/AWB/AF/PDAF
stats), scaling/cropping in hardware, YUV/NV12 output, HDR, BPS/IPE/ICP (firmware-driven, no upstream driver), JPEG
encoder, FD, LRME, EIS, multi-camera sync/SAT. PDAF on GW1 (and the Sony PD library use) is out of reach. The 64 MP QCFA
mode would need a software remosaic.

**Software path:** libcamera **Simple pipeline handler** recognises `qcom-camss` and uses the **Soft ISP**
(debayer, black level, simple AWB/AGC, colour correction, gamma, on CPU, with GPU debayer in recent libcamera releases).
Apps: `cam`, `qcam`, GNOME Snapshot / PipeWire (libcamera SPA) on Phosh. Each sensor needs an entry in libcamera's
`camera_sensor_properties` (unit cell size, test patterns) and a `CameraSensorHelper` (gain code model) for AGC to work
properly; check which of imx471 / hi846 / s5kgw1 / ov02b10 are present in the libcamera version shipped by Alpine
(hi846 is likely present because of the Librem 5; the others likely not). Use 2x2-binned modes (2304x1728/2328x1748,
1632x1224) for preview; full 16 MP software debayer on the CPU will be slow.

Raw capture without libcamera: `media-ctl` links `msm_csiphyN -> msm_csidM -> msm_vfeK_rdi0 -> video node`,
then `v4l2-ctl --stream-mmap` / `yavta` dumps of RAW10; enable the sensor test pattern first to validate the CSI link
independently of optics and exposure.

**Tuning/calibration reuse:**
- Reusable directly: black level 64 @10-bit, white level 1023, CCMs (`colorTransform1/2`, `forwardMatrix1/2` for D65 and
  Standard A, i.e. DNG-style matrices) per sensor from dumpsys, exposure/gain ranges, orientation, focal length, pixel
  size, lens intrinsics -> libcamera tuning YAML + sensor properties.
- Reusable with parsing work: per-unit EEPROM data (AWB unit/golden ratios, 17x13 LSC grids, AF inf/macro DAC for the
  main VCM, IMX471 DPC table). Read on mainline via `at24` (read-only) or take the dumps already in `persist/camera/`.
  Soft ISP currently has limited/no LSC support, so LSC is a later item.
- Not reusable: `com.qti.tuned.sm8250_*.bin` chromatix (proprietary binary for Spectra IFE/BPS/IPE modules and Qualcomm
  3A algorithms), CHI nodes, PDAF libraries (`pdlib*`), Oplus algorithms, ICP firmware, SAT/RTB/stereo calibration
  (only useful for a multi-camera pipeline that does not exist on mainline).

---

## 4. Draft DT (UNTESTED, derived from the stock DT; not built, not booted)

Placeholders to resolve before use are marked `TODO`. Lane counts other than IMX471 are guesses. Labels like
`vreg_l15a_1p8`, `vreg_l3c_0p8`, `vreg_l9c_2p96`, `vreg_s8c_1p3`, `vreg_s5a_1p9`, `vreg_bob`, `vreg_l5a_0p88`,
`vreg_l9a_1p2` exist in `sm8250-oneplus-common.dtsi`. Bring nodes in one at a time (section 5), not all at once.

```dts
/* ===================== UNTESTED DRAFT: bitra camera subsystem ===================== */
#include <dt-bindings/clock/qcom,camcc-sm8250.h>
#include <dt-bindings/leds/common.h>

/* Hi-846 DVDD needs L3C at 1.2 V (stock range 0.8-1.2 V); the OnePlus common tree pins it to 0.8 V. */
&vreg_l3c_0p8 {
	regulator-min-microvolt = <1200000>;
	regulator-max-microvolt = <1200000>;
};

/* Main VCM supply L9C: stock asks 2.8 V (range 2.70-2.96 V) - already allowed by the common tree */

&i2c2 {
	clock-frequency = <400000>;		/* stock qcom,clk-freq-out = 400 kHz */
	status = "okay";

	pm8008: pmic@8 {
		compatible = "qcom,pm8008";
		reg = <0x8>;

		interrupts-extended = <&tlmm 63 IRQ_TYPE_EDGE_RISING>;
		reset-gpios = <&tlmm 112 GPIO_ACTIVE_LOW>;

		vdd-l1-l2-supply = <&vreg_s8c_1p3>;
		vdd-l3-l4-supply = <&vreg_bob>;
		vdd-l5-supply = <&vreg_s5a_1p9>;
		vdd-l6-supply = <&vreg_bob>;
		vdd-l7-supply = <&vreg_bob>;

		pinctrl-names = "default";
		pinctrl-0 = <&pm8008_default>;

		gpio-controller;
		#gpio-cells = <2>;
		gpio-ranges = <&pm8008 0 0 2>;
		interrupt-controller;
		#interrupt-cells = <2>;
		#thermal-sensor-cells = <0>;

		regulators {
			vreg_cam_front_dvdd: ldo1 {	/* IMX471 DVDD */
				regulator-name = "pm8008_l1";
				regulator-min-microvolt = <1100000>;
				regulator-max-microvolt = <1100000>;
			};
			vreg_cam_main_dvdd: ldo2 {	/* GW1 DVDD */
				regulator-name = "pm8008_l2";
				regulator-min-microvolt = <1050000>;
				regulator-max-microvolt = <1050000>;
			};
			vreg_cam_main_avdd: ldo3 {	/* GW1 AVDD */
				regulator-name = "pm8008_l3";
				regulator-min-microvolt = <2800000>;
				regulator-max-microvolt = <2800000>;
			};
			vreg_cam_uw_macro_avdd: ldo4 {	/* Hi846 + OV02B10 AVDD (shared) */
				regulator-name = "pm8008_l4";
				regulator-min-microvolt = <2800000>;
				regulator-max-microvolt = <2800000>;
			};
			vreg_pm8008_l5: ldo5 {		/* no camera consumer found */
				regulator-name = "pm8008_l5";
				regulator-min-microvolt = <1800000>;
				regulator-max-microvolt = <1800000>;
			};
			vreg_cam_front_avdd: ldo6 {	/* IMX471 AVDD */
				regulator-name = "pm8008_l6";
				regulator-min-microvolt = <2900000>;
				regulator-max-microvolt = <2900000>;
			};
			vreg_pm8008_l7: ldo7 {		/* unused fifth module slot */
				regulator-name = "pm8008_l7";
				regulator-min-microvolt = <2800000>;
				regulator-max-microvolt = <2800000>;
			};
		};
	};
	/* Pixelworks Iris5 @0x26 also lives here (bypassed) */
};

&tlmm {
	pm8008_default: pm8008-default-state {
		int-pins {
			pins = "gpio63";
			function = "gpio";
			input-enable;
			bias-disable;
		};
		reset-pins {
			pins = "gpio112";
			function = "gpio";
			drive-strength = <2>;
			bias-pull-up;
		};
	};

	cam_main_default: cam-main-default-state {	/* GW1: MCLK0 + reset0 */
		mclk-pins { pins = "gpio94"; function = "cam_mclk"; drive-strength = <6>; bias-disable; };
		rst-pins  { pins = "gpio90"; function = "gpio"; drive-strength = <2>; bias-disable; };
	};
	cam_uw_default: cam-uw-default-state {		/* Hi846: MCLK1 + reset1 */
		mclk-pins { pins = "gpio95"; function = "cam_mclk"; drive-strength = <6>; bias-disable; };
		rst-pins  { pins = "gpio78"; function = "gpio"; drive-strength = <2>; bias-disable; };
	};
	cam_front_default: cam-front-default-state {	/* IMX471: MCLK2 + reset2 */
		mclk-pins { pins = "gpio96"; function = "cam_mclk"; drive-strength = <6>; bias-disable; };
		rst-pins  { pins = "gpio76"; function = "gpio"; drive-strength = <2>; bias-disable; };
	};
	cam_macro_default: cam-macro-default-state {	/* OV02B10: MCLK3 + reset5 */
		mclk-pins { pins = "gpio97"; function = "cam_mclk"; drive-strength = <6>; bias-disable; };
		rst-pins  { pins = "gpio130"; function = "gpio"; drive-strength = <2>; bias-disable; };
	};
};

&camss {
	vdda-phy-supply = <&vreg_l5a_0p88>;
	vdda-pll-supply = <&vreg_l9a_1p2>;	/* stock mipi-csi-vdd = L9A 1.2 V */
	status = "okay";

	ports {
		port@0 {			/* CSIPHY0: Hi-846 ultra-wide */
			camss_in_uw: endpoint {
				remote-endpoint = <&hi846_out>;
				clock-lanes = <7>;
				data-lanes = <0 1 2 3>;		/* TODO: 2 or 4 lanes */
			};
		};
		port@2 {			/* CSIPHY2: S5KGW1 main */
			camss_in_main: endpoint {
				remote-endpoint = <&gw1_out>;
				clock-lanes = <7>;
				data-lanes = <0 1 2 3>;		/* TODO: D-PHY 4 lanes or C-PHY (bus-type = <1>, data-lanes = <0 1 2>) */
			};
		};
		port@3 {			/* CSIPHY3: OV02B10 macro */
			camss_in_macro: endpoint {
				remote-endpoint = <&ov02b10_out>;
				clock-lanes = <7>;
				data-lanes = <0>;		/* TODO: likely 1 lane */
			};
		};
		port@4 {			/* CSIPHY4: IMX471 front */
			camss_in_front: endpoint {
				remote-endpoint = <&imx471_out>;
				clock-lanes = <7>;
				data-lanes = <0 1 2 3>;
			};
		};
	};
};

&cci0 {
	status = "okay";
};

&cci0_i2c0 {				/* CCI0 master 0: main camera */
	/* TODO main VCM: IC + address unknown (module bin). VAF = L9C 2.8 V, IOVDD L15A. Example shape:
	lens_main: lens@c {
		compatible = "TODO";
		reg = <0x0c>;
		vdd-supply = <&vreg_l9c_2p96>;
		vio-supply = <&vreg_l15a_1p8>;
	};
	*/
	/* TODO EEPROM (P24C128E, 16 KiB): address unknown
	eeprom@50 { compatible = "puya,p24c128e", "atmel,24c128"; reg = <0x50>; read-only; vcc-supply = <&vreg_l15a_1p8>; };
	*/

	main_cam: camera@2d {
		compatible = "samsung,s5kgw1";		/* TODO: driver does not exist yet */
		reg = <0x2d>;
		clocks = <&camcc CAM_CC_MCLK0_CLK>;
		assigned-clocks = <&camcc CAM_CC_MCLK0_CLK>;
		assigned-clock-rates = <19200000>;
		reset-gpios = <&tlmm 90 GPIO_ACTIVE_LOW>;
		vio-supply = <&vreg_l15a_1p8>;
		vana-supply = <&vreg_cam_main_avdd>;
		vdig-supply = <&vreg_cam_main_dvdd>;
		pinctrl-names = "default";
		pinctrl-0 = <&cam_main_default>;
		orientation = <1>;
		rotation = <270>;			/* Android orientation 90 */
		/* lens-focus = <&lens_main>; */

		port {
			gw1_out: endpoint {
				remote-endpoint = <&camss_in_main>;
				data-lanes = <1 2 3 4>;		/* TODO */
				link-frequencies = /bits/ 64 <0>;	/* TODO from vendor tables */
			};
		};
	};
};

&cci0_i2c1 {				/* CCI0 master 1: ultra-wide + front (per stock cci-device/cci-master; verify) */
	front_cam: camera@10 {
		compatible = "sony,imx471";
		reg = <0x10>;
		clocks = <&camcc CAM_CC_MCLK2_CLK>;
		assigned-clocks = <&camcc CAM_CC_MCLK2_CLK>;
		assigned-clock-rates = <19200000>;
		reset-gpios = <&tlmm 76 GPIO_ACTIVE_LOW>;
		avdd-supply = <&vreg_cam_front_avdd>;	/* PM8008 L6 2.9 V */
		dvdd-supply = <&vreg_cam_front_dvdd>;	/* PM8008 L1 1.1 V */
		dovdd-supply = <&vreg_l15a_1p8>;
		pinctrl-names = "default";
		pinctrl-0 = <&cam_front_default>;
		orientation = <0>;
		rotation = <90>;			/* Android orientation 270 */

		port {
			imx471_out: endpoint {
				remote-endpoint = <&camss_in_front>;
				data-lanes = <1 2 3 4>;
				link-frequencies = /bits/ 64 <748800000 400000000>;
			};
		};
	};

	uw_cam: camera@22 {
		compatible = "hynix,hi846";
		reg = <0x22>;
		clocks = <&camcc CAM_CC_MCLK1_CLK>;
		assigned-clocks = <&camcc CAM_CC_MCLK1_CLK>;
		assigned-clock-rates = <19200000>;	/* driver tables assume 25 MHz: TODO */
		reset-gpios = <&tlmm 78 GPIO_ACTIVE_LOW>;
		vddio-supply = <&vreg_l15a_1p8>;
		vdda-supply = <&vreg_cam_uw_macro_avdd>;	/* PM8008 L4 2.8 V */
		vddd-supply = <&vreg_l3c_0p8>;		/* L3C, set to 1.2 V above */
		pinctrl-names = "default";
		pinctrl-0 = <&cam_uw_default>;
		orientation = <1>;
		rotation = <270>;

		port {
			hi846_out: endpoint {
				remote-endpoint = <&camss_in_uw>;
				data-lanes = <1 2 3 4>;		/* TODO */
				link-frequencies = /bits/ 64 <80000000 200000000>;	/* driver menu; changes with 19.2 MHz PLL */
			};
		};
	};

	/* TODO EEPROMs of IMX471 (P24C64E, 8 KiB) and Hi846 (P24P128ED4H, 16 KiB): addresses unknown, must differ */
};

&cci1 {
	status = "okay";
};

&cci1_i2c0 {				/* CCI1 master 0: macro */
	macro_cam: camera@3d {
		compatible = "ovti,ov02b10";		/* TODO: driver does not exist yet */
		reg = <0x3d>;
		clocks = <&camcc CAM_CC_MCLK3_CLK>;
		assigned-clocks = <&camcc CAM_CC_MCLK3_CLK>;
		assigned-clock-rates = <24000000>;	/* observed on stock */
		reset-gpios = <&tlmm 130 GPIO_ACTIVE_LOW>;
		dovdd-supply = <&vreg_l15a_1p8>;
		avdd-supply = <&vreg_cam_uw_macro_avdd>;	/* PM8008 L4, shared with Hi846 */
		pinctrl-names = "default";
		pinctrl-0 = <&cam_macro_default>;
		orientation = <1>;
		rotation = <270>;

		port {
			ov02b10_out: endpoint {
				remote-endpoint = <&camss_in_macro>;
				data-lanes = <1>;		/* TODO */
				link-frequencies = /bits/ 64 <0>;	/* TODO */
			};
		};
	};
	/* TODO EEPROM (GT24P64, 8 KiB): address unknown */
};

/* Rear flash: stock drives channels 0+1 together (flash_0/flash_1, torch_0/torch_1, switch mask 0x03).
 * Currents are totals split across both channels by leds-qcom-flash; start low. */
&pm8150l_flash {
	status = "okay";

	led-0 {
		function = LED_FUNCTION_FLASH;
		color = <LED_COLOR_ID_WHITE>;
		led-sources = <1 2>;
		led-max-microamp = <200000>;		/* torch total; stock 300 mA per channel, max 500 */
		flash-max-microamp = <1000000>;		/* total; stock 1100 + 1000 mA, max 1500 per channel */
		flash-max-timeout-us = <1280000>;	/* stock duration 1280 ms */
	};
};
/* ===================== end UNTESTED DRAFT ===================== */
```

Notes on the draft:
- Sensor nodes without a driver (GW1, OV02B10) must stay out of a test image or be `status = "disabled"`; their
  bindings/property names are placeholders.
- `CONFIG_VIDEO_HI846` must be added to `bitra_defconfig`; the VCM driver config too once the IC is known.
- The bitra tree currently has `&pm8150l_flash { status = "disabled"; }` and the OnePlus `led-0` (`led-sources = <1>`);
  the override above replaces `led-sources`.
- Mainline `sm8250.dtsi` already defines `cam_mclk0/1/3_default` (4 mA) and RB5 `cam2_default` (gpio96 + gpio78); the
  bitra states above use new labels to avoid mixing in the RB5 reset pin (gpio78 is the Hi846 reset on bitra).

---

## 5. Prioritized bring-up plan

Every image follows the repo rules: build, stage, owner says "go", RAM-boot only (`fastboot boot`), one agent on the
phone. Nothing here writes firmware LUNs; EEPROMs must be treated read-only (never instantiate at24 without `read-only`).

0. **Collect the missing facts (no kernel work, read-only).** From the LineageOS install, copy (adb pull, sha256)
   `/odm/lib64/camera/com.qti.sensormodule.{qtech_s5kgw1,truly_hi846,truly_imx471_2169A,shine_ov02b}.bin` and
   `com.qti.sensor.{s5kgw1,hi846,imx471,ov02b}.so`, and the four `persist/camera/eeprom_*.bin` dumps. Extract: lane count,
   PHY type, link rate, CCI frequency, power-up sequence/delays, register tables (init + modes), actuator IC/address,
   EEPROM addresses/maps. Optionally stream each camera once on stock with `persist.vendor.camera.logInfoMask` /
   `camxoverridesettings.txt` logging to capture CSIPHY lane/rate lines.
1. **PM8008 + rails.** Add `&i2c2` + `pm8008` only. Test: driver probes, `/sys/kernel/debug/regulator` lists pm8008_l1..l7,
   enable/disable one LDO via a debug consumer, no OCP interrupt. Low risk; also verifies gpio112/gpio63.
2. **CCI + IMX471 probe (existing driver).** Enable `cci0`, add the IMX471 node, `camss` still disabled. Test: dmesg shows
   chip id 0x0471 read at 0x10. If it NACKs, try `cci1_i2c1` (the stock node sits under CCI1) and check rail order.
   This validates PM8008 L1/L6, L15A, MCLK2 at 19.2 MHz, reset gpio76.
3. **camss + IMX471 raw stream.** Enable camss with port@4. Test: `media-ctl -p`, link csiphy4 -> csid0 -> vfe0_rdi0, set
   2328x1748 SRGGB/SBGGR10 (driver code), enable the sensor **test pattern** (colour bars), capture with `v4l2-ctl
   --stream-mmap --stream-count=10`, check the frame in a raw viewer. Then real image, then 4656x3496.
4. **libcamera on Phosh.** `cam -l`, `cam -c1 -C10 -F`, then Snapshot/PipeWire. Add imx471 sensor properties/helper to
   libcamera if missing; first tuning YAML with black level 64 and the dumpsys CCMs. Update docs/27 camera row.
5. **Flash LED.** Enable `pm8150l_flash` with `led-sources = <1 2>` at low torch current; test via
   `/sys/class/leds/white:flash/brightness`; then V4L2 flash controls. Watch `camera_flash_therm`.
6. **Hi-846 ultra-wide.** Enable `CONFIG_VIDEO_HI846`, add the node (L3C override to 1.2 V). First milestone: chip id
   0x4608 at 0x22 (probe reads it even with the clock warning). Then port 19.2 MHz PLL/mode tables (and add 3264x2448)
   from the vendor data; upstreamable improvement (log in docs/24).
7. **Main GW1 + VCM.** New `s5kgw1` driver, start with 4608x3456 2x2-binned and a 1080p/720p mode; identify the VCM
   and reuse ak7375/dw97xx if it matches; AF via libcamera later (no PDAF). Full 64 MP QCFA needs a software remosaic:
   park it.
8. **OV02B10 macro.** Small new driver, 1600x1200@30, 24 MHz MCLK. Low user value, do last.
9. **EEPROMs / calibration.** at24 read-only nodes once addresses are known; parse AWB/LSC/AF DAC for tuning.

## 6. What cannot be determined from this data

- Lane count, PHY type (D-PHY vs C-PHY) and link frequency of GW1, Hi846 and OV02B10 (IMX471 assumed from the driver).
- Main VCM IC model and I2C address; EEPROM I2C addresses and memory maps.
- Exact power-up sequence and delays (CamX module bin), per-sensor CCI speed (1 MHz vs 400 kHz).
- Whether IMX471 is really on CCI0 master 1 (stock `cci-device=<0>`) or CCI1 master 1 (node placement); CCI interrupt
  counts (CCI0 121, CCI1 109) do not settle it. Verify at step 2.
- Mirror/flip register defaults and therefore the Bayer order under mainline register tables.
- Whether the two flash channels are two identical LEDs or a dual-tone pair; what flash channel 2 (750 mA) drives.
- Purpose of PM8008 L5, PM8008 GPIO1 (`func1` output), `camera_dvig0_ldo` (gpio125) and the fifth module slot
  (MCLK4/gpio98, reset gpio92, CSIPHY1, PM8008 L7, VCM L5C) on this SKU.
- Whether L3C has another consumer on bitra that needs 0.8 V (stock shows none).
