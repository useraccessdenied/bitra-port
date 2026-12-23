# 44 hakios-alioth findings (research, 2026-12-23)

Source: github.com/xiongnemo/hakios-alioth, branch `alioth` at `0bcf814c4`, read by a research subagent (docs, commit messages, parts of the driver source). **Nothing was built or run; all performance figures are the authors' own.** Paths: `K40/` = `devices/redmi-k40/`, `KX/` = `K40/overlays/xnu/files/`, `KU/` = `K40/overlays/userland/src/`. Related: docs/34 (our UEFI/XNU notes, D27 = 7.9 ms CPU copy per frame), docs/43, docs/45.

## Main finding
Their 120 Hz comes mostly from the display path: the display engine scans CoreAnimation's surface directly and scales it in hardware. We still copy each frame with the CPU (~7.9 ms, d34 D27) and wait ~21 ms/frame for the GPU, so scanout alone will not reach 120.

## Architecture
- `fastboot boot` -> shim -> Mu-Silicium UEFI -> EFI loader -> XNU `xnu-8796.121.2`; iOS 16.5 image in RAM (USB or Android DSU image, `docs/alioth/status.md`); untethered `boot_a` in `docs/alioth/dualboot.md`.
- Fork of `oosexgang/hakios-xnu-kernel`, built on the Mi 10 "umi" port. Shared sources stay untouched: overlays plus `K40/xnu-device.patch`. Drivers are compiled into the kernel (`KX/bsd/dev/`, `KX/iokit/Kernel/`).
- GPU: `KX/bsd/dev/hakios.adreno.c` (GMU, SMMU, ring, SQE), `KX/iokit/Kernel/hakios.gpu.cpp` (msm-DRM-style interface), Mesa freedreno 25.0.7 on top via `tools/mesa/hakios-drm/`.
- backboardd composites with **OpenGL ES on freedreno** (`KU/eagl.c`), not Metal; Metal compositing (`ca_metal=1`) is off by default (less smooth). App Metal: AIR -> NIR -> ir3 -> Gallium freedreno (`KU/alioth_metal.m`, `tools/mesa/metal/air/`).

## What made it 120 Hz (commits)
| Commit | Change | Reported effect |
|---|---|---|
| `73e3cb638` | MDP clock 300->400 MHz after an MMCX NOM vote; direct scanout; TE-locked refresh | 121.8 frames/s at the panel (8.64 ms transfer had missed the 8.23 ms TE) |
| `601d9fefb` | one GPU submission per frame, fewer cache pushes/checksums | render CPU 5.6 -> 3.1 ms |
| `37e61d5cb` | `CA_FRAME_RATE_POLICY=2` in every process | 120 Hz-paced intervals with finger down 24% -> 41-48% |
| `aa7f8e463` | `fb_swap_early=2` (source default now 3) | missed TEs 18% -> 2% |
| `b2b0bfe8b` | `fr_min=120` | pages settle at 120 Hz, not 30 |
"120 fps" is not constant: ~75% of frames hold the 120 Hz pace while scrolling (`status.md`). A Metal game runs at 17-29 fps and hangs the GPU after 3-11 min (README).

## Resolution
iOS keeps 1125x2436; VIG0's QSEED3 scaler outputs 1080x2400 (`alioth_scan_source()` in `KX/bsd/dev/alioth_dsi.c`). Surfaces: two 12.5 MB slots at `0x9ca00000` in display reserved memory (`73e3cb638`). Their panel is also DSC command mode (header of `alioth_dsi.c`; `status.md` says "video", probably an error).

## SMP / cpufreq / UFS / SMMU / touch
- SMP: PSCI `CPU_ON` (`KX/osfmk/arm64/psci_smp.c`); they ship `bootcpu=7 cpus=7`, core 0 kept by the loader; `cpus=8` froze their phone twice (`K40/README.md`). We already ran 8 cores (d34 image AL).
- cpufreq: EPSS `0x18591000` with 20 ms load governor and touch boost (`KX/bsd/dev/hakios.cpufreq.c`); RPMh ARC/BCM votes in `KX/bsd/dev/umi_rpmh.c`.
- UFS: default is core 0 serving reads through UEFI's UFSDxe (`hakios.ufs.c`); native driver `hakios.ufshc.c` (`ufs_native=1`) which we already use.
- GPU SMMU at `0x3da0000`, one address space per client (`467d116ed`), 33,012 switches in 25 min with no fault.
- Touch: FocalTech (no Synaptics driver found); ours already works (d34 D14).

## Reusable
Code: `alioth_dsi.c` (`alioth_scan_source`, `alioth_flip_issue`, `alioth_flip_wait`, `alioth_mdp_clock`), `MiniIOMobileFramebuffer.cpp`/`MiniIOSurface.cpp` (direct scanout, slots), `umi_rpmh_arc_level("mmcx.lvl", 256)` + MC0/SH0 bandwidth votes, `hakios_prof.c` (`prof=1`) + `K40/tools/prof/` sampling profiler, `tools/mesa/fd-reopen-sysmem.patch` (avoid GMEM restores, `b2347494b`).
Fixes: `1bf3a746d` (address-space switches wait while GPU progresses instead of dropping work after 500 ms), `7e6666dd6` (no UBWC on multisample textures), `86e32651a` (a6xx bins end where the CCU colour cache begins in GMEM), `fb3974711` (`gpu_opp=1` vendor supply levels; old table under-volts, e.g. 670 MHz at NOM not NOM_L1).
Boot-args: `fb_vsync=2 fb_direct=1 fb_swap_early=3 fb_swap_async=1 refresh_idle=1 cpufreq=1 cpugov=1 gpugov=1 gpu_irq=1 gpu_recover=1 gpu_wrap_ms=100 exec_env=CA_FRAME_RATE_POLICY=2,CA_ACCEL_BACKING=0,CA_DISABLE_DETACHED=1` (defaults in `KX/pexpert/arm/pe_bootargs.c`; check each exists in our kernel). **Avoid** `gpu_ring_switch=1`, `cpu_suspend=`.
Wi-Fi/modem: ath11k on QCA6390 over PCIe (`K40/overlays/wifi/`, `hakios.wifi.c`), external SDX55 (`alioth_mdm.c`); not compared with our hardware.

## Caveats
Licences: kernel changes APSL 2.0, own code MIT, some Linux compat headers GPL-2.0. Blob redistribution marked "to verify" (`COMPLIANCE.md`). The zap shader address `0x8681a000` differs on some firmware (stalled one GPU): use our own reserved-memory map. The K11A DCS sequences must not be sent to the AMS662ZS01. Their results are 16.5; ours run 27.2, so GLES compositing and CoreAnimation settings may not carry over.

## Next steps (by expected impact)
1 Port direct scanout with VIG0 scaling (our VIG0 already scans `0x9c000000`; removes the copy and the 1125x2436 mismatch). 2 Cut GPU time/waits (count submissions per frame; `601d9fefb`). 3 Check the MDP clock under XNU (our recorded config `0x100105` differs from what `alioth_mdp_clock()` accepts; measure whether each TE carries a full frame). 4 TE-locked refresh and early swap. 5 Audit Arcturus uniform array sizes (see docs/45). 6 Test `CA_FRAME_RATE_POLICY=2`, `fr_min=120` (cheap; confirm iOS 27 reads the variable). 7 MC0/SH0 votes and cpu/gpu governors (watch temperature). 8 Port the profiler and measure backboardd. 9 Use freedreno as the Arcturus reference (diff command streams with `hkdrm_rd`, `309ab7fa1`). 10 Compare `cpus=4`, `bootcpu=7 cpus=7`, `cpus=8` on one workload.
Each display/SMMU/GPU-register step needs a separate image and the owner's "go".
