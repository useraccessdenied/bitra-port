# Charging, USB PD and VOOC on bitra: stock-stack capture analysis (2026-11-28)

Static analysis only. Nothing touched the phone. Inputs: the 12-minute read-only capture in
`scratchpad/chg/` (trace.txt, dmesg.txt, usb_pd logs, 360 snapshots, interrupts.txt), the stock DT
(`scratchpad/survey/stock.dts`, boot dmesg `survey/dmesg.txt`), the LineageOS A16 vendor kernel
(`android/roms/lineageos/a16/kernel/realme/sm8250/drivers/power/oplus/`, `drivers/usb/pd/`) and the mainline fork.

Helper scripts (stdlib Python, run with `python3 -I`, read-only) are in
`scratchpad/tools/`: `snapdiff.py` (snapshot diffs), `i2cparse.py` (ftrace i2c events -> register
transactions, output `tools/i2c_tx.txt`), `pddec.py` (PD PHY SPMI traffic -> decoded PD messages,
output `tools/pd_decoded.txt`).

Clock mapping: `wall = 16:37:40.870 + (uptime - 2214.01 s)` (snapshot s0000 header).

## 0. Summary of the main findings

1. **Every attach in this capture was a USB PD source** (Mac, a Lenovo PD 3.0 + PPS charger, a Xiaomi PD 3.0 charger).
   No non-PD (BC1.2/plain 5 V) adapter was seen: all 5 attaches have `APSD=UNKNOWN PD=1/2` and a Source_Capabilities message.
   The 16:41:14 snapshot with 500 mA is a contact bounce while inserting the Xiaomi charger (attach 2428.551, detach 2428.758, real attach 2429.577).
2. **The stock PD engine always requests PDO1 = 5 V / 3 A** (RDO `0x1304b12c`) for every charger, including the one with 9/15/20 V and PPS 5-11 V / 5-21 V.
   PPS is never used: the policy engine selects PDO1 unconditionally (`pd_eval_src_caps()` -> `pd_select_pdo(pd, 1, 0, 0)`), and the Oplus code returns early because this build has no PPS charge pump.
   A 9 V request (`oplus_pdo_select(9000, 2000)`) only happens when the per-cell voltage is below `vbatt_pdqc_to_9v_thr` (no DT property, driver default **4000 mV**); with a full battery (4.39-4.42 V/cell) it never triggered.
3. **The charger is the MP2650-family buck-boost (it identifies as MP2762A, REG15 = 0x1d) on i2c-8 @0x5c, fully driven by software.**
   The PM8150B buck is permanently suspended by the stock driver (`USBIN_CMD_IL 0x1340 = 0x01`, `BATTERY_CHARGER_STATUS_1 0x1006 = 0x47` = DISABLE_CHARGE in 1395/1395 reads). The PM8150B only does Type-C, the PD PHY, BC1.2 detection (APSD) and the ADC.
4. **The "charge pump" at i2c-8 @0x68 is a MAX77932 2:1 divider** (boot log: `reg16 value is 0x60, hwid = 0x60`, work_mode auto) that makes VPH (about 4.35 V) from the 2S battery/VSYS (about 8.8 V).
   It is the system power rail, not a fast-charge path. Stock software only reads it. This corrects dt-gap.md, which calls it a "2:1 divider for VOOC".
5. **The RK826 VOOC MCU (i2c-10 @0x0a) gets zero I2C transactions in the whole window.** Without a VOOC adapter, its only activity is a 10 ms reset pulse (tlmm 10) plus "normal mode" on the D+/D- switch lines (tlmm 82, 119) at each unplug of a DCP-class charger.
6. Stock charging policy seen: **Mac** = SDP class (PD source with the USB-comm bit): ICL 500 mA, charge current 1100 mA. **Lenovo/Xiaomi** = DCP class: ICL request 1800 mA, software AICL stops at 1500 mA, charge current 1100 mA, then **2000 mA** after 0.75 s (`pd_temp_normal_fastchg_current_ma`). CV = 8870 mV requested, which the register rounds to **4425 mV/cell (REG04 = 0x73)**.
7. Battery: BQ28Z610 reports FCC 1340-1387 mAh of 2465 mAh design (SOH register 0x2e = 57 %), 1698 cycles, cells 4.39-4.42 V, temperature 38-40 C.
   It is a worn pack, so mainline should start with conservative limits.

## 1. Timeline (plug and unplug, charger type, stock response)

| # | wall clock (uptime) | event | charger identity (PD Discover Identity VID) | power_supply | stock response |
|---|---|---|---|---|---|
| 0 | before 16:37:40 (attached at boot, usb_pd_0 at up 1443-1470) | Mac attached | Apple, VID 0x05ac, PD 3.0, 1 PDO 5 V/3 A, USB comm + DRP + DRD | usb online, real_type USB_PD, pd_active=1, pc_port online, ac 0 | ICL 500 mA, charge current 1100 mA, status Full |
| 1 | 16:38:40.48 (2273.62) | unplug Mac | | usb 0, Discharging, main/force_main_fcc 1500000 | `oplus_chg_variables_reset`, PM8150B Type-C set to sink-only (0x1544 = 0x02) |
| 2 | 16:38:50.31 (2283.445) | plug Mac | Apple | usb_pd, pd_active=1, pc_port 1, current_max 3 A | `charger_type=4` (SDP), mp2650 init, ICL 500 mA (`setting 00`), charge current 1100 mA, AICL ends at 500 mA (chg_vol 5075 mV) |
| 3 | 16:39:46.01 (2339.150) | unplug Mac | | | |
| 4 | 16:40:04.25 (2357.389) | plug **Lenovo PD+PPS** | VID 0x17ef (Lenovo), PD 3.0, 6 PDOs incl. 2 PPS APDOs | usb_pd, **pd_active=2**, ac online 1 | `charger_type=5` (DCP class), ICL request 1800, software AICL 500->800->1000->1200->1500 mA (ends at 1500 because the request is below 2000), charge current 1100 then 2000 mA at 2358.24 |
| 5 | 16:40:56.75 (2409.887) | unplug Lenovo | | | `reset_fastchg_after_usbout`: switch normal mode, RK826 reset pulse |
| 6 | 16:41:15.41-.62 (2428.551-2428.758) | contact bounce (plugin, detach 0.2 s later) | | snapshot 16:41:14 shows ICL 500000 | RK826 reset pulse again |
| 7 | 16:41:16.44 (2429.577) | plug **Xiaomi PD** | VID 0x2717 (Xiaomi), PD 3.0, 4 fixed PDOs 5/9/15/20 V | usb_pd, pd_active=1, ac online 1 | same as #4: ICL 1500 mA after AICL, charge current 1100 then 2000 mA (2430.496) |
| 8 | 16:41:54.24 (2467.380) | unplug Xiaomi | | | RK826 reset pulse |
| 9 | 16:42:47.56 (2520.700) | plug Mac (stays until the end, 16:59:50) | Apple | Rp first medium then high; usb_pd, pd_active=1, pc_port 1 | as #2: ICL 500, charge current 1100; `battery/status` Full from 16:43:53 (2586.6); "Battery full by sw" at 2722.07 |

Measured values from the snapshots (oplus sign: `battery/current_now` negative = charging, in mA):

| session | VBUS (usb/voltage_now, from MP2650 REG1C) | input current (usb/input_current_now, MP2650 REG1E) | battery current | battery V (2S, per-cell avg by oplus) |
|---|---|---|---|---|
| Mac (#0, #2, #9) | 4.690-4.702 V | 475-500 mA (at the 500 mA ICL) | -100 to -171 mA (top-off) | 4.39-4.42 V/cell |
| Lenovo (#4) | 4.48-4.58 V (4.975 V unloaded at AICL start) | 550-1487 mA | -133 to -195 mA | 4.36-4.42 V |
| Xiaomi (#7) | 4.54-4.66 V | 531-1356 mA | -147 to -186 mA | 4.36-4.42 V |
| unplugged | n/a | 0 | +66 to +183 mA (discharge) | 4.34-4.36 V |

Because the battery was full, the charge current never exceeded a top-off of about 150-190 mA. The input current above that is system load. The charge-current settings (1100/2000 mA) were never exercised, so round 2 is needed (section 6).

Other observations:
- The Mac does PD 3.0 collision avoidance: every about 43 s it switches Rp to 1.5 A ("SinkTxNG", `typec mode is 7`) and sends an Alert `0x02100000` (battery status change). The phone answers Get_Status, and Rp goes back to 3 A 15 ms later. This explains the periodic "Type-C Source (medium - 1.5A)" lines and the single `usb/current_max=1600000` snapshot at 16:49:01.
- `main/force_main_fcc` / `force_main_icl` and PM8150B FCC writes (0x1061: 0x1e -> 0x20 -> 0x22 -> 0x24 -> 0x26 -> 0x28, 1 s apart, i.e. the smb5 FCC stepper 1500 -> 2000 mA) still happen at every plug. They have no effect because PM8150B USBIN is suspended (section 3).

## 2. USB PD: negotiation per charger (decoded from the PD PHY register traffic)

The trace has every PD PHY SPMI access (SID 2, 0x17xx). The RX buffer (0x1780..) and the TX header/data (0x1760/0x1762..) were decoded with `tools/pddec.py`. These reads happen in IRQ context and are attributed to whatever task was running (surfaceflinger, binder, cat...), so the "ignore comm=cat" rule must not be applied to 0x17xx.

### Mac (Apple, VID 0x05ac)
```
RX Source_Capabilities rev3.0 n1  PDO1 3f01912c Fixed 5000mV 3000mA  (DRP, USB suspend, unconstrained, USB comm, DRD)
TX Request RDO 1304b12c  pos=1 op=3000mA max=3000mA USB-comm=1 NoSuspend=1
RX Accept (+7 ms)  RX PS_RDY (+35 ms)
TX VDM Discover Identity REQ -> ACK: ID header d50005ac (VID 0x05ac), product 0x7308..., 
TX Discover SVIDs -> ACK: ff01 (DisplayPort), 05ac (Apple);  TX Discover Modes ff01 -> 00001c46
RX Source_Capabilities again (2f01912c, unconstrained bit dropped) -> same Request
RX Get_Sink_Cap  -> TX Sink_Caps: 2601912c 5V/3A, 0002d12c 9V/3A, 0003c0e1 12V/2.25A
RX Get_Source_Cap -> TX Source_Caps: 36019096 5V/1.5A
RX Get_Source_Cap_Ext -> TX Source_Cap_Ext; Get_Sink_Cap_Ext -> Not_Supported
RX Get_Battery_Cap / Get_Battery_Status -> answered; Get_Status, Get_Manufacturer_Info -> Not_Supported
periodic: RX Alert 02100000 -> TX Get_Status -> RX Status 00008006 00000000  (every ~43 s)
```

### Lenovo 65 W PD 3.0 + PPS (VID 0x17ef), attach 2357.389
```
2357.4868 RX Source_Capabilities rev3.0 n6:
   PDO1 0a11912c Fixed  5000mV 3000mA (unconstrained, DRD)
   PDO2 0012d12c Fixed  9000mV 3000mA
   PDO3 0014b12c Fixed 15000mV 3000mA
   PDO4 00164145 Fixed 20000mV 3250mA
   PDO5 c8dc323c PPS 5000-11000mV 3000mA
   PDO6 c9a4323c PPS 5000-21000mV 3000mA
2357.4875 TX Request 1304b12c (PDO1, 5 V/3 A)        <- 0.7 ms after RX
2357.4936 RX Accept   2357.7796 RX PS_RDY (286 ms)
2357.7806 TX Discover Identity -> ACK VID 0x17ef (product type DFP=3 "power brick")
2357.7873 TX Discover SVIDs -> RX Not_Supported; adapter sends its own Discover SVIDs -> we answer Not_Supported
```
`usb/pd_active=2` (PPS present). No PPS request ever: no `Request` with an APDO position, no `Get_PPS_Status`, no periodic re-request (PPS needs a request at least every 10 s).

### Xiaomi PD 3.0 (VID 0x2717), attach 2429.577
```
2429.7595 RX Source_Capabilities rev3.0 n4: 5V/3A (0a01912c), 9V/3A, 15V/3A, 20V/3.25A
2429.7605 TX Request 1304b12c (PDO1)  -> Accept, PS_RDY (+130 ms)
Discover Identity ACK VID 0x2717, Discover SVIDs ACK 0x2717
```

### Common facts
- **PD revision 3.0** with every source (header spec-rev bits = 10b). The phone (sink) always runs as **UFP/sink**. No PR_Swap, DR_Swap, VCONN_Swap or FR_Swap was seen. No Hard Reset and no Soft Reset: the PD PHY `sig-tx`/`sig-rx` IRQ counts are 0, and `msg-tx-failed`/`msg-tx-discarded`/`msg-rx-discarded` are 0 (interrupts.txt).
  The log text `psy_changed: hard reset: typec mode:8` is only a debug label in `policy_engine.c` for "VBUS present while in SNK_DISCOVERY". It is not a Hard Reset.
- The phone sends **Discover Identity/SVIDs as UFP**. This is the Oplus hook: if the adapter answers with **SVID 0x22D9 (Oplus)**, `oplus_usbpd_connect_cb()` sets `pd_svooc = true` and the charger switches to the SVOOC path over a C-to-C cable (`policy_engine.c:1502`, `oplus_battery_msm8250.c:16096`). Here: Lenovo answered Not_Supported and Xiaomi answered 0x2717, so the log shows `oplus_chg_fast_switch_check: voocphy use PD,switch return` every 5 s.
- **Why always 5 V:** `pd_eval_src_caps()` selects PDO1 immediately. A higher contract only comes from `oplus_chg_set_pd_config()` -> `oplus_pdo_select(9000, 2000)` when `batt_volt < vbatt_pdqc_to_9v_thr` (default 4000 mV/cell, the stock DT has no such property). It drops back to 5 V when the voltage exceeds `vbatt_pdqc_to_5v_thr = 0x1004 = 4100 mV` (stock DT).
  `oplus_chg_pd_config()` also returns early unless `oplus_pps_get_support_type() == PPS_SUPPORT_NOT`. **So the stock engine never ramps current with PPS on this phone.** With a non-Oplus PD charger the best stock case is a fixed **9 V / 2 A** contract into the MP2650.
- Peer flags decide the charger class: a Source_Cap PDO1 with the USB-comm bit (the Mac) -> `opchg_set_pd_sdp(true)` -> charger_type 4 (SDP) -> ICL 500 mA even with a 5 V/3 A contract. PDO1 without USB comm (Lenovo, Xiaomi) -> charger_type 5 (DCP) -> ICL 1800/2000 mA.

### Hardware (PD PHY / Type-C block) vs software
PM8150B SID 2. PD PHY base 0x1700 (`qpnp-pdphy.c`), Type-C base 0x1500 (`smb5-reg.h`).

| done in hardware | register traffic seen |
|---|---|
| CC detection, Rp level (default/1.5 A/3 A), attach/detach, orientation, VBUS detect | IRQs `typec-cc-state-change` (134), `typec-attach-detach` (14), `usbin-plugin` (14); reads of 0x1506/0x1508/0x1509/0x150b/0x150d (Type-C status) |
| BMC PHY, preamble, CRC, automatic GoodCRC, TX retries, RX buffering, frame filter | at attach: `0x1746 EN_CONTROL <- 00, 01` (PHY enable), `0x174c FRAME_FILTER <- 0x21` (SOP + Hard Reset receive). Per TX: `0x1760` header, `0x1762..` data, `0x1742 TX_SIZE`, `0x1744 TX_CONTROL <- 00 then 0x41` (SEND_MSG, retry count 2). Per RX: read `0x1748 RX_SIZE`, `0x174a RX_STATUS`, `0x1780..` buffer, then `0x174b RX_ACKNOWLEDGE <- 0`. At detach: `0x174e BIST_MODE <- 0`, `0x1746 <- 0` |

| done in software |
|---|
| The whole policy engine (`usbpd0` state machine: SNK_Startup -> Discovery -> Wait_for_Capabilities -> Evaluate -> Select -> Transition_Sink -> Ready), PDO evaluation and RDO building, timers (SinkWaitCap, PSTransition 450 ms), VDM discovery, Alert/Status handling, Battery_Cap/Status replies, charger class decision, VBUS voltage selection |
| Oplus glue in `smblib`: Type-C mode (`0x1544 TYPE_C_MODE_CFG <- 0x02` sink-only on detach, `<- 0x10` DRP + Try.SNK when the ccdetect GPIO (tlmm 14) sees a cable), `0x1362 USBIN_OPTIONS_1 <- 0x18/0x10` (BC1.2 detection re-armed at detach, off once PD is active), `0x1344/0x1345` adapter-allow override / VBUS pull-down, `0x1384` continuous-AICL threshold, `0x1150 DCDC_FSW_SEL <- 0x0f/0x08` |

Mainline `qcom_pmic_typec` (port + pdphy) + TCPM maps 1:1 onto this split. The mainline pdphy driver programs the same 0x17xx registers, and TCPM is the policy engine. It already works on bitra (docs/33: PD 3.0 contract 5 V/3 A with the Mac).

## 3. The charger path: who sets what

### 3a. PM8150B SMB5 (SPMI SID 2): detection only, buck suspended
- `0x1340 USBIN_CMD_IL = 0x01` (USBIN_SUSPEND_BIT) in all 35 reads, and `0x1440 DCIN_CMD_IL = 0x01`.
  The vendor `smblib_set_usb_suspend()` (`oplus_battery_msm8250.c` ~1555-1570) forces `suspend = true` whenever an external charger IC is present (`!oplus_charger_ic_chip_is_null()`).
- `0x1006 BATTERY_CHARGER_STATUS_1 = 0x47`: bits 2:0 = 7 = DISABLE_CHARGE.
- The FCC/FV/ICL that smb5 still writes (`0x1061 FCC` 1500->2000 mA, `0x1070 FLOAT_VOLTAGE_CFG <- 0x4d` = 4370 mV, 240 periodic writes, `0x1370 USBIN_CURRENT_LIMIT_CFG = 0x20` = 1600 mA) are bookkeeping only. They match `battery/voltage_max 4370000`, `main/force_main_icl 1600000` and `force_main_fcc`, so **the battery-class sysfs numbers from PM8150B (voltage_max 4370000, constant_charge_current 2000000 ...) do not describe the real charger.**
- Smb also writes `0x1690 MISC_SMB_CFG <- 0x12` and `0x1648 MISC_SMB_EN_CMD <- 0x09 then 0x01` at the PPS attach. These are SMB1390 charge-pump enable overrides, which are irrelevant here (no SMB1390 traffic; dt-gap says the SMB1390 master is unused).

### 3b. MP2650 / MP2762A (i2c-8 @0x5c): the real charger
Register map from `charger_ic/oplus_mp2650.h`:
REG00/REG0F input current limit 1st/2nd (50 mA/LSB). REG01 VINDPM (100 mV/LSB). REG02 charge current (50 mA/LSB). REG03 [7:4] precharge, [3:0] termination (100 mA/LSB).
REG04 [6:1] CV per cell = 3712.5 mV + n x 12.5 mV, [0] recharge offset 100/200 mV. REG07 [7:6] cell count (00 = 2S), [5:4] precharge threshold, [3:0] OTG ILIM (250 mA/LSB).
REG08 [7] REG_RST, [6] WTD_RST, [5] OTG_EN, [4] CHG_EN, [3] LEARN, [2] NTC_GCOMP, [1] BFET_EN, [0] BFET_ALWON. REG09 [6] TERM_EN, [5:4] watchdog 0/40/80/160 s, [3] safety timer EN, [2:1] timer length.
REG0A NTC/JEITA (bits 5:4 = 11 means NTC disabled). REG0B [4:3] fsw, [2] HW AICL. REG13 status (read only): [3:2] 00 not charging / 01 pre / 10 fast / 11 done.
REG14 faults. REG15 ID. ADC (10 bit, left aligned in 16 bits, little endian): 0x16 VBAT 12.5 mV, 0x18 VSYS 12.5 mV, 0x1A IBAT 12.5 mA, 0x1C VIN 25 mV, 0x1E IIN 6.25 mA.
Hidden: 0x2d slew/ripple, 0x30 option, 0x31/0x33/0x36 analog trims, 0x3e burst mode (written only between `0x53 <- 0x95` unlock and `0x53 <- 0x00` lock), 0x10/0x11 ILIM2 timing.

**What every attach does** (example 2357.488-2357.535, identical at 2283.54, 2429.76, 2520.80). Each write is preceded by a read (read-modify-write):
```
mp2650_reset_charger (SW path):  10<-01 11<-ff 12<-77 2d<-0f 36<-f5  53<-95 3e<-00 53<-00 (burst on)
  00<-00 0f<-00 01<-2d 02<-14 03<-32 04<-4e 05<-03 06<-05 07<-14 08<-16 09<-4c 0a<-36 0b<-00
  0c<-c0 0d<-01 0e<-23 31<-03 33<-15 2d<-0f
mp2650_disable_charging          08<-06            (CHG_EN=0)
mp2650_set_chging_term_disable   09<-0c            (TERM_EN=0)
input_current_limit_init         00<-03 0f<-03     (150 mA)
float_voltage_write(4500)        04<-7e            (4500 mV/cell, temporary)
otg_ilim_set(1250mA)             07<-15
set_complete_charge_timeout(off) 09<-06            (safety timer off)
set_option(1)                    30<-00
set_prechg_voltage_threshold     07<-35            (7.2 V)
set_prechg_current(480)          03<-92
charging_current_write_fast      02<-05            (250 mA, WPC default)
set_termchg_current(100)         03<-91
set_rechg_voltage                04<-7f
set_switching_frequency          0b<-08            (800 kHz, HW AICL off)
set_vindpm_vol(4440)             01<-2c            (4.4 V)
otg current/voltage              07<-36 06<-05 06<-05
set_mps_otg_enable               08<-26            (OTG_EN bit 5 = 1)
other_registers_init             10<-01 11<-ff
unsuspend / enable_charging      08<-26 -> 08<-36  (CHG_EN=1)
set_wdt_timer(40 s)              09<-16            (WDT 40 s, safety timer off, TERM off)
input_current_limit_without_aicl(500) 00<-0a 0f<-0a
float_voltage_write(8870)        04<-73            (4425 mV/cell = 8850 mV pack; 0x73 also sets recharge 200 mV)
charging_current_write_fast(1100) 02<-16
input_current_limit_write(1800)  software AICL: read 1c (VIN) then 00/0f <- 10 (800) 14 (1000) 18 (1200) 1e (1500), 55 ms apart,
                                 VIN 4.975 -> 4.85 V, stops at 1500 because the request is below 2000
                                 (Mac: request 500 -> stays 0x0a)
set_vindpm/aicl point            01<-2c then 01<-2d (4.5 V); 03<-91
0.7 s later, PD config:          02<-28 (2000 mA charge current), ICL re-run 1e->18->14->10->0a->10->14->18->1e (step down then AICL up again)
burst mode                       53<-95 3e<-00 53<-00; 08<-76 (CHG_EN + WDT kick)
```
**Steady state, every 5-6 s** (`oplus_chg` work): `RD 1c` (VIN), `RD 08`, `RD 1e/1f` (IIN), `RD 01; WR 01<-2d` (VINDPM 4.5 V, `mp2650_set_vindpm_vol [4520]`), `RD 13`.
Then while charging `WR 08<-76` (CHG_EN=1 + watchdog kick); when full or unplugged `WR 02<-16, 55 ms later 02<-06` (1100 -> 300 mA), `WR 08<-26, 08<-66` (CHG_EN=0 + kick).
Then a full register dump 0x00-0x22, 0x48/0x49, 0x2d, 0x30, which is the `mp2650_dump_reg` line in dmesg.

Decoded steady-state values with the Lenovo charger (2402.04 dump):
REG00 0x1e = 1500 mA ICL. REG01 0x2d = 4.5 V VINDPM. REG02 0x28 = 2000 mA. REG03 0x91 = precharge, ITERM 100 mA. REG04 0x73 = 4425 mV/cell, recharge -200 mV.
REG07 0x36 = 2S, precharge threshold 7.2 V, OTG ILIM 1.5 A. REG08 0x36 = CHG_EN + OTG_EN + NTC_GCOMP + BFET_EN. REG09 0x16 = WDT 40 s, safety timer off, HW termination off.
**REG0A 0x36 = NTC disabled**, so the chip has no hardware JEITA. REG0B 0x08. REG12 0x77. REG13 0x0b = fast charge. REG14 0x00 = no fault. REG15 0x1d = ID.
VBAT 0xb100>>6 = 708 -> 8850 mV. VSYS 0xb040 -> 8812 mV. IBAT 0x02c0 -> 137 mA. VIN 0x31c0 -> 4975 mV. IIN 0x18c0 -> 619 mA (matches `usb/input_current_now`).

How the sysfs numbers relate: `usb/voltage_now` and `usb/input_current_now` come from MP2650 REG1C/REG1E (the cat-attributed reads of 1e/1f, 720 of them). `ac/online` and `pc_port/online` come from the Oplus charger_type.
`battery/*` is the gauge. `main/*`, `usb/input_current_settled`, `battery/constant_charge_current` and `battery/voltage_max` are PM8150B smb5 values with no effect (3a).

Notes:
- REG08 bit 5 (OTG_EN) is set by stock during normal charging (`mp2650_set_mps_otg_enable()` in `mp2650_hardware_init`). The actual boost is gated by the `mps_otg_en` GPIO (pm8150 GPIO3, gpiolib 1095, read 0 at every init: `mp2650_wireless_get_mps_otg_en_val`).
  docs/26 found bit 5 = 0 in the bootloader state. **So mainline host-mode VBUS through the pm8150 GPIO3 regulator alone may not work until REG08 bit 5 is set** (relevant to docs/33).
- The 300 mA charge current that docs/26 attributed to the bootloader (REG02 = 0x06) is also exactly what the stock driver leaves when the battery is full or the charger is removed (`02<-06` 144 times).
  The bootloader state may therefore just be the last Android state.
- Watchdog: stock enables a 40 s watchdog and kicks it every 5 s. On expiry the chip falls back to register defaults; the header comments say ICL 3 A, charge current 3 A, CV 4.2 V/cell (needs datasheet confirmation).
  The bootloader leaves it disabled (docs/26). A mainline driver must either keep it disabled or kick it reliably.

### 3c. Charge pump / divider (i2c-8 @0x68), MAX77932
Only the snapshot `cat /proc/oplus_charge_pump/register` reads it (10437 reads of regs 0x00-0x10, all from comm `cat`). There are no kernel writes in the window.
Values: 0x04 = 0x10 (work mode auto, `MAX77932_WORK_MODE_REG` bit 0 = 0), 0x05 = 0x30, 0x06 = 0x20, 0x07 = 0x9f, 0x08 = 0x0f, 0x09 = 0x17, 0x0a = 0x31, 0x0b = 0x82, 0x0c = 0x26, 0x0e = 0x10. Boot: `charge_pump_get_hwid ... reg16 value is 0x60, hwid = 0x60` (MAX77932), `work_mode [1]`.
VSYS 8.81 V (MP2650) / `usb/voltage_vph` 4.35 V = 2.03, consistent with a 2:1 divider feeding VPH. Mainline already runs on it in its power-on default mode. **No driver is needed for charging.**

### 3d. i2c-10: bq27541 driver on a BQ28Z610 gauge (0x55) and the RK826 (0x0a)
- **RK826 @0x0a: 0 transactions** in 12 minutes. The vendor driver only uses I2C for firmware check/update (`rk826_fw_check_then_recover`, REG_SYS0 0x52C0 etc., 16-bit register addresses).
  `vooc_is_platform_gauge = 0` (boot log), so it never polls VBAT/IBAT through the MCU. Fast-charge communication is over GPIOs (section 4).
- Gauge @0x55 (driver `oplus_bq27541.c` in BQ28Z610 mode), polled every 5 s by the oplus work, by `android.hardware` (health HAL) and by `cat`:
  `0x08 Voltage` 0x226a = 8810 mV (pack). `0x06 Temperature` 0x0c30 = 312.0 K = 39 C. `0x0c Current` (+152 mA). `0x2c SOC` 100 %. `0x10 RemainingCapacity` / `0x12 FullChargeCapacity` 0x0555 = 1365 mAh.
  `0x2a CycleCount` 0x06a2 = 1698. `0x2e SOH` 0x39 = 57 %. `0x3c DesignCapacity` 0x09a1 = 2465 mAh.
  Manufacturer Access through `WR 3e <- 71 00` then `RD 40` returns the two cell voltages (e.g. 0x1140/0x112a = 4416/4394 mV). Other blocks: `3e <- 73 00` (IT status), `74 00` (DOD0 etc.), `75 00` (Qmax: 0x0839/0x086e).
  `WR 61 <- 00` + `RD 4e/4f` (21 times) is a MAC data-length/checksum read. The Oplus driver doubles capacities for UI (charge_full_design 4930000 = 2 x 2465).

## 4. GPIO activity (gpiolib numbers; TLMM base = 1100, confirmed by the boot log `charge_pump_hwid_gpio : 1133` = tlmm 33 and `vooc_asic_id_gpio = 1164` = tlmm 64)

| gpiolib | line | stock DT name | activity in the capture |
|---|---|---|---|
| 1114 | tlmm 14 | smb5 `qcom,ccdetect-gpio` (IRQ `ccdetect-change`, 21 IRQs) | read 0 = cable present, 1 = absent, at every plug/unplug (e.g. 2282.672 -> 0, 2339.150 -> 1). Oplus switches Type-C between sink-only and DRP on it |
| 1150 | tlmm 50 | smb5 `qcom,chargerid_switch-gpio` | set 0 at every unplug. **Set 1 at 2357.815 and 2430.083, back to 0 77 ms later** (`oplus_chg_fast_switch_check`, PD -> "voocphy use PD, wait 50ms"). It is a charger-ID mux; `chgid_v_chan is NULL`, so it is effectively a no-op |
| 1182 | tlmm 82 | rk826 `qcom,charging_switch1-gpio` (D+/D- to MCU vs USB) | read 0 every 5 s (normal mode). **Driven 0 twice at each DCP-class unplug** (2409.8876, 2428.7583, 2467.3803) |
| 1219 | tlmm 119 | rk826 `qcom,charging_switch1_ctr1-gpio` | driven 0 at the same three unplugs |
| 1110 | tlmm 10 | rk826 `qcom,charging_reset-gpio` | at the same three unplugs: 0, then 10 ms later 1, then 10 ms later 0 (`opchg_set_reset_sleep`). Not done at Mac unplugs (SDP class) |
| 1095 | pm8150 GPIO3 | mp2650 `qcom,mps_otg_en-gpio` | read 0 inside `mp2650_hardware_init` at every attach (2283.5446, 2357.4879, 2429.7608, 2520.7996) |
| 1221 / 1222 / 1164 | tlmm 121 / 122 / 64 | rk826 clock / data (IRQ `mcu_data`) / asic_id | no gpiolib events. The `mcu_data` IRQ count is 1 since boot. The clock line is driven through pinctrl states (`opchg_set_clock_active/sleep`), which never appears as a gpio event (see section 6) |
| 1138, 1175, 1225, 1211 | tlmm 38, 75, 125, 111 | touchscreen reset, panel reset, panel, NFC IRQ | display/NFC activity at 2697-2700 (screen on), unrelated |

The sequence at a DCP-class unplug is `reset_fastchg_after_usbout()`:
`opchg_set_switch_mode(NORMAL)` (82 = 0, 119 = 0), then `oplus_vooc_check_set_mcu_sleep()` / `opchg_set_reset_sleep()` (82 = 0, reset 0 -> 10 ms -> 1 -> 10 ms -> 0).

## 5. What mainline needs to charge properly (prioritized)

### Safety constraints (apply to everything below)
- **No write to MP2650 (i2c-8 0x5c), MAX77932 (0x68), RK826 (i2c-10 0x0a), the gauge or any PM8150B charger register without explicit owner approval for that exact write** (CLAUDE.md hard rule). Everything below is read-only until approved.
- Never bind a PM8150B charger driver that clears `0x1340` USBIN suspend or enables PM8150B charging. The PM8150B buck is a 1S charger and the pack is 2S. Keep `pm8150b_charger` disabled (dt-gap.md already says so).
- Limits for this pack: CV at most 4425 mV/cell (stock REG04 0x73, never 0x7e/0x7f = 4.5 V). Charge current at most 2000 mA (stock PD maximum).
  Given SOH 57 % (FCC about 1.36 Ah), start with **at most 1000-1100 mA** (stock "normal" 1100 mA, about 0.8 C of the real capacity).
  ICL at most 1500 mA at 5 V, at most 2000 mA at 9 V. Use the stock temperature windows: cold (below `cold_bat_decidegc` 0x14) 300 mA; warm above 45 C (`warm_bat_decidegc` 0x1c2) 600 mA at 4130 mV/cell (`temp_warm_vfloat_mv` 0x1022); stop at 53 C (`hot_bat_decidegc` 0x212). See `qcom,*_fastchg_current_ma` / `*_vfloat_mv` in stock.dts 29330-29460.
  **The MP2650 NTC is disabled (REG0A = 0x36), so all thermal protection must come from software using the gauge temperature.**
- Keep the RK826 MCU idle and the D+/D- switch in normal mode (tlmm 82 = 0, 119 = 0). Never drive tlmm 10/82/119/121/122 from mainline without a full VOOC implementation.

### P0: DT-only / read-only (no new code)
1. `/battery` (simple-battery): `voltage-max-design-microvolt = <8850000>` (the real CV), `voltage-min-design-microvolt = <6600000>`, `charge-full-design-microamp-hours = <2465000>`, `constant-charge-current-max-microamp = <1100000>`, `constant-charge-voltage-max-microvolt = <8850000>`. Add `monitored-battery = <&battery>` on `fuel-gauge@55`. The bq27xxx driver handles BQ28Z610 already.
2. GPIO hogs or `gpio-reserved-ranges`-style protection: keep tlmm 10/82/119/121/122/64 untouched (pcie1 pinctrl must stay disabled, dt-gap.md). Optionally add `gpio-line-names`.
3. Read-only checks on mainline (allowed, no writes): PM8150B `0x1340`/`0x1006` (is USBIN suspended on mainline too?), MP2650 dump with `tools/mp2650-status.py`, tlmm 10/82/119 levels from debugfs.
4. Keep `sink-pdos = <5 V/3 A>` for now: a 9 V contract must wait for the MP2650 driver (VINDPM must move to 8.5 V and the ICL must follow).

### P1: minimal MP2650 (MP2762A) driver, the only real blocker
There is no mainline driver (`mp2629_charger.c` is a different MPS part). Proposed minimal design, register level from the vendor driver:
- i2c + regmap (8-bit). Readable 0x00-0x29, 0x2d, 0x30, 0x48/0x49. Volatile 0x13-0x29. Writable only 0x00-0x04, 0x08, 0x09, 0x0f; **never** the hidden 0x2d/0x31/0x33/0x36/0x3e/0x53 test registers.
- probe: check REG15 = 0x1d and REG07[7:6] = 00 (2S). **Do not reset** (no REG08 bit 7, no copy of the stock "SW reset" table). Register a `power_supply` (type USB) with status (REG13[3:2]), health (REG14), voltage_now/current_now (REG16/1A), input_voltage/current (REG1C/1E), constant_charge_current (REG02), constant_charge_voltage (REG04 x2), input_current_limit (REG00).
- Stage A (read-only build, `writes=0` module parameter default): sysfs only. It can be merged without approval.
- Stage B (owner approval needed; every write logged):
  - CV: REG04 [6:1] = 57 (4425 mV/cell) or lower; keep bit 0.
  - Charge current: REG02 = I/50 mA, clamped to the battery node maximum and the temperature window.
  - ICL: REG00 and REG0F = min(TCPM `current_max`, 1500 mA at 5 V / 2000 mA at 9 V) / 50 mA. Step it up in 50-100 ms steps with a VIN check (REG1C at least 4.5 V at 5 V), like the stock software AICL, or enable HW AICL (REG0B bit 2) after testing.
  - VINDPM: REG01 = 0x2d (4.5 V) at 5 V, 0x55 (8.5 V) at 9 V (`MP2762_AICL_POINT_VOL_9V`).
  - CHG_EN: REG08 bit 4.
  - Termination: either HW (REG09 bit 6 = 1, REG03[3:0] ITERM 100-200 mA) or a software full-detect from the gauge like stock (stock clears CHG_EN when full and re-enables below recharge).
  - Watchdog: keep REG09[5:4] = 00 as the bootloader leaves it, and enable the safety timer (REG09 bit 3, 12 h) as a backstop. Or kick it at 10 s if 40 s is chosen. Never let it expire into the 3 A defaults.
  - Input source from TCPM: `power-supplies` link to the Type-C port psy (`tcpm-source-psy-*`). On `external_power_changed` read `voltage_max`/`current_max`/`online`; an unknown source (default Rp, no PD) gets 500 mA. 1.5 A/3 A Rp -> 1500 mA ICL.
- OTG: the regulator (pm8150 GPIO3) probably also needs REG08 bit 5 = 1, and REG07[3:0] OTG ILIM (stock 1.5 A). This could be an MP2650 regulator op later.

### P2: PD 9 V (DT + driver)
Once P1 stage B exists: `sink-pdos = <PDO_FIXED(5000, 3000, ...) PDO_FIXED(9000, 2000, 0)>`, `op-sink-microwatt = <18000000>`. TCPM then requests 9 V/2 A from the Lenovo/Xiaomi-class chargers (stock does the same: `oplus_pdo_select(9000, 2000)`).
Optionally mimic stock and only accept 9 V when the cells are below about 4.0-4.1 V. With 9 V/2 A in and 2 A out at 8.8 V, this equals the stock PD performance (about 17-18 W).
**PPS gives nothing on this phone:** the MP2650 is a regulating buck-boost, and there is no direct-charge (input) charge pump. The MAX77932 is a VSYS->VPH divider.

### P3: legacy (non-PD) chargers: BC1.2
Without APSD a USB-A DCP with an A-to-C cable shows default Rp and would get 500 mA. Options:
(a) use only Rp/PD, which is simplest and safe;
(b) add a detection-only mode to the fork's `qcom_pm8150b_charger.c` (APSD result 0x1308, `0x1362` BC1P2_SRC_DETECT), which must **not** touch USBIN suspend, FCC or FV.
This capture has no BC1.2 data (all attaches were PD with BC1.2 disabled). Needs round 2.

### P4: VOOC / SuperVOOC: skip for mainline
Requirements, for completeness:
- BC1.2 DCP detection, or PD Discover SVIDs = 0x22D9 (Oplus adapter over C-to-C).
- Then switch D+/D- to the MCU (tlmm 82/119), reset the RK826 (tlmm 10), and serve its interrupt-driven bit protocol on tlmm 122 (data, IRQ) / 121 (clock, driven through pinctrl). The AP reads bits with 1 ms clock pulses and replies 7-bit words (`vooc_reply_mcu_bits = 7`) containing allowed current level (24 levels 1-12.5 A, `qcom,vooc_current_lvl`), battery temperature/SOC windows and adapter checks.
- The power path is then switched and regulated by the MCU and adapter, not by the AP. MCU firmware integrity checks exist (`rk826_fw_check_then_recover`).
A mistake here means 10 V/6.5 A straight into a worn 2S pack, so the safe approach is: **ignore VOOC, keep the MCU in reset/sleep and the switch in USB mode, and charge via PD fixed 9 V + MP2650.**
A SuperVOOC adapter still offers BC1.2/QC or PD 5-9 V fallback, which the MP2650 path handles.

## 6. What is missing, and what round 2 should capture

### Missing in this capture
- Any real charging: the battery was full, so the 1100/2000 mA settings, the CC/CV transition, termination, recharge and the temperature-window behaviour are unobserved.
- The **9 V PD path** (`oplus_chg_set_pd_config` -> `oplus_pdo_select(9000, 2000)`, RDO pos 2, VINDPM 8.5 V, ICL re-run), because the cells were above 4.0 V.
- A non-PD charger (BC1.2 DCP/SDP/CDP): APSD results (`0x1307`/`0x1308`) and the oplus ICL by type.
- Anything VOOC: MCU handshake, switch to VOOC mode (tlmm 82 high), data/clock bit traffic, RK826 I2C, adapter ID (chargerid), current levels.
- OTG (source role).

### Round 2 plan (battery 20-70 %, ideally 30-50 %, phone cool < 35 C; `vooc-high-temp` is 43 C and the battery was 39-40 C in round 1)
Sessions, each at least 3-5 min, with 30 s unplugged between them:
1. **VOOC/SuperVOOC adapter with its own cable** (the main goal). If it is a C-to-C SuperVOOC adapter, the PD Discover SVIDs answer 0x22D9 is the trigger; with USB-A, BC1.2 DCP is.
2. The same adapter with a non-Oplus cable (shows the fallback).
3. Lenovo (or Xiaomi) PD at the same SOC (captures the 9 V negotiation the mainline design will copy).
4. A plain USB-A 5 V adapter with an A-to-C cable (BC1.2), and optionally a PC USB-A port (SDP).
5. Mac (baseline, short).

Trace events to keep: i2c adapters 8 and 10 (now including 0x0a traffic), gpio_value/gpio_direction, spmi SID 2, regulator. Add:
- `irq_handler_entry`/`irq_handler_exit` filtered to the `mcu_data`, `ccdetect-change`, `usbin-*`, `typec-*`, `msg-*` IRQs: the MCU protocol is IRQ-timed.
- kprobes (if `CONFIG_KPROBE_EVENTS` is on in the stock build) on `opchg_set_clock_active`, `opchg_set_clock_sleep`, `opchg_read_ap_data` (return value), `opchg_reply_mcu_data` (args `ret_info`, `device_type`), `opchg_set_switch_mode` (mode), `switch_fast_chg`, `oplus_vooc_fastchg_func`, `oplus_pdo_select` (vbus, ibus), `mp2650_charging_current_write_fast` (chg_cur), `mp2650_input_current_limit_write`.
  The clock line is moved by `pinctrl_select_state`, so without kprobes the clock edges are invisible. dmesg `send_bit[...]` and `reply_counts` lines partly cover the replies.
- SPMI: also capture SID 0 (pm8150: GPIO3 OTG enable, and the ADC used for USB connector/BTB temperature, `usbtemp`) if cheap.
- PM8150B registers to watch in the existing SID 2 trace: `0x1307`/`0x1308` (APSD status/result), `0x1310` (USBIN status), `0x1340` (suspend: does stock ever release it during VOOC?), `0x150b` (Type-C status), `0x1362`.
- In the snapshot script: add `battery/fastcharger`, `battery/voocchg_ing`, `battery/chargerid_volt`, `battery/batt_cc`, `battery/battery_cc`, `usb/fast_chg_type` (whatever exists under `/sys/class/power_supply/battery/` in the Oplus build: list the directory once). Also `/proc/charger_log`, `/proc/oplus_chg/*` if present, `cat /proc/interrupts | grep -E 'mcu_data|ccdetect|usbin|typec|msg'` every snapshot (cheap and shows MCU IRQ counts), and the gauge cell voltages (already in dmesg `gauge regs`).
- Snapshot cadence: keep 2-4 s, but do the reads in **one long-lived process** (e.g. a single python or shell loop with builtin reads) instead of one `cat` per file. Every `cat` causes SPMI/i2c reads attributed to comm `cat`, which pollutes the trace (10437 charge-pump reads and the 1e/1f reads in round 1). Drop `/proc/oplus_charge_pump/register` (static) or read it once per minute.
- Dump the usb_pd ipc log at 2-5 s intervals during attaches (round 1 dumps at 20 s were fine, but the 48 KB buffer wraps during busy attaches).
- Write markers (wall clock + uptime) into the trace (`echo "plug VOOC" > /sys/kernel/tracing/trace_marker`) at each plug/unplug. This removes all the guesswork about which adapter was which.

---
Evidence pointers: snapshot diffs (`tools/snapdiff.py` over `chg/snap`), `tools/i2c_tx.txt` (31226 decoded transactions), `tools/pd_decoded.txt` (325 lines, every PD message),
`chg/dmesg.txt` (OPLUS_CHG lines around 2283.54, 2357.49, 2429.76, 2520.80; `mp2650_dump_reg` every 5 s),
vendor sources: `drivers/power/oplus/charger_ic/oplus_mp2650.[ch]` (register map, `mp2650_reset_charger`, `mp2650_hardware_init`, `mp2650_input_current_limit_write`),
`oplus_charge_pump.[ch]` (MAX77932 hwid), `vooc_ic/oplus_rk826.c`, `vooc_ic/oplus_vooc_fw.c` (`switch_fast_chg`, `opchg_set_reset_sleep`, `opchg_reply_mcu_data`),
`oplus_charger.c` (`oplus_chg_fast_switch_check` 10296, `oplus_chg_pd_config` 11979, `oplus_get_vbatt_pdqc_to_9v_thr` 1856),
`charger_ic/oplus_battery_msm8250.c` (`oplus_chg_set_pd_config` 15719, PM8150B USBIN suspend ~1555, Oplus SVID 0x22D9 16096-16119),
`drivers/usb/pd/policy_engine.c` (`pd_eval_src_caps` 934-985), `drivers/usb/pd/qpnp-pdphy.c` (PHY registers).
