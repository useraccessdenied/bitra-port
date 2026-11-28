# NFC: live capture on the LineageOS A16 debug build (2026-11-28)

Method: `strace` (read/write/ioctl) of `android.hardware.nfc-service.nxp` attached across an NFC off/on cycle (so the whole start-up is recorded), then three taps of a card. Raw trace, card identifiers and tag payloads stay on the workstation only (the card's UID and data are personal). Stock stack, nothing tested on mainline.

## What the stock stack uses
| item | value |
|---|---|
| HAL | `android.hardware.nfc-service.nxp` (AIDL), config `/vendor/etc/libnfc-nxp.conf` (+ optional RF/transit configs, absent) |
| chip | NXP **SN100U** (NQ/SN1xx family; firmware file `/vendor/firmware/sn100u.bin` is opened at start-up, firmware download is available but not shown to have run) |
| bus | I2C address 0x28 (stock bus number 3; mainline numbers it `i2c1`, docs/27), device `/dev/nq-nci`, kernel driver `qcom,nq-nci` (downstream) |
| GPIOs (TLMM) | VEN 83, IRQ 111, FIRM (download request) 110, CLKREQ 7; pinctrl states `nfc_active` / `nfc_suspend` |
| interface | read/write of raw NCI frames, one ioctl (0xe9 / 4, "set reset-read-pending") at open and close; no power-control ioctl is needed, VEN is driven by the driver on open |
| kernel log | `nfc_write: failed to write 0` appears during use: the driver's retried wake-up write when the chip is asleep (benign) |

## Start-up sequence the HAL sends (NCI, in order)
1. `CORE_RESET_CMD` (reset type 0 = keep configuration), `CORE_INIT_CMD`.
2. A burst of vendor `CORE_SET_CONFIG` commands with NXP proprietary parameters (A0xx ids: clock/PLL settings, RF/antenna tuning tables, transition-state registers) in about 10 frames of up to 250 bytes: this is the **antenna/RF tuning** that the stock `libnfc-nxp.conf` carries. The mainline `nxp-nci` driver sends none of it.
3. `CORE_RESET` (reset config) + `CORE_INIT` again, `NFCEE_DISCOVER`/mode-set, `RF_SET_LISTEN_MODE_ROUTING`, then `RF_DISCOVER_CMD` with 5 poll configurations (NFC-A, NFC-B, NFC-F, one more passive poll and ISO15693), and a deactivate/re-discover when the screen state changes.
4. Taps: the chip reports `RF_INTF_ACTIVATED` for an NFC-A target, the HAL runs the ISO-DEP/NDEF path and reads the tag; each tap is followed by a deactivate and a rediscover.

## What it means for mainline
1. Detection already works on mainline (docs/27: ATQA 0400, SAK 20). The stock data adds what is missing for **range and reliability**: the vendor RF tuning `CORE_SET_CONFIG` frames above. Plan: send them once after `CORE_INIT` (from a small kernel hook or a netlink/raw-NCI tool; they are vendor data, so keep them in the firmware package, not in the repo) and compare read range with and without.
2. The same poll set (A, B, F, 15693) should be requested on mainline; the kernel NCI core already enables A/B/F, 15693 is the one to check.
3. Host-card-emulation, NDEF and card routing are done by the Android NFC service and its routing table, not by the chip alone: mainline has no equivalent yet (docs/27 lists HCE as missing).
4. Power: the HAL leaves the chip polling when the screen is on and uses `RF_DISCOVER` with a low duty cycle when off (`mPowerSavingState=1`, listen modes 0xf, poll modes 0x2f); this matters for the standby comparison.
5. Not captured: raw NCI read frames in full (the HAL reads header and payload in separate calls and the multi-threaded strace splits them); the write side is complete.
