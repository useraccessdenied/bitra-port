# Mu-Silicium UEFI on bitra, and the XNU / HakiOS idea (2026-11-23)

Goal: try the Darwin kernel (XNU) through the HakiOS project, at least to a framebuffer boot (and a USB NCM shell if it exists).

## HakiOS review (source read, nothing of it built or run)
- HakiOS ([oosexgang/hakios-xnu-kernel](https://github.com/oosexgang/hakios-xnu-kernel), POCO X6 fork [JosephMontfort/hakios-xnu-kernel-garnet](https://github.com/JosephMontfort/hakios-xnu-kernel-garnet)) is an XNU port that
  runs **as a UEFI application** (`loader.efi`, built without EDK2) on top of a Mu-Silicium UEFI that is started with `fastboot boot`. Payload (kernel + images + boot args)
  follows the UEFI image and is copied to reserved RAM by a BootShim.
- No SM8250 device package exists (only SM7325 / SM7435 phones). Porting is data (`board.dts` + `soc.dtsi` from the phone's live DT, framebuffer address from the loader log).
- **No USB NCM / gadget driver.** The loader has a small fastboot-protocol server on top of the UEFI USB-gadget protocol (needs UEFI USB device mode); debugging is
  the framebuffer plus loader logs. A network shell would be a new XNU driver.
- Writes: only to a partition named `darwin` (GUID/LBA-checked) and `logdump`; bitra has neither, so by default nothing is written. No network code found in the loader.
  The prebuilt binaries in the garnet fork were NOT used; Darwin user space needs an Apple IPSW the user supplies (identity.h, placeholder otherwise).

## Mu-Silicium for bitra
Project-Silicium/Mu-Silicium has `Platforms/Realme/bitraPkg` (SM8250-AC, status table "Inactive"). Built from source, RAM-booted with `fastboot boot` (nothing flashed):

| Step | Result |
|---|---|
| Release build, RAM boot | blank screen, phone resets to Alpine after ~1 min (release logs nothing) |
| DEBUG build | log is drawn on the framebuffer (FrameBufferSerialPortLib): works, too fast to read -> `PcdFrameBufferDelay` per newline |
| UEFI stops in `UFSDxe.efi`: `ufs_error_log: 28b`, `ASSERT_EFI_ERROR (Device Error)` `UFS.c +1029` | fixed by `EnableUfsIOC` = 1 (bitra had 0, the working sibling alioth has 1) in `ConfigurationMapLib.c` |
| Next stop: `pil-abl Failed to read from partition / Failed to load ELF file / uefipil.cfg auto processing failed, target panic` | `[AUTO] ABL` in `Binaries/bitra/RawFiles/uefipil.cfg` makes PIL load the `abl` partition (LUN 4, type GUID matches the real GPT) and that read fails; emptied the `[AUTO]` list |
| Result | **UEFI reaches BDS**: DXE drivers (UFS, SDCC, PMIC x5, SPMI, RPMh, clocks, USB init, SMBIOS, ACPI) load, the Silicium logo shows, `[Bds] Booting USB Storage`, `USB boot desired, but no USB devices found`, then it resets into Alpine (nothing to boot) |

Minor errors in that log, not fatal: `CPU Vectors region not present in cfg file` (ArmCpuDxe), `Rpmh Sleep callback registration failed (0x...03)`, `PlatformUpdateSmBiosType17: Failed to get DDR Speeds`.
The `abl` read failure itself was not diagnosed (probably the UFS driver does not expose LUN 4 to PIL, or the ABL image check); it is skipped, not solved.

## HakiOS loader.efi runs on bitra (2026-11-23)
`loader.efi` built from the HakiOS tree (`arch/arm64/boot/build.sh`, clang + lld-link, 76 KB, placeholder identity), embedded in the UEFI firmware volume (`FILE APPLICATION` GUID
7A6E1A52-0C5D-4E3B-9B1F-4C1D2A0B7E01 in `bitraPkg/Include/RAW.inc`) and registered as a Boot Manager entry "HackiOS" in `PlatformBootOptions.c`. With `PcdFrameBufferDelay` back at 10 ms the boot is fast again.
Owner photo of the screen: the HackiOS banner (the text says "POCO X5 Pro", hard-coded) and
`XNULOADER v3 | UEFI recovery`, `CurrentEL=1 MIDR=51df805e CNTFRQ=19200000 image=a1000000`, `display 1080 x 2400 at 9c000000`, `platform qemu-virt` (no bitra board package, so it falls back),
`no payload at f0000000 (magic 0)`, `usb: start failed 800000000000000e` (EFI_NOT_FOUND: no UEFI USB-gadget protocol, as expected), `USB recovery unavailable; holding in loader`.
So: UEFI -> boot manager -> HakiOS loader -> framebuffer text works; what is missing is a payload (kernel + userland) and a bitra board package.

## What it means for XNU
- **Framebuffer boot of the UEFI: reached.** The HakiOS loader could draw on the same framebuffer (0x9C000000, 1080x2400x32).
- **USB NCM shell: not possible in this stack.** Mu-Silicium lists USB device mode as not working on bitra (there is no USB device after the UEFI starts), and HakiOS has no network gadget anyway.
- Remaining work before a Darwin kernel runs: get `loader.efi` into the firmware volume (or a USB/ESP) as the boot option, hand the payload over (boot-image ramdisk), write the bitra `board.dts`/`soc.dtsi`, and
  provide Apple's `identity.h` from an IPSW. None of this is done.

## Reproduce
Sources are kept outside the repo (`~/projects/bitra/mu-silicium`): `git clone --recursive --depth 1 https://github.com/Project-Silicium/Mu-Silicium`, a Python venv with `pip-requirements.txt`,
the AOSP clang (has lld-link), a shim directory with an empty `uuid/uuid.h` plus a `libuuid.so` symlink (no sudo, host has only the runtime library), and
`sed -i 's/"scope": "edk2-build"/"scope": "unused-x86-nasm"/' Mu_Basecore/BaseTools/Bin/nasm_ext_dep.yaml` (the x86 nasm NuGet package needs Mono and is not used for AArch64).
`uefi/mu-silicium-bitra/` holds the changes as patches (`mu-silicium-bitra.patch`: `EnableUfsIOC`, `PcdFrameBufferDelay`; `mu-silicium-binaries-bitra.patch`: the `[AUTO]` list) and `build.sh`.
Build `python3 build_uefi.py -d bitra [-r DEBUG]`, then `ssh mac "stage --sha256 H x.img"`, `to-fastboot`, `ramboot x.img`. If the UEFI hangs, hold power ~15 s and power on normally (a keys-entered fastboot also works for `ramboot` here).

## XNU kernel built for bitra (2026-11-23, host only, nothing run on the phone yet)
Plan: HakiOS "garnet" tree (Darwin userland 16.5 / xnu-8796.121.2, no pointer authentication; the main HakiOS tree's Darwin 26/27 needs a team tree that is not public).
Owner-supplied IPSW: `iPhone10,3,iPhone10,6_16.5_20F66_Restore.ipsw` (6.17 GB, BuildManifest checked: 16.5 / 20F66; kept outside the repo, not unpacked yet).
- `tools/hakios-device.py new bitra --soc sm8250 ... --fdt <stock kona v2.1 dtb>` made `devices/bitra` (copy in `uefi/hakios-bitra/device-package/`). 12 of 16 SoC values came from the tree; missing: soc_cmd_db, soc_mpss_mem, modem_ipa_fw_at, soc_pas_mpss (all modem related). All 23 phone drivers are left out to begin with.
- Build prerequisites on this immutable host without root: autoconf 2.72, automake 1.17 (Perl `threads` disabled in its installed Config.pm; missing core Perl modules File::Compare/Copy/Find taken from the perl 5.44 source), libBlocksRuntime + libdispatch (tpoechtrager/apple-libdispatch; block.cpp removed and one stub symbol because it does not compile against libstdc++ 16), cctools-port (ld64, nm, otool ...) and the iPhoneOS 16.5 SDK (theos/sdks), the uuid header shim from the Mu-Silicium build. Script: `uefi/hakios-bitra/toolchain2.sh`, environment `xnu-env-host.sh`.
- `xnu-deps/setup.sh` then `./xnu-build.sh -j16 -k BUILD_DSYM=0` (dsymutil is not in the AOSP clang; the dSYM is optional). The build ends with the documented `check_all_exports` error; the kernel is linked.
- Config: `devices/bitra/configs/bitra.config` leaves every phone driver out; `CONFIG_HAKIOS_ADRENO710=y` is built in only because HakiosGPU (always built) needs symbols from an Adreno driver (inert without `adreno=N`). Built in: adreno710 + virtio drivers; boot arg `ufs=2`.
- Result: `hakios-kernel-bitra`, Mach-O arm64, 14.9 MB, `Darwin Kernel Version 22.5.0 ... xnu-8796.121.2`, sha256 `355dd2de...f907d5`. Untested: no payload image, no loader board entry for bitra, nothing booted.

## First XNU boot on bitra (2026-11-24)

The HakiOS loader (patched with a `bitra` platform: GICv3 0x17a00000/0x17a60000, selected by the framebuffer at 0x9c000000) starts the
iOS 16.5 XNU kernel (xnu-8796.121.2) on the phone from `fastboot boot` + the Mu-Silicium boot menu entry "HackiOS" (press Vol-up at the Mu logo).
Photographed on the panel: loader banner, `platform bitra`, `display 1080 x 2400 at 9c000000`, kernel mapped and entered (`jumping to fb41d4a8`),
then the kernel's own verbose log (iBoot version, IONVRAM, `Security policy loaded: ... Seatbelt sandbox`). The kernel's text and UEFI's debug
console draw over each other, so the screen is garbled. Not yet: root image (`hello`) result, anything past policy init, a clean log.

Payload delivery: a 15 MB copy by the boot shim with the MMU off never finished (phone stuck on the fastboot logo; tests with 80 B, 15 MB zero,
different destinations isolated it). The shim (`uefi/hakios-bitra/BootShim-payload.S`) now only leaves a mailbox at 0x9FEFF000 (FD tail) and the loader
copies the payload with caches on (`loader-bitra.patch`). Also fixed: a literal pool after the `_Payload` label shifted the FD copy.
Build: `uefi/hakios-bitra/mkbitraimg.py --payload payload.bin -o img` (payload from `xnuloader/mkpayload.py kernel=... ramdisk=...`).

### Userland runs (2026-11-24, later)
Kernel log pages (loader shows its own log and the kernel's log in 20 s pages after the run, `show_log_pages` in `loader-bitra.patch`, since the
kernel's console and UEFI's overdraw each other) show a complete boot: `Added memory device md0/rmd0`, `BSD root: md0`, `bsd_init: done`,
`load_init_program: attempting to load /sbin/launchd`, then `pid 1 exited (exit 0)` and the panic `initproc failed to start` - which is what the
test program `hello` (the root image) does by design. So the iOS 16.5 kernel runs on the SM8250 and executes a Darwin process.
Two bugs found on the way: (1) RAM keeps the previous run's payload across the warm reset and the loader reused it (its magic was still there),
so images sent later seemed to change nothing: the loader now takes the shim's mailbox first; (2) the kernel only gets its root image and
boot-args when `rd=md0` / ramdisk entries are present (`mkbitrapayload.py` puts small entries first and pads the end).
Not working / open: display is the loader's text only (XNU draws 1125x2436 on the 1080x2400 panel), `cpus=1`, no storage/touch, no Darwin userland
image yet (the 2.5 GB system image from the IPSW must come from somewhere other than the boot image: UFS or the Alpine partition).

### System image built (2026-11-24)
`sysimage/unpack.sh` on the owner's iPhone10,3/10,6 16.5 20F66 IPSW (Apple files stay in `hakios-src/garnet/sysimage`, outside the repos), then
`PREBUILT=1 REST=1 SYSTEM=1 userland/build.sh`: `userland/system.apfs`, 2,475,704,320 bytes, sha256 a70a25e6f589913ded1a39111687a0c55d526cc725de1d846f2dd11dadd6677d
(not published: it holds Apple's files). It cannot travel in the fastboot boot image (2.4 GB); HakiOS sends it over USB (`xl ramdisk`), which bitra lacks.
Plan: put it in unused space of `userdata` (past the Alpine ext4; only `userdata`/`boot` may be written) and read it through the UFS driver (`ufs=2`).
Logs: the loader dumps the whole kernel log at once; `pages=N` among the payload's arguments shows it in N-second pages. Mu's `PcdFrameBufferDelay` is 0 again.

## `darwin` partition created, system image written (2026-11-24)
- Owner approved a GPT edit on the UFS LUN that also holds the firmware partitions (safeguards below) to give HakiOS a dedicated partition.
- Before: `userdata` = sda11, 59,094,515 x 4 KiB sectors (ext4 filled all of it, 1.85 GB used). Backups in `backups/gpt-20261124/`
  (primary and backup GPT sectors, `sfdisk -d`, original LBA 0; the rootfs tarball, sha256 2c4b4b18..., stayed on the build host).
- Steps: RAM-booted the initramfs without `bitra.root` (image `d-1`), copied e2fsck/resize2fs/sfdisk plus musl libs from the rootfs into RAM, `e2fsck -f`,
  `resize2fs /dev/sda11 16777216` (64 GiB), then `sfdisk --no-reread` with a script that changes only sda11's size and adds
  `sda12 : start=19460616 size=16777216 name="darwin"` (type Linux data). sfdisk also rewrote the protective MBR (LBA 0); the original sector was restored with dd.
- Verified: entries 1-10 and the unchanged header fields byte-identical to the backup; only the two header CRCs, entry 11 and the new entry 12 differ.
  About 113 GiB at the end of the LUN is left unallocated.
- `scripts/write_darwin_part.py` writes an image to sda12 in 64 MiB chunks (stage, put, sha256 on the phone, dd), then reads the whole range back.
  A single `put` of the 2.4 GB file timed out (0 bytes arrived); 64 MiB chunks take about 4 s each.
- `system.apfs` (2,475,704,320 bytes, sha256 a70a25e6f589913ded1a39111687a0c55d526cc725de1d846f2dd11dadd6677d) is on sda12; readback hash matches, also after a reboot.
  Alpine boots from the shrunk `userdata` (63 GB, 2.5 GB used).
- Next: boot HakiOS with `ufs=2`/darwin root; the HakiOS UFS driver on the SM8250 controller is untested.

## Boot-image payload limit, gzip payload, storage blocker (2026-11-24, night)
- **Only about 12.5 MiB of the decompressed boot image reach RAM intact.** Per-MiB checksums printed by the loader (payload at 0xA03800A0)
  matched the host for MiB 0-11, MiB 12 was partly wrong and MiB 13-18 read as zeros (the loader is loaded at 0xA1000000, 12.5 MiB into
  the image; moving the ramdisk with `--ramdisk_offset 0x4000000` changed nothing). The earlier "15 MB payload copy hangs", the loop
  "kernel resets right after `jumping to`" and the failures of the 20-24 MB flash-root images all come from this: the tail of the kernel file was missing.
  The 16 MB image of the first working boot only lost the unused end of the kernel file.
- **Fix:** `mkbitraimg.py --gz` carries the payload gzip-compressed (20.2 MB -> 5.5 MB); the loader (`gunzip()` in `loader.c`, a small
  freestanding inflate) inflates it into the payload region and checks CRC-32 and size (`bitra: inflated ... CRC ok`). Verified: the flash-root
  payload (real `flashboot.apfs` boot volume, `stage0` as launchd) runs and the kernel halts at the end, then the phone returns to Alpine.
- **APSS watchdog:** read at start (`en=0 sts=0 bark=7ffff bite=fffff`): the bootloaders leave it disabled, so it was not the cause of the resets.
- **No UFS block device in Mu's UEFI:** `ufs: connect: 157 handles, 3 connected`, no BlockIo, no PartitionInfo. `UFSDxe` (Qualcomm binary from
  the phone's firmware) is in the DXE list but exposes nothing, so the loader cannot serve `darwin` (`ufs=2` needs it). Next: read why from Mu's
  in-RAM debug log (`fwlog:` lines, loader scans 0x9FFF7000), then either fix the UEFI side or use the kernel's own UFS host controller driver (`ufs_native=`).
- **`darwin` partition now holds Apple's layout** (`rootfs.apfs` + both cryptexes back to back, 8,365,539,328 bytes, sha256 9efb156f...; the piece hashes match
  the HakiOS documentation 9f430a58 / 2279bf44 / 6b9d1f09). Its type GUID is still the Linux data type (a write path would need APFS container type 7C3457EF-0000-11AA-AA11-00306543ECAC;
  reads do not check it). The RAM side: `flashboot.apfs` (4 MB boot volume, `CRYPTEXES=flash FLASHBOOT=1 PREBUILT=1`) as `resident`, `root.apfs` as `ramdisk`.
- Test images are kept in `releases/` (gitignored): `xnu-bitra-H.img` has 10 s pauses in the loader (after the firmware-log lines and before the jump).

## Image H result: the firmware UFS driver runs, but exposes no block device (2026-11-25)

Photos of image H (loader pauses 10 s). Mu's own log (RAM log buffer at 0x9FFF7000, read by the loader) says:

    Boot Device : UFS.
    UFS INQUIRY ID: SAMSUNG KLUEG8UHDB-C2D1 1903.
    UFS Boot LUN: 1.
    restore_to_ufs_from_buf: Backup region is corrupted either..
    boot_dev_ufs: 0x1
    BOOT: You are calling UFSFirmwareOps function now..
    ERROR: ufs fw head magic error!.   (twice)

So UFSDxe initialised the controller and talked to the disk (inquiry, boot LUN), and then only the firmware-update
path (UFSFirmwareOps) complained. Nothing in the log says why no BlockIo/PartitionInfo appears. The gzip payload
(5.5 MB -> 20.2 MB, CRC ok) and the kernel run are fine; this image (flashboot as md0, no root_apfs) mounts the
1-file boot volume, finds no launchd and halts, as expected.

Consequence: `ufs=2` cannot serve `darwin` (the loader needs BlockIo). The controller is live at 0x1d84000 (same
address as SM8250's `ufshc`), so the way forward is `ufs_native=1`, but the kernel's unit map (`ufs_native_map`,
`ufs_shared_pa` page) is built from the loader's BlockIo survey. For bitra the loader must instead publish a
synthetic unit list (LUN 0, 4096-byte blocks, 61,777,920 blocks) or the kernel must probe LUNs itself.
Also unknown: whether the controller's DMA (SMMU config) lets it reach the loader's `hc_area`.

## Images I and J: the kernel's own UFS driver on bitra (2026-11-25, built, not yet run)
- Kernel rebuilt with `CONFIG_HAKIOS_UFS=y` (`devices/bitra/configs/bitra.config`; the first bitra kernel had no UFS code at all).
- Loader (bitra, `ufs=2 ufs_native=1`, no PartitionInfo): publishes its own table, unit0 (LUN 0, 61,777,920 blocks of 4096) and
  `darwin` (start 19,460,616, 16,777,216 blocks, from `backups/gpt-20261124/gpt-after.sfdisk`), flagged `BLOCK_PART_SYNTH`, and offers
  the controller (0x1d84000) with its `hc_area`. UEFI's transfer list is kept and put back as before. Read only (`ufs_write` off).
- Kernel (`hakios.ufs.c`): for synthetic units the native map has no loader read to compare with, so it reads LBA 1 of the unit with
  its own driver and requires `EFI PART`.
- I = `root_apfs=ufs_darwin ufs=2 ufs_native=1 bootcpu=7 cpus=1`; J = the same without `bootcpu=7` (in case core 7 does not start).
  Both gzip payloads (5.7 MB). Unknown until run: whether the controller's DMA (SMMU) can reach `hc_area`.
- Patches: `loader-bitra.patch`, `kernel-ufs-bitra.patch`.

## Images I/J results and image K (2026-11-25)
- I (`bootcpu=7`): resets right after `jumping to`, no kernel output. J (core 0): the kernel boots with the UFS driver built in, finds the
  controller (CAP 1587031f, VER 300, HCE 1) and UEFI's list (9a12d000), whitelist self-test passes, and prints
  `native: transfer list switched from UEFI's 9a12d000 to this kernel's a3455000`; then the phone resets (nothing more on screen).
  After the switch the kernel rings a TEST UNIT READY (no data) as proof, so the controller's fetch of the list/UCD from the loader's
  image memory (a3455000) is what resets the phone (XPU/SMMU), not a data buffer.
- K = J with the list area in UEFI pages (`allocate_pages` BootServicesData; Qualcomm's UFSDxe keeps its list in its own pool).
  Still open if K also resets: the kernel's data buffers (`kmem_alloc_contig`, high RAM) and the core-7 start (I).

## Post-mortem log in RAM, and where the reset is (2026-11-25, images L/M)
- Photos were slow, so the kernel now mirrors its console into a 1 MiB ring at PA 0xf0000000 (loader reserves it with `allocate_pages`;
  `pm_put`/`hakios_pm_map` in `osfmk/console/video_console.c`). After a reset Alpine reads it (`tools/xnulog`: `insmod xnulog.ko`,
  `cat /proc/xnulog`; `echo > /proc/xnulog` zeroes it). Zero it and check it is all zeros before each run: then whatever is in it after
  can only be from that run (an empty ring = the run never reached the kernel's console).
- L (K + ring): log ends at `transfer list switched ... to this kernel's 99b26000` (list in UEFI pages): same reset as J/K.
- M (`ufs_native=3`, dry run: switch in/out/in, no command): no reset; the kernel runs to init and the user-space tests
  (19 of 23 checks pass; failing: the darwin mount [native reads off in this mode], the /private/var memory fs, a symlink, launchd.darwin).
  So the controller restart with a different list is harmless; the reset comes with the first command (the proof's TEST UNIT READY
  doorbell, i.e. the controller's first DMA fetch of this kernel's UTRD/UCD). Next: breadcrumbs around the doorbell (image N).
- Image N (breadcrumbs): the log ends at `proof: ringing slot 0 now (list 99b26000 run 1 HCS 10f IS 400)`; the `rung` line never prints, so the
  phone resets when the doorbell is written, i.e. at the controller's first DMA fetch of this kernel's UTRD/UCD (UTRD `10000000 0 f 0 99b27000 0
  800080 01000000`, sane). Image O (Mu with the stock `EnableUfsIOC = 0`): Mu does not boot at all (ABL goes to recovery); the patch's `EnableUfsIOC = 1` is
  needed on this phone. Remaining suspect: which memory the controller's DMA may reach (SMMU). Next: send the TEST UNIT READY through UEFI's own list
  and descriptor memory (no switch) to see whether DMA to UEFI's own pages works.
- Image P (`ufs_native=4`, TEST UNIT READY through UEFI's own list and its own UCD, kernel, no switch): resets at the doorbell too
  (`uefi-tur 1 ... ringing UEFI's slot 0 ... now` is the last line). Image Q (the same test from the loader at UEFI time, loader ring at
  0xf0100000 read with `insmod xnulog.ko pa=0xf0100000`): also resets (last line `uefi-tur: ringing UEFI's slot 0 now (HCS 10f IS 400 doorbell 0 run 1)`).
  So a doorbell from anything but UEFI's driver resets the phone (`androidboot.startupmode=hard_reset` in Alpine's cmdline afterwards),
  from the loader too, with UEFI's own memory and format. Not the kernel's mappings, not our memory, not our command.
- Linux has the UFS controller (SIDs 0xe0, 0x4e0) in a translated IOMMU domain (apps SMMU 15000000, SMMUv2, 87 stream groups, 74 context banks;
  `iommu_groups/8: DMA 1d84000.ufshc`). Theory: UEFI's driver maps its buffers in the SMMU around each command; an unmapped DMA is an SMMU fault
  that the secure side turns into a hard reset. Image R: the loader dumps the SMMU stream matching entries (`smmu_dump=1`) and sets the entries
  matching the UFS stream IDs to bypass (`smmu_bypass=1`) before the TEST UNIT READY.

## The UFS reset is the SMMU (2026-11-25, image S) 
Loader ring of S (apps SMMU 0x15000000, read at UEFI time; reading is safe): `sCR0 2d0406` (USFCFG=1: a transaction of a stream that no
group matches is a fault), `IDR0 4c017e57` (87 stream groups), only 5 valid SMR: ids 0x4a0, 0xc0, 0x0, 0x20 and 0x820 (mask 0x402); none matches the UFS stream IDs 0xe0 / 0x4e0
(DT `iommus`). UEFI's UFSDxe maps the controller only around its own commands; a doorbell from anyone else is a DMA of an unmatched stream: SMMU
fault, hard reset (`androidboot.startupmode=hard_reset`). This explains J..R (kernel and loader alike, UEFI's memory or ours).
Fix under test (image T): make a free stream group for each of 0xe0 and 0x4e0, S2CR type bypass first, SMR valid last, then retry the
TEST UNIT READY. The kernel's own driver will have to do the same (map 0x15000000, same two groups) before it takes the controller.
- Image T: the two new groups (0xe0, 0x4e0, SMR valid, S2CR type 1 = bypass) were written, but the S2CR reads back `20000` (type 2 = fault): this SMMU
  does not accept plain bypass from the non-secure side (idle groups are `...200ff`, also fault). Then the loader's TEST UNIT READY died in a loader
  exception: UEFI's list address (UTRLBA 9a135000) now held code (UEFI frees its list memory after use and reuses it; the list in UTRLBA is stale, so it
  cannot be used for commands, and the loader-side TUR test was dropped). Image U: a stage 1 context bank (free CB, `CBAR` type 1, 64-bit, TCR 39-bit 4 KB WB,
  MAIR0 0xff) with one identity table of 16 x 1 GB blocks (`0x741`), `SCTLR.M`, and the two groups translate (S2CR type 0, that bank); the kernel's
  own driver then does its proof and reads (`ufs_native=1 smmu_bypass=1`).
- Linux's view (Alpine, `/dev/mem` mmap of 0x15000000, read-only): UFS streams 0x4e0 (group 2) and 0xe0 (group 3) -> S2CR type 0, context bank 6;
  bank 6 `CBAR 0001f300` (stage 1, stage 2 bypass, MemAttr f, BPSHCFG 3). **Reading the registers of an enabled context bank hangs the bus** (reading bank 6's SCTLR
  from Linux did; so did my own read-back after `SCTLR <- 1` of bank 69 in image X, which is why the loader ring stopped there, not at the write). Context banks
  64-69 read fine while unused (CBAR 0, SCTLR e0); the SCTLR read of bank 63 hangs (it is enabled). Next (image Y): same, without reading banks back after enabling, CBAR 0001f300.

## The kernel's own UFS driver reaches the storage (2026-11-25, image Z)
Images X/Y: enabling a translated context bank (writing `SCTLR` with `M`) hangs the bus on this SMMU, and so does reading any enabled bank, so no page table.
Image Z does what Linux's Qualcomm SMMU code does for streams that should bypass (the hypervisor refuses S2CR bypass; Linux reserves the **last
context bank (73) as a bypass bank**: `CBAR` type 1 `0x10000`, `SCTLR.M` left 0, and bypass groups get S2CR type 0 with that bank): the loader writes
`CBAR(73) = 0x10000`, makes free groups 4 and 5 for the stream IDs 0xe0 and 0x4e0 with S2CR 73, and invalidates (`smmu_bypass=1`).
Result: no reset. The kernel's own transfer list is fetched, the proof TEST UNIT READY of LUN 0 runs (`OCS 0, response 21`) and the drive answers
`status 02, sense 2/04/02` (not ready, initializing command required: the unit has to be started, as Linux's sd driver does). The driver took that for
a failed proof and fell back to the loader (the loader has no Block I/O here), so the darwin mount failed with EIO.
Next (image AA): the driver treats a CHECK CONDITION to TEST UNIT READY as an answer, and on 2/04/02 sends one **START STOP UNIT, plain start** to the unit and asks again.
That is one new opcode in the driver's whitelist (`hc_refusal`): `0x1b` only with CDB4 = 0x01 (start, no LOEJ, power condition 0), not immediate, no data, only to
a unit reads may go to; stop, LOEJ, every power condition and the well-known units stay refused (self-test cases added). It writes no data.
- Image AA/AB: a TEST UNIT READY, and a READ of LUN 0, answer `2/04/02` (not ready, initializing command required); a plain START STOP UNIT to LUN 0 is refused by the drive
  (`5/24/00`). So the unit takes no I/O: the device is likely in a low power mode. The proof now counts a controller-run command with a valid response as proven.
  Image AC: the driver's one non-read command changes to what Linux's ufshcd sends to wake a UFS device: START STOP UNIT of the **device well-known unit
  (0xD0), power condition ACTIVE (CDB4 = 0x10)**, not immediate, no data. Every other START STOP UNIT (a normal unit, other power conditions, start/stop/eject
  bits) and every other use of a well-known unit stays refused (self-test cases). It writes no data.
- Image AC: the device-unit ACTIVE wake works (`START STOP UNIT` of 0xD0, power condition ACTIVE: response 00 status 00) and the TEST UNIT READY then passes. The first block-1 read
  completed without an error line but the bytes were not `EFI PART` (image AD dumps blocks 0-2 on that failure). Image AD: the run did not get that far: the kernel refused to start
  (`UEFI's command descriptor is not where it was`): UEFI's list memory (UTRLBA 9a136000) held code again. Mu's UFSDxe frees that memory after use and it is reused, so the driver's
  check that UEFI's slot 0 holds a read is only said now, not required (image AE); UEFI's list is put back by the address in the registers.
- Image AE/AF: with the stale-list check informational, the run reaches the proof (wake OK, TEST UNIT READY OK) and a READ of LUN 0: the controller says success (`OCS 0`, response `status 0`,
  residual 0, PRD target 1_02acc000, 4096 bytes, a correct READ(10) of LBA 1), but the whole 256 KB buffer stays zero. So the data DMA does not arrive where the CPU looks. Suspects:
  the buffer is above 4 GB and cached. Image AG: the data buffers are in the loader's UEFI area (below 4 GB, mapped uncached, behind the lists).

## iOS 16.5 root volume boots from the phone's UFS `darwin` partition (2026-11-25, image AG)
Image AG (`root_apfs=ufs_darwin ufs=2 ufs_native=1 smmu_bypass=1 cpus=1`, kernel with `CONFIG_HAKIOS_UFS`, loader with the SMMU bypass bank and the DMA buffers in its UEFI area):
`unit0 is LUN 0: its GPT header read natively`, then the kernel's own driver serves `/dev/ufs_darwin`: `apfs: volume 0 "SydneyF20F66.D22D221OS" ... 142299 files, 136413 directories`
mounts read only as the iOS volume, the root is switched onto it, the System Cryptex (container 1 at 5368 MB) and the App Cryptex (container 2 at 7968 MB) mount, `=== 45 checks, 0 failed ===`.
Then `exec /sbin/launchd.darwin: No such file or directory` and the kernel halts (cleanly: the phone returns to Alpine). Nothing was written to the phone (`ufs_write` off).
What it took, in order: (1) gzip payload; (2) Mu's UFSDxe exposes no Block I/O, so the kernel's own UFS driver (`ufs_native`) with a table from the loader; (3) a post-mortem log in RAM (kernel `0xf0000000`,
loader `0xf0100000`; `tools/xnulog`) since the failures were hard resets; (4) the resets were the apps SMMU (`0x15000000`): `sCR0.USFCFG=1` and no stream group for the UFS stream IDs 0xe0/0x4e0, so
the controller's first DMA faulted; plain S2CR bypass is refused, enabling a translated context bank hangs the bus; Linux's own trick works (the last context bank, 73, with `CBAR` type 1 and `SCTLR.M` 0,
bypass groups with S2CR type 0 -> that bank); (5) the unit answered `2/04/02` until the **UFS device was woken** (START STOP UNIT to well-known unit 0xD0, ACTIVE; one new opcode in the driver's
whitelist, narrow, self-tested); (6) UEFI's list memory is stale (freed and reused), so its content is only said; (7) read data never arrived in kernel memory above 4 GB (cached): buffers are in the loader's UEFI pages (below 4 GB, uncached).
Open: why (7) (address above 4 GB or the cache attributes) is not known; throughput not measured (uncached 256 KB slots); `bootcpu=7` still resets; `launchd.darwin`; the SMMU bank and groups are set by the loader (`smmu_bypass=1`), not the kernel.

## Apple's launchd runs (2026-11-26, image AH)
`launchd.darwin` is not a file on the iOS volume: it is the name of the launchd that only the RAM-root recipe's `system.apfs` has. On the flash recipe the root is Apple's own volume
and its launchd is `/sbin/launchd` (525,088 bytes, decmpfs). The prebuilt `init` I used (`PREBUILT=1`, no ld64 for the Darwin tools) predates the source's mapping of the name for `flash_root_mode`,
so the image needs an rc that execs `/sbin/launchd` itself: `uefi/hakios-bitra/rc.launchd.flash` (`RC=rc.launchd.flash PREBUILT=1 FLASHBOOT=1 CRYPTEXES=flash ./build.sh` in `userland/`).
Image AH: the root pivots onto the iOS volume, `exec /sbin/launchd`: `Darwin Bootstrapper Version 7.0.0 ... launchd/RELEASE_ARM64`, its boot tasks, and ~21 services spawned from our `/redwood` LaunchDaemons:
backboardd, SpringBoard, containermanagerd, cfprefsd, notifyd, logd(+helper), lsd, powerd, runningboardd, usermanagerd, wifid, distnoted, fseventsd, datamigrator, iconservicesagent, MobileGestaltHelper, ACCHWComponentAuthService, var_store...
backboardd creates 1125x2436 BGRA surfaces and swaps them to the (mini) framebuffer (several IOMobileFramebuffer selectors not implemented). Noise: `lsd` "denied attempt to escape CPU monitor (missing required
entitlement)" 583 times and `minisandbox: privilege 1015 refused to lsd` (the AMFI/Sandbox stand-ins), `map_with_linking_np: region 0, not code signed` for our test binaries. The 90 s `loader_return_after`
brought the kernel back at ~140 s of kernel time (log 246 KB in the loader), the phone went to Alpine by itself.
Faster logs: the screen is the slow part (each console line is drawn and the framebuffer scrolled; launchd's volume throttles the whole boot). Image AI: `vcquiet=1` feeds the RAM ring but skips drawing, the kernel ring is 8 MiB and
WRAPS (keeps the newest 8 MiB; `tools/xnulog/readring.py` unrolls a dump), the loader ring moved to 0xf0800000 (`insmod xnulog.ko pa=0xf0800000 size=0x100000`; the kernel ring is `pa=0xf0000000 size=0x800000`, the module defaults).
- `loader_quiet=1` (image AJ): the loader skips its photograph pauses, writes the kernel's log into its own ring (now 4 MiB at 0xf0800000, `insmod xnulog.ko pa=0xf0800000 size=0x400000`) instead of drawing it, one summary line. The firmware's own on-screen logging
  is `DebugLib` through `FrameBufferSerialPortLib`; a DEBUG build prints (`PcdDebugPrintErrorLevel 0x8007EE0F`), a RELEASE build does not (level 0): image AK = AJ's payload with the RELEASE Mu (`EXTRA="-r RELEASE" sh uefi/mu-silicium-bitra/build.sh`,
  `mkbitraimg.py --mode RELEASE`); not yet run on the phone.
- Image AK (RELEASE Mu, `loader_quiet=1`, `vcquiet=1`; 2026-11-26): runs like the DEBUG images (23 services spawned, `kernel log: 280092 bytes, in the loader ring at f0800000`, phone back in Alpine by itself). Mu prints nothing; the `fwlog:` lines in the loader ring are
  Mu's log buffer text left from earlier boots (it keeps text across resets).

## All 8 cores, and the iOS UI (2026-11-26, image AL)
Image AL = AK with `cpus=8` (kernel on core 0, no `bootcpu`): the kernel registers cores 0-7 (MPIDR 0x000..0x700), starts the big cores 4-7 first and the small 1-3 later with PSCI CPU_ON over SMC (the same conduit Linux uses here: `PSCIv1.1`, `SMC Calling Convention v1.1`),
`GenericARMPE: the slower cores started too: 8 processors running`, 45 checks 0 failed, 27 launchd services, and **the owner saw the iOS UI come up: SpringBoard home screen with the dialer and apps** (touch is not wired yet; the display geometry is the UEFI framebuffer 1080x2400
under 1125x2436 surfaces). Kernel time to launchd dropped from ~50 s to ~30 s. At `loader_return_after` PSCI stops the other cores (`psci: cpu 6 ends the system`) and the boot processor returns to the loader.
Log: 430 KB in the loader ring; the unimplemented-service noise is SpringBoard asking launchd for services the image does not have (sleepd, chronod, commcenter, biome, mobileactivationd ...).

## Touch: the Synaptics S3908 driver (2026-11-26, images AM-AO)
`drivers/input/hakios.synaptics.c` (copy in `uefi/hakios-bitra/`): I2C by hand on GPIO 36 (SDA) / 37 (SCL), address 0x4b, interrupt GPIO 39 (read as a level), reset GPIO 38; TouchComm v1 from the phone's own answers
and the working Linux driver; samples go to `/dev/hakios-touch` as a fraction of the panel. Image AM (`touchscreen=1`) reset the phone ~2 s after launchd started with no `touch:` line; AN (a line before every access)
stopped at `the interrupt line (gpio39) to an input with a pull-up`: **writing GPIO 39's registers resets the phone** (reading all of GPIOs 36-39 is fine: bootloader state is plain GPIO, no pull). The chip drives its interrupt line, so AO writes
only the I2C pins, and GPIO 38 (reset) only if the chip does not answer, every register write logged first. Power of the chip's two PM8150C supplies is not switched by this driver (whatever the boot loader left).
- **Why runs sometimes went to recovery (fixed, image AR):** the Mu patch had Mass Storage as boot option 0 (hidden) and HackiOS as option 1; without a Vol-up press in time Mu tried the empty mass storage first, failed, and the phone reset into recovery.
  `PlatformBootOptions.c` now has HackiOS first (no key needed).
- **Pin controller writes are blocked before the OS handoff (images AP, AR):** from the loader (UEFI up) a no-op write of a pin's CFG back to itself resets the phone, for gpio36 and for gpio0; reads are fine
  (the scan of gpio0..179 shows 47 pins configured by the firmware, e.g. gpio133-145 `CFG 1`, gpio146-179 `CFG 801`). Image AS (`tlmm_test=2`): exit boot services first, then the same writes, then PSCI SYSTEM_RESET.

## Touch screen works (images AT..BB, 2026-11-26)
- **Raw TLMM (pin controller) writes reset the phone from every state tried**: UEFI up (AQ/AR), after ExitBootServices (AS), any pin (gpio0/36/50), via SCM IO_WRITE (AU: returns -2, no effect). Not the mapping (AT: the page is Device-nGnRnE, MAIR byte 0). Reads work, but the raw read view is not trustworthy (gpio38 CFG read 0 after a successful protocol ConfigGpio).
- **Mu's own protocols write fine** (AV found the GUIDs by listing every protocol of every handle and matching them to the Qualcomm driver binaries; layouts from Qualcomm's QcomPkg/Include/Protocol): TLMM `ad9aec18-7bf0-4809-9e96-3012309f3df7` (ConfigGpio/GpioIn/GpioOut, EFI_GPIO_CFG macro), I2C `b27ae8b1-3e10-4d07-ab5c-eb9a6dc6fa8f`, PMIC VREG `22d38d3d-e8b6-4f8f-9c26-bceb07d6cb68`. PMIC device 2 = PM8150C (LDO1 = l1c 1.8 V, LDO11 = l11c 3.1 V); `VregControl` hangs forever from the loader (AX, AY), the I2C protocol only registers the buses Mu uses (instances 2, 6, 12 (= SE3, the haptics bus at 0xa8c000, an AW8697 answers at 0x5a), 16, 17), not the touch engine (SE5).
- **What works (AZ/BA/BB)**: the loader (`touch_pins=1`) sets the pins through the TLMM protocol (gpio36/37 function 1 "qup13" with pull-up, gpio38 reset high, gpio39 input); the kernel's touch driver powers the chip through RPMh (raw RSC writes are NOT blocked: `ldoc1` 1.8 V, `ldoc11` 3.0 V from the command database), votes the QUP1 clocks (SM8250 GCC offsets match), and drives the serial engine at 0xa94000 as an I2C master (GENI firmware protocol 3, FIFO mode, 400 kHz: divider 2, 24 source clocks per bit). GENI status bits: GP IRQ n is bit 9+n (NACK = bit 10), bit 7 is RX data ready (not an error; image BA took it for one). The S3908 answers "TouchComm v1, mode 01, part s3908PR0-15.0, 8640 x 19200, 10 touch objects"; ~1700 reports, 0 bad; strokes: first move after ~45 ms, moves never more than 3 ms apart.
- DWC3 (USB, 0xa600000) probe (AX): clocked and readable after Mu's fastboot, core ID 0x33313130 (DWC_usb31), GCTL in host mode (PRTCAPDIR 1), no event buffers, DEVTEN 0: idle; a gadget driver would start from scratch (PHY, device mode, events, EP0, bulk).
- The three `smc` calls inside Mu's TLMMDxe are TZ feature probes (SCM info service, IS_CALL_AVAILABLE), not an unlock.
- Next: UI speed (5-19 frames a second; apps render on the CPU): the cpufreq driver (EPSS 0x18591000, three groups: the SM8250 layout) enabled for bitra, image BC.
- **cpufreq result (BC, 2026-11-26):** raw EPSS writes (0x18591000) and the RPMh BCM DDR vote (16383 on MC0/SH0) are allowed and do not reset the phone. Groups: cores 0-3 (A55) row 13 -> 16 = 1804 MHz, cores 4-6 row 0 -> 17 = 2419 MHz, core 7 row 0 -> 20 = 3187 MHz. A loop on core 0 ran 379 -> 451 (+19%). UI still 10-20 fps while scrolling (driver cost 2-6 ms/frame, so the time is in the CPU-side software rendering by SpringBoard/backboardd, no GPU); touch 3346 reports, 0 bad. No thermal guard yet.
- **2026-11-27: the `darwin` partition (sda12) was removed** at the owner's request (its 64 GiB went to `userdata`, docs/38). HakiOS/iOS boots need it recreated and the iOS volume rebuilt from the restore ipsw (`ref/`); the old partition table is in `android/backups/lun0-gpt-20261127/`.


## Move to `hakios-xnu-kernel` (xnu-12377, Darwin 26/27) with OpenDuet (2026-12-19, built on the host, nothing run on the phone)
The owner moved the project from the garnet fork (iOS 16.5 / xnu-8796) to `oosexgang/hakios-xnu-kernel` (branch `common`, kept in `hakios/main/`, our work on its local branch `bitra`, not pushed). Mu-Silicium is no longer needed: ABL starts **OpenDuet**
(OpenCore's freestanding UEFI shim, `boot/opencore/Platform/OpenDuet`) from `fastboot boot`, which starts the loader and the kernel. OpenDuet has **no UFS driver and no Block I/O**, so the kernel's own UFS driver (`ufs_native=1`) is the only storage path.
- **Garnet fixes found not present upstream** (docs/34 above): the SMMU bypass bank for the UFS streams, the device wake (START STOP UNIT of 0xD0, ACTIVE), the data buffers in loader memory below 4 GB, the stale UEFI list, the gzip payload. All ported (`hakios/main` commits on branch `bitra`; exported to `uefi/hakios-main-bitra/`):
  `drivers/board/ufshc.c` (whitelist exception, proof loop, buffers), `drivers/board/ufs.c` (synthetic unit0, GPT listing read natively), loader `src/smmu_ufs.c` (`smmu_dump=1`, `smmu_bypass=1`; writes only with bypass, and only if no group already matches the UFS streams),
  `src/ufs_service.c` (unit0 from the loader's own table when there is no Block I/O: 61,777,920 blocks of 4096), `src/inflate.c` (gzip payload, CRC checked), `src/watchdog.c` (APSS watchdog 0x17c10000 read, petted, disabled; SM8250 has no Haven watchdog).
- **Board package** `arch/arm64/boot/dts/bitra/` (`board.dts`, `soc.dtsi`) from the phone's live tree (`android/roms/mainline/stock/stock.fdt`) with `tools/boards.py new`, then fixed by hand: TLMM 0xf100000 (the tool had picked the LPASS pin block), display clocks from `gcc-sm8150.c`/`dispcc-sm8250.c` (`gcc_disp_ahb` halt 0xb00c, MDSS GDSC 0x3000, AHB 0x2080), DPU INTF_1 0xae6b800, EPSS cpufreq (as mainline), Adreno 650 block. `device/realme/bitra/` is the OpenCore manifest. `boards.py check` passes.
- **What this kernel is** : Darwin 26/27. The iOS 16.5 stack (the Apple IPSW in `ref/`) does not run on it; the first image uses `tools/qemu-root.sh` (a root of nothing of Apple's, `tools/qemu-init` as launchd).
- **Open before a boot**: whether ABL delivers the whole decompressed image on this SoC (the payload is 23.7 MB; the image carries it gzip-compressed, 6.9 MB, and the loader inflates it); whether ABL leaves the apps SMMU so that UFS DMA works or needs the bypass bank; raw TLMM writes under OpenDuet (they reset the phone under Mu).
- Build recipe: `hakios/work/theos` (the old theos symlinks pointed at the moved `hakios-src`), AOSP clang `clang-r563880c` first in PATH, `kernel/build.sh -j16`; loader `arch/arm64/boot/build.sh`; image `tools/opencore.sh build --device bitra ... --defconfig bitra_first`, then `uefi/hakios-bitra/mkbitra_gz.py`.
- **First boot result (2026-12-19, image `bitra-first-gz3.img`, sha256 6e398fa6629b533358a5b0cf0e7ee3eb2c2044b3e0734a41e8f68a428652cc4e):** OpenDuet stripes white/blue/green/yellow, the loader inflated the gzip payload (CRC ok) and started xnu-12377 (1 core, 7935 MB, 1080x2400 framebuffer console), which ran the test launchd. **The kernel's own UFS driver works under OpenDuet:** it took the controller from OpenDuet's list (0xFFFF0000) to its own at 0xF73D0000 (loader area, below 4 GB), the device answered TEST UNIT READY "not ready" (2/04/02) until the START STOP UNIT wake of unit 0xD0, then the GPT of LUN 0 was read natively (11 entries: ssd, persist, misc, keystore, frp, cache, metadata, vm-system, rawdump, super, userdata). ABL already maps both UFS streams (SMMU groups 2/3), so the bypass bank is not needed (not written); APSS watchdog was already disabled by ABL. Two packer/loader bugs found: OpenDuet needs an XNUP container (gzip is an entry `gz`, not the whole payload); the loader's own image may sit above 4 GB, so the buffer area is now allocated below 4 GB from the firmware. Not yet tested: touch, GPU, display beyond the framebuffer, TLMM writes.

### 2026-12-19: SM8250's TLMM is three tiles (touch pins were read at the wrong place)

SM8250's pin controller has three register tiles (Linux sm8250.dtsi pinctrl@f100000: west 0x0f100000, south 0x0f500000,
north 0x0f900000); GPIO n is 0x1000 n into ITS tile (pinctrl-sm8250.c PINGROUP(n, TILE)). Pins 36-39 are SOUTH.
HakiOS used the west base for every pin, so the touch pins were read/written in empty slots. The fix is a per-pin tile map
in soc.dtsi pins { size, tile-map } (generated by hakios tools/tlmm_tiles.py from pinctrl-sm8250.c).

Image bitra-touch_a (touchscreen=-1, read only) on the phone: gpio36..39 read cfg 0x1 at the south addresses
0xf524000..0xf527000 (GPIO function 0, pull-down, 2 mA, input) and cfg 0 at the old west addresses; gpio133 (a west pin,
control) reads cfg 0x1 at its address either way. So ABL leaves the touch pins as plain GPIO inputs (not muxed to QUP13),
and the earlier "all zero" reads and probably the old "raw TLMM writes reset the phone" finding (gpio0/36/50 are all south
pins) were the wrong-tile bug. Not proven for the writes until bitra-touch_b (one same-value write to gpio38) is run.

Images bitra-touch_b and bitra-touch_c (2026-12-19, phone survived both): touch_b wrote gpio38's own CFG (0x1) back at 0xf526000, no reset.
touch_c (touchscreen=1 touch_pins=1 synaptics_steps=3): RPMh found ldoc1 (0x42f00, 1800 mV) and ldoc11 (0x41500, 3000 mV) and switched them on
(first RPMh request under OpenDuet works); gpio38 IO <= 0x2 and CFG <= 0x200 (output, no pull) worked; 300 ms later INT (gpio39) still read 0
(unchanged: no information, INT is behind a pull-down); reset driven low again and CFG restored to 0x1; run ended normally. So raw TLMM writes
(IO and CFG, changed value) are fine at the per-tile address; the old "reset on every raw TLMM write" was the wrong-tile bug.
Next: step 4+ (gpio36/37 to function 1, QUP13 clocks, I2C transfers to address 0x4b).

### 2026-12-19: GPU (Adreno 650) steps 1-5 on the phone (images bitra-gpu, bitra-gpu5)
adreno=3 (reads only): GCC gpu_cfg_ahb on, GPU memnoc/snoc clocks off; cmd-db has gfx.lvl 0x30050, cx.lvl 0x30000, mx.lvl 0x30010;
qfprom speed bin 0x78419b = 0x51 (speed bin 2, gaming bin 0); CX and GX GDSCR 0x222001 (collapsed); gpucc readable.
adreno=5: step 4 cleared the CX GDSC collapse bit (cx_gdscr 0x222001 -> 0xf8222000, on); step 5 voted the GPU clocks, set the GMU clock to
200 MHz and turned on GMU/CX/SMMU clocks; the frequency counter measured cxo 19.2 MHz, cx_gmu 199.999 MHz, cxo_aon 19.2 MHz, gx_gmu 0 Hz,
AHB 41.6 MHz. No reset. Next: adreno=10 (steps 6-9 read, step 10 writes two words into GMU memory).

adreno=10 (image bitra-gpu10, 2026-12-19): step 6 GMU alive (held in reset, always-on counter counts at 19.198 MHz), step 7 RSCC idle, step 8/9 GPU SMMU
IDR0 0x4c017e06 / IDR1 0x20000005 (6 SMRs, 5 contexts); S2CR/CB0 values read as noise (the hypervisor answers for this SMMU), step 10 wrote two words
into GMU DTCM (0x3d71000/4), read them back, restored them: the GMU's memory takes what is written. No reset.
GPU firmware for steps 12+: hakios/work/fw-bitra/ = a650_gmu.bin + a650_sqe.fw (linux-firmware, SQE version 0x112 >= 0x095) and a650_zap.mdt + a650_zap.b02
(this phone's stock vendor firmware); packed as /fw-bitra/ into hakios/work/bitra-images/qemu-root-fw.apfs (tools/qemu-root.sh + mkapfs.py -z --plain fw-bitra),
read back by tools/apfs/apfs.py with identical sha256. Not in any repo.

### GPU steps 11-12 (2026-12-19, adreno=11, adreno=12)
- adreno=11 (bitra-gpu11): the TZ SCM calls work under OpenDuet. "Is this call available" (0xc2000601, 0x2000201 / 0x2000205) answers 0x1 for PAS init_image and
  auth_and_reset. The "supported" query (0x..207) returns 0 for audio, video and the GPU zap shader and -3145792 for the modem (started by this phone's stack): tells nothing.
- adreno=12, first run (bitra-gpu12): no page of XNU memory below 4 GB is free (vm_page_find_contiguous finds 0 pages even after a zone GC). Nothing went to TZ.
- Fix: the UEFI loader (ufs_block.c hc_init) allocates a spare 32 KB below 4 GB in the same AllocateMaxAddress call as its UFS buffer area, 16 KB aligned, and
  publishes spare_pa/spare_size at the END of loader_block.native (offsets 40/48; sizeof unchanged, 11008). Kernel: hakios_loader_spare() (ufs.c); needs ufs=2 and
  ufs_native=N on the command line (the loader offers it only then).
- bitra-gpu12b: kernel panic (synchronous exception) in _bzero from zap_header: ml_io_map_unmappable(.., VM_WIMG_WCOMB) of memory OUTSIDE the kernel's DRAM window is
  mapped as Device memory by the pmap (wimg_to_pte; hakios_normal_nc_lo/hi are never set), and bzero's DC ZVA faults on Device memory. Fix: aligned 32-bit stores.
- bitra-gpu12c: **TrustZone accepts the zap shader's signature from this kernel**: PAS init_image (SMC 0x42000201, pas id 0xd, header at 0xf7be4000, 6860-byte
  a650_zap.mdt) returns 0, answer 0, in 2.2 s (a preemptible call); the 20 s watch passed; PAS shutdown (0x42000206) returned 0. No reset, no fault.
- Next (steps 13-16, not yet changed): release the GMU after loading its firmware. Review items before that: no reads of an enabled SMMU context bank (the apps SMMU hung
  the bus), sCR0.CLIENTPD and SMR matching for the GPU stream, RSCC/PDC programmed before the GMU leaves reset, A650 GMU_AHB_FENCE_RANGE_0 = 0x802800a0, an explicit
  HFI block and barrier, sysreset asserted at once on a failure, CB2 may be TZ-owned.

### GPU step 13 (2026-12-19, bitra-gpu13, adreno=13)
- Step 13 built the GMU's memory space and tore it down again; the phone ran the whole 150 s, no hang, reset or panic.
- a650_gmu.bin (41548 B) block table placed: 0x4000/0x8000, 0x144000/0x13000, 0x157000/0x9000, 0x60000000/0x1000 (type 7), plus 0x60002000 and 0x60006000 (log, HFI).
- GPU SMMU (0x3da0000): context bank 1 written with the SCTLR.M=1 enable (SCTLR 0x1027) after reading TTBR0 (0x9dc000 / 0x10001), TCR (0x803519), TCR2 (0x38071,
  written 0x38011: hardware bits differ, accepted) and FSR (0x400) back while the bank was still off. After the enable only global registers were read:
  S2CR(1) = 0x1, SMR(1) = 0x84000005 (valid, mask 0x400, stream 5), CBAR(1) = 0x1f300, CBA2R(1) = 0x1, sGFSR = 0. The hypervisor returns what is written.
- Teardown wrote SMR(1) = 0, S2CR(1) = 0x20000 (fault), CB1 SCTLR = 0, then CX off. The context bank's fault check is off by default (adreno_cb_reads=1 turns it on).
- Review findings still open before step 15 (not run): RSCC wake failure must abort (goto fail), poll RPMh TCS0-3 and drain the GMU's bus transactions (GBIF halt, CX side only)
  before the SMMU is torn down, PTE_UNPRIVILEGED on the GMU's log/HFI pages (Linux does), write the sysreset before logging it.

### GPU step 14 (2026-12-19, bitra-gpu14, adreno=14)
- Step 14 loaded a650_gmu.bin into the GMU with the CM3 held in reset (sysreset = 1); ran the whole 150 s, no hang, reset or panic. About 2.3 s for the copy.
- Written: 0x55d0 bytes at GMU 0x4000 and 0x398 at 0x157000 (into our memory, mapped by step 13); 0xc0 at 0, 0x140 at 0x200, 0x370c at 0x400, 0xec0 at 0x10004000,
  0x18 at 0x10007fdc through the GMU's registers (ITCM/DTCM). Versions read back from the GMU: core 0x20010008, power 0x20010008, HFI 0x20000001 (the file's own).
- Next: step 15 releases the CM3. Fixes first (review findings, see step 13 above).

### GPU step 15 (2026-12-19, bitra-gpu15, adreno=15): THE GMU'S FIRMWARE RUNS
- First time the GMU's CM3 ran under HakiOS. 150 s run, no hang, reset or panic.
- PDC (0xb290000, first ever access): gpu_enable read 0x100, wrote 0x80000001, read back 0x80000001; gpu_seq_start_addr 0. RSCC program written and read back
  (seq_mem_0 0xaaaae5a0.., drv_config 0x4000000a, rsc_status0 0x1000000), 4 TCS slots idle, no wake failure.
- GMU registers set as Linux a6xx_gmu_fw_start: FAL/FALNEXT 1, GENERAL_7 1, BOOT_CONFIG 2, QTBL 0x60006000/1, AHB_FENCE_RANGE_0 0x802800a0 (A650), CM3_CFG 0x4052,
  SFR 0x6050200, CP_MSG 0x60002003, SYS_BUS/ICACHE/DCACHE 1, INTER_FRAME 0x9c40400, RPMH_CTRL 0xf11; CM3_SYSRESET <- 0.
- **cm3_fw_init_result = 0x100** (started; core version 0x20010008 uses mask 0x1ff == 0x100), gmu2host_intr_info 0, ao_host_interrupt_status 0, hfi_ctrl_status 1.
  The SMMU fault check is off (adreno_cb_reads=0), so a GMU DMA fault is not visible.
- Stop: CM3_SYSRESET 1, GBIF halt drained (halt_ack 0x3), gx_gdscr 0x222001 (GX off), TZ gave the zap shader up (0), RPMh channel NOT asked to sleep (the firmware ran,
  as a6xx_rpmh_stop), SMMU SMR/S2CR/SCTLR undone, CX off. launchd started.
- Open for step 16+: HFI queue headers leave rx/tx watermark and rx_request at 0 (Linux 1/1/1, a6xx_hfi.c:1051); AHB_FENCE_STATUS_CLR/AO_AHB_FENCE_CTRL writes before
  the reset (a6xx_gmu_force_off) are not done; read CB1 FSR/FAR after SCTLR=0 for a fault trace.

### GPU step 16 (2026-12-19, bitra-gpu16, adreno=16): the GMU's HFI queues are up
- Step 16 wrote HFI_CTRL_INIT = 1; HFI_CTRL_STATUS bit 0 was already up on the first read; hfi_version_info 0x20000001. No HFI message was sent
  (the stop's PREPARE_SLUMBER is now only sent if a message went out: found by two reviews, fixed before this run). 150 s, no hang, reset or panic.
- Table/queue headers as Linux a6xx_hfi_queue_init (watermarks 1/1, rx_request 1); vendor-layout differences kept: table size in dwords (210), queue starts at
  0x350 + 0x1000*n, debug queue priority 40.
- Stop: AHB_FENCE_STATUS_CLR 7, AO_AHB_FENCE_CTRL 0, CM3 reset, GBIF drain (halt_ack 0x3), GX off (gx_gdscr 0x222001), zap shader given up, RSC not asked to sleep,
  SMMU undone, then CB1 read while disabled: FSR 0x400 (= the idle value read before the bank was enabled in step 13: no fault), FAR 0x1797f6b5dffef / FSYNR0 0x10c2c
  (only meaningful with a fault), CX off.
- Next: step 17 sends the first HFI messages (perf/bw tables, HFI_START, CORE_FW_START) and asks the GMU to power the 3D core: needs a review of 17-20 (and a test that
  the slumber IS sent once a message went out). GX power on is the first time the GPU core itself is powered.

### GPU step 17 (2026-12-20, bitra-gpu17, adreno=17): the GMU powers the 3D core; its first registers read
- Votes: 3D core 0x400202/0x800203/0x900304 (default level index 1, 305 MHz), GMU 0x400202. RPMh bus resources as Linux (MC0 0x50000, SH0 0x50004, ACV 0x5007c, SN11 0x500a4).
- Messages, all accepted by the GMU: table of speeds (4, 59 words), bus votes (3, 160 words), "start the core firmware" (14), speed wanted (30), then the request to power the core, then "start" (10).
- Grant: sptprac_pwr_clk_status 0xc0 -> 0, gpucc gx_gdscr 0x222001 -> 0xf8222800 (bit 31 = on), gx_cfg_gdscr 0x70400, rpmh_power_state 0. The two-word gate (sptprac and gdscr) passed.
- Measured 3D core clock 305000228 Hz (305 MHz asked). The line also printed "GMU 0 Hz" (what that probe measures is not understood: harmless, open).
- Core registers (the first time): rbbm_status 0x1, rbbm_int_0_status 0, rbbm_clock_cntl 0, cp_rb_base 0. No hang: "THE 3D CORE HAS POWER AND ANSWERS".
- Stop: the "slumber" message was accepted; sptprac back to 0xc0 and gx_gdscr 0x222001 (GX off) BEFORE the stop's gx_off, so no GX IO clamp was written (by design: only when we switch GX off ourselves). The clamp write is therefore still unverified on the phone. Then fence clear, CM3 reset, GBIF drain (halt_ack 0x3), zap shader given up, SMMU undone, CX off, and the system went on to launchd ("OPENDUET: RESET ASKED").
- CB1 read after the teardown: fsr 0x400 as in step 16 (far/fsynr0 differ per run and mean nothing without a fault).

### GPU step 18 (2026-12-20, bitra-gpu18, adreno=18): refused by the hypervisor, undone cleanly
- Step 17 ran again as before (core powered, registers read).
- Stream-table check: IDR0 0x4c017e06 / IDR1 0x20000005 (6 SMRs, 5 contexts), sCR0 0x230406 (USFCFG = 1: an unmatched stream faults), only ONE valid entry: entry 1 = 0x84000005 / S2CR 0x1 (the GMU's own space from step 13). Entries 0 and 2 invalid, so the ownership check passed and the writes began.
- Memory: a650_sqe.fw 31964 bytes, three ranges seen by the core (0x1000000 ring, 0x1100000 microcode, 0x1200000 scratch). Context 0: cb0 actlr read 0x3; CBAR/CBA2R/TCR 0x803519/TCR2 0x38071/MAIR/TTBR0 (0x1_00aa5000) read back as written; FSR 0x400 (idle value).
- The failure: SCTLR(0)=0x1127, S2CR(0)=0 written, SMR(0)=0x84000000 written, SMR(0) READ BACK 0 -> "the SMMU did not take what was written: stream 0 is not going through context 0". The hypervisor ignored the write (SMR(1) = 0x84000005 was accepted in step 13).
- The unconditional undo ran (SMR 0, S2CR fault, SCTLR 0), "step 18: FAILED; the steps after it are not attempted", the stop was clean (slumber accepted, GX off, drain 0x3), launchd started. Nothing was loaded into the core.
- Hypothesis (not proven): the hypervisor accepts only SMRs it recognises: Linux programs ONE entry for the GPU, id 0 / mask 0x401 (iommus <&adreno_smmu 0 0x401>, value 0x84010000), not our two entries with mask 0x400. Or entry 0 is reserved. Next run: the Linux value, a boot-arg to choose the entry, and a read-only dump of all six entries when a write is refused.

### GPU step 18, second run (2026-12-20, bitra-gpu18b, adreno=18): the core's SMMU context and memory are set up
- Image 8c9e46e+: ONE stream entry as Linux (iommus <&adreno_smmu 0 0x401>): SMR(0) = 0x84010000 (id 0, mask 0x401), S2CR(0) = 0 (context 0), no second entry. The hypervisor TOOK it: SMR read back 0x84010000, S2CR 0, CBAR 0x1f300, CBA2R 0x1, sGFSR 0 (no global fault). (The two-entry form with mask 0x400 was ignored in the first run; most likely the hypervisor accepts only the Linux form: not proven which part it objects to.)
- Context 0: SCTLR written 0x1127; TTBR0 high 0x1 / low (page-table root, changes per boot), TCR 0x803519, TCR2 0x38071, FSR 0x400 (idle). cb0 actlr read 0x3 (not written).
- Memory the core sees: ring 0x1000000..0x1007fff, microcode 0x1100000..0x1107fff (a650_sqe.fw, 31964 bytes), scratch page 0x1200000..0x1200fff. Nothing is loaded into the core and the core is not started, so no translation has happened yet: only the programming is verified.
- The step-17 gate (sptprac and gx_gdscr) passed again before the final rbbm_status read (0x1).
- Stop: slumber accepted, GX off, drain 0x3, zap shader given up, SMR(1) (GMU) and SMR(0) (core) written 0, S2CR fault (0x20000), SCTLR 0; launchd started; no hang.
- Next: step 19 (the zap shader loaded: TrustZone authenticates it and takes memory) is the first step that changes the secure world's state beyond step 12's header check: review before running.

### GPU step 19 (2026-12-20, bitra-gpu19, adreno=19): TrustZone authenticates and starts the zap shader
- Files: a650_zap.b02 1676 bytes, a650_zap.mdt 6860 bytes (3 phdrs; one PT_LOAD at 0x5000, 1676 bytes; Linux's size 0x1000, offset 0). GX gate (sptprac 0, gx_gdscr 0xf8222800) passed before the first SMC.
- SMCs, all return 0 / answer 0: give-up (0x42000206, pas 0xd), init_image (0x42000201, header in the loader's spare page 0xf7be4000), mem_setup (0x42000202, 0x8e21a000, 0x1000), then 1676 bytes written at 0x8e21a000 (region begins 10 d0 6d 01), the region unmapped (page-aligned) BEFORE auth, auth_and_reset (0x42000205): "TRUSTZONE HAS AUTHENTICATED AND STARTED THE ZAP SHADER" (about 6 ms).
- Stop: slumber accepted, drain 0x3, PAS shutdown (0x42000206) returned 0 after the authenticated zap ("the zap shader: TrustZone has given it up"), SMMU undone, system went on to launchd; no hang. adreno_zap_keep=1 was not needed.

### GPU step 20 (2026-12-20, bitra-gpu20, adreno=20): the 3D core's command processor runs and takes its first command
- Entry gate (sptprac 0, gx_gdscr 0xf8222800) passed; the core's registers written as Linux a6xx_hw_init (protect table, APRIV 0x6e, UCHE/ROQ/... as step 20's list); SQE base 0x1100000, RB base 0x1000000, RB_CNTL 0x800020c (read back as written); then CP_SQE_CNTL = 1: after 20 ms rbbm_status 0x1, rbbm_int_0_status 0, cp_hw_fault 0, cp_interrupt_status 0, cp_protect_status 0, cp_rb_rptr 0, SMMU sGFSR 0 (no SMMU fault).
- First command CP_ME_INIT (8 dwords, ring up to word 9): "the 3D core has done it (ring read up to 9, status 0x1)", cp_hw_fault 0: "THE 3D CORE TAKES COMMANDS". The core fetched the microcode and the ring through context 0 / the single stream entry: this is the first real translation through them.
- Stop (core running): core read only after the GX gate; cp_rb_rptr 9 of 9; GMU ao_gpu_cx_busy 0x30000000 (sees it busy); GBIF halt (clients/arbiter halted, GBIF_HALT written 0: halt_ack 0x3, rbbm_gbif_halt_ack 0, read back GBIF_HALT 0, RBBM_GBIF_HALT 0); the GMU accepted slumber, GX off (0x222801), CM3 reset, PAS shutdown returned 0, SMMU undone; launchd started; no hang, no fault.

### GPU step 21 (2026-12-20, bitra-gpu21, adreno=21): the 3D core leaves secure mode and writes a word into our memory
- Entry gate passed (sptprac 0, gx_gdscr 0xf8222800); CP_SET_SECURE_MODE(0) (the zap shader answers it): ring up to word 11, cp_hw_fault 0, status 0x1; then CP_MEM_WRITE (0x1200000, 0x600dc0de) + the two wait packets: ring up to word 17, cp_hw_fault 0.
- "the page reads 0x600dc0de: THE 3D CORE WRITES OUR MEMORY ON COMMAND": the first write by the GPU, through SMMU context 0 into the scratch page (RW, unprivileged, uncached), seen by the CPU after a cache invalidate.
- Stop: cp_rb_rptr 17 of 17, GMU sees the core busy 0x30000000 (as in step 20), GBIF halted and let go (GBIF_HALT 0), slumber accepted, GX off, PAS shutdown 0, SMMU undone; launchd started; no hang, no fault (sGFSR 0).
- GPU core bring-up through steps 1-21 is done on the phone: GMU, power, SMMU, zap shader, command processor, a write to memory. Step 22 (a frame filled by the GPU on the panel) needs the display (MDP) which is still blocked (docs/27).

## Display, first read-only run (2026-12-20, bitra-disp.img: display_probe=2, first run of the RAM log ring)

Photos only (the ring's reader needs Linux). The run did not hang: every read came back with a value. Two faults of the probe itself
made it slow and noisy, both fixed afterwards (commit "display_probe honours adreno_pause"): `adreno_pause` was parsed after `display_probe`
ran, so every read waited the default 2200 ms (the loader's 150 s ended the run after about 70 reads, at MDP_TOP SPLIT_UPPER_PIPE_CTRL, before
the pipes/CTL/LM were reached), and `get()` armed the hang watcher before that wait, so every read printed "THE BUS HUNG ... not come back in
3xx ms" although it came back with its value. Those lines in this run are false.

What the registers said (SM8250, first-hand):
- Clocks: gcc disp_ahb 0x1, dispcc mdss_mdp 0x221 (on), pclk0 0x1, byte0 0x1, byte0_intf 0x1, esc0 0x1, vsync 0x1, mdss_ahb 0x1, mdp_lut 0x220;
  mdss_core_gdscr 0xf822f000 (on); gcc disp_hf_axi 0x4221, disp_sf_axi 0x80004220 (CLK_OFF set), disp_xo 0x80000000 (off).
  Sources: mdp_clk_src cfg 0x100105, pclk0 cfg 0x100, byte0 cfg 0x101.
- INTF_1 (0xae6b800): timing_engine_en 0 and all timing registers 0 (command mode), but the frame counter runs: 121 frames in 1.001 s
  (frame 17394 -> 17515): the panel is refreshed at 120 Hz by someone, with the scan line moving (so the pipeline does autorefresh/TE kicks).
- DSI0 (0xae94000): HW_VERSION 0x20040000, CTRL 0x1f5, STATUS0 0x5 (the stuck value of the backlight=2 run, seen again with nothing sending),
  FIFO_STATUS 0x11111310, CMD_DMA_CTRL 0x14000000, CMD_CFG0 0x100008, CMD_CFG1 0x13c2c, DMA_BASE 0x99c54000 (the firmware's DCS buffer), DMA_LEN 8,
  CMD_MDP_STREAM0_CTRL 0x4390039 (dtype 0x39), STREAM0_TOTAL 0x9600168 (2400 lines; width 0x168 = 360 = 1080/3: DSC on),
  COMPRESSION_MODE_CTRL 0x3901 (DSC enabled), TRIG_CTRL 0x4 (DMA trigger = software; BLOCK_DMA_WITHIN_FRAME bit 12 NOT set: the first hypothesis for the
  stalled DCS write), TRIG_DMA 0x1, LANE_STATUS 0x1f00, DLN0_PHY_ERR 0x88888, ACK_ERR_STATUS 0, TIMEOUT_STATUS 0, ERR_INT_MASK0 0x7ffffbff,
  INTR_CTRL 0x500, CLK_CTRL 0x23f, CLK_STATUS 0x8037c3, TEST_PATTERN_GEN_CTRL 0, CMD_MODE_MDP_CTRL2 0x10006.
- MDP_TOP (0xae01000): DISP_INTF_SEL 0, SSPP_SPARE 0, SPLIT_DISPLAY_EN 0. Not reached: CTL/LM/pipes, so the framebuffer's pipe, stride and format are still unknown.
- At the end the phone was reset by the loader ("OPENDUET: RESET ASKED"); the last photo shows a magenta band at the top of the panel at that moment.
- The 2.2 s per read also meant the ring/Linux read-back was not tried (no Linux session yet).

### Display summary (bitra-disp3.img, 2026-12-20): what scans out, and what that means for GPU step 22

Read from one photo of the DISPLAY SUMMARY block (display_probe=2, full run, no false hang lines; the kernel went on to launchd):
- **vig0 is the active pipe** (staged in ctl0, mixer LM0, blend stage 4; fetch_pipe_active 0): SRC0_ADDR **0x9c000000** (a physical address, inside the
  firmware's 0x9c000000..0x9e300000 reservation, not an IOVA), **stride 4320** (= 1080 x 4, NOT a multiple of 64), 1080x2400, SRC_FORMAT 0x237ff
  (4 bytes a pixel), fetch mode 0 (linear, no UBWC fetch). The other seven pipes (vig1-3, dma0-3) are idle (all zero).
- **Autorefresh is ON**: INTF_1 tear_autorefresh_config 0x80000001 (enable, frame count 1), tear_check_en 1, vsync_cfg 0x180042, sync_thresh 0x50004.
  The earlier run measured 121 frames in 1.001 s: the panel is refreshed at 120 Hz without anybody kicking it. So whatever is in the buffer at 0x9c000000
  appears on the panel by itself: step 22 needs no display bring-up.
- **DSI0**: STATUS0 0x5, TRIG_CTRL 0x4 with BLOCK_DMA_WITHIN_FRAME (bit 12) CLEAR, CMD_DMA_CTRL 0x14000000, CMD_MDP_STREAM0_CTRL 0x4390039,
  COMPRESSION_MODE_CTRL 0x3901 (DSC). With autorefresh running back to back and bit 12 clear, a DCS write cannot find a gap: the first hypothesis for the
  stalled backlight=2 write stays; Linux sets bit 12 (dsi_host.c) and backlight.c does not.
- GPU consequence: RB_2D_DST_PITCH is in units of 64 bytes, and 4320 is not a multiple of 64, so a 2D blit cannot take the panel's stride as its pitch. A
  solid fill of whole rows does not need to: four rows are 17280 bytes = 270 x 64, so the frame can be filled as 600 rows of 4320 pixels with pitch 17280.
  Anything that needs the true 1080-pixel rows (a picture) needs a buffer of the GPU's own and a re-point of the pipe (SRC0_ADDR/YSTRIDE0 + CTL flush).
- Probe bug seen: the summary says "INTF_1 frame rate not measured" although the run measures it (the summary state is reset after the measurement).

## GPU step 22 (2026-12-20, bitra-gpu22.img, first automated run: tools/hakios-run.py, log read from the RAM rings over `ssh bitra`)

adreno=22 (steps 1-22, adreno_fb_hold=10 adreno_pause=300 loader_return_after=240): steps 1-21 as before, then step 22: the 3D core's 2D engine (CP_BLIT op 3 solid fill, registers as Mesa's
fd6_clear_surface) filled the panel's own frame, physical 0x9c000000 (1080x2400, stride 4320, the memory vig0 scans out), through the GPU's table at core VA 0x18000000 as an image of
4320 x 600 pixels with pitch 17280 (4 panel rows = one image row: 4320 is not a multiple of 64, 17280 = 270 x 64). Three bands of 800 panel rows: red, green, blue as words 0xffff0000,
0xff00ff00, 0xff0000ff (memory B,G,R,A). The CPU read 12 samples back through the console's mapping (4 per band, both sides of each boundary): **all 12 equal to the expected word**:
"THE 3D CORE FILLS THE PANEL'S BUFFER: the three bands read back". The console was off for the draw and 10 s after, came back, the kernel went on to launchd.
New for this run: A650 RB_CCU_CNTL 0x18000000 and RB_DBG_ECO_CNTL 0x04100000 are written before the blit (Mesa's values; Linux a6xx_gpu.c does not write them). Not yet seen:
whether the three bands were visible on the panel for the 10 s (the log cannot say); the owner watches for that.

## GPU: the kept core and its first user process (2026-12-20, bitra-gpuk2.img and bitra-gpuu4.img, logs read from the RAM rings with tools/hakios-run.py)

**K1+K2 (adreno=22 adreno_keep=1 adreno_selftest=1000):** step 22 as before, then the core is kept and the service HakiosGPU starts; the kernel itself submitted 1000 command buffers (CP_MEM_WRITE + fence each, ring wrapped 2 times) and every fence completed with the value matching: "selftest: 1000 submissions, ring wrapped 2 times, 0 failures: THE KEPT GPU TAKES COMMANDS FROM THE KERNEL". The kernel went on to launchd.
**U4 (adreno=22 adreno_keep=1, root image gpu-submit.apfs):** PID 1 (tools/qemu-init, static, speaks IOKit MIG itself) ran /bin/gpu_submit_test: it opened HakiosGPU, GET_PARAM (chip id 0x0000000206050002, gmem 1179648 bytes), allocated a GEM buffer (write-combined mapping), submitted PM4 through GEM_SUBMIT, waited on the fence and read 0x600dc0de back; then 100 counter submits: "gpu_submit_test: first submit fence 1 done; word=0x600dc0de" and "gpu_submit_test: 100 submits, 0 mismatches". **The first user-space process to drive the A650 on this phone.** Not yet: user-space drawing (a fill/triangle), interrupts, SMMU fault reads, hang recovery, Mesa.

**U5 (bitra-gpuu5.img, 2026-12-20, root image gpu-fill.apfs):** the first DRAWING from user space: /bin/gpu_fill_test (PID 1 of tools/qemu-init) allocated a GEM buffer (1080x600, pitch 4352 = 68 x 64, a normal 1088-wide image, no pitch trick), poisoned it with 0x12345678, submitted the step-22 2D sequence (A650 RB_CCU_CNTL 0x18000000, RB_DBG_ECO_CNTL 0x04100000, three CP_BLIT solid fills of 200 rows, CP_EVENT_WRITE flushes, waits) through HakiosGPU GEM_SUBMIT, waited on the fence, and read **12/12 samples** back (red 0xffff0000, green 0xff00ff00, blue 0xff0000ff, memory B,G,R,A); both event words came back as told. "THE 3D CORE FILLED OUR BUFFER FROM USER SPACE: 12/12 samples". The 10 s panel show is by kHakiosShow (CPU copy), not scanout. Next: Mesa freedreno on the phone, display flip of a GPU buffer (pitch 4352), interrupts.

## D3: a read-only window of `super` as the Darwin root (2026-12-20, bitra-d3.img)

Plan (docs of this session, scratchpad plan-darwin-root.md): the Darwin 27.2 root goes into the free tail of `super` (9.5 GiB, the vendor ext4 is ~50 MiB at its start; writes to `super` are owner-approved, docs/38), not into a new `darwin` partition (that would mean shrinking Linux's userdata). Kernel change (hakios/main 2746941): the native UFS driver validates the GPT (header and table CRC32) and adopts the entries; boot-args `root_apfs_part=super root_apfs_off=0x4000000 root_apfs_expect=193032 [root_apfs_size=]` add a READ-ONLY synthetic partition `darwin` covering super from 64 MiB on, so `root_apfs=ufs_darwin` works unchanged; offset below 64 MiB for super is refused.
**First run panicked** ("Unaligned kernel data abort" in ufs_root_window): the partition table is the loader's page (device-mapped); memset/memcpy of an entry became 16-byte vector stores. Fixed (7251699): the entry is built on the stack and copied by eight aligned 64-bit volatile stores (a union, so no aliasing). The host test mock is normal memory and cannot see this class: reminder for every write into a loader/MMIO page.
**Second run (fixed kernel):** all 11 GPT entries read natively (super = 10: blocks 193032..2683399, userdata 2683400..61777914), "root window: super + 0x4000000, 10133438464 bytes at LBA 209416 (read-only)", first bytes 6d 00 01 00 01 00 01 00 (old data), "NXSB at +32: absent" (nothing flashed yet), kernel on to "all is well". Nothing was written to the phone.
Also: tools/hakios-run.py reads --expect/--forbid as literal text now (--regex for patterns); "panic" alone matches the harmless 'iBoot didn't extract panic log from previous session crash' boot line: use 'PANIC:'.

## D4 + D5: the Darwin 27.2 root is flashed into super's tail and the kernel mounts it (2026-12-20, bitra-d5.img)

**D1** (host, Claude agent): `darwin/tools/unpack.sh` on `ref/iPhone12,1_27.2_24B119_Restore.ipsw` (5 min; `ipsw fw aea` fetched the two .aea keys from Apple's key server), `pacstrip cache` (49 s), `fips26.py`, `mkimage26.py --prune`: `work/ios27/system27-prune.apfs`, 4,499,415,040 bytes, sha256 d13030b6f44da5573e4254cb1ebea5ebd79a09ea29a542a3bff5de86ab063955 (63,016 files, 3,194 arm64e Mach-Os pacstripped; /sbin/launchd is the OLD stand-in stage0 from the garnet prebuilt until kernel/build.sh's toolchain is built; no libSystem on disk: it is in the dyld cache as on iOS 27). `--min` (2.0 GiB) is also built. Host tools: `source scratchpad/hosttools/env.sh` (ldid, ipsw v3.1.763, pacstrip, llvm-*; built/fetched 2026-12-20).
**D4** (flash, owner go "start D4 after D1"): `tools/flash-super-window.py IMAGE --go` wrote the image at `super + 0x4000000` through `ssh bitra` + `sudo dd` (direct, fsync, 256 MiB segments each retried): readback sha256 d13030b6... = the image, and the first 64 MiB of super (the vendor ext4) unchanged: b24415e0d166c6d392397ebaaa0aadae07debc3d3684a1d813df4788edd35454. The first attempt died at 809 MB when Tailscale lost the phone for a few minutes (a single 4 GB ssh stream); the segment version took 1286 s at 3.3 MiB/s.
**D5** (bitra-d5.img: D3's args + `root_apfs_size=0x10c2fa000 apfs_volume=ufs_darwin apfs_volume_at=/mnt`, small root with QEMU_ROOT_PROBE): "root window: super + 0x4000000, 4499415040 bytes at LBA 209416 (read-only)", "NXSB at +32: present", **"apfs: volume 0 "System" of container 0: 62414 files, 26116 directories, 1093962 blocks of 4096 used"**, "apfs: /dev/ufs_darwin mounted on /mnt, read only, in 26 ms"; PID 1 listed /mnt (usr bin sbin System Library private Applications ...) and stat'ed /mnt/sbin/launchd (34496 B, the stand-in), launchd.darwin (639568 B, Apple's) and /mnt/usr/lib/dyld (1446480 B). Nothing written. Next: D6 root switch (needs flashboot.apfs: stage0 + firmware + mount points, rebuilt stage0, our jobs/launchd daemons: `inj26.sh`, `root26-darwin.sh`, `jobs26`), D7 launchd/dyld/libSystem.

## D6 + D7: Darwin 27.2's own launchd boots on SM8250 (2026-12-20, bitra-d6/d6b/d6c/d7.img)

- D6 (bitra-d6.img): root switch to the flashed Darwin volume works (stage0 on md0/md1, `root_apfs=ufs_darwin`, "image id 2486632F...", Darwin `launchd.darwin` runs from the dyld cache = dyld + libSystem fine). Abort: "failed to query hardware target: 22" = `sysctl hw.target` (IOPlatformExpert::getTargetName false; the loader had no iPhone identity, so hw.machine is also plain `arm64`). Fix `drivers/iokit/GenericARMPE.cpp`: getTargetName/getProductName from the device tree, fall back to n104ap / iphone12,1 (d6b did not have the fallback and failed the same way).
- D6c: launchd ran 28+ boot tasks (mount-phase-1/2, fips, keybag, init_featureflags ...), then `launchd_cache_loader`: open /System/Library/xpc/launchd.plist ENOENT (the pruned image had no job cache). Fix: flash system27-d6.apfs (4599853056 B, sha256 583095e4...80f9, 610 jobs + launchd.plist) over the window: flash-super-window.py readback ok, vendor region b24415e0... unchanged.
- D7 (bitra-d7.img, root_apfs_size=0x1122c3000): no panic for the whole 400 s run; 44 Darwin processes ran (launchd.darwin, containermanagerd, cfprefsd, lsd, securityd, logd, apsd, geod, locationd, mDNSResponder, configd, backboardd, ...). Known next problem: backboardd loops on `work_interval_ctl(...) = 45` (ENOTSUP) ~4900 times; SpringBoard gets its inserted libs. No GPU in this image. Log: logs/*-bitra-d7.log.

## D8c: the GPU runs from a dyld-linked Darwin 27.2 process (2026-12-20, bitra-d8c.img)

bitra-d8c.img = D7 (Darwin 27.2 root from super, system27-d6.apfs) + `adreno=22 adreno_keep=1` + root26-gl.apfs (our small root: libOSMesa.8.dylib, gl_test, gpu_submit_test jobs) + `systrace=0` (debug's systrace=1 made Darwin's daemons fill the 1 MiB log ring with 9000 syscall lines and hid the test output in the first try, d8b). The firmware has to be in `fw-bitra/` of the small image (the GPU driver's directory, board.gpu.firmware): d8 failed at step 12 until root26-darwin.sh also put it there.
Result: "adreno: THE GPU STAYS ON for the system to draw with: the service HakiosGPU", then in Darwin userland `gpu_submit_test: chip id=0x0000000206050002, gmem=1179648 bytes`, `first submit fence 1 done; word=0x600dc0de`, `100 submits, 0 mismatches`: a dyld-linked process of the iOS 27.2 userland drives the Adreno 650 through our HakiosGPU client. gl_test (Mesa freedreno OSMesa) did not start: dyld "Library not loaded: /hakios/lib/libOSMesa.8.dylib ... (__TEXT segment fileoffset is not zero)": the lld-linked dylib has __TEXT at file offset 0x4000 (headers before it); dyld needs 0.

## D8d: OpenGL ES 3.2 on the Adreno 650, from the iOS 27.2 userland (2026-12-20, bitra-d8d.img)

Fix of d8c's dyld refusal: the cross-built libOSMesa.8.dylib had `__TEXT` at file offset 0x4000 because `llvm-strip -x` moved it; link with `-Wl,-x` instead (darwin/userland/mesa25e.sh; sha256 f8501123...9a5f, 14992208 B). Result of the run (log logs/20261220-213520-bitra-d8d.log):
- `gpu_submit_test: first submit fence 1 done; word=0x600dc0de`, `100 submits, 0 mismatches` (as d8c).
- `gl_test: freedreno; FD650; OpenGL ES 3.2 Mesa 25.0.7`: Mesa's freedreno driver, through our hakios-drm stand-in and the HakiosGPU client, on the real GPU (HakiosGPU submissions 102 and 103: 1736 and 68 command words).
- `gl_test: 1080 x 2400 drawn in 9757 ms, read back in 4237 ms; error 0; ... corner 26 26 51 255, the middle 68 69 118 255, near the red corner 235 12 8 255, near the green 12 235 8 255, near the blue 10 10 235 255; 673920 of 2592000 pixels inside the triangle (26%; 26% by geometry)`: the colour-interpolated triangle is right. `the picture is on the panel (0), for 3 seconds` (kHakiosShow 0x7f).
Slow (10 s draw, 4 s readback): one CPU core, shader compile (ir3), no caches/tiling tuning, GMEM/flush behavior untuned. Open: whether the owner saw the picture on the panel; /usr/bin/uname missing (rc.jobs exit 127); configd keeps aborting.

## D9: the lit 3D scene on the Adreno 650 (2026-12-20, bitra-d9.img, 1 CPU)
gl_scene 12 540 1200 1 (3202 triangles/frame, depth, Blinn-Phong x2, mipmapped checker, noise sphere): `freedreno; FD650; OpenGL ES 3.2`, compile+link 8643 ms (one core), glFinish per frame 98..1574 ms (mean ~480 ms, i.e. ~2 fps; spread = the 44 Darwin daemons sharing the one core with the driver), final readback 1022 ms; pixels match the host softpipe reference within 1 (corner 47 78 76, centre 5 26 47); the last frame was sent to the panel (result 0) and the owner SAW it (sphere, torus, chess ground), static because only the last frame is shown. The harness waited 600 s but loader_return_after=600 plus boot needs ~700 s: use --wait or a shorter budget. `cpus=1` is a boot-arg choice, not a kernel limit: image AL (2026-11-26) ran 8 cores (PSCI CPU_ON) and showed the iOS 16.5 home screen; D10 tries cpus=8 on the 27.2 kernel.

## D10: eight cores on the 27.2 kernel, the animated scene (2026-12-20, bitra-d10.img)
`cpus=8` (kernel on core 0, PSCI CPU_ON 1-7): "all 8 processors are running (RRRRRRRR)", no panic, Darwin userland as before. gl_scene 40 540 1200 2 (every frame read back and sent to the panel): compile+link 1819 ms (was 8643 ms on one core), glFinish 266 ms (frame 2) .. 3.6 ms (frame 40), per-frame cycle (glFinish+readback+panel) 360-550 ms while the boot's daemons are busy (frames 1-30) falling to 27-60 ms by frames 34-40 (~17-35 fps); summary "shown 40 frames, mean cycle 336 ms (2.97 fps)". The loader ran 420 s, Linux back after 522 s. So the scene is limited by CPU contention while launchd starts its jobs, and the steady-state cost per frame is tens of ms (readback ~36 ms, panel ~20 ms, GPU a few ms). Next: start the scene later or run more frames, then the Arcturus path (tools/arcturus, AIR -> ir3 for Metal).

## While the owner was away (2026-12-20 night): analysis results and the staged D11 image
- **Review of the session's kernel changes (agy-sonnet, read-only):** UFS window arithmetic and the read whitelist: no finding. Real findings kept for later (none blocks the research use): (1) every adopted GPT entry gets /dev/ufs_NAME + /dev/rufs_NAME nodes (root read of the vendor image possible; fix: nodes only for `darwin`); (2) HakiosGPU kHakiosSurface has no ownership check on surface ids; (3) `gpu_private` defaults 0 (ring and fence page writable by user IBs); (4) all GPU clients share SMMU context 0; (5) no byte cap per client in gemNew; (6) softpin buffers not tracked for DRM_GEM_CLOSE; (7) GPT entry names with `/` go into devfs names; (8) GenericARMPE name helper 1-byte over-read (fixed, 771b539). `ufshc.c` has a WRITE(10)/SYNC window armed only by `ufs_write=1` (our images never set it: no `ufs_write` in any of bitra_d3..d11 config.plist); the "never writes" comments in ufs.c are stale for that boot-arg.
- **SpringBoard:** launched in both d9/d10; the likely reason there is no home screen is backboardd's only recorded swap (0x6e0 SwapEnd) having four zero surface IDs, i.e. nothing composited (the GL demo used its own kHakiosShow path). configd aborts 9x per run because hw.model had no value (`GenericARMPE::getModelName` added, falls back to N104AP); mobileactivationd aborts (CFStringGetCString on a dictionary in NSXPC); containermanager fsctl 0xc1104a71 ENOTSUP; lsd graft-info ENOTTY, protection class ENOTSUP, AMFI 95.
- **Display:** MiniIOMobileFramebuffer implements selectors 3,4,5,7,8,28,72,77 (+partial 74,79); notification type 9 (asked by backboardd) is refused; selectors 15,17,18,22,27,33,50,84,88 fall to the success+zero default. The 16.5 home screen (2026-11-26) came from CPU-rendered 1125x2436 BGRA IOSurface swaps scaled onto the panel; that path is still in the source.
- **Arcturus:** `make test` 324 ok / 0 failed (54 compiler checks skipped: libair.a not built in the Mesa trees). Blocker: c_api.cpp accepts only chip id 0 and 0x06030500 (A635); the A650 reports 0x06050002, so arcturus_engine_open refuses it. HakiosGPU provides every selector the engine calls. Injection is by Metal's IOAcceleratorES bundle discovery (MetalPluginName=HakiosMetal -> ArcturusDevice), not by DYLD_INSERT_LIBRARIES. Status: work/arcturus/ARCTURUS-STATUS.md.
- **Staged, not booted:** bitra-d11.img (D10 + the configd fix + root26-sb.apfs = no gl_scene job, `rwtouch` swipe, `ps` + fbtrace=12 surftrace=24): sha256 608b1670f37731f318d2a544cc161aadf46d0d09065bb8814a8f524338d57279.

## Staged for the owner's one-go test (2026-12-21 early; none booted)
- **bitra-d11.img** sha256 608b1670f37731f318d2a544cc161aadf46d0d09065bb8814a8f524338d57279: D10 (8 cores) + GenericARMPE getModelName (configd) + root26-sb (no gl_scene job; `rwtouch` swipe, `ps`) + `fbtrace=12 surftrace=24`. Look for: configd no longer aborting, `MiniIOMobileFramebuffer:` swap lines (0x6e0 SwapEnd: are the surface ids non-zero now? `created surface N`), the type-9 notification refusal.
- **bitra-d12.img** sha256 2fa2796ca75c52b038cbec00931fc1bce7627fe2f9d9515efd04ad8c01dcbc28: D11's boot-args with `arcturus=1` (metal=0 removed) + root26-arc.apfs (10.1 MB: Arcturus A650 bundle at /hakios/lib/ArcturusEngine.bundle, HakiosMetal.bundle link, arcturus-engine-probe, libOSMesa, gl_test, gl_scene; jobs: hello_dyn, gpu_submit_test, probe). Look for: `ArcturusEngine: arcturus=1: bound ArcturusDevice via ArcturusEngine.bundle`, `Arcturus A650 chip=... unverified=ubwc_mode,cp_protect,has_ccu_flush_bug`, `probe: ok / probe: FAIL / probe: N failed`, `probe: no GPU:`, dyld errors for the bundle, GPU faults or hangs. Risk: untested A650 register constants (the profile's unverified list), a hang is possible; the loader still resets after 420 s.
- Engine: work/arcturus/out/ArcturusEngine.a650 sha256 eff5fb9c6d73...6aaec, arcturus-engine-probe.a650 5fefa40d37d5...6bb5. Host tests: 329 ok, 0 failed (plain); with MESA=1: 3 compiler tests fail ('reader: unsupported module record 20'; fixtures were rebuilt with a too-new llvm-as: open).
- A650 port of the engine was done by a Claude Sonnet agent after Gemini (4.5 h), agy-opus (159 h) hit quota and both Codex agents failed on their approval policy.

## D11 + D14 results (2026-12-21 00:00-00:20, owner on the phone)
- **D11 (8 cores, display diagnostics):** the real iOS 27.2 **lock screen** appeared on the panel (backboardd swaps carry surface ids 147/152, 1125x2436 BGRA, alternating: the zero-id problem is gone) plus our SpringBoard overlay "Compiling arcturus shaders" (`darwin/userland/inject_shader_hud.m`; Start writes `/private/var/tmp/arcturus_warmup.go`). No touch (touchscreen=0). No panic. mobileactivation/CollectionsPoster/PosterBoard still abort.
- **D14 (`bitra-d14.img` sha256 246e096c2e3d...c9ed = D11 + `touchscreen=1 touch_pins=1 touch_poll_all=1`):** **touch works under 27.2** with the kernel's own TLMM writes (reset gpio38, I2C gpio36/37 function 1; INT never written; no phone reset): S3908 answered TouchComm v1, 733 reports 0 bad, the Start button was tapped, the owner reached the **home screen**, scrolling/swiping at ~0.5-3 fps (CPU-composited, 1125x2436 copy to the panel). Owner: "touch worked and shaders compiled".
- **Staged, not booted: `bitra-d15.img`** sha256 4429a8ad9b8885181cc30d32b689488cd1cf906966a94822dc2f9fc72154c9a0 = D14 + `arcturus=1` + root26-arc (Arcturus A650 bundle + probe). Look for `ArcturusEngine: arcturus=1: bound ArcturusDevice`, `Arcturus A650 chip=`, `probe: ok/FAIL`.

## D15 result and D16 (2026-12-21, owner away)
- **D15 (`bitra-d15.img` 4429a8ad...c9a0 = D14 + `arcturus=1` + root26-arc): no SpringBoard.** Kernel bound ArcturusDevice, backboardd took the Metal road through the engine (`Arcturus A650 chip=0x6050002 GMEM=0x120000 CCU=3 ...`), and the probe on the real A650: **81 ok, 183 failures**. Compute works (CP_MEMCPY 500000 bytes, fills, 96-unit dispatch, 40 command buffers in flight, 16 MB copy 556 MB/s). **The first render pass (`tri_flat`) hangs the GPU** ("did not finish in 5 s"), after which all GPU work fails and backboardd never gets a frame (one swap, surfaces 0 0 0 0). Hang state: RBBM_STATUS 0xc00905 = CP_BUSY + CCU_BUSY + COM_DCOM_BUSY only; the CP read the whole ring: it waits on a CCU flush/idle. The kernel's step-22 2D blit with the same RB_CCU_CNTL/PC_CCU_FLUSH passed on this A650, so the cause is something the engine's 3D pass adds (candidates ranked in the agent report: CP_REG_WRITE tracker for RB_RENDER_CNTL, SP_FS_CTRL_REG0 early-preamble reset, LRZ writes as plain pkt4; none confirmed). Also all shader compiles on the phone failed with `reader: unsupported module record 20`.
- **Fixes (host, merged into bitra):** GMEM share alignment per chip (A650 0x3000, Mesa), one-shot hang report at the first fence timeout, AIR reader skips module record codes above IFUNC (record 20 comes from the newer llvm-as that made our test fixtures; real Apple metallibs parse fine: 33 modules checked). Host tests: plain 330 ok / 0 failed, MESA=1 331 tests, 1 failed check (a cache-file permission test, pre-existing, unrelated).
- **Staged, not booted: `bitra-d16.img`** sha256 9473eea7fe08cfdf47ec8dc954fdbcbf6723f3aa52be22c8d97c23a8e3c4a04e = D15 boot-args + root26-arc2 (engine ArcturusEngine.a650b a7249f06...07ed, probe 8c8ef30b...094f). Expect: compiles now pass; the render hang may well remain (then still no SpringBoard picture: D14 is the known-good display image). Look for `probe: N failures`, first FAIL after `tri_flat`, the one-shot hang report line. The reader fix is verified in the staged tree (519 of 1201 new code windows found in the bundle), not in the final image bytes.
- Next on the hang: a clear-only pass before any triangle (bisect: clear hangs => pass start/tail or static state; clear ok => 3D draw state), then the engine's existing bisect knobs (`staticsExclude`, `renderCntl`, `tailCcuFlush`).

## D16 result and D17 (2026-12-21 ~01:45)
- **D16 (`bitra-d16.img` 9473eea7...a04e): the render pass still hangs; compiles now work.** probe: 98 ok, 171 failures (was 81 / 183). The AIR reader fix works (record 20 gone); a new reader error appears on some shaders: `reader: FLOAT constant of a non-float type` (pack_id, argument buffers). Compute fill_id_air wrote 0 of 4096 words (FAULTS 0), tex_fill R32Uint got 0x7 not 0x5678 (compiled-shader results wrong). The new one-shot report fired: `Arcturus hang: queue 1 fence 213 timed out. kernel/profile: chip 0x6050002/0x6030500, GMEM size 1179648/524288, GMEM base 0, highest bank bit 16/14, UBWC swizzle 6/6, macrotile 1/1`; tri_flat: 6 of 2016 interior pixels the colour, then the GPU stops answering again (no gpu_recover). Still one backboardd swap with surfaces 0 0 0 0: no picture.
- **Staged, not booted: `bitra-d17.img`** sha256 15b50bda7ce6c12ac45bf144b3603cd9d75089f3e51553e96bd7e4eadf52923d = D16 + `gpu_recover=1` + `loader_return_after=540` + root26-arc3 (sha 7ac45ea1..., probe job `arcturus-engine-probe --bisect`: tri_flat under each render-state group switched off in turn and each alternative on, one boot, the core reset after each hang; a COMPLETED variant that paints the 2016 pixels is the finding). Look for `probe: ok/FAIL bisect:` lines and `adreno: ... recover`.

## D17-D20 results, and a cancelled flash (2026-12-21 night)
- **D17 (arcturus=1 + gpu_recover=1, probe --bisect):** SpringBoard up through the Arcturus Metal road, liquid-glass animation, better fps (backboardd swaps carry real surface ids 5/7/8); no icons, opening an app hangs. Log ring wrapped (WidgetRenderer_Default crash loop, 208+ aborts, 357 "Too many corpses"), probe lines lost. Cause of the aborts (symbolized from the shared cache, strong inference): `RenderBox` precondition failure "unable to find default.metallib": the flashed `system27-d6.apfs` (pruned) has no RenderBox.framework metallibs. PosterBoard/CollectionsPoster abort separately (Collections.plist missing key `order`).
- **D18 (arcturus=0, probe --bisect):** probe 83 ok; the first render pass (tri_flat) hangs, `gpu_recover=1` logs "3D CORE RECOVERED", then the kernel's blame rule killed the probe on the second hang (`HakiosGPU: hang blame ... hung GPU twice ... killing`). New boot-arg `gpu_blame_s` (BoardGPU.cpp; 0 = never kill).
- **D20 (`bitra-d20.img` 513d18bd...3a4a = D18 + gpu_blame_s=0): bisect not a clean measurement.** All 31 tri_flat variants and all 8 end_only variants hung (even an empty dispatch + end sequence), always with RBBM_STATUS 0xc00905 (CP_BUSY, CCU_BUSY, COM_DCOM_BUSY), ring read == written: after the first hang the core is not really restored by `gpu_recover` (46 "recovered" lines). Only the first hang is informative. Next: one variant per boot, or diff Mesa's PM4 for a triangle (Mesa draws correctly on this A650) against the engine's.
- **system27-d7.apfs** (sha256 7caf13e7...c7b4, 4609282048 B, adds RenderBox + CoreImage metallibs, 21 files, 34 MB; builder: darwin/tools/mkimage26.py KEPT_METALLIB_DIRS, uncommitted in main-rd) was being flashed to super+64 MiB (owner approved the reflash) and was CANCELLED by the owner after ~512 MiB (0.8-1.3 MiB/s over Tailscale). **The Darwin volume in `super` is now a d6/d7 mix: no HakiOS boot until the flash is redone.** Vendor ext4 (first 64 MiB) untouched (writes only at +64 MiB). Redo: `python3 tools/flash-super-window.py .../system27-d7.apfs --go`, then boot-arg `root_apfs_size=0x112bc1000`.

## system27-d7 flashed, D21 (2026-12-21 09:00-09:34)
- **Reflash done:** `system27-d7.apfs` (7caf13e7...c7b4) in super+64 MiB, readback matched, vendor 64 MiB unchanged (b24415e0...5454); 1305 s at 3.4 MiB/s (the first attempt crawled at ~1 MiB/s on a slower link).
- **D21 (`bitra-d21.img` 6a1203bd...3a93d: arcturus=1, gpu_recover=1, root_apfs_size=0x112bc1000, root26-arc4 = no probe job): SpringBoard up, icons draw, apps open (owner).** WidgetRenderer_Default / iconservicesagent aborts gone (RenderBox metallibs present); no GPU hang or recovery line in the log; remaining aborts: PosterBoard x60, CollectionsPoster x60 (Collections.plist `order`), mobileactivation x16. Loader ran 600 s, Linux back after 709 s. **Open: wrong colours in Safari (cyan), Photos, Weather** (home/lock screen fine): suspect a pixel-format/swizzle/sRGB/wide-colour mapping in the engine; agent auditing and adding `ArcturusEngine fmt:` one-line-per-format logging.

## D22 (2026-12-21 10:16-10:28): cpufreq=1 thermal=2 metal_noubwc=1 metal_fmt=1 tl_console=1
- `bitra-d22.img` a4f46607...575d. Owner: colours still off with UBWC textures disabled (so the compressed-upload suspect is out), "not all icons: greens and blues off only in some app icons"; fps improved slightly but not consistent; phone warm (as always with iOS). Log: Linux back after ~11.5 min.
- **CPU clocks:** `cpufreq: on core 0 a loop ran at 337, now at 401` (+19%, as on 16.5). No `thermal: hottest` line appeared (count 0): thermal=2 is not verified to read the sensors on this kernel.
- **Frame statistics (fb driver, `fps:` lines, tl_console=1):** while moving 25-44 frames/s (e.g. 31.0, 44.0, 39.8, 31.8, 35.1, 33.7; one dip 15.3), longest frame 45-89 ms; per-interval histograms mostly 10-35 ms; many idle "pauses". So the CPU present path delivers ~30-40 fps when frames come; the inconsistency is in how often CoreAnimation produces them.
- **Formats the engine saw (`ArcturusEngine fmt:`):** BGRA8Unorm (most surfaces, passes), RGBA8Unorm surface 'RGBA' (RT|RW), **RGBA16Float surfaces with FourCC 'RGhA' made by iconservicesagent** (e.g. 142x117, usage 0x7: app icons in wide-gamut half float), YCbCr8_420_2P 'private' ('420f' video), R8/A8/RG8, R16Float, RG32Float, Depth32Float_Stencil8. No UNSUPPORTED/SUBSTITUTED line appeared in the first lines read. Current best hypothesis for "greens and blues off in some icons": extended-range / Display-P3 half-float icon content (negative or >1 components) being clamped or shown without gamut mapping on an sRGB-treated path; unverified (needs a photo of an affected icon next to the expected one).

## D23 (2026-12-22 10:31-10:43): adreno_speed=5 + metal_px=1 (+ D22's cpufreq=1 thermal=2 metal_noubwc=1 metal_fmt=1 tl_console=1)
- `bitra-d23.img` 5a5a5869...d745. The first attempt (10:24) did not boot: harness said phone `absent` (not in fastboot or Linux; the phone was off/unreachable), nothing was sent; second attempt booted after the owner brought the phone back. Linux back after 708 s.
- **Frame rate while moving: 53-60 fps** in nearly every 1 s window (D22: 25-44), longest frames 22-37 ms (a few 74-87 ms): `adreno_speed=5` (GPU 525 MHz) is the big win; the GPU worked ~5.5-6.1 ms per submission on the idle-screen lines (was 7.3). No `Arcturus hang` / `RECOVERED` / `no answer` lines. The GMU clock-measure lines were not searched for the 525 MHz figure (not confirmed in the log; the effect is seen in fps).
- **metal_px data (76 lines, `ArcturusEngine px:`):** the app-icon surfaces (RGBA16Float, FourCC 'RGhA', iconservicesagent) hold **extended-range wide-gamut values**: R channel down to -0.38 and up to 1.49 with negatives on 200-256 of 256 samples for saturated green/blue icons (e.g. 154x154 min R -0.217 max B 1.488; 29x30 min R -0.335; 48x192 negatives=256); neutral/greys icons have none. The composed 1125x2436 BGRA8 frames read min 0 max 1 (no data outside [0,1]). So the engine keeps negatives in the half-float icon surfaces; where they are lost or mis-converted on the way to the final 8-bit frame is still open (candidates: sampler/clamp in the compositor shader, extended-sRGB -> panel space matrix, our BGR/RGBA format handling in the final pass).

## D24-D26 (2026-12-22): the render-pass hang was the probe's chip profile; half-float colours are kept
- D24 (`d24` 5008bd69...) and D22/D23 lost their job output: the 1 MiB kernel ring wrapped (tl_console + metal_px + metal_fmt over 11 min). D25 (`5fe34873...`): those three off, 240 s -> the probe lines survive. D25 confirmed GPU 525 MHz (`probe: GPU 0 ... 525 MHz`, adreno_speed=5 works; the owner saw it cooler and smoother) and showed the Clear of an RGBA16Float to (-0.2, 0.9, 1.4, 1) exact, but the first draw hung (192/4096 pixels).
- **Cause of the hang found by a PM4 comparison against Mesa (agy-heavy and codex-astra agreed; reports in the session scratchpad `pm4cmp/`): the standalone probe never called `a6xx::selectChipProfile` (the plug-in does, `c_api.cpp:deviceOn`), so it encoded A635 constants (two-CCU RB_CCU_CNTL 0x10000000/0x3c400000, 64-wide bins, GMEM 0x80000) on the A650 (0x18000000/0x8a400000, 96-wide, GMEM 0x120000).** D26 (`d0f6ec6d...`, probe selects the profile, prints `probe: chip profile A650 for chip 0x6050002, GMEM 0x120000: selected`): `tri_cflat` and every draw finish; full probe 279 ok / 10 FAIL, FAULTS 0, no hang.
- Half-float path, all four exact on A650: Clear, a draw into RGBA16Float, an RGBA16F texel sampled into RGBA16F (-0.2 0.9 1.4 1 kept, within 1 ulp), and sampled into RGBA8 (`00 e5 ff ff`: clamped, not wrapped). **So the engine's render/sample paths are not what damages the extended-range icon colours** (this probe uses the float-returning `texture2d<float>` sample; a `half` sample and CoreAnimation's own shaders are not covered yet).
- The 10 remaining FAILs: fill_id_air 0/4096 words and tex_fill R32Uint (7 vs 0x5678), tex_fill_arr (compute writes), 4x reader `FLOAT constant of a non-float type` (pack_id, argument buffers, tex_sample_gid, ctex), a depth test with no depth attachment accepted, and two GMEM-vs-sysmem comparisons (0 pixels differ where some must).
- Still open from the PM4 comparison (not needed for the hang): CCU clean/invalidate events around the sysmem/GMEM CCU switch (render.cpp ~2684/2948), `GRAS_LRZ_CNTL` TRACK_LRZ quirk for A650 (`lrzTrackQuirk` unused), GMEM LRZ feedback bit.

## D26 follow-up (2026-12-22 evening): parallel tracks
- Merged into `bitra`: AIR reader vector-splat constants (9fe62ce; newer llvm-as writes `<4 x half> <...>` as ONE FLOAT/INTEGER record; pack_id, argbuf_res, tex_sample_gid, tri_ctex_fs now read via air2nir), opt-in `fb_wc=1` (49db15a: write-combined second mapping of the panel framebuffer, 64-bit stores, DSB ST, logs `fb_wc: ... memory attribute`; the kernel's default mapping of 0x9c000000 is Device per adreno.c and the patch's wimg_to_pte).
- The three failing compute probe tests (fill_id_air, tex_fill, tex_fill_arr) run fixtures compiled for the A635 (tools/kernels.mk CHIP_ID=0x06030500) on the A650: a probe artefact, not proven the whole cause (codex-sol report: probe should compile the AIR for the selected profile).
- Colour: the loader rewrites the device tree's `artwork-display-gamut` from P3 to sRGB (arch/arm64/boot/src/devicetree.c:96-113, because WebKit draws 10-bit surfaces otherwise); boot-arg `gamut=p3` keeps it. D28 tests that. The icon surfaces hold values up to 1.49, more than a P3-to-sRGB conversion can give (max ~1.09-1.22), so they may be made out of range by iconservicesagent itself (claude-max opus report; unproven). Ideas not yet run: a recording of the frame (rec_secs/rec_mb, tools/recording.py) to tell frame from panel; half-typed sample probe; sRGB-target single draw (linear 0.5 -> bc); stale-constant probe for compute (CACHE_INVALIDATE ordering, compute.cpp:542-596).
- Images: D27 46e03d0b... (fb_wc=1 + tl_console), D28 f878a80f... (gamut=p3).

## D27-D29 (2026-12-23)
- **D27** (`46e03d0b...`, fb_wc=1 + tl_console): first attempt(s) refused by the harness (phone absent; ssh answered a few minutes later: the check ran while Linux was still starting). `fb_wc:` line: the console's mapping of 0x9c000000 has memory attribute 0xc (Device), this driver's second mapping 0x44 (Normal non-cacheable): the mapping works and the phone did not stop. No clear speed-up: the copy costs ~7.9 ms/frame in the driver (D23: 8.8) and the frames wait ~21 ms for the GPU, so the copy is not the bottleneck; the fps medians (D27 34, D23 60) are from differently-used windows and are not comparable.
- **D28** (`f878a80f...`, gamut=p3): booted; no new unsupported/substituted format lines. Owner's photos (upside down): most icons render, liquid glass is good; Settings shows a pale box with no gear, Health/Mail/Books/Podcasts/Games a plain pale box or blob where the glyph/art should be, the Weather and Calendar widgets are blank pale boxes, Photos petals overlap oddly, Weather/Find My are washed out, Contacts' left colour strip is smeared. gamut=p3 made no obvious difference to the owner. Owner's suspicion: a userland-image artefact (not the driver).
- **D29** (`41028d7c...`, metal_px + metal_pxgrid, new in the plug-in: a 40x20 character picture of each sampled colour surface). The layers iconservicesagent draws (RGBA16Float 'RGhA' 124x124, 142x117, 102x102, 154x154) DO hold the glyph shapes (diagonal silhouette, filled blob, a saturated disc with red < 0): the shapes exist in the layer surfaces; the pale box is made later (compositing of the layers) or by something other than these passes. WidgetRenderer_Default's 480x480 surfaces were above the grid's size limit (400). Not yet known: the pass that makes the box.
- Next candidates: grids for the big surfaces (480x480 widgets, backboardd's frame) at a finer resolution; log per draw (pipeline name, blend state, texture formats, mask/swizzle) in iconservicesagent/backboardd for the pass that combines the layers; check texture swizzle/alpha handling of RGBA16Float layers sampled by the combining shader.

## D30 (2026-12-23): `metal_paths=0` and trace

Image bitra-d30.img (sha256 a7ba495f5fe50396d66c5b1a23d953ec1b1bc1de62deed4a81602ed04e546d7b): D26 base + `metal_paths=0` + `metal_trace=1`, 200 s. Booted, no panic, Linux back after 325 s.
- Owner: the pale icons (Settings, Health, Mail, widgets) are unchanged with the CPU path map off, so `ca_paths` is not the cause.
- The log held no `probe:` lines, so the new R32Float additive-blend probe (commit 3fe1496) did not report; cause not yet found. The trace cap (800) did not hold (about 2000 trace lines).
- path_exterior/interior/edges/blit draws do reach the engine (trace).
- Upstream (oosexgang/hakios-xnu-kernel, branch `common`) merged: two tool-only commits (0ebfd9b). Upstream docs: iOS 27 GPU draw "not working" in the README; measured 60-82 fps; 16.5 reached 100-118; their ceiling is the CPU copy to the panel, fix is scanout with no copy.
- Open: probe output, `cpus=4`, scanout without copy, a 1080-wide device identity (untested).
