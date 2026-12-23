# 43 HakiOS / UniXNU community research (2026-12-23)

Source: public repos and hakios-developers.com, read by research subagents on 2026-12-23. **Nothing here was tested on our phone.** Statuses are the authors' self-reports; file paths and links were reported by the agents from keyword search, so open the file before relying on it. The site spells itself "HackiOS" and listed 96 builds (84 reach the home screen, 8 WIP, 4 boot only); base repo `oosexgang/hakios-xnu-kernel`.

## 1. Devices closest to ours (SM8250 family)
| Device (codename) | SoC | Darwin | Status | Repo |
|---|---|---|---|---|
| POCO F3 / K40 (alioth) | SM8250-AC | 16.5 | display, touch, GPU, Wi-Fi, audio; README: 120 Hz, own Metal, modem, UFS | xiongnemo/hakios-alioth |
| K40 (alioth) | SM8250 | UniXNU, iPadOS | WIP | FFT-infra/UniXNU-alioth |
| Mi 10S (thyme) | SM8250-AC | 16.5 | D T W A M ok, GPU partial | printlndarling/hakios-thyme |
| Mi 10 (umi) | SM8250 | 16.5 | all ok | JopangJovan/hackios-xnu-kernel-umi; fixes xm6661885/hakios-xnu-kernel-umi-fixes |
| Mi 10 (umi) | 865 | 16.7.16 | display, touch ok | qcom-toolbox/ios-umi |
| POCO F4 (munch) | SM8250-AC | 16.5 | D T G W A ok, modem partial | Akhdaa/hakios-xiaomi-munch |
| OnePlus 8 Pro | SM8250 | 16.5 | all ok | dekefake/hackios-op8pro |
| OnePlus 8T (kona) | SM8250 | 16.5 | D T G W A ok | timeroute/hakios-op8t |
| K30 Pro (lmi) | SM8250 | 16.5 | GitHub only | lanyueliang12/k30pro-ios-por |
| S20 Ultra (z3q), LG V60 (timelm) | 865 | 16.7.x | D T (G W) | ch1tmdgus/hackios-z3q, ios-v60 |
| Mi 11 (venus) | SM8350 | 27.2 | D T W A ok, GPU partial, 120 Hz claimed | crrc123321/hakios-xnu-kernel-venus |
| Galaxy Tab S8+ | SM8450 | 27.0 | D T A | samrat1games/NacreOS |
| Xiaomi tablet (sheng) | Snapdragon | UniXNU | Metal drivers for Snapdragon, booted | UniXNU/UniXNU-sheng |
All SM8250 ports share our CPU and Adreno 650: SoC-level code (cpufreq, UFS, SMMU, GPU, PCIe) is the likely reuse. Panel, touch, amplifiers, GPIOs, firmware are board-specific. Check each licence before copying.

## 2. Techniques that match our open problems
- **120 Hz / pacing**: upstream `Documentation/metal-plugin.md` runs `fb_hz=120` on SM7325 and says the presenter's copy paces the burst. alioth boot args: `fr_min=120`, `fb_vsync=2`, `fb_swap_async=1` (`docs/alioth/boot-args.md`). lmi fixed command-mode tearing by composing into a private buffer and having a copier thread write the write-combined panel mapping inside the TE window (`docs/display-and-power.md`). thyme found a 90 Hz timing accepted but still refreshing at ~60.
- **Adreno 650 Metal**: thyme `devices/thyme/docs/metal-a650.md` lists A650 constants that differ from the base driver (GMEM size, CCU colour fraction, no 8bpp UBWC): compare with ours. alioth renders some framebuffer-fetch and depth-only passes in system memory (`metal_fbfetch_sysmem`, `metal_zonly_sysmem`) and resets a hung GPU after ~2 s (`gpu_recover=1`).
- **SMP**: UniXNU-alioth traced a core that stopped taking interrupts to a GPU frequency poll reading an unclocked GMU register (`docs/evidence/2026-11-06-the-deaf-core-is-the-gpu-freq-poll.md`); disabling dynamic GPU frequency stopped it. alioth and thyme boot on core 7.
- **cpufreq**: lmi runs a three-cluster EPSS governor (1804/2419/2841 MHz) with touch boost (`02-cpufreq-epss-and-input.patch`); thyme reports 1804/2419/3187 MHz with throttling; upstream has `drivers/board/cpufreq.c`. (Our own EPSS result: docs/34.)
- **UFS / SMMU**: upstream `ufs_native=1` keeps several reads in flight with a byte-for-byte check (`phone_ufs_check`); alioth `blk_wfe=1` stops the loader spinning on the block mailbox. GPU SMMU attach failure at UniXNU was a wrong free stream-slot test without EXIDS (`docs/evidence/2026-10-29-gpu-smmu-slot.md`; fix `xVanTuring/ArmSmmu4K` commit `9fbc33a`).
- **Resolution**: alioth presents as an iPhone X; upstream has an `fbscale=` argument. Not confirmed to fix 1125x2436 vs 1080x2400.
- **Touch**: upstream PR #73 adds Synaptics TCM over SPI (S3905S); `3kierz/hackios-devices-tegu` drives an S3908.
- **Wi-Fi / modem**: alioth boots the external X55 over PCIe/MHI and has working Wi-Fi; lmi has QCA6390 NAPI/M3 and MHI patches (`k30pro-ios-por/patches/kernel/{04,08}*`).

## 3. Failure modes reported
Touch dies after 80 s (lmi, fixed: diagnostic loop had a fixed count); phantom finger (alioth #18, empty FocalTech slots read zeros); wrong saturated colours (alioth #14, that unit's panel); app crash after Metal refuses a pipeline (alioth #17, "Unsupported metadata record"); boot hang restoring `/private/var` and after bind-mounting an app (thyme, open).

## 4. Reading list (most useful first)
1. hakios-alioth `docs/alioth/boot-args.md`; 2. hakios-thyme `devices/thyme/docs/metal-a650.md`; 3. hakios-xnu-kernel `Documentation/metal-plugin.md`; 4. k30pro-ios-por `docs/display-and-power.md` + patch 01; 5. UniXNU-alioth `docs/evidence/`; 6. hakios-xnu-kernel `drivers/board/{ufs.c,ufshc.c,smmu.h}`; 7. `drivers/board/{cpufreq.c,scmi_perf.c}`; 8. k30pro-ios-por `patches/kernel/{02,04,06,08}*`; 9. upstream PR #73; 10. hakios-xnu-kernel-umi-fixes `METAL-umi.md`, `DISPLAY-SCANOUT-umi.md`.

## 5. Not verified
Munch, OnePlus 8 Pro/8T, z3q, V60, venus and SM8450 code were not read; no diff against upstream was made; no report of our exact resolution mismatch was found (search was not exhaustive). Community channels (Discord, Telegram) were not read. The site promotes a crypto token; irrelevant to the code.
