# 42 - SDX55M modem and GNSS: what others have done, and our path (2026-12-01)

Follows docs/39 (our phases 0-3: the modem reaches mission mode, real IMEI, SIM ready, but stays `offline`/`CFUN 7`; lost MSIs worked around by software polling; no TFTP request seen until instance 3 was understood).
Since then two other projects have the **same modem working on mainline**, one of them on this exact phone.

## Who has it working
| Project | Phone | Kernel | Modem result (their claims, not verified by us) |
|---|---|---|---|
| [zacharykka/rmx3370-ubuntu](https://github.com/zacharykka/rmx3370-ubuntu) | **realme GT Neo 2 (RMX3370, bitra)** | 7.4.0-rc3 + 9 patches | mission mode in ~16 s, SMS via `mmcli`, **live 5G NR SA data** on `rmnet_data0@mhi_hwip0`, dual SIM; runs for hours (crash-free after the EFS sync responder) |
| [omnipha/linux-qualcomm-sm8250](https://github.com/omnipha/linux-qualcomm-sm8250) (our kernel fork's upstream) | OnePlus 8 Pro (instantnoodlep), same SDX55M | 7.2 | registered LTE/5G NR, IPv4 data via patched ModemManager (`qmapmux0.0`), GNSS NMEA via QMI LOC; issues [#4](https://github.com/omnipha/linux-qualcomm-sm8250/issues/4) (closed), [#11](https://github.com/omnipha/linux-qualcomm-sm8250/issues/11) GNSS, [#12](https://github.com/omnipha/linux-qualcomm-sm8250/issues/12) suspend |
| [darknagel/oneplus-instantnoodlep-nura-unofficial](https://github.com/darknagel/oneplus-instantnoodlep-nura-unofficial) | OnePlus 8 Pro | - | reference userspace (`rfsd.py`, `sdx55-sim.py`, ...); no license file, so nothing copied |
| [jfbobier/Oneplus-8T-kebab-pmos-bringup](https://github.com/jfbobier/Oneplus-8T-kebab-pmos-bringup) | OnePlus 8T | 7.2 | mission mode stable, blocked on MCFG (same stage as our docs/39) |

Upstream (mailing list): Qualcomm's "Sahara protocol enhancements" series (Kishore Batta, v1 2025-08 .. v6 2026) moves the qaic Sahara client to `drivers/bus/mhi/host/clients/` with per-device image tables (QDU100); not merged as far as found. The omnipha in-kernel loader is derived from the same qaic code.

## The answers to our open questions (docs/39)
1. **Lost MSIs / SMMU fault at `0x64100000`.** Both projects independently: do not use the DWC iMSI-RX for pcie2; use the **GICv3 MBI** like stock (`kona-pcie.dtsi`: `qcom,pci-msi` at `0x17a10040`, GIC_SPI 832..863 = INTID 864..895): `&intc { msi-controller; mbi-alias = <0 0x17a10000>; mbi-ranges = <864 32>; }`, `&pcie2 { msi-parent = <&intc>; }` (rmx3370 uses `msi-map`, OnePlus `msi-parent` with `<832 32>`; 864 is the stock range by the binding's INTID convention). pcie0 (Wi-Fi) stays on iMSI-RX. Replaces our RAM-page doorbell remap and the 50 ms polling.
2. **SBL never hands over to mission mode** unless `AP2MDM_STATUS` (gpio56) = 1 and `AP2MDM_ERRFATAL` (gpio57) = 0 (rmx3370 pitfall 19; OnePlus uses gpio hogs). Our `qcom-ext-sdx55m` driver requested gpio56 `GPIOD_OUT_LOW` at probe, i.e. actively held it low.
3. **Crash 120-150 s after mission mode** = `remotefs_sahara.c:850` assertion: the modem pushes `m9kefs1/2` over MHI ch 10/11 (Sahara memory debug) and crashes if nobody completes the transfer (rmx3370 pitfall 21). Matches our docs/39 round 2.
4. **Modem stays `offline` (QMI 52 DeviceNotReady).** Two causes found by others: (a) no MCFG because TFTP was not served on the modem's instance; stock `tftp_server` publishes service 4096 versions 1..10 on **ten separate sockets** (rmx3370 pitfall 20; our `sdx55d` already uses one socket per instance); (b) on the OnePlus, **a firmware set that does not match the device's modem partition** (8 of 13 images differed): our images come from the phone's own `modem.img`, so (b) should not apply, but check after any OTA/Lineage reflash.
5. **QMI over QRTR node 3**, not `wwan0qmi0` (matches ours). MPSS publishes its 35+ services after MCFG is served; rmx3370 sizes IPCR to 64 descriptors on its own event ring and rebinds `mhi*_IPCR` (never `rmmod qrtr_mhi`, Wi-Fi shares it) to replay late services.
6. **Data path**: `IP_HW0` (ch 100/101) as `mhi_hwip0` + rmnet QMAP (`WDA Set Data Format raw-ip+QMAP`, `WDS Bind Mux Data Port` mux 1, `WDS Start Network`), same as our Lineage trace (lineage-reference/mobile-data.md). `mmcli --simple-connect multiplex=none` black-holes traffic on the OnePlus.
7. **ModemManager**: stock MM (`qcom-soc` plugin) sees `qrtr3` but needs patches for data on `mhi_net` (OnePlus set 0003-0007 against MM 1.25.95 git). Debian forky has MM **1.24.2**: registration/SMS/location likely work unpatched, data needs a backport or our own helper (rmx3370 uses a Python `bitra-wwan`).
8. **Runtime PM**: `mhi_pci_status_cb` calls `pm_runtime_allow()` at mission mode; M3 resume failed once on the OnePlus (link retraining). Workaround there: udev holds `power/control=on` for `0002:01:00.0`. Suspend with the modem is open everywhere.
9. **GNSS**: QMI LOC (service 16) on node 3. MM 1.25 drives it through `qcom-soc` (`--location-enable-gps-nmea`), GeoClue reads MM; fallback is a small QMI LOC client feeding a pty for gpsd. Our `qmi-gnss-xtra-rs` (time/XTRA injection) fits beside MM.
10. **Firmware hygiene** (both projects agree): device-unique `mdm1m9kefs1/2`, `mdm1oemnvbktmp`, `mdmddr` are copied read-only to a local directory; the UFS partitions are never written; EFS pushes go to a local copy (rmx3370) or are dropped (omnipha kernel loader).

## Our path (decided 2026-12-01, kernel branch `bitra-modem`, worktree `android/roms/mainline/linux-modem-wt`)
1. Merge omnipha `main` (62 commits: in-kernel Sahara loader `MHI_BUS_SAHARA` with the SDX55 image table, EFS channel pair, RDDM collection, MHI wakeup) into `bitra`; set `drivers/bus/mhi`, `drivers/net/wwan` to upstream (drops our five Phase 2 experiment commits).
2. DT: GICv3 MBI for pcie2 (INTID 864..895), `modem@0,0` with `qcom,flashless` under `&pcie2/pcie@0` (selects `mhi_qcom_sdx55_flashless_info`).
3. `qcom-ext-sdx55m`: hold `AP2MDM_STATUS` high from probe; the PMIC reset stays a manual recovery path.
4. Firmware: `/lib/firmware/qcom/sdx55m/` from `super.img` (unchanged). The kernel table asks for `efs1.bin`/`efs2.bin`/`efs3.bin` (ids 16/17/20) and `mdmddr.mbn` (34), which in `modem.img` are placeholders: provide the device's copies through `/lib/firmware/updates/qcom/sdx55m/` (searched first) pointing to `/var/lib/bitra-modem/images/{mdm1m9kefs1,mdm1m9kefs2,mdm1oemnvbktmp,mdmddr}`.
5. Userspace: `sdx55d` for TFTP only (its Sahara/EFS ports never appear because the kernel client binds those channels), ModemManager 1.24.2 for registration/SMS first; data and GNSS after that.
6. First test on the phone (needs the Mac, a RAM boot, the owner's go): `dmesg` shows no SMMU fault, `mhi0` mission mode, `mdm2ap_status` high, `sdx55d` logs TFTP requests (`server_check.txt`, `mcfg.tmp`, `mbn_sw.dig`), `qmicli -d qrtr://3 --dms-get-operating-mode` -> online, `mmcli -m 0` registered.

## Sources
- [rmx3370-ubuntu README](https://github.com/zacharykka/rmx3370-ubuntu), `docs/pitfalls-and-debugging.md` (17-23, 26), `patches/0004`, `patches/0005`, `tools/tqftpserv-sdx55/`
- [omnipha issue #4](https://github.com/omnipha/linux-qualcomm-sm8250/issues/4), [#11](https://github.com/omnipha/linux-qualcomm-sm8250/issues/11), [#12](https://github.com/omnipha/linux-qualcomm-sm8250/issues/12); `Documentation/instantnoodlep/modem-userspace/README.md`
- [SM8250 MSI masking / global IRQ thread (x1e80100 PCIe3)](https://lkml.iu.edu/hypermail/linux/kernel/2409.3/03311.html), [sm8250 PCIe1/2 MSI IRQ fix](https://lore.kernel.org/lkml/20220112035556.5108-1-manivannan.sadhasivam@linaro.org/T/)
- [Sahara protocol enhancements v6](https://ratatoskr.run/linux-doc/2026/07/17198095/t)
- Stock: `android/roms/droidian/kernel/arch/arm64/boot/dts/vendor/qcom/kona-pcie.dtsi` (`pcie2_msi`)
