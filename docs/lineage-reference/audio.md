# bitra audio: stock (LineageOS A16) reference vs mainline, static analysis (2026-11-28)

Sources: survey `scratchpad/survey/` (live stock DT `stock.dts`, `etc/mixer_paths.xml`, `etc/audio_platform_info_intcodec.xml`,
`etc/audio_policy_configuration.xml`, `asound_cards.txt`, dmesg/logcat, `tr/tr/audio-hal.txt`), the realme kernel source on disk
(`android/roms/lineageos/a16/kernel/realme/sm8250/techpack/audio/`: `dsp/voice_mhi.c`, `dsp/q6voice.c`, `asoc/kona.c`,
`asoc/codecs/tfa98xx-v6/`), the mainline fork (`android/roms/mainline/linux`, `sm8250-realme-bitra.dts` + `sm8250-oneplus-common.dtsi`,
`sound/soc/codecs/{wcd938x,tfa987x}.c`) and `port/docs/31-audio.md` + the UCM in `port/rootfs-overlay/`.

Limits of the data (read first):
- **No call, no playback and no recording happened during the HAL strace or the survey.** The trace covers HAL start-up only (the only PCM opened is
  `pcmC0D10c`, the sound-trigger "Listen 1" capture). Policy state: `AUDIO_MODE_NORMAL`.
- strace does not decode `SNDRV_CTL_IOCTL_ELEM_WRITE` (`_IOC(..,0x55,0x13,0x2c8)`, 48 calls): only pointers, so **no control names/values can be
  recovered from the trace**. The per-use-case sequences below come from `mixer_paths.xml` (identical sha256 in the survey, in
  `android/reference/sm8250c_device_bitra/audio/` and in the LineageOS build output) plus the HAL logic; the HAL did open exactly
  `/vendor/etc/mixer_paths.xml`, `audio_platform_info.xml` + `audio_platform_info_intcodec.xml`, and `/proc/asound/card0/codecs/wcd938x/variant`
  (= `WCD9385`, mainline compatible `qcom,wcd9385-codec` is right).

## 1. Stock audio topology

Sound card `kona-mtp-snd-card` (machine `qcom,kona-asoc-snd`, APR/Elite ADSP, msm-4.19 techpack). Codec chain: bolero (RX/TX/VA/WSA macros,
WSA unused: `qcom,wsa-max-devs = 0`), WCD9385 on SoundWire (rx slave on swr1/master id 2, tx slave on swr2/master id 3), 2x TFA9874 on
TERT_MI2S, BT via QCA6390 SLIMbus (`slim@3ac0000`, btfmslim codec), DP audio via msm-ext-disp.

| Function | Hardware | Stock path |
|---|---|---|
| Loudspeaker(s) | **2x NXP TFA9874** (rev 0xc74) on `i2c@884000` (= mainline `i2c15`) @0x34 and @0x35, I2S on **TERT_MI2S** (RX on SD1, TX/VI on SD0; AP is master), container firmware `tfa98xx.cnt` (3979 B, "OPPO TFA 9874, 2 ndev, profiles speaker/receiver"), stock DT: 0x34 `tfa_channel=1`, 0x35 `tfa_channel=0`, 5-8 ohm, supply = regulator.7 (S4A 1.8 V); **no reset GPIO in the stock DT** | Media: `TERT_MI2S_RX Audio Mixer MultiMediaN` + `TFA_CHIP_SELECTOR=3` + `TFA Profile=speaker` (both amps, stereo) |
| Earpiece (receiver) | **not the WCD EAR output**: it is one TFA9874 in the `receiver` profile. `TFA_CHIP_SELECTOR=2` = CHIP_SELECTOR_RIGHT = the amp with `tfa_channel=1` = **0x34** (so 0x34 is the top/earpiece amp; mainline already labels 0x34 "Top Speaker") | `handset`/`voice-handset`: `TFA_CHIP_SELECTOR=2`, `TFA Profile=receiver`, BE TERT_MI2S_RX. WCD `EAR_RDAC`/`RX_EAR Mode` stay off in every path |
| Speakerphone in call | `persist.vendor.audio.voicecall.speaker.stereo=true` -> `voice-speaker-stereo` = both amps (`SELECTOR=3`, speaker profile); mono variant `speaker-mono` = SELECTOR 1 = 0x35 (bottom) | TERT_MI2S_RX |
| Speaker protection | TFA9874 has no on-chip DSP: the NXP algorithm runs in the ADSP (spkr_prot "Enabled, vendor_enhanced_info 0x3", `get_smartpa_pm_result_apr`), V/I feedback over **TERT_MI2S_TX** (`TERT_MI2S_RX_VI_FB_MUX=TERT_MI2S_TX`, PCM "Tertiary MI2S_TX Hostless Capture") + per-amp impedance calibration | none on mainline |
| Mic 1 (bottom, "main") | WCD938x analog **AMIC1 -> ADC1**, **MIC BIAS1 @ 2.7 V** | TX macro `TX SMIC MUX ADC0` |
| Mic 2 (top, "ref") | WCD938x analog **AMIC5 -> ADC4 (ADC4 MUX INP5)**, **MIC BIAS3 @ 2.7 V** (stock card routing: `"AMIC5","MIC BIAS3"`) | `TX SMIC MUX ADC3` (= WCD ADC4, see port map below) |
| (3rd "anc" mic) | Only in generic Oplus factory paths (`anc-mic-test`: WCD codec DMIC5 / `SWR_DMIC4`); `oplus_mic_count=2`, so probably not fitted on bitra | - |
| Headset (analog over USB-C) | WCD938x HPHL/HPHR + headset mic **AMIC2 -> ADC2 INP2, MIC BIAS2 @ 2.7 V**, through **FSA4480** (@0x42, `qcom,msm-mbhc-usbc-audio-supported=1`, mbhc `hphl-swh=1`, `gnd-swh=1`, headset bias always on, `hs_ext_micbias=true`). No 3.5 mm jack node in the DT (USB-C only, confirm physically) | RX_CDC_DMA_RX_0 (HPH, class-H LOHIFI/HIFI) and TX_CDC_DMA_TX_4 |
| Headset buttons | MBHC; Oplus thresholds **130/131/253/425/426/426/426/426 mV**, keys MEDIA, VOICECOMMAND, VOLUMEUP, VOLUMEDOWN | |
| USB digital audio | USB_AUDIO_RX/TX (+ ADSP USB offload) | |
| BT SCO / A2DP | QCA6390 over **SLIMbus** `SLIM_7_RX/TX` (SCO, `BT SampleRate`), A2DP offload on SLIM_7 too | |
| DisplayPort audio | `DISPLAY_PORT_RX` via msm-ext-disp | |
| FM | an **RTC6226 FM tuner** node at i2c 0x64 on the same bus (`fmint-gpio` tlmm 51); policy declares FM Tuner; analog audio route unknown, `play-fm` path is generic SLIMBUS_8 | low priority |
| Voice wake | VA macro DMICs -> `VA_CDC_DMA_TX_0` -> LSM (sound_trigger) | not needed |

PCM devices (`asound_cards.txt`, ids from `audio_platform_info_intcodec.xml`):
0 MultiMedia1 (deep buffer), 1 MultiMedia2, **2 VoiceMMode1 (call, subscription 1)**, 3 VoIP, 4 MultiMedia3, 5/6 AFE-PROXY, 8 AUXPCM hostless,
9 MultiMedia5 (low latency), 10, 16-22 Listen (LSM), 12 MultiMedia10, 13 MM_NOIRQ (ULL), 14 HDMI_RX hostless, **15 VoiceMMode2 (call, subscription 2)**,
23 MultiMedia9 (in-call record / in-call music), 29 MM_NOIRQ_2 (mmap), 30 CDC_DMA hostless, 31 TX3_CDC_DMA hostless (phone-mic loopback),
32 Tertiary MI2S_TX hostless (speaker VI), 33 WSA CDC DMA0 capture, 34 MultiMedia6, 35 USB hostless, 36/38 SLIMBUS_7/8 hostless, 39 TX CDC DMA5 capture,
40 Primary MI2S_TX hostless, 41 TX4_CDC_DMA hostless (headset-mic loopback), 42 Primary TDM0 hostless.

SoundWire TX port map (stock `swr2` `qcom,swr-port-mapping` + wcd `tx_swr_ch_map`): master port 2 = WCD ADC1 (ch1) + ADC2 (ch2),
**port 3 = ADC3 (ch1) + ADC4 (ch2)**, port 4 = DMIC0-3, port 5 = DMIC4-7. So TX-macro `SMIC ADC0/1/2/3` = WCD ADC1/2/3/4. In mainline terms this is
`qcom,tx-port-mapping = <2 3 4 5>` (what sm8250-mtp and xiaomi-pipa use), **not** the OnePlus `<2 2 3 4>` that bitra inherits.

Stock WCD938x DT: micbias1 2700 mV, micbias2 2700, **micbias3 2700**, micbias4 1800; mic-bias supply BOB at 3.296 V.

## 2. Mainline vs stock: what is wrong or missing

| Item | Mainline now | Stock | Action |
|---|---|---|---|
| Top mic bias | bitra `audio-routing` `"AMIC5","MIC BIAS4"` (doc 31 says "AMIC5->BIAS4 as stock"; the live stock DT says otherwise) | `"AMIC5","MIC BIAS3"` | **Change to MIC BIAS3.** Explains doc 31's finding "ADC4 INP5 silent even with MIC BIAS4/AMIC5/ADC4 powered": the mic got no bias |
| Micbias voltages | `micbias1 1800000`, `micbias3 1800000` (oneplus-common) | 2700 / 2700 / 2700 / 1800 mV | set `qcom,micbias1-microvolt` and `qcom,micbias3-microvolt` to 2700000 in the bitra DT (bottom mic is under-biased today, may also explain the low level and "ADC1 Volume 16" needed) |
| TX port map | `<2 2 3 4>` (ADC1/2 and ADC3/4 both on master port 2; DMIC0-3 on 3) | `<2 3 4 5>` | set `<2 3 4 5>`. With `<2 2 3 4>` ADC4 would land on SMIC lane "ADC1" and codec DMICs on the wrong lanes (consistent with the `pcm_read: I/O error` on SWR_DMIC). Doc 31 tried `<2 3 4 5>` once, but with the wrong bias, so the test was not conclusive; retest both together |
| Second PCM channel silent | DEC1 path follows ADC4 (unbiased) | `handset-mic`/`handset-dmic-endfire`: DEC0<-ADC0 (bottom), DEC1<-ADC3 (top), 2ch on TX_CODEC_DMA_TX_3 | should fix itself with bias + port map; then drop the `bitra_mic` remap-source workaround |
| Earpiece | not available as a separate output; no per-amp control | top amp 0x34 alone, `receiver` profile (lower gain/EQ) | needs a per-amp enable (or slot mute) and a gain control in `tfa987x.c` (see 5); route mono to 0x34's slot only. Until then: no earpiece, and DO NOT play call audio at speaker gain into an ear |
| Amp L/R | 0x34 `sound-channel 0`, 0x35 `sound-channel 1` | 0x34 `tfa_channel 1`, 0x35 `tfa_channel 0` (stock slot assignment is decided by the container, not proven) | only matters for stereo image/earpiece slot; verify with a left-only tone |
| Amp `reset-gpios` | tlmm 91 / 99 (copied from 8T; unused by `tfa987x.c`) | stock has none; on bitra gpio91 = `usb2_id_det`, gpio99 = `cam_sensor_mclk5` | remove from the bitra DT (harmless today, wrong if the driver ever starts using them) |
| Speaker protection | none (`tfa987x.c` disables V/I sense, no DSP), no volume control | ADSP algorithm + calibration | keep the PulseAudio volume cap; long loud playback is unprotected |
| Headset buttons | `qcom,mbhc-buttons-vthreshold-microvolt = <75000 150000 237000 500000 ...>` | 130/131/253/425/426... mV | change to `<130000 131000 253000 425000 426000 426000 426000 426000>` |
| USB-C analog headset | FSA4480 probes, but mainline `wcd938x.c` has **no typec mux/switch support** (only `wcd939x.c` has it; wcd938x only knows `mux-controls`/`us-euro-gpios`) | FSA4480 + MBHC USB-C mode | needs a wcd938x patch modelled on wcd939x's typec analog-audio handling, plus `mode-switch` link pm8150b typec -> fsa4480 -> wcd938x. Upstream candidate (docs/24) |
| Headset mic BE | no DAI link for TX_CODEC_DMA_TX_4 (dai@122 declared only) | TX_CDC_DMA_TX_4 via `TX_AIF2_CAP` | either add a TX4 link, or capture the headset mic on the existing TX3 link (`TX SMIC MUX0=ADC1`, `ADC2 MUX=INP2`) |
| BE formats | all BEs fixed 48 kHz / 2 ch / S16 (`sm8250_be_hw_params_fixup`) | TERT_MI2S S24_LE 2ch, TX3 S16 | fine for now |
| Voice call | nothing: no q6voice/CVD driver, no VoiceMMode FE, no voice routing mixers, no voice-mhi | see 3 | see 3 and 5 |
| BT SCO | no SLIMbus btfm codec in mainline | SLIM_7 | test HFP over HCI SCO (PipeWire/PulseAudio) first; SLIMbus path is a big separate job |

## 3. Mixer sequences per use case (stock `mixer_paths.xml`, resolved)

Playback (FE MultiMedia1/5/... -> BE):
- **Speaker (stereo)**: `TERT_MI2S_RX Audio Mixer MultiMedia1 = 1`; `TFA_CHIP_SELECTOR = 3`; `TFA Profile = speaker`. (MultiMedia5 for low latency, etc.)
- **Earpiece**: `TERT_MI2S_RX Audio Mixer MultiMediaN = 1`; `TFA_CHIP_SELECTOR = 2`; `TFA Profile = receiver`.
- **Headphones**: `RX_CDC_DMA_RX_0 Audio Mixer MultiMedia1 = 1`; `RX_HPH_PWR_MODE = LOHIFI`; `RX HPH Mode = CLS_H_HIFI`; `RX_MACRO RX0/RX1 MUX = AIF1_PB`;
  `RX_CDC_DMA_RX_0 Channels = Two`, `Format = S24_LE`; `RX INT0_1 MIX1 INP0 = RX0`; `RX INT1_1 MIX1 INP0 = RX1`; `RX INT0/1 DEM MUX = CLSH_DSM_OUT`;
  `RX_COMP1/2 Switch = 0`; `HPHL/HPHR_COMP Switch = 0`; `HPHL/HPHR_RDAC Switch = 1`; `RX_RX0/RX1 Digital Volume = 80`; `HPHL/HPHR Volume = 16`.

Capture (FE MultiMedia1 -> `MultiMedia1 Mixer TX_CDC_DMA_TX_3 = 1`; headset: `... TX_CDC_DMA_TX_4 = 1`):
- **handset-mic / handset-dmic-endfire (stereo, default record)**: `TX_CDC_DMA_TX_3 Channels = Two`; `TX_AIF1_CAP Mixer DEC0 = 1`; `TX DEC0 MUX = SWR_MIC`;
  `TX SMIC MUX0 = ADC0`; `ADC1_MIXER Switch = 1`; `TX_DEC0 Volume = 84`; `TX_AIF1_CAP Mixer DEC1 = 1`; `TX DEC1 MUX = SWR_MIC`; `TX SMIC MUX1 = ADC3`;
  `ADC4_MIXER Switch = 1`; `TX_DEC1 Volume = 84` (ADC volumes left at the defaults ADC1 = 12, ADC4 = 12; ADC4 MUX default INP5).
- **speaker-mic / speaker-dmic-endfire**: same, swapped: DEC0 <- ADC3 (top), DEC1 <- ADC0 (bottom), `ADC1 Volume = 8`, `ADC4 Volume = 8`.
- **headset-mic**: `TX_CDC_DMA_TX_4 Channels = One`; `TX DEC0 MUX = SWR_MIC`; `TX SMIC MUX0 = ADC1`; `TX_AIF2_CAP Mixer DEC0 = 1`; `ADC2_MIXER Switch = 1`;
  `ADC2 MUX = INP2`; `ADC2 Volume = 10`; `TX_DEC0 Volume = 87` (+ downstream-only `Bob Regulator Mode Switch = MODE_FAST`).
- Factory tests confirm the mapping: `main-mic-test` = ADC0/ADC1 (bottom), `ref-mic-to-speaker` = SMIC ADC3/ADC4 (top), `mmi-mic-record` = both.

**Voice call** (USECASE_VOICEMMODE1_CALL = PCM 2, VoiceMMode2 = PCM 15 for SIM 2; VoLTE/CS/VoWLAN all use these, the RIL only changes the VSID):
- Route path `voicemmode1-call <device>`:
  - handset/speaker: `TERT_MI2S_RX_Voice Mixer VoiceMMode1 = 1`; `VoiceMMode1_Tx Mixer TX_CDC_DMA_TX_3_MMode1 = 1`
  - headphones: `RX_CDC_DMA_RX_0_Voice Mixer VoiceMMode1 = 1` + `TX_CDC_DMA_TX_3_MMode1`; headset: `RX_CDC_DMA_RX_0_Voice ...` + `VoiceMMode1_Tx Mixer TX_CDC_DMA_TX_4_MMode1 = 1`
  - BT: `SLIM_7_RX_Voice Mixer VoiceMMode1` + `VoiceMMode1_Tx Mixer SLIM_7_TX_MMode1` (+ `BT SampleRate = KHZ_16` for WB); USB: `USB_AUDIO_RX/TX ...`
- Device paths: `voice-handset` (= TFA selector 2, receiver profile); `voice-speaker-stereo` (selector 3); TX with fluence (`persist.vendor.audio.fluence.voicecall=true`)
  = `voice-dmic-ef`: `TX_CDC_DMA_TX_3 Channels = Two`; DEC0 <- `SMIC ADC0` + `ADC1_MIXER Switch = 1`, `ADC1 Volume = 10`; DEC1 <- `SMIC ADC3` + `ADC4_MIXER Switch = 1`,
  `ADC4 Volume = 10`; `HDR12 MUX = NO_HDR12`; `ADC4 MUX = INP3` (invalid enum for ADC4, ignored -> INP5); `IIR0 INP0 MUX = DEC0` (sidetone source).
  Speakerphone TX `voice-speaker-dmic-ef`: DEC0 <- ADC3 (top), DEC1 <- ADC0, ADC volumes 8.
- Sidetone: `sidetone-handset` (`IIR0 Enable Band1..5 = 1`, `IIR0 INP0 Volume = 54`, `RX INT7 MIX2 INP = SRC0`) or the DSP `Voice Sidetone Enable = 1` (`afe-sidetone`).
- Volume/mute: `Voice Rx Gain`, `Voice Tx Mute`, `Voice Rx Device Mute` take {value, VSID (-1 = all), ramp ms}.
- In-call record: `MultiMedia9 Mixer VOC_REC_UL/DL = 1`; in-call music: `Incall_Music Audio Mixer MultiMedia9 = 1`.
- Rates: the BEs stay at their normal rates (TERT_MI2S 48 kHz S24 2ch; TX3 48 kHz S16 2ch); the voice FE PCM is hostless. From the QTI HAL source (not
  visible in this trace): at call start the HAL opens PCM 2 playback+capture with `pcm_config_voice_call` (1 ch, 8000 Hz, S16, period 160) as
  hostless streams, after applying the device paths, sending the ACDB voice calibration for the rx/tx acdb ids, and enabling `voicemmode1-call`.
- Call-state trigger seen in logcat: qcrild's `IQcRilAudio` -> `AudioController setParameters "vsid=<0x10C01000 CS | 0x10C02000 VoLTE | 0x10002000 VoWLAN>;call_state=<1 inactive, 2 active>"`
  -> audio HAL `voice_extn`. Only `call_state=1` occurred in the capture.

**Where call audio flows (answer to the key question): through the SoC's ADSP, not directly modem<->codec.**
- There is no modem PCM/MI2S/TDM/AUXPCM link to the codec in any call path; every call path is `<codec BE>_Voice Mixer VoiceMMode1` (q6 routing into
  the ADSP voice processor). The codec BEs are the same ones used for media (TERT_MI2S_RX + TX_CDC_DMA_TX_3).
- In the ADSP, CVD runs the call: MVM (session "VoiceMMode1", VSID 0x11C05000; created by the AP as a **passive** session with
  `VSS_IMVM_CMD_SET_POLICY_DUAL_CONTROL`), CVS (vocoder) and CVP/vocproc (EC/NS/fluence, attached to the AFE ports), over APR.
- The SDX55M is outside the SoC, so the vocoder packets cross **PCIe/MHI**: `voice_mhi.c` (`qcom,voice-mhi-audio` under `qcom,msm-audio-apr`,
  `memory-region` = `mailbox_region`, 128 KiB no-map, 4 MiB aligned) allocates the mailbox, maps it for the ADSP (audio SMMU, `msm_audio_ion_dma_map`)
  and for the PCIe device (`dma_map_resource` on the MHI device of channel **80 "AUDIO_VOICE_0"**, an `mhi,offload-chan`, EE AMSS, under
  `pcie2`/`mhi_0`), then sends **`VSS_IPKTEXG_CMD_SET_MAILBOX_MEMORY_CONFIG` (0x0001333B)** to the ADSP MVM with {ADSP IOVA, PCIe IOVA, size}.
  `voc_start_voice_call()` calls `voice_mhi_start()` (an `mhi_device_get_sync` vote that keeps the PCIe link up for the call) before creating the
  MVM/CVS sessions; `voice_mhi_end()` drops it.
- How the modem controls its side of the ADSP MVM (dual control) is not visible in these files.

What mainline needs for calls:
1. A q6voice driver for APR CVD (MVM/CVS/CVP), with a voice FE DAI ("VoiceMMode1"), q6routing voice mixers for TERT_MI2S_RX and TX_CODEC_DMA_TX_3
   (plus RX_CODEC_DMA_RX_0 / TX_CODEC_DMA_TX_4 for headset), passive MVM session named "VoiceMMode1" with dual-control policy, vocproc on the AFE port
   ids of TERT_MI2S_RX and TX_CODEC_DMA_TX_3, a simple topology first (mono TX, no fluence: needs no ACDB), start/stop on the hostless PCM.
   The out-of-tree msm8916 q6voice work (Stephan Gerhold, the "q6voice project" referenced in docs/20) is APR-based and is the closest starting point;
   our ADSP is APR too (mainline sm8250 uses q6asm/q6adm/q6afe, not AudioReach).
2. A voice-mhi driver: an MHI client for an **offload channel 80 "AUDIO_VOICE_0"** (needs that channel added to our SDX55 channel table in
   `pci_generic.c`; mainline `mhi_channel_config` has an `offload_channel` flag), the `mailbox_region` reserved-memory node (add to the bitra DT,
   128 KiB, `no-map`), mapping it for the ADSP (q6 audio SMMU context, SID 0x1801) and for PCIe, the `SET_MAILBOX_MEMORY_CONFIG` command to MVM
   after both ADSP and SDX55 are up, and a runtime-PM vote on the MHI device during calls.
3. Userspace: callaudiod/ModemManager drive a UCM `Voice Call` verb that sets the voice mixers and opens the voice PCM; RIL equivalent of
   "call active" comes from ModemManager. VoLTE additionally needs IMS on the modem (separate problem); its audio path is identical.
4. Working earpiece (amp selection + low gain) and the top mic (bias fix) before a usable handset call.

## 4. Firmware / calibration the stock stack loads

| Item | Path (stock) | Local copy | Mainline |
|---|---|---|---|
| ADSP image | `adsp.mdt/b00-b18` (modem partition) | done | has it (`qcom/sm8250/realme/bitra/`) |
| ACDB | `/odm/etc/acdbdata/{Speaker,Headset,Hdmi,Handset,Global,General,Bluetooth}_cal.acdb`, `adsp_avs_config.acdb` (-> `/vendor/etc/acdbdata/`), deltas in `/data/vendor/audio/acdbdata/delta/*.acdbdelta` | `android/roms/lineageos/a16/out/target/product/bitra/odm/etc/acdbdata/` (+ `vendor/etc/acdbdata/adsp_avs_config.acdb`), also `android/ref/axion/odm/etc/acdbdata/` | not used: mainline q6 drivers send no calibration. Calls can work without it (no EC/NS tuning); fluence/dual-mic EC needs CVP cal (an ACDB parser would be a large project) |
| TFA container | `tfa98xx.cnt` (3979 B, `/odm/firmware/`) | `.../odm/firmware/tfa98xx.cnt`, `android/ref/axion/odm/firmware/` | not used by `tfa987x.c`; the profiles (speaker/receiver gains, EQ) could be read out of it for register values |
| Speaker protection | ADSP module + `/dev/msm_audio_cal`, per-amp impedance cal (`tfa98xx_get_cal_ctl`) | - | none |
| WCD938x | no firmware | - | - |
| Calibration transport | `/dev/msm_audio_cal`, `/dev/msm_rtac`, hwdep `hwC0D1000` | - | n/a |

## 5. Prioritized list for mainline

1. **Top mic** (DT, low risk): `"AMIC5","MIC BIAS3"` (and keep `AMIC4`,`MIC BIAS3`), `qcom,micbias1-microvolt = <2700000>`, `qcom,micbias3-microvolt = <2700000>`,
   `qcom,tx-port-mapping = <2 3 4 5>`. Test: `arecord -D hw:0,1 -c 2 -r 48000 -f S16_LE` with DEC0<-ADC0/ADC1, DEC1<-ADC3/ADC4 (ADC4 MUX INP5), talking at
   the top edge; then with `<2 2 3 4>` restored to see which of the two changes mattered. Retest bottom-mic gain at 2.7 V (`ADC1 Volume` back towards 8-12).
2. **UCM**: stereo `Mic` with the stock `handset-dmic-endfire` sequence; drop `bitra-mic.pa` remap once ch2 is live.
3. **Earpiece**: extend `tfa987x.c` with per-amp controls (a DAPM switch or `Speaker Switch` per prefix, and the `AMP_CFG` gain field as a volume),
   then a UCM `Earpiece` device = top amp (0x34) only at low gain; confirm with a left/right tone which slot each amp takes. Start very quiet.
4. **Headset buttons** threshold fix; then **USB-C analog headset**: wcd938x typec support (port from wcd939x), DT graph pm8150b -> fsa4480 -> wcd938x,
   UCM `Headphones`/`Headset` devices (RX_CODEC_DMA_RX_0 sequence above; headset mic ADC2 INP2/BIAS2).
5. **Calls**: q6voice (APR CVD) + voice-mhi (offload channel 80, mailbox_region, SET_MAILBOX_MEMORY_CONFIG), only after the SDX55 is up on MHI with
   QMI working. Gate tests: MVM version query answers; MAILBOX config acked; passive session attach; then a CS call with handset routing.
6. Clean-ups: remove the tfa `reset-gpios` (91/99), log the bias/port-map/q6afe fixes in docs/24 where they are upstream material.
7. Later: BT HFP (HCI SCO first), DP audio, FM tuner (RTC6226, route unknown), speaker protection (unlikely).

Cannot be determined from this data:
- Actual control writes and order at call start, and whether the vocoder runs at 8/16/48 kHz on this network (no call captured; strace does not
  decode control values). Suggested capture on LineageOS during an active call: `tinymix` full dump idle vs in call, `logcat -b all` with
  `audio_hw_primary`/`voice`/`msm8974_platform` verbose, `dmesg` with q6voice/voice_mhi dynamic debug, `cat /proc/asound/card0/pcm2p/sub0/hw_params`.
- How SDX55 exercises dual control of the ADSP MVM (over the mailbox or elsewhere).
- Which TDM/I2S slot each TFA9874 listens to on stock (set by the container), and the exact gain of the `receiver` profile.
- Whether the bitra has a 3.5 mm jack (DT says USB-C audio only) and whether RTC6226 FM audio is wired at all.
