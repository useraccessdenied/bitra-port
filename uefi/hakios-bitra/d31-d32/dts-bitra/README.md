# realme GT Neo 2 (bitra), SM8250-AC

Board package for HakiOS, started 2026-12-19 from the phone's live device tree
(`android/roms/mainline/stock/stock.fdt`) with `tools/boards.py new`, then corrected by hand.
Clock offsets come from Linux's `gcc-sm8150.c` / `dispcc-sm8250.c`, DPU/DSI addresses from `sm8250.dtsi`.

Booted by OpenDuet (started by ABL from `fastboot boot`); no Mu-Silicium and no `uefi { }` section.

Nothing here has run on this kernel yet. Update this file per block when a run says something.
