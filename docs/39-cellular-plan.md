# 39 - Cellular modem: read-through and plan (2026-11-27)

Status today (docs/27): **not working**. `pcie2`/`pcie2_phy` are disabled in our DT (`sm8250-realme-bitra.dts`), no modem nodes, no SIM, calls, SMS, data or GNSS. Nothing in this plan has been run on the phone yet.

## What the phone has (facts, from the stock DT and the backups)
- The modem is a **discrete Qualcomm SDX55M on PCIe2** (`pcie@1c10000`, MHI), booted by the application processor, not the SM8250's own MPSS. Stock DT (`kona.dtsi`): `qcom,mdm0` with `compatible = "qcom,ext-sdx55m"` (the downstream ESOC driver), `err_fatal_irq`, `status_irq`, `mdm2ap_vddmin_irq`, sysmon id 20, ssctl instance 0x10.
- Handshake GPIOs (stock): `mdm2ap-errfatal` = TLMM 1, `ap2mdm-errfatal` = TLMM 57, `mdm2ap-status` = TLMM 3, `ap2mdm-status` = TLMM 56. PCIe2 pins: PERST gpio85, CLKREQ gpio86 (function `pci_e2`), WAKE (kona-pinctrl). `qcom,mdm-link-info = "0306_02.01.00"`. The modem power and reset lines beyond these, if any, are not yet found (read the downstream ESOC driver).
- **The modem has no flash of its own that we know of**: its storage lives in the phone's UFS (`mdm1m9kefs1/2/3/c` = its EFS, `mdm1oemnvbktmp`, `mdmddr`, `modemst1/2`, plus Oplus `oplusstanvbk`/`oplusdycnvbk`), and `modem.img` carries `image/sdx55m/` (sbl1, apps, mdmddr, devcfg, aop, ...). So the AP must push the firmware ("flashless" boot) and serve the EFS (`rmtfs`).
- Mainline already has pieces: `drivers/bus/mhi/host/pci_generic.c` knows `qcom-sdx55m` (`qcom/sdx55m/sbl1.mbn`, `edl.mbn`), SM8250 `pcie2` exists in `sm8250.dtsi`, QRTR/rmtfs/qrtr-tools/tqftpserv/pd-mapper exist in Debian trixie and Alpine. Missing: an ESOC replacement (no upstream driver for the GPIO handshake/power-up), the Sahara client over MHI EDL for the remaining images (only `qaic` has one in-kernel), SM8250 IPA/MPSS nodes, voice (q6voice, not mainline: calls will not work first).
- Research (docs/20): no SM8250 phone with a confirmed working modem was found; OnePlus 8 wiki lists calls/SMS/data broken (snippet, undated). Expect this to be research, not routine bring-up.

## Safety rules for this work (non-negotiable)
1. **IMEI/NV protection.** Backups of every modem-related partition already exist in `android/backups/20261116-213951/parts/` (`mdm1m9kefs1/2/3/c`, `mdm1oemnvbktmp`, `mdmddr`, `modemst1/2`, `oplusstanvbk`, `oplusdycnvbk`, `persist`, `modem`, with `.sha256`). Step 0: verify the hashes and keep a second copy off this machine. Never write these partitions from the AP except through the final, tested `rmtfs`.
2. **Bring-up with copy-on-write.** Run `rmtfs` against device-mapper snapshots (RAM or file backed COW) over the real EFS partitions, so a confused modem cannot touch the real NV while we learn. Switch to the real partitions only after the modem is stable and the owner agrees.
3. No raw TLMM writes (resets the phone, docs/34): the modem GPIOs go through the DT and the GPIO subsystem only. Never touch `xbl`, `hyp`, `aop`, `devcfg`, `keymaster`, `imagefv`, `multiimgoem`, `abl` (docs/20).
4. The usual image rules apply: send an image to the phone only after the owner says go.

## Phases (each ends with a gate the owner approves)
**Phase 0 - backups and reading (no phone writes).** Verify the backup hashes; read the downstream ESOC driver and the SDX55M boot handshake in the realme kernel (`drivers/esoc/`: which GPIO sequence powers the modem, what `mdm_helper` userspace does, how images are sent, PCIe link-up timing); read the stock `init.*.rc` and vendor `mdm_helper`/`pm-service` configs in the extracted vendor image; list `modem.img` `sdx55m/` and the MHI channel config for SDX55M (compare with `pci_generic.c`). Gate: a written boot sequence (GPIO, PCIe, MHI/Sahara, firmware list).
**Phase 1 - PCIe2 link.** Enable `pcie2` + `pcie2_phy` with PERST/CLKREQ/WAKE and the modem GPIO sequencing (DT plus a small driver or `gpio-hog`/pwrseq for the AP-to-modem status lines), RAM-boot test only. Expected first result: the modem enumerates in BootROM/EDL state (`lspci`, MHI EDL channel) or not at all. Gate: stable enumeration without a reset.
**Phase 2 - firmware push.** Sahara over MHI EDL (kernel `qcom-sdx55m` BHI path for sbl1, plus a userspace Sahara client in stdlib Python for the rest, or an upstream-style driver if one appears), with the firmware extracted from the owner's `modem.img` (same hash-manifest and vendor-image handling as docs/38: no blobs in the repo). Gate: the modem boots to its normal MHI state and shows QMI services on QRTR.
**Phase 3 - EFS and QMI.** `qrtr-ns`, `rmtfs` on the snapshots, `tqftpserv`, `pd-mapper`; `qmicli`/ModemManager sees the modem; read-only queries first (IMEI, firmware, SIM state). Gate: IMEI correct and unchanged versus the backup, SIM detected.
**Phase 4 - services.** ModemManager + NetworkManager: SMS, then mobile data (rmnet over MHI, IPA not needed unless required), then calls: **voice needs the q6voice path (not in mainline)**, likely out of scope for the first version; VoLTE/IMS later (docs/20 section 3). GNSS after the modem works. Gate per feature, documented in docs/27.
**Phase 5 - production.** Real EFS partitions instead of snapshots, suspend/resume with the modem, power use, packaging in the Debian/Fedora recipes (docs/37) and `super.img` if modem firmware must ship (marked proprietary as the other vendor files).

## Open questions for the owner
- Are calls required for the first cellular milestone, or are SMS and mobile data enough (voice is the hardest part)?
- Is a SIM with data available for testing, and which operator and bands (India: bands and VoLTE-only networks mean calls need IMS)?
- OK to use dm snapshots over the live EFS partitions during bring-up, with the backups verified first?
