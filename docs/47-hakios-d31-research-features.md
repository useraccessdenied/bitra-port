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

## D32 (built and staged 2026-12-24, NOT booted): scanout slots and flip buffers from the loader's low region
`bitra-d32.img` 16a4e5d9...39cd (hakios/main branch `bitra-d31`, commit "D32"). Boot-args as D31. The loader already keeps 128 MB below 4 GB for the kernel (`lowdma=0xf7bf0000 lowdma_mb=128`, nothing uses it with wifi=0); the kernel's window is above 4 GB, so its own pieces below 4 GB never existed. New: `MiniIOSurfaceLowPool()` (MiniIOSurface.cpp) maps the top `lowdma_scan_mb` (80) MB of that region Normal non-cacheable once (`ml_io_map_wcomb`, hakios_normal_nc range left open over it so user/GPU mappings are Normal too), carves 4 scanout slots (11056 KB, `IOMemoryDescriptor::withPhysicalAddress`; surfaces' `memory` is now an IOMemoryDescriptor, user mappings add kIOMapWriteCombineCache for these) and the 2 flip buffers (10 MB). Switch: `lowdma_scan=0` turns it off. Not for use with wifi=1.
Look for: `lowdma_scan: 80 MB ... mapped`, `a 1125x2436 frame of the window server's ...: in one piece, for the display controller`, `flipping:` lines (`buffer N from the loader's low region`), then fps (copy gone?) and `AN UNDERRUN` (flipping then undone). Risks: cache aliasing of the region (UEFI had it mapped cacheable before; stale dirty lines), a user/GPU mapping that is not Normal-NC (Device alignment faults in bzero/memcpy), GPU SMMU mapping of the surface pages.

## Test plan for when the phone is back (prepared 2026-12-24, nothing here has run on hardware)

State: the phone is in Alpine on userdata; the Darwin root (`system27-d7.apfs`) is in `super` at +64 MiB (verified by readback); `bitra-d32.img` is staged on the Mac. Each boot needs the owner's "go" for that image (CLAUDE.md). Every image is a RAM boot that writes nothing to flash.

| order | image | sha256 | what it changes | what to read |
|---|---|---|---|---|
| 1 | `bitra-d32.img` | 16a4e5d9...039cd | scanout slots and flip buffers from the loader's low region (`lowdma=`), write-combined | `lowdma_scan: 80 MB ... mapped`; "in one piece, for the display controller"; `flipping: buffer N from the loader's low region`; `fps:` lines; `AN UNDERRUN`; any panic or bus hang |
| 2 | `bitra-d33.img` | 84cfd942...6b28 | D32's kernel + `gpu_exact=0` (one pipeline-idle wait less per GPU submission) | same, and compare `fps:` and `tl: q` against D32 |

`bitra-d33.img` is built (`work/bitra-images/`, build-d33.log) but not staged: `bitra-agent stage bitra-d33.img --sha256 84cfd9429075477640e7c85a0546539536b3128d55adce946f15ad5c96676b28 < bitra-d33.img` when the Mac is reachable.

Read the rings after each run (the kernel ring is 8 MiB): `insmod /root/xnulog.ko pa=0xf4100000 size=0x800000` and `pa=0xf4000000 size=0x100000` for the loader's; header 64 bytes, then text; grep on the phone, do not `get` the whole file.

If D32 does what it should, in order of what to look at next:
1. flipping on and no underrun: the frame copy is gone; compare the fps median with D31's ~30 (17-60 while moving).
2. flipping on, underruns: the low region's mapping or the pipe's fetch timing; try `lowdma_scan_mb=` smaller, or `fb_flip=0` to keep the pool but copy.
3. flipping off, "no piece": the pool did not map; read the `lowdma_scan:` line for why.
4. panic or alignment fault in bzero/memcpy on a pool address: the mapping is Device; the `hakios_normal_nc_lo/hi` window did not take effect (pmap).
5. `lowdma_scan=0` returns to D31's behaviour.

Not in either image (needs a decision or a measurement first):
- `metal_fp32` (branch `bitra-f-shaderfp32`, commit aaa9aaf): widens half reciprocal and divide to float for the pale-icon hypothesis. Compiled and host-tested 2026-12-24: `make test MESA=1` in `graphics/arcturus` runs 335 tests, the new `half_divisions_and_roots_are_widened_only_when_asked` passes, and the 2 failing checks (`compiler_reads_the_vector_splat_constants_llvm_as_writes`, `a_cached_stage_that_does_not_hold_together_is_compiled_again`) fail the same way on the base commit 0ebfd9b (334 tests), so they are not from this change. Not on hardware: the engine runs from the Darwin root, so using it needs the iOS cross build (`mk-mesa.sh`, `darwin/userland/arcturus.sh`) and a new root image; no D32/D33 image has it.
  Host Mesa tree: `XNUDEPS=.../hakios/xnu-12377-hakios-deps graphics/arcturus/tools/mk-mesa-host.sh` (Mesa 25.0.7 from archive.mesa3d.org, hash checked; a venv at `$XNUDEPS/build/mesa-host/venv` made with `uv venv` + `uv pip install mako pyyaml packaging meson ninja`, since the script's own `pip` step is skipped when the venv exists; took about 4 minutes). Then `PATH=<android clang-r563880c>/bin:$PATH make test MESA=1 -j16` (llvm-as comes from that clang).
- `mdp_clock`: the display clock's source and divider read as 460 MHz if `disp_cc_pll0` is 1380 MHz; raising it to 345 or 400 could slow it. Measure `disp_cc_pll0` first.
- GPU submission costs left from the audit: the kernel's duplicate cache invalidates (adreno.c ~5502, render.cpp ~1224) matter little because Arcturus already uses its quick batch start after the first init; fence polling at 50-200 us is the remaining one.
- `console_screen=1` is on in both images; it is not known whether the kernel still paints to the panel while the UI runs. If fps stays low with flipping on, test `console_screen=0`.

Patches and the (gitignored) board dts for D31/D32 are exported to `uefi/hakios-bitra/d31-d35/` (git format-patch from 0ebfd9b, plus `dts-bitra/`).

## Planner comparison: Arcturus render.cpp vs the NativeMetal planner (2026-12-27)

Source: a read-only review of the public Snapdragon8Elite-Hackintosh repo (`metal-v2/unixnu-nativemetal/`, its own licence is BSD-2-Clause-Patent; the repo root is MIT) against `graphics/arcturus/src/render.cpp` and `command.cpp`. Code was read, nothing was measured. Their target is an Adreno 740 (3 MiB GMEM); ours is an Adreno 650 (1.125 MiB). Do not copy their thresholds: "more than 4 tiles goes to sysmem" would demote nearly every full-screen pass on the 650.

Ours decides GMEM vs sysmem when the pass opens, from draws, tile count and measured time (`render.cpp:3817-3857`, `likeVerdict` in `command.cpp:418`). Theirs uses static rules after the whole pass is known and has no timing feedback. Check `CommandBuffer::passTimes()` before changing anything: it says whether the planner matters for the 17-60 fps.

Ideas, ranked (all apply to a6xx as-is unless noted):
1. Let timing veto GMEM. `likeVerdict` only promotes; a pass at the minimum weight always gets tiles (`render.cpp:3844`). Add a sysmem probe.
2. Put load/store actions and UBWC into `tuneKeyOf` (`render.cpp:2547`), which now hashes only size and formats.
3. Keep binning for partial-screen passes. The grid moves to the draw area and disables binning when its corner is not 0,0 (`render.cpp:4540-4546`).
4. Re-pick the bin width at close if nothing fetched the framebuffer (`gmemTiles`, `render.cpp:2477`). Estimated 4 to 2 tiles for a 700x700 draw area on a 1080-wide target.
5. Skip binning when it cannot pay (they need at least 3 tiles and 4 draws, or 2 tiles and 8 draws). Tune on the phone.
6. Chain adjacent GMEM passes without the cache-mode restore (needs a6xx adaptation, `render.cpp:2946-2951`).
7. Flush for copies only on a real conflict (needs a6xx adaptation, high corruption risk).
8. Merge passes whose attachment sets differ (needs a6xx adaptation, medium to high risk).

Do not copy: their static thresholds, replacing timing with rules, a7xx-only commands (`CCU_RESOLVE`, `RB_RESOLVE_CNTL_3`), excluding framebuffer-fetch passes from binning, or the serialized batch layer.

## Boot results D32, D33, D34 (2026-12-27)

| image | scanout pieces | frames in scanout | fps while moving (median / min / max) | underruns |
|---|---|---|---|---|
| D32 | 4 x 11056 KB: too small, "no piece put aside free" x3 | 0 | 24.8 / 16.3 / 146.7 (69 samples) | 0 |
| D33 (D32 + `gpu_exact=0`) | same | 0 | 27.0 / 11.1 / 60.0 (46) | 0 |
| D34 (D32 + 1 MB room per piece) | 4 x 12016 KB, "in one piece, for the display controller" x3 | all (e.g. 301 of 301) | 60.0 / 56.5 / 61.8 (158) | 0 |

- Cause of the D32/D33 miss: the pieces were `PAGE + round_page(4608*2436 + 64 KB)` = 11056 KB, the window server's frames asked for `IOSurfaceAllocSize` 11567104 (+ state page = 11300 KB). Fix: 1 MB of room (`MiniIOSurfaceSetScanout`, commit e07652e on `bitra-d31`).
- D34 holds 60 fps with no underruns and no panics. `gpu_exact=0` did not help on its own (D33). The 60 cap is probably `CA_FRAME_RATE_POLICY=2`; the panel scans at ~121.7 Hz, so 120 needs a policy/CA change.
- Reading the rings: use `grep -a`; the text has binary bytes and plain grep prints nothing.

### D35 (D34 + `fb_hz=120`, commit 7317591, sha 1fbc8b42...)
The 60 cap was `fb_hz`'s default (60), the refresh the driver tells the window server; not `CA_FRAME_RATE_POLICY`. D35: 158 `fps:` samples while moving, median 119.95, min 93.5, p90 120.1, max 121.6; all frames in scanout (601 of 601); 0 underruns, 0 flushes not taken, no panics. The one low 5 s window (242 frames, 48 a second) is a quiet stretch, not a stall (the ring shows 0 swaps waiting). Not judged yet: how it looks (tearing, smoothness): needs the owner's eyes.

**Correction (2026-12-27, D35 run 2):** the owner saw no picture on D35. The ring (31 `fps:` samples, median 118.6; all frames in scanout; 0 underruns; every flush taken) cannot see the panel, so the fps/scanout results above are the driver's counts, not proof the screen shows the UI. D32-D34 were not watched closely and may have been dark as well. Bisect planned: D36a `fb_scanout=0` (CPU copy into the low-region flip buffers), D36b `fb_flip=0` (D31's display path).

### D36a (D35 + `fb_scanout=0`, sha 9525548e..., commit 1790132): the panel shows the UI (owner, 2026-12-27)
With the CPU copying each window-server frame into the flip buffers (low region, shown by address, `fb_hz=120`) the display comes up. Ring: 51 frames shown by address, 0 in scanout, 0 underruns; 41 `fps:` samples, median 30.7 (min 11.2, max 62.1), i.e. D31-like speed. So flipping and the low-region flip buffers are fine; what leaves the panel dark in D35 is the direct scanout of the window server's surfaces (pieces at 0xfabf0000..; pipe SRC0_ADDR at the piece, QSEED scaler 1125x2436 -> 1080x2400, stride 4544 vs the panel's 4320). Not yet known whether the cause is the pipe setup (scaler/stride/source rect) or the surface's content. D36b (`fb_flip=0`) is staged but was not booted: D36a already answers the question it was for.

### D38-D40: why the real UI is at ~37 fps (2026-12-28)
- D38 (GPU can map the scanout pieces; picture up, owner confirmed) = 37.6 fps median while moving; D39 (UBWC textures on) 38.0: no change, nor did `gpu_exact=0` (D33). The GPU is the limit: 10-24 ms per submission, 55-82% busy in the moving windows; the display side is idle.
- D40 (`metal_fps=draws`, 1141 engine lines): of 7437 ms of GPU time listed by program, **6142 ms (83%) is one program, `VfxXh+A3Xhf`** (fragment shader of 32 words, no textures, a solid fill): 12448 draws at ~490 us each, in the heavy windows 790 draws in 2 s at 822 us, each over the whole 1125x2436 surface at (0,0). 11 MB per fill at ~860 us is ~12.8 GB/s, the memory write rate (docs/47 ddr notes: 12.4 GB/s without the DDR vote). So the frame is many full-screen solid fills, bound by memory writes.
- The slowest passes are 13-15 draws of 1125x2436 in sysmem or 44 tiles, 5-7 ms typical, spikes to 20-60 ms in both modes (tiles total 1326 ms in 109 listed passes, sysmem 1827 ms in 95): GMEM vs sysmem is not what separates them.
- Ideas, not tried: (1) turn the first full-screen constant-colour draw of a pass into a clear (free in GMEM, a fast clear in sysmem); (2) skip fills fully covered by a later opaque full-screen draw; (3) the DDR vote for bitra (board.dts lacks `ddr-rpmh`; max vote was 15.4 vs 12.4 GB/s) and (4) fewer full-screen passes by merging passes (docs/47 planner idea 8).

**Correction to the D38-D40 section (2026-12-28, from a code read of the engine):** (1) the logged "1125x2436 at (0,0)" is viewport intersected with scissor (`drawArea`, render.cpp:2581), not the pixels covered: whether `VfxXh+A3Xhf` fills the screen is not proven, and the 12.8 GB/s figure assumed full coverage. (2) The 83% is of sysmem draw time only (draws in tiles are counted 0 us, command.cpp:528). (3) `v:6` is the vertex count. Still true: the program is opaque (no ` blend` in its line), about 10 draws a frame at ~38 fps. A draw-to-clear conversion gains little in sysmem (a linear IOSurface has no fast clear: CP_BLIT writes every pixel); in GMEM a clear is free but needs the colour, which the engine cannot extract yet; no overdraw elimination exists. Next measurement: covered samples per draw with the occlusion-query path (render.cpp:2231). Decision rule: samples near 2,740,500 with blend 0 and mask 0xf justifies dropping earlier side-effect-free draws; much lower means partial quads. This is an engine change: it needs the iOS cross build and a new Darwin root in `super` (a kernel-only image cannot carry it).
