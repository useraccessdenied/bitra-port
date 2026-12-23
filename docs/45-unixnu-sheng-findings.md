# 45 UniXNU (sheng) findings (research, 2026-12-23)

Source: github.com/UniXNU/UniXNU-sheng and the UniXNU org, read by a research subagent; **nothing was run**. "Works" claims are the authors'. `UniXNU-sheng` is board glue; the GPU work is in `Adreno740` (kernel) and `NativeMetal` (userspace); older `AdrenoMetal` is deprecated. Related: docs/43, docs/44.

## Architecture
- Boot: ABL -> Mu-Silicium (`UniXNU/uefi-sheng`) -> `DarwinBoot` -> XNU; FAT payload in the boot image (`UniXNU-sheng/board.toml`); kernel patches `patches/xnu-12377/`.
- Kernel GPU (C++, bundle `org.blu-sharky.NativeAdreno`): `Adreno740/Info.plist` declares GPU, SMMU, GMU; `NativeAdrenoAccelerator.cpp` publishes a class named `AGXAccelerator` so Apple sandbox profiles accept it; board bring-up in `UniXNU-sheng/package/GpuPowerProbe.cpp`.
- Metal -> Adreno (`UniXNU/docs/drivers/native-metal.md`): `objc/NativeAdrenoMetalV2` (Metal bundle) -> `rust/metal-plan` (passes, GMEM, hazards, fences) -> `cpp/pm4-a740` (PM4 from pinned Mesa headers) -> `rust/backend-xnu-adreno` (submission; `rust/backend-linux-msm` runs on Linux).
- Shaders: AIR -> own bitcode reader -> Mesa NIR -> **ir3** (no SPIR-V, no LLVM); Mesa pinned at `85fda3b36405` with an on-disk cache; reported 11,353 of 15,638 OS shaders compile and all 194 non-imageblock QuartzCore shaders (`cpp/air-to-nir/README.md`).
- Display: `GopFramebuffer/NativeLegacyDisplay.cpp` acts as IOMobileFramebuffer; with `dpu-scanout=2` the display pipes fetch the surface directly.

## Distance from our SoC
sheng: SM8550 / Adreno 740 (a7xx), dual-DSI panel. Ours: SM8250-AC / Adreno 650 (a6xx), DSC command-mode panel. The compiler gate accepts only 740/750 (`air_to_nir_cabi.cpp:268`). Portable: design, SMMUv2 code, recovery logic, AIR frontend. Not portable: register tables, the PM4 emitter as written, BV-thread packets, GMU constants. Closest sibling: `UniXNU/UniXNU-fuxi` (1080x2400 DSC command-mode phone running iOS 27; its `porting.toml` still lists display/GPU checks as next actions). No Adreno 650 path was found.

## GPU bring-up details
- GMU: `UniXNU-sm8550-common/kits/Sm8550Platform/ShengGmu.c` checks the firmware hash, loads ITCM/DTCM/icache, reads back, releases CM3, starts HFI; any failure holds the GMU in reset.
- SQE and zap: `NativeAdrenoCpInit.cpp` sets the SQE base, sends `CP_ME_INIT`; `zapAndSecure()` in `GpuPowerProbe.cpp` loads the zap shader via SCM then `CP_SET_SECURE_MODE`.
- SMMU: GPU owns context bank 0, GMU a separate bank (`ShengGpuSmmu.h`); `gpuSetActlr()` sets ACTLR `0x301` (prefetcher off, it can keep stale translations); SCM aperture call lets the CP switch page tables (`openCpAperture()`); TTBR0 retry in `ArmSmmu4K` `bfd6b5fb`, large blocks `c5781541`.
- Ringbuffer: the GMU can silently drop a `CP_RB_WPTR` write; `NativeAdrenoRing::writeWptr` checks the AHB fence status and retries up to 200 times (5,361 of 5,397 stalls ended only when WPTR was rewritten).
- Power: `gpu/GpuDcvsPolicy.h`, `GpuIfpc.h`, `GpuLlcc.h` in sm8550-common.
- Coherency: `NativeAdrenoCpu.cpp` does `dc cvac/civac/ivac` + `dsb sy`; maintenance scoped to submitted buffers (`fb77ed20`, default in `55c77e97`); coherent imports opt-in (`daaee625`).
- Hang recovery (`noteStall()` in `NativeAdrenoSubmit.cpp`, `gpuRestart()` in `GpuPowerProbe.cpp`): at 50 ms sample CP progress twice (do nothing if it moved); else invalidate TLB and rewrite WPTR; at 200 ms drain the bus; full restart = halt SQE, halt bus, soft reset, **complete hw_init**, ring restart, CP init, leave secure mode. A soft reset under a live GMU with IFPC/ACD resets the whole SoC. One process's fault no longer fails the others (`88241faf`).

## Reuse against our problems
1. Pale icons / negative RGB (hypotheses from their `reports/metal-upstream-rendering.md`): cropped Settings icons and negative RGB traced to uniform arrays declared smaller than the bound range; `NativeMetal` `c9c823bc` widens FP16 reciprocal/divide to FP32 on GPUs before gen 8. Audit Arcturus uniform array sizes.
2. Resolution: `QcomDsiDcsDisplay/src/QcomDpu9FuxiScanout.cpp` scales 1206x2622 -> 1080x2400 in the VIG0 pipe; phase step `(src << 21) / dst` (ours 1125->1080, 2436->2400). Check offsets/filter against the Linux SM8250 DPU catalog.
3. Hangs: our D20 result (every variant hung after the first) fits an incomplete restore; compare `gpu_recover` with the sequence above.
4. cpufreq: `package/CpuFreqProbe.cpp` has a 16 ms governor with touch boost and a frame-rate floor; our EPSS base and core groups differ.
5. UFS: `ShengUfs/SmmuTakeover.h` plans/checks a bypass bank; `2fe240cf` handles a stream left mapped after a warm reset; `4138a899` replaces bypass with a coherent identity map; `e4bff387` handles a non-snooping controller (commit says not run on hardware).
6. Touch/panel: their Novatek SPI touch does not help our S3908; `QcomDsiCmdDma.c` and `QcomDpu9CmdVblank.c` are good references for DCS commands and TE vblank.
7. Shader compiler: ir3; use theirs as a test oracle for Arcturus's AIR reader.

## Licences
`Adreno740`, `AirNir`, `ArmSmmu4K`, `AdrenoPM4` MIT; `NativeMetal` BSD-2-Clause-Patent; `metal2vulkan` GPL-2.0+/LGPL-3.0+ (avoid copying); `QcomDsiDcsDisplay` has no detected repo licence (source carries BSD SPDX tags); `NativeAdrenoA740HwInit.h` is tagged MIT but partly generated from Linux `a6xx_catalog.c` (check provenance). No vendor GMU firmware in git; the zap image is signed, use ours.

## Next steps
Zero-copy scanout; 1125x2436 -> 1080x2400 scaling in that pipe; ACTLR readback of our GPU bank vs Linux; uniform-array audit and FP16 -> FP32 retest on the icon shaders; full `gpu_recover` restart (secure-mode exit included); WPTR fence check + "is the CP moving?" test before recovery; scope cache maintenance per submission; EPSS governor with touch boost; run their AIR corpus tool on our metallibs. Display/SMMU steps need a separate image and the owner's "go".
Not verified: any fps figure for sheng, any hardware result for fuxi, a6xx support, whether SM8250's display scaler matches the SM8550 register layout.
