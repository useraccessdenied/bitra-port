# Camera: live capture on the LineageOS A16 debug build (2026-11-28)

Closes most of the "(unknown)" items of `camera.md` (section 1.4, 6). Method: `/sys/module/cam_debug_util/parameters/debug_mdl`
set to SENSOR|CPAS|ACTUATOR|FLASH|CCI|CSIPHY|EEPROM|OIS while the owner used Aperture (every lens, front, flash, torch, video),
then once more while restarting `vendor.camera-provider-2-4` (the EEPROMs are only read at provider start). Raw logs stay on the
workstation; this page holds the derived facts. Everything below is the stock CamX stack, nothing is tested on mainline.

## Sensor map (all addresses 7-bit; GPIO numbers are SoC TLMM numbers)
| module | sensor id (stock) | I2C | CCI master | CSIPHY | PHY / lanes | MCLK pin | reset GPIO | EEPROM (CCI, size read) |
|---|---|---|---|---|---|---|---|---|
| main 64 MP S5KGW1 | 0x971 | 0x2d | 0 | 2 | **C-PHY, 3 trios**, 2.483 Gsps (stock table picks the 5.7 Gsps entry); sensor reg 0x0114 = 0x0201 | 94 (MCLK0) | 90 | 0x50 on M0, 6537 B, fast+ |
| ultra-wide Hi-846 | 0x4608 | 0x22 | 1 | 0 | D-PHY, **4 lanes** (stock loads the 4-lane init set; same register values as the mainline `hi846_init_4lane`) | 95 (MCLK1) | 78 | 0x51 on M1, 16383 B |
| front IMX471 | 0x471 | 0x10 | 1 | 4 | D-PHY, **4 lanes** (reg 0x0114 = 0x03, matches `imx471.c`), RAW10 (0x0112 = 0x0a0a) | 96 (MCLK2) | 76 | 0x54 on M1, 8192 B |
| macro OV02B10 | 0x2b | 0x3d | 0 | 3 | D-PHY, 1 lane (inferred; sensor is 1-lane, the log does not print lanes for D-PHY) | 97 (MCLK3) | 130 | 0x52 on M0, 7955 B |
| main VCM | none (no id) | 0x0c | 0 | n/a | n/a | n/a | none | none |

Notes
- EEPROM addresses 0x50/0x51/0x52/0x54 are all distinct, so no address clash on one CCI bus (M0 has 0x2d, 0x3d, 0x0c, 0x50, 0x52; M1 has 0x22, 0x10, 0x51, 0x54).
- Bus speed: stock uses fast mode for the main EEPROM (mode 3, 1 MHz) and mode 1 (fast, 400 kHz) for the others; sensor writes mix modes.
- Only the main sensor goes through the C-PHY data-rate path (`cam_csiphy_cphy_data_rate_config`, three register sets for the three trios: 0x144/0x15c/0x16c, 0x344/0x35c/0x36c, 0x544/0x55c/0x56c, plus 0x9b4/0xab4/0xbb4). The fork's camss already has C-PHY code in `camss-csiphy-3ph-1-0.c` and the CSID (generation-specific, untested on SM8250 here), so the main camera is not blocked by missing infrastructure; it still needs a sensor driver.
- The Hi-846 and IMX471 never ran concurrently with the main sensor in a way that changes any of this; the macro sensor ran alone.

## Power-up sequences (order as executed by the stock sensor driver; seq types 1 VANA, 2 VDIG, 3 VIO, 4 VAF; rail names/voltages are in `camera.md` 1.2/1.3)
| module | order |
|---|---|
| S5KGW1 | RESET low, VANA, VDIG, VIO, VAF, RESET high, MCLK on |
| Hi-846 | VANA, VDIG, VIO, MCLK, RESET (low to high); the first RESET write is the sensor's own GPIO 78, GPIO 90 shown next to it is the main sensor sharing the log |
| IMX471 | VANA, VDIG, VIO, MCLK, RESET (GPIO 76) |
| OV02B10 | RESET low, VIO, VANA, MCLK, RESET high |
Delays are not in the log (they are in the module binaries); the mainline drivers carry their own.

## Main VCM (actuator)
- Slave 0x0c (stock "0x18" 8-bit), CCI M0, 8-bit register addresses, 8-bit data.
- Init writes registers 0xc2, 0xd0 (=0x56), 0xc8 (=0x03), then a stream of 0xc5/0xc6 writes: 0xc5 values sweep 0x61..0xff with 0xc6 low bytes 0x00..0x19, so 0xc5/0xc6 are a position high/low pair. This is **not** the AK7375 register map (0x00/0x02), nor DW9714/DW9768. The IC is not identified; candidates are the Giantec GT97xx / Dongwoon DW97xx family with a closed-loop or OIS-style map. A new tiny driver or a userspace `i2c-dev` tool would be needed; focus and image quality do not block first light.
- Power: VAF rail only (`cam_vaf`), no GPIOs.

## Flash
Driven through the PMIC flash class (`cam_flash_pmic_*`, led trigger packets); the log shows only NOP and init packets, no currents. Use the PM8150L flash LEDs with the DT in `camera.md` 1.6.

## Other facts
- EEPROM contents were not captured here (and are per-unit calibration: never committed).
- CPAS/AXI votes seen: camnoc clocks and bus bandwidth are voted in 4 steps; mainline camss uses fixed rates (no action).
- Camera clock source index per module differs (4, 2, 3, 3) because it is an index into each module's own clock list, not an MCLK number: the MCLK pin column is the reliable one.

## What changes for the mainline plan (`camera.md` section 5)
1. First light: **IMX471 (front)** is the right first target: D-PHY 4 lanes, driver in the fork, CCI M1 address 0x10, reset GPIO 76, MCLK2 (GPIO 96), rails VANA/VDIG/VIO. Fill `data-lanes = <1 2 3 4>` and use the PHY index 4 (CSIPHY4 on the stock side; mainline csiphy index follows the camss DT order).
2. Hi-846 next (4 lanes, CSIPHY0, CCI M1 0x22, reset GPIO 78, MCLK1).
3. OV02B10 (no driver in the fork) and the main S5KGW1 (no driver, C-PHY) are later; the main needs a new S5KGW1 sensor driver and a working C-PHY path (code exists in camss, untested).
4. EEPROM nodes: the four addresses above, `st,24c64`-style (`atmel,24c64`/`24c128`) with the right size; only needed for calibration, not for streaming.
