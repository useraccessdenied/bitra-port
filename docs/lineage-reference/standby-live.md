# Standby on stock (LineageOS A16, vendor 4.19 kernel), measured 2026-11-29

Reference for the mainline standby gap (docs/27, docs/28: mainline never enters AOSD/CXSD/DDR). Condition matched to the owner's mainline test: **screen off, Wi-Fi connected (5 GHz AP), Bluetooth on, NFC off, airplane mode on (no modem radio), on battery, no USB**. The strace wrappers that the survey image had in `/vendor` were removed first (docs/40 pitfalls); without that the run is not representative. Phone had been booted 3 minutes when the measurement started (settle time 150 s plus an idle screen-off period of about 2 min).

## Result
| item | value |
|---|---|
| window | screen off at 13:59:13, USB plugged at 14:34:27: **35.2 min on battery**. Snapshots `u0` (14:02) to `e1` (14:37, last 3 min plugged), 2130 s |
| battery | level 89 % before and after. Fuel gauge `charge` 2274 -> 2266 mAh over 35.2 min = **8 mAh, about 13.6 mAh/h (0.3 %/h of the 2.55 Ah the gauge reports as full)**. Gauge resolution is 2 mAh, so 0.2-0.4 %/h. |
| APSS asleep (master_stats) | **2086 s of 2130 s = 98 %**, 3511 sleep entries |
| ADSP / SLPI / CDSP asleep | 99.7 % / 99.8 % / 100 % |
| RPM system sleep | cxsd and ddr: **+108 entries** in the window, last sleep 2086 s (the whole window); aosd count also rose. The SoC sat in CX shutdown / DDR self-refresh almost all the time. |
| Android suspend | `suspend_stats` success +6, fail +3; the vendor kernel idles mostly through its own LPM cpuidle (cluster power-down plus RPMh system sleep), not through s2idle |

For comparison the owner's note on mainline: "battery reduces to nearly half compared to LineageOS (which reduces 2-3 %) with Wi-Fi and Bluetooth on". The time period of that comparison is not recorded; ask before computing a ratio.

## Wake-ups in the window (2130 s)
Top interrupts: arch_timer 22296 (about 10/s, mostly awake time), apps_rsc 8120, i2c_geni (several, touch, sensors, charger) 5306 + 1997 + 676, ipcc_1 4922, glink-native-adsp 3477, glink-native-slpi 1571, cpu-llcc bwmon 1316, msm_drm 1076, WLAN CE 2 and 5 about 1000 each (Wi-Fi beacons/ARP), kgsl 676.
Top wakeup sources (activations): `DIAG_WS` 180, `event1` (power key or fingerprint) 147, `eventpoll` 105, `NETLINK` 95, `9-004b` 76, `qcom-step-chg` 42, `qrtr_3` 35 (modem QRTR link), `battery` 33, `userspace-abort` 26, `usbpd0` 20.

## State at idle (snapshot `u0`)
- 63 clocks enabled, mostly bus/AHB, XO and the PCIe blocks: `gcc_pcie_0_*` (Wi-Fi) and `gcc_pcie_2_*` (modem) plus `gcc_pcie_wifi_clkref_en` and `gcc_pcie_mdm_clkref_en` stay enabled on stock even when idle with the screen off. The modem PCIe link stays up in airplane mode (the modem is not powered off).
- UFS symbol clocks on, QUP wrap AHB clocks on, `bi_tcxo`/`bi_tcxo_ao`/`xo_board` on, `gpll0` on.
- Raw snapshots are on the workstation only (scratchpad); sizes are about 1.6 MB per snapshot.

## What mainline should be compared against
1. `/sys/kernel/debug/qcom_stats/` (or `/sys/power/rpmh_stats`) after a screen-off period: expect **cxsd and ddr counts rising and APSS asleep above 95 %**. docs/27 and docs/28 say mainline never enters them; the stock list above shows the SoC can, with Wi-Fi and Bluetooth on and the PCIe links up. So the Wi-Fi link by itself is not the blocker.
2. `cat /sys/kernel/debug/clk/clk_summary` and `pm_genpd_summary` on mainline during the same screen-off period; diff against the 63 enabled clocks and look for clocks or power domains that are on in mainline and off on stock (typically display, GPU, camera, video, or a missing `genpd` off).
3. `cat /sys/kernel/debug/wakeup_sources`, `/proc/interrupts` deltas: stock is quiet (about 1 wake source event per 12 s after the first minute).
4. Whether mainline idles through s2idle (`/sys/power/mem_sleep`) or cpuidle: stock uses RPMh system sleep through cpuidle; mainline needs `cluster power-down` plus the RSC sleep votes (`qcom,rpmh-rsc` sleep sequence, `qcom_cpu_idle`/PSCI OSI) for AOSD/CXSD/DDR.

## Method notes
- `standby_run.sh` (scratchpad) waits for the USB cable to be pulled, sleeps the screen, then snapshots; snapshots take a long time on a sleeping phone (the `u0` snapshot ended 17 minutes after it started because every command waits for a wake-up), so do not trust the script's own `T0`; use the epoch files and the `dumpsys batterystats --history` plug and screen lines for window boundaries.
- Do not run `pgrep -f` from `adb shell` with the script name on the command line: it kills the invoking shell.
- adbd restarts non-root after every reboot: run `adb root` again.
