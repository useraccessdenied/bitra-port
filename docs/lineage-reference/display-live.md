# Display: live capture on the LineageOS A16 debug build (2026-11-28)

Static analysis of the panel is in `dt-gap.md` (stock dvt node `..._ams662zs01_1080_2400_cmd_dvt`). This page adds what the running stock stack does. Method: settings changes for refresh rate and brightness while reading backlight sysfs, DRM debugfs, the kernel log and `dumpsys display`; the screen was switched off and on once. No panel registers were touched.

| item | observed |
|---|---|
| panel | EDID string "samsung ams66…" (AMS662ZS01), DSI **command mode**, 1080x2400, connector `DSI-1` |
| modes | `1080x2400@120` and `@60`, each in two variants (name suffixes 133333 and 138333): four DRM modes. The pair per rate is the dynamic DSI clock switch (stock DT: 800/829 MHz). Android only exposes 120 and 60 Hz (`mSupportedRefreshRates = [120, 60]`); no 90 Hz |
| active timing | 120 Hz: hdisplay 1080 sync 1130-1140 total 1180; vdisplay 2400 sync 2421-2423 total 2432, flags 0x8 / 0x40000000 |
| transfer times | `mdp_transfer_time_us` = 7533 us at 120 Hz and 15657 us at 60 Hz (the stock "idle" TE budget); a refresh-rate change logs `dsi_display_set_mode` once and takes about 1 s |
| backlight | `panel0-backlight`, 0..2047 (11 bit, DCS control). Android level N maps to about N x 8 (level 1 = 4, 10 = 77, 40 = 318, 80 = 640, 128 = 1025, 200 = 1604, 255 = 2047): linear, no extra high-brightness range exposed through sysfs |
| Android brightness model | 0.0-1.0 mapped through a spline to this 0-2047 range (`mBrightnessToBacklightSpline`), minimum-brightness curve defined |
| colour modes | 0 (native), 7, 9 (stock also lists HDR types 2, 3, 4) |
| panel on/off, ESD | no panel DCS traffic in the kernel log at default log level; `esd_status_interval` is 0 in debugfs (ESD polling disabled in this run) |

For mainline: modes and brightness range already match (docs/27). Remaining stock behaviour that mainline lacks is the vout GPIO 125 power sequence and the ESD error-flag GPIO 100 (see `dt-gap.md`); both are static findings, not changed by this run. If a deeper panel capture is wanted (DCS init and sleep sequence), it needs kernel DSI command logging, which this build does not enable.
