# bitra: stock live DT vs mainline DT, gap analysis (excluding sensors, audio, camera)

Static analysis, 2026-11-28. Nothing was run on the phone.

Inputs:
- Stock: `survey/stock.dts` (live `/sys/firmware/devicetree` of LineageOS A16 on the 4.19 vendor kernel), plus survey dmesg, interrupts, i2c bus listing, getprop, lshal, and the straces `tr/tr/gnss.txt` and `loc_launcher.txt`.
- Ours: `out/.../sm8250-realme-bitra.dtb`, decoded with the tree's dtc into `reports/dt-gap-data/ours.dts`. Source is `sm8250-realme-bitra.dts`, which includes `sm8250-oneplus-common.dtsi` and `sm8250.dtsi`.
- The scripts and their raw outputs are in `reports/dt-gap-data/`. `dtparse.py`/`show.py` parse and print nodes, with phandles resolved to labels. `gpiomap.py` maps every TLMM pin used by enabled nodes, for both trees (`stock_gpio.txt` and `ours_gpio.txt`). The other outputs are `resmem.py` (reserved-memory map), `tz.py` (thermal zones), `reg.py` (RPMh regulators), `pmicgpio.py` (PMIC GPIO users) and `qrtr.py` (decodes QRTR name-service packets in the straces). Node lists: `stock_ok.txt` has 784 enabled stock nodes with a compatible, `ours_ok.txt` has 235.

All stock values below are quoted from `stock.dts` (raw phandle `0x65` = TLMM) and checked against `interrupts.txt` and dmesg where possible. All the kernel-side facts were checked in the fork (`drivers/...`).

---------------------------------------------------------------------------------------------------

## 0. Key findings (most important first)

1. **Haptics IRQ is on the wrong GPIO.** Ours: `haptics@5a interrupts-extended = <&tlmm 118 IRQ_TYPE_EDGE_FALLING>` with pinctrl on gpio118. That value comes from the OnePlus 8T.
   - Stock: `aw8697_haptic@5A irq-gpio = <tlmm 47>` with pinctrl `aw_irq_gpio_default` on gpio47, and `/proc/interrupts` shows `msmgpio 47 Edge aw8697`.
   - On bitra, gpio118 is the PM8150B charger's `charger/charger_error_default` pin (smb5 `pinctrl-0`).
   - `aw8695-haptics.c` really does request this IRQ. The result: the AW8697 fault interrupts (OCP, OVP, UVLO, over-temperature) and playback-done never arrive, and the handler fires on charger-error edges instead.
   - Fix is DT only: gpio47.
2. **Panel "vout" (AVDD enable) is driven on the wrong pin and not at all as a GPIO.**
   - Ours: pinctrl `panel_vout_default`/`panel_vout_suspend` on **gpio8**, and no `vout-gpios` property.
   - Stock (`qcom,mdss_dsi_oppo21619samsung_ams662zs01_1080_2400_cmd_dvt`, the panel the stock cmdline selects): `qcom,platform-panel-vout-gpio = <tlmm 125 0>`. Stock has a gpio8 "panel_vout" pinctrl state too, but no enabled node references it.
   - The panel driver already supports an optional `vout-gpios`. Today the panel only works because the bootloader leaves gpio125 on. Panel power-off, suspend and resume are therefore never done correctly, and the sleep state drives an unrelated pin (gpio8) low.
   - Fix is DT only: `vout-gpios = <&tlmm 125 GPIO_ACTIVE_HIGH>` and move the pinctrl states to gpio125. Before relying on it, check on the phone that gpio125 reads as an output and high.
3. **The prime core cannot reach 3.19 GHz.** The EPSS LUT of the SM8250-AC has 3187200 kHz: stock dmesg shows `qcom_cpufreq_hw_read_lut ... Frequency[3187200]`, and docs/34 shows core 7 running at 3187 MHz. `sm8250.dtsi` `cpu7_opp_table` stops at 3091200000.
   - Because interconnect scaling is on, `qcom-cpufreq-hw` marks that LUT entry invalid ("failed to update OPP for freq=3187200", already in known-issues).
   - Fix is DT only: add `opp-3187200000 { opp-hz = /bits/ 64 <3187200000>; opp-peak-kBps = <8368000 51609600>; }` to `&cpu7_opp_table` in the bitra dts.
4. **No board thermistors are described, so there is no skin, board or USB-connector temperature and no thermal zone for them.**
   - Stock has 17 ratiometric ADC channels and 11 ADC_TM thermal zones. Ours has only ref/vref/die_temp and three usb/chg channels, and all three `adc-tm@3500` are disabled.
   - Mainline drivers exist (`qcom-spmi-adc5`, `qcom-spmi-adc-tm5`). This is the biggest real gap for thermal management: the only zones today are SoC TSENS and PMIC die temperatures. It also matters for USB connector overheat protection while charging.
   - Fix is DT only (section 3.4).
5. **The PM8009 is not fitted on this phone, but our DT describes it.**
   - Stock dmesg: `rpmh_regulator_probe: smpf1/smpf2/ldof1..7: could not find RPMh address for resource` and `qpnp-power-on ... pm8009@a: Register read failed`.
   - Ours still has `rsc/regulators-2` (`qcom,pm8009-1-rpmh-regulators`, label `vreg_f`, 9 rails). It also has a dead `/qca639x` node (`compatible "qcom,qca6390"`, which no driver in the fork binds) that takes its supplies from `vreg_s2f_0p95`.
   - Delete both. The camera rails really come from the PM8008 on i2c2; that is for the camera analyst.
6. **The flash LED is disabled, and the OnePlus setup it inherits is wrong for bitra.**
   - Stock `pm8150l@5/qcom,leds@d300` (`qcom,qpnp-flash-led-v2`, okay) drives two channels:
     - `flash_0`: 1100 mA, max 1500 mA
     - `flash_1`: 1000 mA, max 1500 mA
     - `torch_0`/`torch_1`: 300 mA, max 500 mA
     - `led_switch_2 qcom,led-mask = <3>` (both channels together)
   - All four `qcom,camera-flashN` use flash_0 + flash_1.
   - Ours: `&pm8150l_flash { status = "disabled"; }`, and the 8T child has `led-sources = <1>` only.
   - The fix is a DT change: one LED with `led-sources = <1>, <2>` for `leds-qcom-flash` (section 3.5).
   - There is **no notification LED**: the stock tri-led nodes (pm8150l red/green/blue, pm8150b `hr_led1/2`) are kona defaults with no evidence of use. This answers the docs/27 "check stock for an LED node" row.
7. **GNSS is inside the external SDX55M.** It is reached with QMI LOC (service 0x10) over QRTR, and the QRTR link to the modem runs over MHI on PCIe2.
   - There is no separate GNSS chip, no LNA or TCXO GPIO, no SLPI or SoC GNSS block, and no AP DT node.
   - Mainline needs no DT work for GNSS: once the modem is in mission mode, ModemManager/libqmi (QMI LOC or the modem's NMEA port) do the rest. Evidence in section 4.
8. Smaller DT-only items:
   - The TFA9874 `reset-gpios` 91/99 are wrong: stock amps have none, gpio91 is the USB ID detect line (`/vendor/extcon_usb1 id-gpio`) and gpio99 is CAM MCLK5. The driver ignores them; delete them.
   - Two bootloader log regions are missing from reserved-memory.
   - CDSP and Venus can be enabled with stock firmware names.
   - The `simple-battery` node is empty.
   - Details are in section 3.

---------------------------------------------------------------------------------------------------

## 1. Stock enabled nodes by block: equivalent / different / missing / N/A

Legend:
- **EQ**: present and equivalent
- **DIFF**: present but different, details given
- **MISS**: missing, and a mainline driver exists
- **MISS-NODRV**: missing, and no mainline driver exists
- **N/A**: downstream-only infrastructure, no mainline counterpart needed

Camera, audio and sensor nodes are omitted, but conflicts they cause in other blocks are listed. (`stock_ok.txt` and `ours_ok.txt` hold the full lists.)

### Display / panel / GPU
| stock node (compatible) | status in ours |
|---|---|
| `qcom,mdss_mdp@ae00000` (qcom,sde-kms), `mdss_dsi_ctrl0@ae94000` (dsi-ctrl-hw-v2.4), `mdss_dsi_phy0@ae94400` (dsi-phy-v4.1), DSI PLL | EQ: `display-subsystem@ae00000`, `dsi@ae94000`, `phy@ae94400`. Supplies match: DSI vdda 1.2 V = L9A, PHY 0.88 V = L5A, refgen. |
| `qcom,dsi-display-primary` + panel `..._ams662zs01_1080_2400_cmd_dvt` | **DIFF**: reset gpio75 EQ, TE gpio66 (mdp_vsync) EQ, vddio L14A EQ, vci L13A EQ, vout-supply L2C EQ (stock range 1.12-1.304 V, ours fixed 1.2 V). **vout GPIO 125 missing (ours: pinctrl on gpio8)**. ESD error-flag gpio100 (`oplus,esd-err-flag-gpio`, polarity 1) not used. Panel status read (reg 0x0a, expect 0x9f) not used. |
| panel timings | Stock dvt panel: timing@0 120 Hz and timing@1 60 Hz, DSC 8 bpc / 8 bpp, slice 540x30, 2 slices per packet, dynamic DSI clocks 800/829 MHz. Ours: the driver has 120 and 60 Hz modes, EQ. No 90 Hz timing in the dvt node (`oplus,90fps_switch` is only a flag). |
| brightness | Stock max 2047, default 1174, DCS backlight, peak 540 nits, HBM on/off command sets, DC-dimming tables, FOD tables. Ours: 0..2047, EQ. HBM/DC/AOD/FOD command sets are not in the driver (driver work, optional). |
| `display_gpio_regulator@1` (5.5 V `display_panel_avdd`, no GPIO, boot-on) | N/A (dummy fixed regulator) |
| `pm8150l@5/qcom,amoled` (ab/ibb/oledb, `qcom,swire-control`) | N/A: ELVDD/ELVSS are controlled by the panel over SWIRE, nothing to do on the AP |
| `pixelworks@26` (iris5, i2c2) | N/A: skipped on purpose (docs/27), no driver bound on stock either |
| `qcom,dp_display@ae90000` (okay on stock), `mdss_dp_pll` | DIFF: `mdss_dp` disabled in ours. Stock uses USB-plug CC gpio65 (`qcom,usbplug-cc-gpio`) and the FSA4480 for AUX. Whether this phone's port carries DP or SuperSpeed at all is not proven by the stock tree, which is kona generic. |
| `qcom,kgsl-3d0` + `gpu-pwrlevel-bins` | EQ: speed bins 0..4 top at 587/670/525 MHz; ours has the 305..670 OPPs with `opp-supported-hw` and the speed_bin nvmem cell. ZAP: stock `a650_zap` PAS 13; ours sets `firmware-name` (EQ). |

### Input: touch, keys, haptics, fingerprint
| stock | ours |
|---|---|
| `i2c@a94000/synaptics_21619@4B` (synaptics-s3908): irq gpio39 (flags 0x2008), reset gpio38 active-low, vdd_2v8 = pm8150a_l11 (2.9-3.3 V), vcc_1v8 = pm8150a_l1, `touchpanel,panel-coords = <8640 19200>`, display 1080x2400 | EQ (`syna,s3908`, the same GPIOs and rails). Note the panel coordinates are 8x the display: check that the driver scales, or that `touchscreen-size-x/y` is right if orientation is still open. |
| `gpio_keys` vol_up = pm8150 gpio6, vol_down = pm8150 gpio7 (active-low, debounce 15) | EQ |
| `pm8150@0/qcom,power-on@800`: pon_1 KEY_POWER, pon_2 (resin) KEY_VOLUMEDOWN | EQ. Stock also has both resin and gpio vol-down, so keep resin. Stock sets `qcom,pmicwd` (PMIC watchdog), not used in ours. |
| `i2c@a8c000/aw8697_haptic@5A`: reset gpio72, **irq gpio47** | **DIFF: irq gpio118 in ours (bug, see 0.1)**. The f0/drive values in ours come from the OnePlus 8T; stock gives none in DT (its driver calibrates at runtime). |
| `pm8150b@3/qcom,haptics@c000` (PMIC LRA, `vdd = regulator-haptics-boost` on pm8150b gpio5) | N/A: stock registers it as `qti-haptics` but the motor is on the AW8697 (owner felt it with our driver). Not needed. |
| `jiiov_fp` (jiiov,fingerprint, okay): irq gpio23, reset gpio68, `ldo-supply = L16A` (3.3 V, `ldo-config 3300000`); `goodix_fp` (second-source G3S, same pins); `oplus_fp_common` ID pin gpio9 (`fp-id 0` = JIIOV_0302, `1` = Goodix G3S) | MISS-NODRV. Optical under-display sensor. Stock has **no HLOS SPI bus enabled** (all 20 `spi-geni` nodes disabled, `/sys/bus/spi/devices` empty): the image path belongs to TrustZone and the HLOS driver only does power, reset and IRQ. Not feasible on mainline (needs the vendor TA). The L16A range in ours is 2.704-2.96 V, stock 3.024-3.304 V; this only matters if FP is ever tried. |

### NFC
| stock | ours |
|---|---|
| `i2c@984000/nq@28` (qcom,nq-nci; chip from `/soc/nfc_chipset`: **NXP SN100T**): irq gpio111 (level), VEN gpio83, firmware gpio110, CLKREQ gpio7, no clock/supply properties | EQ for the parts `nxp-nci` uses (irq 111, enable 83, firmware 110). CLKREQ gpio7 is not used (no clock is requested from the PMIC, so fine). Pinctrl states are missing in ours (`nfc_int`, `nfc_enable`, `nfc_clk_req` active/suspend), which is optional. Note SN100T is an NCI 2.0 part; target detection already works (docs/27). |

### Charger / fuel gauge / VOOC / wireless
| stock | ours |
|---|---|
| `i2c@888000/bq27541-battery@55` (oplus,bq27541-battery, `qcom,batt_bq28z610`) | EQ (`ti,bq28z610`) |
| `i2c@994000/mp2650-charger@5c` (oplus,mp2650-charger), OTG enable = pm8150 gpio3 | DIFF: bus enabled, no driver. OTG VBUS as a gpio regulator on pm8150 gpio3, EQ. MISS-NODRV for the charger itself. |
| `i2c@994000/charge_pump-divider@68` (oplus,charge_pump-divider, hwid gpio33) | MISS-NODRV (chip not identified; 2:1 divider for VOOC) |
| `i2c@888000/rk826_fastcg@0a` (oplus,rk826-fastcg, VOOC MCU): reset gpio10, clock gpio121, data gpio122 (IRQ `mcu_data`), switch1 gpio82, switch1_ctr1 gpio119, asic_id gpio64 | MISS-NODRV (proprietary VOOC protocol) |
| `pm8150b@2/qcom,qpnp-smb5` (okay): `qcom,vbatt_num = <2>` (**2S battery**), `qcom,external_gauge`, `qcom,sec-charger-config = <1>`, `qcom,hvdcp-disable`, `qcom,qc3-disable`, `ship-gpio` gpio22, `ccdetect-gpio` gpio14, `chargerid_switch-gpio` gpio50, `usb-icl` 2 A, `batt_capacity_mah = 5000`, io-channels chg_mid/usb_in_i/sbux/vph/chg_temp/usb_temp/usb_supp_temp | DIFF: ours keeps `pm8150b_charger` (`qcom,pm8150b-charger`, a fork driver) **disabled; keep it that way**. The PM8150B buck is a 1S charger and the pack is 2S, charged by the MP2650. Stock uses SMB5 only for input detection (APSD), Type-C and the USB-in ADC. |
| `halo,hl6111r@25` (i2c15) | N/A: no driver bound on stock (`bus_i2c.txt` shows `2-0025 hl6111r` with no driver), so the wireless RX is not fitted |
| `qcom,smb1390@10` / `smb1390_slave@18` (i2c15) | N/A: the master @0x10 is absent from the stock i2c bus list (only `2-0018 i2c-pmic`); kona default |
| `/battery` | DIFF: ours `simple-battery` is empty. Stock: 2S, `vbatt_full_thr 4435` mV/cell, `vbatt_power_off 3300` mV/cell, `batt_capacity_mah 5000` (the gauge reports a design capacity of about 2465 mAh at pack level, docs/27). |

### USB / Type-C / PD
| stock | ours |
|---|---|
| `ssusb@a600000` dwc3 `dr_mode drd`, `maximum-speed super-speed-plus`, `hsphy@88e3000` (vdd L5A, vdda18 L12A, vdda33 L2A), `ssphy@88e8000` (qmp-dp-combo: core L9A, vdd L18A) | EQ (`usb@a6f8800`, the same rails) |
| `pm8150b@2/qcom,usb-pdphy@1700` + smb5 Type-C | EQ (`typec@1500` with pdphy reg 0x1700, `vdd-pdphy` = L2A) |
| `fsa4480@42` (i2c15): hs-det gpio11 | DIFF: ours `fcs,fsa4480` without a hs-det GPIO (audio side) |
| `/vendor/extcon_usb1` (linux,extcon-usb-gpio): **ID gpio91** (IRQ `vendor:extcon_usb1` in `/proc/interrupts`) | MISS (driver exists, but the Type-C port manager already gives the roles; not needed). **Conflict: our TFA9874 node claims gpio91 as `reset-gpios`.** |
| smb5 `ccdetect` gpio14 (IRQ `ccdetect-change`) | MISS (Oplus CC/water detect helper; not needed) |
| `ssusb@a800000` | disabled on stock too: EQ |
| `qcom,msm-eud@ff0000` | N/A |

### Storage
| stock | ours |
|---|---|
| `ufshc@1d84000`: vcc L17A, vccq L6A, vccq2 S4A, 2 lanes; `ufsphy_mem`: pll L9A, phy L5A | EQ |
| SD card | No sdhc node enabled on stock: the phone has no SD slot |

### SIM
| stock | ours |
|---|---|
| `oplus-gpio`: SIM2 detect = **pm8150 gpio10** (with pull states); `oplus_sim_detect` `Hw,sim_det = "modem_det"`; cmdline `simcardnum.doublesim=1 androidboot.opt_sim_count=2` | N/A for the AP: dual nano-SIM, and detection and hot-plug are done by the SDX55M. Optionally name pm8150 gpio10 in `gpio-line-names`. |
| `oplus_rf_cable`: RF cable detect gpio84 (IRQ `rf_cable_irq`) | N/A (factory RF test). Note that our disabled `pcie@1c08000` (pcie1) pinctrl covers gpio82/83/84 (VOOC switch, NFC VEN, RF cable): it must stay disabled. |

### Wi-Fi / BT
| stock | ours |
|---|---|
| `qcom,cnss-qca6390@b0000000`: WLAN_EN gpio20, aon = pm8150_s6, io = pm8150_s4, rfa1 = S5A (1.9 V), rfa2 = S8C (1.35 V); PCIe0 perst 79, clkreq 80, wake 81 | EQ (`qca6390-pmu` with the s6 override, PCIe0, `calibration-variant`) |
| `/vendor/bt_qca6390`: BT_EN gpio21, SW_CTRL gpio124, the same rails | EQ (`qcom,qca6390-bt` via the pmu) |
| `slim@3ac0000/qca6390` (btfmslim, BT audio over SLIMbus) | MISS (BT SCO/A2DP offload over SLIMbus; not needed for BlueZ host audio) |
| `qcom,wil6210` (okay on stock) | N/A: 60 GHz 11ad, not fitted on this phone |
| `/qca639x` (ours only) | **remove**: dead node, supplies from the absent PM8009 |

### Cellular modem (context for GNSS) and IPA
| stock | ours |
|---|---|
| `qcom,mdm0` (qcom,ext-sdx55m): errfatal in gpio1, status in gpio3, ap2mdm status gpio56 / errfatal gpio57, `qcom,sysmon-id 20`, `ssctl-instance-id 0x10`, link info `0306_02.01.00` | EQ in substance (`pmic@8` `qcom,ext-sdx55m-ctrl`, the same 4 GPIOs and pinctrl) |
| `qcom,pcie@1c10000` (pcie2): perst gpio85, clkreq gpio86, wake gpio87 | EQ |
| `qcom,ipa@1e00000`, `ipa_fws` (PAS 15), `ipa_uc` (PAS 27), `rmnet-ipa`, `ipa-mpm` | MISS-NODRV: the mainline IPA driver has no sm8250 entry (only sdx55/sm8350/...). Not needed for data if rmnet/mhi_net over the MHI IP_HW0 channels works (docs/39). |
| `qmi-tmd-devices`, `qmi-ts-sensors` (modem thermal mitigation and the 16 `modem-*-usr` zones) | MISS-NODRV (out-of-tree QMI TMD) |

### Thermal
| stock | ours |
|---|---|
| `tsens@c222000/c223000` | EQ (`thermal-sensor@c263000/c265000`, 28 zones) |
| PMIC temp alarms (pm8150/pm8150b/pm8150l) | EQ |
| ADC_TM zones: `xo-therm-usr` (pm8150 0x4c), `skin-therm-usr` (pm8150 0x4d), `mmw-pa1-usr` (pm8150 0x4e), `4g_pa_therm-usr` (pm8150b 0x4d), `conn-therm-usr` (pm8150b 0x4f), `sc_mos_temp-usr` (pm8150b 0x53), `camera-therm-usr` (pm8150b 0x54), `4g-5g-pa-therm-usr` (pm8150l 0x4d), `skin-msm-therm-usr` (pm8150l 0x4e), `mmw-pa2-usr` (pm8150l 0x4f), `board_temp-usr` (pm8150l 0x54) | **MISS** (adc-tm disabled, no channels) |
| `bcl@1d00` (pm8150b), `bcl@3d00` (pm8150l), `bcl-soc` + the `*-bcl-*`, `*-vbat-*`, `*-ibat-*`, `*-vph-*` zones | MISS-NODRV (no BCL driver in the fork) |
| `lmh_isense_cdsp`, `limits-dcvs` | EQ in function: EPSS `dcvsh` IRQs are in `sm8250.dtsi`'s cpufreq node |
| `shell_front/frame/back` (oplus,shell-temp, virtual) | N/A |

### PMIC misc / RTC
| stock | ours |
|---|---|
| `pm8150_rtc` (qcom,pm8941-rtc, read-only like ours) | EQ. Optional: `rtc-pm8xxx` supports an `nvmem-cells` "offset" in SDAM (stock `pm8150@0/sdam@b100`), which would make the RTC settable. It needs a free SDAM byte range first; do not guess. |
| vadc channels (17 extra, see 3.4) | MISS |
| `qcom,pbs@7200`, `sdam-qnovo@b000`, `revid` | N/A |
| `pm8009@a` (+ RPMh ldof/smpf) | stock probe fails: **not fitted**. Ours: delete `regulators-2`. |
| `regulator-dbb1` (`vdd_tof`, pm8009 gpio1) | N/A (no ToF, no PM8009) |
| PMIC GPIO analog states: pm8150b gpio1/gpio8 (smb5 ADC), gpio7/gpio12 (vadc), pm8150l gpio5 (smb5), gpio7 (vadc) | MISS (needed with the ADC channels behind them, see 3.4) |

### Remoteprocs / firmware names (stock `qcom,pil-tz-generic`)
| stock (firmware-name, PAS id, region) | ours |
|---|---|
| `lpass@17300000` "adsp" 1, pil_adsp 0x91b00000 | EQ (`qcom/sm8250/realme/bitra/adsp.mdt`, adsp_mem 0x91b00000) |
| `ssc@5c00000` "slpi" 12, 0x90600000 | EQ |
| `turing@8300000` "cdsp" 18, 0x8f200000 | DIFF: disabled. Region EQ (`cdsp_mem` 0x8f200000). Enable with `firmware-name`. |
| `venus@aab0000` "venus" 9, 0x8e800000 (+ `qcom,vidc` okay on stock) | DIFF: `video-codec@aa00000` disabled, region EQ (`video_mem`). Enable with the stock firmware (section 3.6). |
| `kgsl-hyp` "a650_zap" 13 | EQ |
| `npu@9800000` "npu" 23, `cvpss` "cvpss" 26, `spss` "spss" 14, `ipa_fws` 15, `ipa_uc` 27 | N/A or MISS-NODRV (no NPU/CVP/SPSS drivers upstream) |
| external modem | no MPSS on this SoC; SDX55M firmware over MHI (docs/39) |

### Reserved memory (stock vs ours)
All fixed carve-outs match base and size exactly (hyp, xbl_aop, cmd-db, smem, removed, every PIL region, the cdsp secure heap, cont_splash, ramoops). Differences:

| stock region | base / size | ours |
|---|---|---|
| `res_xbl_uefi_log_region@80880000` | 0x80880000 / 0x14000, no-map | **missing** (the gap between cmd-db and smem is mapped RAM) |
| `dfps_data_region@9e300000` | 0x9e300000 / 0x100000 | missing (bootloader-to-display data) |
| `disp_rdump_region@9c000000` | 0x9c000000 / 0x800000 | covered by `framebuffer_mem` |
| `kboot_uboot_logmem@0x9FE00000` (oplus,xbl_uefi_kbootlog) | 0x9fe00000 / 0x200000, no-map | **missing** |
| ramoops | 0xb0000000 / 0x400000 | 0x3ff000 (intentional, docs/18) |
| dynamic pools (cma 32 MB, qseecom 20 MB, qseecom_ta 16 MB, secure_display 164 MB, cnss_wlan, adsp/cdsp/sdsp, mem_dump, sp, user_contig) | | N/A (Android ION/qseecom heaps). Ours has the `fastrpc` dynamic pool only. |

The memory node is equivalent: stock `0x80000000+0x39900000`, `0xc0000000+0x140000000`, `0x200000000+0x180000000`, which is the same span as ours `0xc0000000+0x2c0000000`.

### CPU / bus / interconnect
- cpufreq: stock `qcom,cpufreq-hw-epss`, ours `qcom,sm8250-cpufreq-epss`. EQ apart from the **missing 3187200 kHz cpu7 OPP** (0.3).
- Stock memlat/bwmon/devbw (`qcom,arm-memlat-*`, `bimc-bwmon4/5`, `devbw`): ours has `pmu@9091000` (llcc-bwmon) and `pmu@90b6400` (cpu-bwmon), plus interconnect OPPs. EQ in function.
- `qcom,lpm-levels`: ours uses PSCI idle states. N/A.
- TrustZone: `qseecom@82400000`, `smcinvoke`, `qcom,qsee_irq`, `spcom`/`spss_utils`. N/A: only `qcom,scm` is needed; no uefisecapp on phones.

---------------------------------------------------------------------------------------------------

## 2. GPIO cross-check (TLMM), discrepancies only
From `stock_gpio.txt` vs `ours_gpio.txt` (enabled consumers only).

| GPIO | stock owner | ours | verdict |
|---|---|---|---|
| 47 | aw8697 IRQ | unused | **bug**: should be the haptics IRQ |
| 118 | smb5 `charger_error_default` (PM8150B charger) | aw8697 IRQ + pull-up | **bug** |
| 125 | panel `qcom,platform-panel-vout-gpio` | unused | **bug**: panel AVDD enable |
| 8 | unused (orphan pinctrl only) | panel_vout pinctrl (output high/low) | **wrong pin** |
| 91 | USB ID detect (`extcon_usb1`) | TFA9874 top `reset-gpios` (driver ignores it) | remove |
| 99 | CAM MCLK5 | TFA9874 bottom `reset-gpios` (ignored) | remove |
| 100 | panel ESD error flag | unused (in ours it is a CCI pin) | optional (panel driver) |
| 23 / 68 / 9 | fingerprint irq / reset / ID | unused | N/A |
| 7 | NFC CLKREQ | unused | fine |
| 10, 64, 82, 119, 121, 122 | VOOC MCU | unused | needs a driver |
| 14, 22, 50, 6, 15 | smb5 ccdetect / ship / chargerid / input_pg / charger_int | unused | not needed |
| 33 | charge-pump hwid | unused | needs a driver |
| 65 | DP USB-plug CC | unused | DP bring-up |
| 63, 112 | PM8008 IRQ / enable (camera) | unused | camera analyst |
| 1, 3, 56, 57, 85-87, 20, 21, 124, 38, 39, 66, 72, 75, 79-81, 83, 110, 111 | | match | EQ |

---------------------------------------------------------------------------------------------------

## 3. Prioritized change list

### A. Easy, DT only (most valuable first)

**3.1 Haptics IRQ to gpio47** (`sm8250-realme-bitra.dts`)
- Evidence: stock `/soc/i2c@a8c000/aw8697_haptic@5A irq-gpio = <0x65 0x2f 0>`, pinctrl `aw_haptics/aw_irq_gpio_default` (`pins = "gpio47"`, `bias-pull-up`, `input-enable`, drive 2); `/proc/interrupts`: `msmgpio 47 Edge aw8697`.
- Change:
  ```dts
  &aw_irq_gpio_default { pins = "gpio47"; };
  &i2c11 { haptics@5a { interrupts-extended = <&tlmm 47 IRQ_TYPE_EDGE_FALLING>; }; };
  ```
- Driver: `drivers/input/misc/aw8695-haptics.c` (`awinic,aw8697`).
- Also review the 8T f0 and drive values: stock gives no DT values, so the bitra LRA may have a different f0. Use the driver's f0 detection.

**3.2 Panel vout GPIO 125**
- Evidence: stock `qcom,mdss_dsi_oppo21619samsung_ams662zs01_1080_2400_cmd_dvt` (the panel the stock cmdline selects, `msm_drm.dsi_display0=..._cmd_dvt`) has `qcom,platform-panel-vout-gpio = <0x65 0x7d 0>`. The gpio8 `pmx_sde/panel_vout_*` states exist but no enabled node uses them.
- Change: in `&display_panel` add `vout-gpios = <&tlmm 125 GPIO_ACTIVE_HIGH>;` and change `panel_vout_default`/`panel_vout_suspend` to `pins = "gpio125"`. If gpio125 must stay high in suspend, drop the sleep state.
- Driver: `panel-samsung-ams662zs01.c` already does `devm_gpiod_get_optional(dev, "vout", GPIOD_OUT_HIGH)`.
- Check first: read `/sys/kernel/debug/gpio` on mainline (gpio125 should be `out hi`, set by the bootloader).
- Also for the panel, optional: ESD flag gpio100 as an IRQ in the panel driver, and stock status read DCS 0x0a == 0x9f.

**3.3 cpu7 3.19 GHz OPP**
- Evidence: stock dmesg `qcom_cpufreq_hw_read_lut ... Frequency[3187200]`; docs/34 shows row 20 = 3187 MHz; known-issues "failed to update OPP for freq=3187200".
- Change:
  ```dts
  &cpu7_opp_table {
          opp-3187200000 {
                  opp-hz = /bits/ 64 <3187200000>;
                  opp-peak-kBps = <8368000 51609600>;
          };
  };
  ```
- Driver: `qcom-cpufreq-hw.c` (needs an exact OPP match when interconnect scaling is on).
- Thermal side: the existing cpu7 passive trips at 90/95 C cover it.

**3.4 ADC thermistors, ADC_TM and thermal zones** (`qcom-spmi-adc5`, `qcom-spmi-adc-tm5`, bindings `dt-bindings/iio/qcom,spmi-vadc.h`)
- Stock channels (all `qcom,ratiometric`, pre-scaling 1:1 unless noted), from `vadc@3100/*`:
  - pm8150 (`pm8150_adc`): `ADC5_XO_THERM_100K_PU` 0x4c xo_therm, `ADC5_AMUX_THM1_100K_PU` 0x4d skin_therm, `ADC5_AMUX_THM2_100K_PU` 0x4e pa_therm1, `ADC5_VPH_PWR` 0x83 (1:3), `ADC5_VCOIN` 0x85 (1:3).
  - pm8150b (`pm8150b_adc`): 0x4b bat_id, 0x4d 4g_pa_therm, 0x4e smb1355_therm (not fitted, skip), 0x4f conn_therm, `ADC5_AMUX_THM4_100K_PU` 0x50 usb_temp_adc, `ADC5_GPIO2_100K_PU` 0x53 sc_mos_temp, `ADC5_GPIO3_100K_PU` 0x54 camera_flash_therm, `ADC5_GPIO4_100K_PU` 0x55 usb_supplementary_temp, `ADC5_SBUx` 0x99 chg_sbux (1:3), `ADC5_MID_CHG_DIV6` 0x1e (1:6), `ADC5_GPIO1` 0x12 board_id (ratiometric), `ADC5_AMUX_THM2` 0x0e smb1390_therm (skip), 0x83 vph_pwr.
  - pm8150l (`pm8150l_adc`): 0x4d 4g_5g_pa_therm, 0x4e skin_msm_therm, 0x4f pa_therm2, 0x54 board_temp, `ADC5_GPIO3` 0x14 colorctrl_voltage_adc, 0x83 vph_pwr.
- ADC_TM channels (stock `adc_tm@3500/*`):
  - pm8150: 0x4c, 0x4d, 0x4e
  - pm8150b: 0x4d, 0x4f, 0x53, 0x54
  - pm8150l: 0x4d, 0x4e, 0x4f, 0x54
- Thermal zones: names as listed in section 1. Stock trips are only 125 C "passive" placeholders, because userspace thermal-engine did the real policy.
- Suggested mainline policy: `skin-therm` passive about 45 C bound to cpu4-7 and the GPU, and `conn-therm`/`usb_temp` critical (connector overheat).
- PMIC GPIO analog pinctrl for the GPIO-based channels: stock `gpio7_adc_default` and `gpio12C_adc_default` on pm8150b, `gpio7_adc_default` on pm8150l, `gpio1_adc_default`/`gpio8_adc_default` on pm8150b and `gpio5_adc_default` on pm8150l (smb5). Copy their configs from `stock.dts`; the list is in `stock_pmic_gpio.txt`.

**3.5 Rear flash/torch** (`leds-qcom-flash`, compatible `qcom,pm8150l-flash-led`, `qcom,spmi-flash-led` from `sm8250.dtsi`/`pm8150l.dtsi`)
- Evidence: stock `pm8150l@5/qcom,leds@d300` okay. Channels:
  - `flash_0`: `qcom,id 0`, current 1100 mA, max 1500 mA, ires 12.5 mA
  - `flash_1`: id 1, 1000 mA / max 1500 mA
  - `torch_0`/`torch_1`: 300 mA, max 500 mA
  - `led_switch_2` mask 3 (both channels)
  - every `qcom,camera-flashN` uses `flash-source = <flash_0 flash_1>` and `torch-source = <torch_0 torch_1>`
  - `/proc/interrupts` has the `qpnp_flash_led_*` IRQs
- Change:
  ```dts
  &pm8150l_flash {
          status = "okay";
          led-0 {
                  function = LED_FUNCTION_FLASH;
                  color = <LED_COLOR_ID_WHITE>;
                  led-sources = <1>, <2>;
                  led-max-microamp = <300000>;
                  flash-max-microamp = <1000000>;
                  flash-max-timeout-us = <1280000>;
          };
  };
  ```
  Check how the driver splits current over two sources before raising the values.
- docs/27: there is no notification LED (the stock tri-led nodes are unused kona defaults).

**3.6 CDSP and Venus**
- Evidence: stock `qcom,turing@8300000` firmware "cdsp" PAS 18, region `pil_cdsp_region` 0x8f200000/0x1400000. Ours has `cdsp_mem` at the same address and size, but disabled.
- Change (CDSP): `&cdsp { firmware-name = "qcom/sm8250/realme/bitra/cdsp.mdt"; status = "okay"; }`. The firmware was already extracted (docs/27). Driver: `qcom_q6v5_pas` (`qcom,sm8250-cdsp-pas`).
- Venus: stock `qcom,venus@aab0000` "venus" PAS 9, `pil_video_region` 0x8e800000/0x500000 = our `video_mem`. Change: `&venus { firmware-name = "qcom/sm8250/realme/bitra/venus.mbn"; status = "okay"; }`, using the OEM-signed venus from the stock firmware partition. Driver: `venus` or `iris` (`qcom,sm8250-venus`).

**3.7 Remove the PM8009 description**
- Evidence: stock dmesg `rpmh_regulator_probe: smpf1|smpf2|ldof1..ldof7: could not find RPMh address for resource` and `pm8009@a: Register read failed`.
- Change: `/delete-node/ &vreg_f;` (or `status = "disabled"` on `regulators-2`) and `/delete-node/ &qca639x;`.
- Camera rails: PM8008 on i2c2 0x8/0x9 (`qcom,pm8008`, driver `qcom-pm8008`), for the camera analyst.

**3.8 Reserved memory**
- Add the two no-map bootloader regions:
  - `memory@80880000 { reg = <0x0 0x80880000 0x0 0x14000>; no-map; }`, the XBL UEFI log (stock `res_xbl_uefi_log_region`)
  - `memory@9fe00000 { reg = <0x0 0x9fe00000 0x0 0x200000>; no-map; }`, the Oplus `kboot_uboot_logmem`
- Optional: `dfps_data` at 0x9e300000/0x100000.
- Low risk: today Linux can allocate pages that the bootloader writes on the next boot, which matters for kexec and pstore-like reuse. It could also matter if XBL reuses the area after a warm reset.

**3.9 Clean-ups**
- Delete `reset-gpios` from both `tfa9874@34/35` (stock has none; gpio91 is USB ID, gpio99 is CAM MCLK5). `tfa989x.c` does not read them, so this is only correctness and conflict avoidance. Pass this to the audio analyst too.
- Fill `/battery`: 2S pack, `voltage-max-design-microvolt = <8870000>` (2 x 4435 mV), `voltage-min-design-microvolt = <6600000>` (2 x 3300 mV), `charge-full-design-microamp-hours = <2500000>` (pack level; the gauge reports about 2465 mAh). Add `monitored-battery = <&battery>` on the bq28z610.
- NFC pinctrl states: irq 111 pull-down input, VEN 83 / FW 110 outputs, CLKREQ 7 input.
- Optional `gpio-line-names` for documentation: pm8150 gpio10 SIM2 detect, gpio3 MP2650 OTG enable, tlmm 14 ccdetect, 22 ship, 91 USB ID, 100 panel ESD.

### B. Needs new driver work

1. **MP2650 charger driver** (i2c5 0x5c; OTG enable pm8150 gpio3). This is the only way to set the charge current safely; today the bootloader's 300 mA is in effect (docs/26). Stock: `oplus,mp2650-charger`. Status registers are already readable (`tools/mp2650-status.py`). No mainline driver exists.
2. **VOOC / SuperVOOC**: RK826 MCU (i2c16 0x0a, GPIOs 10/82/119/121/122/64) and the charge-pump divider (i2c5 0x68, hwid gpio33). Large proprietary protocol; lowest return.
3. **Panel extras**: HBM (stock `hbm-on`/`hbm-enter-switch` DCS sets: `0x53 0xe0` plus `0x51 0x07ff`), AOD, DC dimming, ESD recovery via gpio100. All of it lives in `panel-samsung-ams662zs01.c`.
4. **BCL** (pm8150b `bcl@1d00`, pm8150l `bcl@3d00`): no driver in the fork. Brown-out protection would be nice but is not required.
5. **QMI TMD/TS** for modem thermal mitigation (`qmi-tmd-devices`, `qmi-ts-sensors`), once the modem runs. Out-of-tree only.
6. **RTC offset in SDAM** (`rtc-pm8xxx` already supports an nvmem "offset"). This is driver-ready, but it needs a verified free SDAM range; do not write SDAM blindly.
7. **Fingerprint (Jiiov JV0302 optical, Goodix G3S as second source)**: infeasible, because the TZ owns the sensor bus and the matcher TA.
8. **AP IPA for sm8250**: not needed if rmnet/mhi_net over MHI works (docs/39). The upstream IPA driver has no sm8250 data.

---------------------------------------------------------------------------------------------------

## 4. GNSS: where it comes from and what mainline needs

**Conclusion: the GPS/GNSS engine is in the external Snapdragon X55 (SDX55M) modem.** The Android GNSS HAL reaches it as a QMI LOC client (QMI service 0x10) over QRTR, and on this phone QRTR to the modem runs over the MHI IPCR channel on PCIe2. There is no standalone GNSS chip, no AP-side GNSS DT node, and no LNA, TCXO or antenna GPIO on the AP. The SLPI is only an optional sensor-assist source (izat `slim_daemon`).

Evidence:
- `tr/tr/gnss.txt` (`android.hardware.gnss@2.1-service-qti`):
  - It loads `libloc_api_v02.so`, `libqmi_cci.so`, `libmdmdetect.so` and `libperipheral_client.so`, and opens `AF_QIPCRTR` sockets.
  - It sends QRTR `NEW_LOOKUP` for **service 0x10 (QMI LOC)**. The packet is `sendto(..., "\n\0\0\0\20\0...", ...)` to the name service at node 1 port 0xfffffffe.
  - It asks the service locator (service 0x40 at APPS port 0x404e) for **`gps/gps_service`**, and the answer is domain **`mdm/modem/root_pd`**. The reply is `recvfrom(11, "...\22\34\0\1\21mdm/modem/root_pd\245...")`.
  - It then reads `/sys/bus/esoc/devices/esoc0/esoc_name` = `SDX55M`, `esoc_link` = `PCIe` and `esoc_link_info` = `0306_02.01.00`.
  - The LOC lookups at boot return empty (cmd 4 with service 0) because they run before the modem is powered. dmesg shows the modem powering on at 7.9 s and the PCIe RC2 link at 8.08 s.
- `loc_launcher.txt`: the same QRTR lookup of service 0x10. It reads `izat.conf`, `gps.conf` and `sap.conf` and `/sys/devices/soc0/soc_id`.
- `etc/gps.conf`: `MODEM_TYPE = 1` (external modem), `LPP_PROFILE = 2`, `CAPABILITIES=0x17`, `NMEA_PROVIDER=0` (NMEA generated by the modem). `gnss_antenna_info.conf` only holds QTI sample values.
- `dumpsys_location`: `GNSS Hardware Model Name: qcom;`. The GPS provider was never started in the capture, so there is no fix data.
- `lshal`: `android.hardware.gnss@2.1` and `vendor.qti.gnss@4.0::ILocHidlGnss`, both hosted by the same QTI HAL.
- `stock.dts` has no `gnss`, `gps`, `lna` or `tcxo` nodes. getprop `ro.baseband = mdm`, `ro.boot.baseband = mdm`.

What mainline needs. Nothing in the DT. The work is entirely in the modem bring-up (docs/39):
1. The modem in mission mode with its EFS/MCFG served. docs/39 says TFTP instance 3 (`mdm/mpss`) is the missing piece; the GNSS engine will not run either until the modem stays up.
2. QRTR over MHI IPCR (`qrtr-mhi`, channels 20/21; already added to the bitra channel table). The LOC service should then appear in `qrtr-lookup` as service 16 on the modem's node, among the roughly 40 services seen on nodes 2/3.
3. Userspace. Two options:
   - (a) ModemManager with libqmi (`mmcli -m any --location-enable-gps-nmea --location-enable-gps-raw`). MM speaks QMI LOC and supports QRTR modems. Then `gpsd` or GeoClue (`geoclue` with the ModemManager source).
   - (b) The MHI "NMEA" channel, if the modem exposes it. The fork's `mhi_wwan_ctrl` maps "NMEA" to a WWAN NMEA port. Stock's `NMEA_PROVIDER=0` suggests the modem side does generate NMEA. Check whether the SDX55 firmware offers NMEA channels 14/15 (some SDX55 tables use 14/15 for NMEA, others for QMI).
4. Optional: XTRA assistance data (`xtra-daemon`, `NTP_SERVER=time.xtracloud.net`), injected through QMI LOC (MM supports `--location-inject-assistance-data`). Time and position injection speed up TTFF.
5. The `pd-mapper` "gps/gps_service" domain is only used by the QTI HAL for PDR notifications; MM and libqmi do not need it.

---------------------------------------------------------------------------------------------------

## 5. Not applicable / confirmed absent on bitra
- IR blaster, hall sensor, alert slider or tri-state key: no nodes in the stock DT, and none in the input list (`qpnp_pon`, `touchpanel`, `touchpanel_kpd`, `qti-haptics`, `gpio-keys`, headset jacks).
- SD card slot, wireless charging RX (hl6111r unbound), 60 GHz Wi-Fi (wil6210), ToF (`vdd_tof` on the absent PM8009), the SMB1390 master, and the notification LED.
- Downstream-only infrastructure:
  - memory and bus: msm-bus/devbw/memlat, ION, mem-offline, mem_dump, msm-rtb, msm-imem
  - debug: iommu-debug, DCC
  - security: qseecom, smcinvoke, spcom, spss
  - compute: NPU, CVP
  - other drivers: TSPP, kryo-erp, core-hang-detect
  - Oplus helpers: devinfo, track-charge, battery_log, sensor-devinfo (handled by our own driver)
