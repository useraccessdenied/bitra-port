# 47 HakiOS D31: the research features, built together (2026-12-24)

Built after docs/43-45. **Not booted yet** (needs the owner's "go" for `bitra-d31.img`).

## What the kernel already had (the research docs 44/45 assumed it did not)
Flipping (`fb_flip`), scanout of the window server's surface with the pipe's QSEED scaler (`fb_scanout`, 1125x2436 -> 1080x2400), the panel TE model (`fb_scan`), early/queued swaps (`fb_queue`), a cpufreq governor with touch/frame hint (`cpufreq.c`), a GPU hang recovery with fence reset (`hakios_gpu_recover`). On bitra all of the display ones were OFF: the board file had no `scanout-pipe`/`ctl0`/`flip-region` and no `display-scan` feature, so the D27 log says "panel scan: no readout counters on this board: frames written at once". That, not missing code, is why every frame is still a ~8 ms CPU copy.

## D31 changes (branch `bitra-d31` in hakios/main, commits 238d3c9 and the gpu_spin one)
- Board data (gitignored dts dir, so recorded here): `soc.dtsi` display { scanout-pipe 0x0ae05000 (VIG0), scanout-flush-bit 0, ctl0 0x0ae02000, scanout-intf-index 1 }, `board.dts` features += "display-scan", screen { statusbar-leading-shift 0, flip-region 0x2300000 }. Values: display summary of docs/34 (vig0 active, SRC0_ADDR 0x9c000000, ctl0 0xae02000) and Linux dpu_6_0.
- Bug fixed on the way: `fIntfIndex` was derived as 55 for INTF_1 on SM8250 (DPU 7 layout); new optional key `scanout-intf-index` (board.h, boards.py, MiniIOMobileFramebuffer.cpp).
- Kernel log ring 1 -> 8 MiB (loader ramlog.c RAMLOG_KERNEL_SIZE; kernel accepts up to 16 MiB). Ring at 0xf4100000 now 0x800000: read with `size=0x800000`.
- `gpu_spin_us=N` (default 0): spin the first N us of a GPU wait (BoardGPU.cpp). D31 does not turn it on.
- Defconfig `bitra_d31_defconfig` = D30 minus metal_paths/metal_trace, + tl_console=1, `exec_env=backboardd:CA_FRAME_RATE_POLICY=2`, `exec_env=SpringBoard:CA_FRAME_RATE_POLICY=2`, loader_return_after=300. Userland = root26-arc10 (same as D30).

## Not in D31
- `metal_fp32=1` (widen half fdiv/rcp/rsq/sqrt to fp32; branch `bitra-f-shaderfp32` aaa9aaf): written by an agent, **never compiled or tested** (needs a MESA=1 host build; no host Mesa tree exists here). Uniform-array sizing: agent found no undersized array by reading (air_to_nir.c:996, 8658; render.cpp:822 unbound UBO reads zeros silently).
- `mdp_clock`: dropped. `0x100105` decodes (source 1, div 3, HW_CTL) to 460 MHz if disp_cc_pll0 runs 1380 MHz, i.e. the firmware may already be above alioth's 400; raising would slow it. Needs a measurement (PLL0 registers) first; MMCX vote path exists (rpmh_resource("mmcx.lvl"), adsp.c rail_position pattern).
- metal_coalesce: unsafe as the code stands (a surface's drawn mark is set at submission; holding a commit back can show a stale frame). Agent's cost list: duplicate colour/depth cache invalidates (adreno.c:5502 and render.cpp:1224), two idle waits per submission (gpu_exact=1), faults() before/after each submit, fences polled at 50-200 us. 21 ms at 5.5-6 ms per submission is ~3.5-4 submissions of real GPU work: look at `tl: q`/`tl: Q` lines (gpu_log=1 touch_lat=1) before optimising.
- cpus=4 comparison, profiler port.

## What to read in the D31 log
`flipping:` lines (off reasons: no clock, pipe fetches other address, underrun -> undone), `panel scan:` model lines, `fps:` windows (compare D23 53-60 fps with the copy), underruns, any `THE BUS HUNG`. If flipping falls back, the log says why; then D31 behaves like D30 plus the 8 MiB ring.

## Environment notes
Build: `PATH=<android>/prebuilts/clang/host/linux-x86/clang-r563880c/bin:$PATH THEOS=hakios/work/theos kernel/build.sh -j24`, loader `arch/arm64/boot/build.sh`, `tools/opencore.sh build --device bitra ... --resident flashboot-arc10.apfs --root-image root26-arc10.apfs --defconfig bitra_d31_defconfig`, `port/uefi/hakios-bitra/mkbitra_gz.py` (needs the same PATH for OpenDuet/launchd).
**The Darwin root in `super`+64 MiB was overwritten by the Android test super flash of 2026-12-24** (hash at +64 MiB no longer system27-d7.apfs): it must be reflashed before any HakiOS boot, which in turn destroys the Android super test image. The phone's Alpine fallback has no Tailscale/Wi-Fi; `ssh bitra` and hakios-run.py's ring read need the agent route (`ssh mac "bitra-agent sh ..."`).

## D31 result (2026-12-24 10:27-10:33, `bitra-d31.img` 05e96fc3...5955, booted after the owner's go)
Darwin root first reflashed (tools/push-darwin-window.py: 5 chunks of 1 GiB, each sha256-checked on the Mac and the phone, whole range read back from `super`: ALL MATCH, root_apfs_size=0x112bc1000; the agent's `put` of a single 4.6 GB file fails: macOS read() >= 2 GiB, EINVAL). Booted, no panic, Linux (Alpine) back after ~6.5 min. The 8 MiB ring held the whole run (7.6 MB of text, no wrap).
- **Panel scan model now works** (display-scan): "a refresh every 8215 us (121.7 Hz), read out in 6200 us (2583 ns a line)".
- **Flipping and scanout are still OFF, for a different reason than the board data**: "MiniIOSurface: scanout: no piece 0 of 11056 KB below 4 GB" and "flipping: no 10240 KB in one piece below 4 GB for buffer 1: off". The pipe fetches 32-bit addresses and the kernel's memory below 4 GB has no free contiguous 11 MB by the time the framebuffer driver starts (the code comment says some 25 MB of it exists in one piece). So frames are still copied by the CPU (fps while moving 17-60, median ~30, longest 30-90 ms; same as D23-D30).
- No panic, no bus hang, no GPU hang lines; CA_FRAME_RATE_POLICY=2 made no visible difference.
- **Next fix**: give the display a region below 4 GB that the kernel does not manage: have the loader reserve ~40 MB (3 x 11 MB slots) with AllocateAddress below 4 GB (e.g. just below 0xf4000000 or in the free RAM next to the rings) and pass it as boot-args (the way `pmring` is); MiniIOSurfaceSetScanout and flipStart take their buffers from it instead of inTaskWithPhysicalMask. Alternatively allocate the buffers before the rest of the kernel fragments the low window.
