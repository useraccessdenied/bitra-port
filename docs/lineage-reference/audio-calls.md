# bitra in-call audio on stock (LineageOS A16): facts from the 4-call capture (2026-11-28)

Static analysis of `scratchpad/call/` (alsa-watch, logcat -b all, dmesg, strace of the audio HAL, DAPM/PCM snapshots, MHI/esoc ipc logs),
`survey/etc/mixer_paths.xml`, `survey/stock.dts`, the vendor kernel (`techpack/audio`) and the HAL source
(`android/roms/lineageos/a16/hardware/qcom-caf/sm8250/audio/hal`). Builds on `reports/audio.md` (topology) and `port/docs/31-audio.md`.
No phone access was used.

## 0. Time bases and what each source can and cannot show

- Wall clock = logcat time = strace time (same phone clock). Kernel time -> wall: **wall = 16:00:46.864 + t_kernel** (from audit epoch
  1795863766.534 at [1919.670] and confirmed by AFE port starts that match HAL path applies to the ms).
- alsa-watch: t=0 = 16:27:29.7 (+-0.15 s), fitted on three events (voicemmode1-call apply 16:28:31.191 -> alsa 61.43/61.49; TX3 AFE start
  16:31:02.153 -> alsa 212.34). It polls every 50 ms **plus the time to read 4924 controls**, so:
  (a) controls changed in the same pass are printed in **numid order, not write order** (use the HAL path order below for ordering);
  (b) an off->on toggle inside one pass is invisible (e.g. `TERT_MI2S_RX_Voice Mixer VoiceMMode1` is cleared and re-set on every device
  switch; strace shows the two writes, alsa-watch shows nothing);
  (c) **write-only controls are invisible**: `Voice Tx Mute`, `Voice Rx Gain`, `Voice Rx Device Mute`, `Voice Tx Device Mute`,
  `Slowtalk Enable`, `Voice ECNS Enable`, `Voice Topology Disable`, `HD Voice Enable` have no `.get` in `msm-pcm-voice-v2.c` (numids 1-4,6-9),
  so mute/volume had to be reconstructed from the HAL log + strace + HAL source.
- strace does not decode `SNDRV_CTL_IOCTL_ELEM_WRITE` (`_IOC(..,0x55,0x13,0x2c8)`); write counts and timing are usable, values are not.
- q6voice/voice_mhi only log at `pr_debug` (not enabled): no CVD/MVM/CVS/vocoder messages in dmesg. The only voice kernel lines are
  `voice_send_vol_step_cmd: DSP returned error[ADSP_EALREADY]` at call start (calls 3 and 4) and the Oplus polling
  `voice_get_cvp_param: active voice session = 297816064` (0x11C05000) every ~0.4 s during calls (Oplus mute/"auddet" feature, not needed).

## 1. The four calls (what was exercised)

| # | wall (alsa t) | network | routes, in order |
|---|---|---|---|
| 1 | 16:28:30.8-16:29:04.5 (61-95) | VoLTE (`call_type=LTE`), to *98 | earpiece only |
| 2 | 16:29:10.7-16:29:58.7 (101-149) | VoLTE | earpiece -> speaker (16:29:12.86) -> earpiece (16:29:15.14) -> speaker (16:29:22.2) -> end on speaker |
| 3 | 16:31:01.8-16:31:51.6 (212-262) | VoLTE dial, **LTE lost at 16:31:17 (RAT -> GSM), call continued as GSM CS** (`call_type=GSM` 16:31:22.4); hold 16:31:47.3 / unhold 16:31:50.6 | earpiece (0.5 s) -> **BT SCO WB** (JBL Tune 770NC, `bt_wbs=on`) -> speaker (16:31:32.0) -> earpiece (16:31:34.9) -> BT (16:31:38.2) -> end on BT |
| 4 | 16:32:55.4-16:33:18.3 (325-349) | VoLTE | earpiece -> speaker (16:33:00.7) -> **mute 16:33:04.93, unmute 16:33:08.21, mute 16:33:14.70, unmute 16:33:16.57** -> end on speaker |

Codec negotiated: IMS `mediaProfile audioQuality=1` on every call once ALERTING/ACTIVE (16:28:35.79, 16:29:14.97, 16:31:21.91, 16:32:58.40);
in `ImsStreamMediaProfile` 1 = **AUDIO_QUALITY_AMR (narrowband)** (2 would be AMR-WB, 17-20 EVS). Call 3 after SRVCC is GSM CS (RILJ
`GET_CURRENT_CALLS ... audioQuality=1`). So all four calls were **narrowband**; no WB/EVS call was captured.

## 2. Q1: HAL side at call start

### 2.1 Event chain (call 1; calls 2 and 4 identical in shape)
| wall | who | event |
|---|---|---|
| 30.679 | Telecom (1622) | `CallsManager: addCall ... CONNECTING` |
| 30.692/.701 | Telecom | `CallAudioModeStateMachine` SIM CALL focus, `AudioManager#setMode(MODE_IN_CALL)`; route EARPIECE |
| 30.721 | com.android.phone (2851) | `ImsPhoneCallTracker dial` |
| 30.763 | **com.qti.phone `AudioController`** (2843; gets `IQcRilAudio` callbacks from qcrild) | `setParameters vsid=297816064;call_state=1` |
| 30.871 | audio HAL (1208) | `adev_set_mode: mode 2` |
| 30.887 | AudioController -> HAL | **`vsid=297816064;call_state=2;call_type=LTE`** (`voice_extn: call type is LTE`) - sent while the IMS call is still DIALING |
| 31.045-.048 | HAL | `update_calls: INACTIVE -> ACTIVE vsid:11c05000`, `voice_start_usecase: enter usecase:voicemmode1-call` |
| 31.050 | HAL | `select_devices`: out **25 voice-handset, acdb 7**; in **183 voice-dmic-ef, acdb 41** |
| 31.058-.086 | HAL | disable `low-latency-playback speaker`, `speaker`, `vi-feedback`, `spkr-vi-record` (ringback/UI stream moved) |
| 31.088 | HAL | **`Apply path: voice-handset`** (first codec/amp write) |
| 31.104-.188 | HAL | ACDB: RX acdb 7 / TX acdb 41 vocproc cal (`ACDB -> Sent VocProc Cal!`), AFE topology 0x112fc (RX) / 0x112fb (TX) |
| 31.157 | HAL | `Apply path: voice-dmic-ef` |
| 31.191 | HAL | **`Apply path: voicemmode1-call`** (2 ELEM_WRITEs: the two voice routing mixers) |
| 31.192 | HAL | `voice_config.rate 8000`; 1 ELEM_WRITE on the HAL's own mixer fd = `Voice Tx Mute {0, 0xFFFFFFFF, 20}` (`voice_set_mic_mute`) |
| 31.1937 | HAL | `open /dev/snd/pcmC0D2c` (VoiceMMode1 capture), HW_PARAMS, SW_PARAMS |
| 31.1978 | HAL | `open /dev/snd/pcmC0D2p` (VoiceMMode1 playback), HW_PARAMS, SW_PARAMS |
| 31.198->.225 | HAL | PREPARE 2c (27 ms), START 2c |
| 31.226->.254 | HAL | PREPARE 2p (29 ms; kernel `msm_pcm_prepare` calls `voc_start_voice_call()` once **both** directions are prepared), START 2p |
| 31.193 | kernel | `__afe_port_start: port id: 0xb037` (TX_CODEC_DMA_TX_3) rate 48000; 0x1004 (TERT_MI2S_RX) restarted at 31.108 with TFA receiver profile |
| 31.254 | HAL | `voice_set_sidetone: enable` -> `Apply path: sidetone-handset` (5 ELEM_WRITEs = IIR0 Enable Band1..5) |
| 31.256/.257 | HAL | 2 ELEM_WRITEs = `Voice Rx Gain {idx, 0xFFFFFFFF, 20}` and `Voice Rx Device Mute {0, 0xFFFFFFFF, 20}` (`platform_set_voice_volume`; `ro.config.vc_call_vol_steps=9`) |
| 31.257 | HAL | `voice_start_usecase: exit: status(0)`. `platform_start_voice_call` is a no-op here (no csd client) |
| 31.391 | marker | `mCallState=2` (dumpsys poll, lags) |
| 35.79 | IMS | ACTIVE, `audioQuality=1` (AMR) |

Latency RIL -> audio (`call_state=2` setParameters -> ...): call 1: first path 201 ms, voice routing 304 ms, both PCMs started 367 ms.
Call 4: `call_state=2` 55.432 -> `voice_start_usecase` 55.494 (+62 ms) -> `voice-handset` 55.549 (+117) -> `voicemmode1-call` 55.652 (+220)
-> pcm2c open 55.655, TX3 AFE start 55.653, sidetone 55.721 (+289 ms). Call 2: `call_state=2` 10.728 -> start_usecase 10.811 (+83 ms).
**The voice session is started at DIALING, not at ACTIVE** (network ringback is in-band through the vocoder).

### 2.2 PCM devices, parameters, rate
- Only **PCM 2 = VoiceMMode1** (`pcmC0D2c` then `pcmC0D2p`) is opened for the call, hostless (no read/write ioctls follow; `hw_ptr 0`).
  HAL config `pcm_config_voice_call` = 1 ch, 8000 Hz, S16_LE, period 160 x 2; the kernel constraints (`period_bytes_min 2048`,
  rates 8000/16000, mono) turn it into **8000 Hz, 1 ch, S16_LE, period_size 1024, buffer 2048** (incall `hw_params.txt` for pcm2c/pcm2p;
  `pcm_status`: RUNNING, owner_pid 2576 = HAL thread). The rate is always 8000 (`voice_config.rate 8000` on all 4 calls; HAL default,
  `platform_get_sample_rate` returned 8000) and **does not reflect the vocoder rate** (the hostless voice FE carries no data).
- Back ends stay at their normal rates: TERT_MI2S_RX 0x1004 48000 (TFA, 24-bit in 32-bit slots), TX_CODEC_DMA_TX_3 0xb037 48000 2 ch S16;
  BT: SLIMBUS_7_RX 0x400e / SLIMBUS_7_TX 0x400f at **16000** (`btfm_slim_enable_ch: rates:16000`, `BT SampleRate = KHZ_16`, mSBC).
- Vocoder rate: AMR-NB per IMS (above). The CVP/vocproc rate is negotiated between the modem (MVM dual control) and the ADSP; not visible.
- Other HAL-side PCMs during calls are UI/tones, not voice: pcmC0D9p (MultiMedia5 low-latency, key clicks/ringback tones, routed to
  TERT_MI2S/SLIM_7 by the same device), pcmC0D12p (MultiMedia10 `audio-playback-voip`, the call-end tone on the receiver), pcmC0D32c
  (TERT_MI2S_TX speaker V/I feedback, **only for media playback, not during voice**).
- Parameters set on the HAL: only `call_state` (1 inactive, 2 active, 3 hold), `call_type` (LTE/GSM) and `vsid` (always 0x11C05000 =
  VoiceMMode1; VoLTE and CS use the same VSID here), plus BT `bt_headset_name`, `bt_headset_nrec=off`, `bt_wbs=on`, `bt_lc3_swb=off`,
  `BT_SCO=on/off`, `A2dpSuspended`, `LeAudioSuspended`. No `tty_mode`, `wide_voice`, `hd_voice`, `volte_` or `evs` parameter was sent.
- `call_type=GSM` -> `platform_set_gsm_mode: enabling gsm mode` -> path `gsm-mode` = `GSM mode Enable = ON` (a WSA-macro control; WSA is not
  used on bitra, so harmless/irrelevant). It stays ON until the mode returns to normal (OFF at alsa 263.29).
- Hold/unhold (call 3) changes nothing in the audio path (HAL `CALL_ACTIVE -> HOLD`, PCM stays open, no routing change).

### 2.3 Devices and ACDB ids seen
| HAL snd_device | acdb | path(s) | when |
|---|---|---|---|
| 25 voice-handset | 7 | `handset` = TFA_CHIP_SELECTOR 2 + TFA Profile receiver | earpiece RX |
| 183 voice-dmic-ef | 41 | DEC0<-ADC0, DEC1<-ADC3, ADC vol 10 | earpiece TX (fluence endfire, `persist.vendor.audio.fluence.voicecall=true`) |
| 27 voice-speaker-stereo | 15 | `speaker` = TFA_CHIP_SELECTOR 3 + TFA Profile speaker | speakerphone RX (`persist.vendor.audio.voicecall.speaker.stereo=true`) |
| 186 voice-speaker-dmic-ef | 43 | DEC0<-ADC3, DEC1<-ADC0, ADC vol 8 | speakerphone TX (`fluence.speaker=true`) |
| 43 bt-sco-headset-wb | 39 | (empty device path) | BT RX |
| 177 bt-sco-mic-wb | 38 | (empty device path) | BT TX |
AFE topologies: RX acdb 7 -> 0x112fc (`No cal sent` for AFE), TX acdb 41 -> 0x112fb. TFA calibration in ADSP (`tfa98xx_adsp_send_calib_values`
0x35 = 6334, 0x34 = 5701 mOhm-ish) and `AFE_PARAM_ID_TFADSP_RX_CFG failed (ADSP_EBADPARAM)` on every receiver start (harmless on stock).

## 3. Q2: exact mixer sequences (alsa-watch; times are alsa t, wall = 16:27:29.7 + t)

Order inside a timestamp group is numid order (see section 0). The HAL path order is: device RX path, device TX path, `voicemmode1-call ...`,
then PCM open/start, then `sidetone-handset`. Use that order for UCM.

### 3.1 Call start on earpiece (call 1, t=61.37-61.62)
| t | control | value | path |
|---|---|---|---|
| 61.367 | TX_CDC_DMA_TX_3 Channels | Two | voice-dmic-ef |
| 61.368 | WSA_CDC_DMA_RX_0 Format | S16_LE | HAL backend-cfg side effect (WSA unused) |
| 61.377 | ADC1_MIXER Switch | 1 | voice-dmic-ef |
| 61.377 | ADC4_MIXER Switch | 1 | voice-dmic-ef |
| 61.418 | TX_AIF1_CAP Mixer DEC0 / DEC1 | 1 / 1 | voice-dmic-ef |
| 61.418 | TX SMIC MUX0 / TX SMIC MUX1 | ADC0 / ADC3 | voice-dmic-ef |
| 61.418 | TX DEC0 MUX / TX DEC1 MUX | SWR_MIC / SWR_MIC | voice-dmic-ef |
| 61.419 | IIR0 INP0 MUX | DEC0 | voice-dmic-ef (sidetone source) |
| 61.435 | VoiceMMode1_Tx Mixer TX_CDC_DMA_TX_3_MMode1 | 1 | voicemmode1-call |
| 61.490 | TERT_MI2S_RX_Voice Mixer VoiceMMode1 | 1 | voicemmode1-call |
| 61.508 | TFA Profile | receiver | voice-handset (handset) |
| 61.509 | TFA_CHIP_SELECTOR | 2 | voice-handset (handset) |
| 61.510 | ADC1 Volume / ADC4 Volume | 10 / 10 | voice-dmic-ef |
| 61.527 | Audio Stream 9 App Type Cfg | 69937 7 48000 45 | ringback/UI stream (MM5) moved to acdb 7 |
| 61.619 | IIR0 Enable Band1..Band5 | 1 | sidetone-handset |
Not changed although in the paths: `HDR12 MUX` (already NO_HDR12), `ADC4 MUX = INP3` (not a valid item; stays **INP5**),
`IIR0 INP0 Volume = 54` (stays 84 per alsa-watch; strace shows only 5 writes for sidetone-handset), `RX INT7 MIX2 INP` (no such control).
Write-only (invisible) at start: `Voice Tx Mute {0,-1,20}`, `Voice Rx Gain {idx,-1,20}`, `Voice Rx Device Mute {0,-1,20}`.
Identical start sequences: call 2 (t=101.23-101.44), call 3 (212.34-212.52, then moved to BT 0.4 s later), call 4 (325.81-326.12).

### 3.2 Earpiece -> speaker (call 2, t=103.05-103.39; same at 112.49, 242.39 from BT, 330.95)
| t | control | value |
|---|---|---|
| 103.054 | IIR0 Enable Band1..5 | 0 (sidetone off: speaker is "not a sidetone device") |
| 103.069 | VoiceMMode1_Tx Mixer TX_CDC_DMA_TX_3_MMode1 | 0 |
| (not seen, strace) | TERT_MI2S_RX_Voice Mixer VoiceMMode1 | 0 then 1 within one poll |
| 103.260 | TFA Profile / TFA_CHIP_SELECTOR | speaker / 3 |
| 103.262 | ADC1 Volume / ADC4 Volume | 8 / 8 |
| 103.374 | TX SMIC MUX0 / TX SMIC MUX1 | **ADC3 / ADC0** (swapped) |
| 103.374 | IIR0 INP0 MUX | ZERO |
| 103.386 | VoiceMMode1_Tx Mixer TX_CDC_DMA_TX_3_MMode1 | 1 |
Kernel: AFE 0xb037 and 0x1004 are closed and restarted (`afe_close` 16:29:12.866/.895, `__afe_port_start` .919/16:29:13.023), TFA
`selector = 3`, profile [0]; **the voice PCM is not reopened and the vocoder session continues** (device switch inside the running session).
### 3.3 Speaker -> earpiece (t=105.36-105.65)
VoiceMMode1_Tx TX3 0 -> TFA Profile receiver, TFA_CHIP_SELECTOR 2 -> ADC1/ADC4 Volume 10 -> SMIC MUX0 ADC0, MUX1 ADC3, IIR0 INP0 MUX DEC0,
IIR0 Enable Band1..5 1 -> VoiceMMode1_Tx TX3 1. (App Type Cfg of stream 9 follows the device: acdb 7 earpiece, 15 speaker.)
### 3.4 Earpiece -> Bluetooth SCO WB (call 3, t=212.73-213.14; and 248.43-248.87)
| t | control | value |
|---|---|---|
| 212.727 | IIR0 Enable Band1..5 | 0 |
| 212.743 / 212.813 | VoiceMMode1_Tx Mixer TX_CDC_DMA_TX_3_MMode1 / TERT_MI2S_RX_Voice Mixer VoiceMMode1 | 0 / 0 |
| 212.880 | ADC1 Volume / ADC4 Volume | 12 / 12 (defaults) |
| 212.928 | Audio Stream 9 App Type Cfg | 69937 39 16000 32 |
| 212.985 | TX_CDC_DMA_TX_3 Channels | One |
| 212.988 | BT SampleRate / BT SampleRate RX / BT SampleRate TX | **KHZ_16** |
| 212.994 | ADC1_MIXER Switch / ADC4_MIXER Switch | 0 / 0 |
| 213.036 | TX_AIF1_CAP Mixer DEC0/DEC1 0; TX SMIC MUX0/1 ZERO; TX DEC0/1 MUX MSM_DMIC; IIR0 INP0 MUX ZERO | |
| 213.043 | SLIMBUS_7_RX Audio Mixer MultiMedia5 | 1 (UI stream follows) |
| 213.062 | **VoiceMMode1_Tx Mixer SLIM_7_TX_MMode1** | 1 |
| 213.064 | **SLIM_7_RX_Voice Mixer VoiceMMode1** | 1 |
| 213.136 | TFA Profile / TFA_CHIP_SELECTOR | speaker / 3 (amp defaults) |
BT device paths are empty; the whole BT route is `voicemmode1-call bt-sco-wb` = `BT SampleRate = KHZ_16` + the two SLIM_7 voice mixers.
Kernel: `btfm_slim_enable_ch: rates:16000` port 16 ch 157 (RX) and port 0 ch 159 (TX), `__afe_port_start 0x400e/0x400f rate 16000`.
Note the HAL first starts the call on the earpiece and only moves to BT after `BT_SCO=on` (16:31:02.317) -> 0.5 s on the earpiece.
### 3.5 Bluetooth -> speaker (t=242.39-242.72)
SLIM_7_TX_MMode1 0, SLIM_7_RX_Voice 0 -> TERT_MI2S_RX_Voice VoiceMMode1 1 -> ADC1/ADC4 Volume 8 -> TX_CDC_DMA_TX_3 Channels Two ->
BT SampleRate(RX/TX) KHZ_8 -> ADC1/ADC4_MIXER 1 -> TX_AIF1_CAP DEC0/DEC1 1, SMIC MUX0 ADC3, MUX1 ADC0, DEC0/1 MUX SWR_MIC ->
VoiceMMode1_Tx TX_CDC_DMA_TX_3_MMode1 1 (TFA already selector 3 / speaker).
### 3.6 Mute / unmute (call 4)
No readable control changed (alsa t=335-347 only shows MultiMedia5 UI clicks). HAL `adev_set_mic_mute state 1` at 16:33:04.931 is followed by
exactly **one ELEM_WRITE** (16:33:04.9317) = `Voice Tx Mute {1, 0xFFFFFFFF (all VSIDs), 20 ms ramp}` (`platform_set_mic_mute`; `HFP Tx Mute`
would be used only for HFP client mode). Unmute = same with 0. Kernel: `voc_set_tx_mute` -> CVS/vocproc mute in the ADSP; nothing on the codec.
### 3.7 Call end and what is restored (call 1, t=94.63-94.85, then tone; same pattern for the others)
`voice_stop_usecase`: sidetone off -> `voicemmode1-call` reset -> device paths reset -> PCM 2 closed:
TFA Profile speaker / SELECTOR 3; ADC1/ADC4 Volume 12; TX_CDC_DMA_TX_3 Channels One; ADC1/ADC4_MIXER 0; TX_AIF1_CAP DEC0/DEC1 0;
TX SMIC MUX0/1 ZERO; TX DEC0/1 MUX MSM_DMIC; IIR0 INP0 MUX ZERO; IIR0 Band1..5 0; VoiceMMode1_Tx TX3 0; TERT_MI2S_RX_Voice VoiceMMode1 0.
Then the call-end tone: `TERT_MI2S_RX Audio Mixer MultiMedia10 = 1` with TFA receiver/selector 2 (94.82-98.12, `audio-playback-voip` on
handset), then TFA back to speaker/3, `adev_set_mode 0`, `GSM mode Enable` OFF (call 3). Restored values = the boot defaults (ADC vol 12,
TFA speaker/3, all muxes ZERO), i.e. the audio_route reset state; nothing voice-specific stays set.

### 3.8 Controls grouped by purpose (everything that moved during calls)
- **FE/BE voice routing (q6 routing, ADSP)**: `TERT_MI2S_RX_Voice Mixer VoiceMMode1`, `VoiceMMode1_Tx Mixer TX_CDC_DMA_TX_3_MMode1`,
  `SLIM_7_RX_Voice Mixer VoiceMMode1`, `VoiceMMode1_Tx Mixer SLIM_7_TX_MMode1`. (Headset would be `RX_CDC_DMA_RX_0_Voice ...` +
  `TX_CDC_DMA_TX_4_MMode1`, not exercised.)
- **BE config (machine driver)**: `TX_CDC_DMA_TX_3 Channels` One/Two, `BT SampleRate`, `BT SampleRate RX/TX` KHZ_8/16.
- **Codec TX path (bolero TX macro + WCD9385)**: `TX SMIC MUX0/1`, `TX DEC0/1 MUX`, `TX_AIF1_CAP Mixer DEC0/1`, `ADC1_MIXER Switch`,
  `ADC4_MIXER Switch`, `ADC1 Volume`, `ADC4 Volume` (8 speaker / 10 earpiece / 12 default); `ADC4 MUX` INP5 (default); `HDR12 MUX` NO_HDR12.
  Mic biases are DAPM-driven (no controls): incall DAPM shows **AMIC1 + MIC BIAS1 -> ADC1** and **AMIC5 + MIC BIAS3 -> ADC4 (ADC4 MUX)**,
  `TX SWR_ADC0`, `TX SWR_ADC3`, TX_AIF1 Capture, TX_MCLK, TX_SWR_CLK on.
- **Amplifier selection/profile (TFA9874 driver)**: `TFA_CHIP_SELECTOR` 2 (0x34 only) / 3 (both), `TFA Profile` receiver/speaker.
  Kernel confirms: earpiece = only 0x34 runs `tfa_dev_start` with `next_profile:receiver`; speaker = both amps (DAPM incall: both
  `tfa98xx.2-0034` and `2-0035` AIF IN/OUTL on).
- **Sidetone**: `IIR0 INP0 MUX = DEC0`, `IIR0 Enable Band1..5 = 1` (earpiece only). The codec IIR output goes to the bolero RX macro
  interpolators, while the earpiece is a TFA amp on TERT_MI2S, so this sidetone most likely never reaches the ear (inference);
  DSP sidetone `Voice Sidetone Enable` stayed 0.
- **Voice (CVD) controls, write-only**: `Voice Tx Mute`, `Voice Rx Gain`, `Voice Rx Device Mute` (values above). `TTY Mode` OFF,
  `Voice Mic Break Enable` 0, `Voc Rec Config` 1, `CVD Version` = "2.4" (bytes 50 46 52) - none changed.
- **App type cfg / UI streams**: `Audio Stream 9/12 App Type Cfg` (MultiMedia5/10 follow the call device), `TERT_MI2S_RX Audio Mixer
  MultiMedia5/10`, `SLIMBUS_7_RX Audio Mixer MultiMedia5/10`, `SLIM7_RX ADM Channels`, `AFE Input Channels`, `BT SOC status`.
- **Noise (ignore)**: `WSA_CDC_DMA_RX_0 Format`, `GSM mode Enable` (WSA macro), `Audio Stream 12 App Type Cfg`.

### 3.9 Minimal enable/disable lists per route (stock names)
Earpiece enable: `TX_CDC_DMA_TX_3 Channels=Two`; `TX DEC0 MUX=SWR_MIC`; `TX SMIC MUX0=ADC0`; `TX_AIF1_CAP Mixer DEC0=1`; `ADC1_MIXER Switch=1`;
`ADC1 Volume=10`; `TX DEC1 MUX=SWR_MIC`; `TX SMIC MUX1=ADC3`; `TX_AIF1_CAP Mixer DEC1=1`; `ADC4_MIXER Switch=1`; `ADC4 Volume=10`;
`TFA_CHIP_SELECTOR=2`; `TFA Profile=receiver`; `TERT_MI2S_RX_Voice Mixer VoiceMMode1=1`; `VoiceMMode1_Tx Mixer TX_CDC_DMA_TX_3_MMode1=1`;
open+start pcm2c then pcm2p (8 kHz mono); `Voice Tx Mute 0 -1 20`; `Voice Rx Gain <idx> -1 20`; `Voice Rx Device Mute 0 -1 20`;
(optional sidetone `IIR0 INP0 MUX=DEC0`, `IIR0 Enable Band1..5=1`).
Earpiece disable: reverse: sidetone off, both voice mixers 0, TFA back to 3/speaker, ADC mixers 0, AIF1 CAP DEC0/1 0, SMIC MUX0/1 ZERO,
DEC MUX MSM_DMIC, ADC vol 12, TX3 Channels One; close PCM 2 (stops the session).
Speaker enable: as earpiece but `TFA_CHIP_SELECTOR=3`, `TFA Profile=speaker`, `TX SMIC MUX0=ADC3`, `TX SMIC MUX1=ADC0`, `ADC1/ADC4 Volume=8`,
no sidetone. Disable: same as earpiece.
BT SCO WB enable: `BT SampleRate=KHZ_16` (RX/TX follow), `SLIM_7_RX_Voice Mixer VoiceMMode1=1`, `VoiceMMode1_Tx Mixer SLIM_7_TX_MMode1=1`
(NB headsets: `voicemmode1-call bt-sco` without the rate = KHZ_8). Disable: the two mixers 0, `BT SampleRate=KHZ_8`.
Device switch while in call: voice mixers off -> new device paths -> voice mixers on; keep PCM 2 open.

## 4. Q3: where the voice data flows (external SDX55M)

- AP side: hostless FE **VoiceMMode1 (PCM 2)** -> q6 routing into the ADSP voice processor (CVD; MVM session "VoiceMMode1" VSID 0x11C05000)
  -> vocproc on AFE **0x1004 TERT_MI2S_RX** (TFA9874s) and **0xb037 TX_CODEC_DMA_TX_3** (WCD938x ADC1/ADC4 via TX macro DEC0/DEC1, 2 ch,
  48 kHz) or **0x400e/0x400f SLIMBUS_7_RX/TX** (BT, 16 kHz). No modem PCM/MI2S/TDM/AUXPCM back end is ever started (all `__afe_port_start`
  in the capture: 0x1004, 0x1005, 0xb037, 0x400e, 0x400f). **0x1005 TERT_MI2S_TX (speaker V/I) is not started during voice.**
- ADSP <-> modem: encoded vocoder packets go through the **voice_mhi mailbox** (`qcom,voice-mhi-audio`, `memory-region = mailbox_region`
  128 KiB no-map 4 MiB aligned, `voice_mhi_voting`; MHI offload channel **80 "AUDIO_VOICE_0"** (`mhi,offload-chan`, data-type 3, ee 4,
  event ring 0) under the SDX55 MHI node; dmesg at boot: `qcom,voice-mhi-audio: assigned reserved memory node mailbox_region`).
  Offload channels are serviced by the ADSP/modem, not by the AP MHI core, so no TREs for ch 80 appear in the AP MHI log (only ch 10/11,
  20/21, 100/101, 109/110 are seen).
- **Indirect evidence in the MHI ipc log (covers kernel 1919.75-2010 = call 4 only)**: outside calls the link goes M0 -> M3
  (`mhi_runtime_suspend`) within 0.25-1 s of every wake; during call 4 it resumes at [1931.4996] (16:32:58.36 = the moment IMS reports the
  call ACTIVE/AMR) and **stays in M0 with no runtime suspend for 20 s** until **`[1951.456627] mhi_device_put dev_wake 0`** (16:33:18.32),
  which coincides with `afe_close: port_id = 0xb037` at [1951.457] - i.e. `voc_end_voice_call() -> voice_mhi_end() -> mhi_device_put()`.
  The matching `mhi_device_get_sync` in `voice_mhi_start()` is not logged by the MHI core. No voice_mhi/q6voice/cvd message was printed
  (pr_debug), `apr.log` is empty.
- Kernel sequence implied by the source for each call: `voice_apr_register` -> (cached) CVD version -> `voice_mhi_start()` (MHI device vote)
  -> create MVM ("VoiceMMode1", passive) + CVS -> `VSS_IMVM_CMD_SET_POLICY_DUAL_CONTROL` -> vocproc setup on the AFE ports -> attach ->
  start. `VSS_IPKTEXG_CMD_SET_MAILBOX_MEMORY_CONFIG` was sent once when ADSP and MHI came up (boot). The only error: `voice_send_vol_step_cmd:
  ADSP_EALREADY` (harmless; volume already at that step).
- QRTR/QMI: not in this capture. On our mainline bring-up (docs/39) the SDX55 registers ~40 QRTR services on nodes 2/3 including **VOICE**
  and **IMS**. On stock, call control is qcrild (QMI VOICE/IMSA) -> `IQcRilAudio` -> com.qti.phone `AudioController` -> HAL parameters;
  IMS signalling is in `org.codeaurora.ims` (QImsService, imsqmidaemon/imsdatadaemon/ims_rtp_daemon running). No CSVT use.

## 5. Q4: daemons and order of events
qcrild (vendor, QMI VOICE/IMSA to the modem) -> `IQcRilAudio` -> **com.qti.phone (pid 2843) `AudioController.setParameters`** ->
AudioFlinger -> **audio HAL** (`android.hardware.audio.service`, pid 1208; `voice_extn`) -> mixer + PCM 2 -> kernel msm-pcm-voice/q6voice/voice_mhi.
In parallel Telecom (1622) sets `MODE_IN_CALL` and the route (EARPIECE/SPEAKER/BLUETOOTH), AudioPolicy routes the "call output" device, and
org.codeaurora.ims (2846) / com.android.phone (2851) handle the IMS call. Timings: Telecom addCall -> setMode ~13-22 ms; IMS UNSOL DIALING
~= `call_state=2` (same ms in call 4); `call_state=2` -> first mixer write 117-201 ms -> voice routing 220-304 ms -> PCM 2 started
~290-370 ms. Mute comes from Telecom -> `adev_set_mic_mute` (single write). Device changes come from Telecom route + AudioPolicy
(`select_devices`), BT additionally from Bluetooth (`BT_SCO=on`, `bt_wbs=on`).

## 6. Q5: microphones per mode
| mode | DEC0 (primary, fluence ch 1) | DEC1 (secondary/noise ref) | ADC gain | evidence |
|---|---|---|---|---|
| earpiece (`voice-dmic-ef`, acdb 41) | `TX SMIC MUX0=ADC0` = WCD **ADC1** <- **AMIC1**, MIC BIAS1 (bottom/"main" mic) | `TX SMIC MUX1=ADC3` = WCD **ADC4** <- ADC4 MUX INP5 <- **AMIC5**, MIC BIAS3 (top/"ref" mic) | ADC1/ADC4 Volume 10 | alsa 61.418, DAPM incall |
| speaker (`voice-speaker-dmic-ef`, acdb 43) | `ADC3` = ADC4/AMIC5 (top) | `ADC0` = ADC1/AMIC1 (bottom) | 8 | alsa 103.374, 331.074 |
Both mics are always captured (TX3 2 ch) and both biases on; only the channel order and gain change. Physical top/bottom labelling comes from
the stock factory paths (`main-mic-test` = ADC0/ADC1, `ref-mic-*` = ADC3/ADC4; see audio.md), not from an acoustic test.

## 7. Q6: specification for mainline

### 7a. UCM2 "Voice Call" verb (mainline control names; items marked [NEW] do not exist in mainline today)
Mainline already has the codec names used below (`lpass-tx-macro.c`: `TX SMIC MUX0`, `TX DEC0 MUX`, `TX_AIF1_CAP Mixer DEC0`, `TX_DEC0 Volume`,
`IIR0 INP0 MUX`; `wcd938x.c`: `ADC1_MIXER Switch`, `ADC4 MUX`, `ADC1 Volume`, `HDR12 MUX`). The DT fixes from audio.md (AMIC5 -> MIC BIAS3,
micbias 2.7 V, tx-port-mapping <2 3 4 5>) are prerequisites for the second mic.
```
SectionVerb {
	EnableSequence [
		# voice session started by opening the hostless VoiceMMode1 PCM (callaudiod/ModemManager hook), not by UCM
		cset "name='Voice Tx Mute' 0 -1 20"                    # [NEW] q6voice
	]
	DisableSequence [ ]
	Value { PlaybackPCM "hw:${CardId},<VoiceMMode1>"  CapturePCM "hw:${CardId},<VoiceMMode1>" }  # [NEW] voice FE DAI
}
SectionDevice."Earpiece" {
	EnableSequence [
		cset "name='TX DEC0 MUX' SWR_MIC"
		cset "name='TX SMIC MUX0' ADC0"
		cset "name='TX_AIF1_CAP Mixer DEC0' 1"
		cset "name='ADC1_MIXER Switch' 1"
		cset "name='ADC1 Volume' 10"
		cset "name='TX DEC1 MUX' SWR_MIC"
		cset "name='TX SMIC MUX1' ADC3"
		cset "name='TX_AIF1_CAP Mixer DEC1' 1"
		cset "name='ADC4 MUX' INP5"
		cset "name='ADC4_MIXER Switch' 1"
		cset "name='ADC4 Volume' 10"
		cset "name='Top Speaker Switch' 1"          # [NEW] tfa987x per-amp enable (stock TFA_CHIP_SELECTOR=2, 0x34 only)
		cset "name='Bottom Speaker Switch' 0"       # [NEW]
		cset "name='Top Speaker Gain' <low>"        # [NEW] stock 'TFA Profile=receiver' gain; value from tfa98xx.cnt
		cset "name='TERT_MI2S_RX Voice Mixer VoiceMMode1' 1"            # [NEW] q6routing voice mixer
		cset "name='VoiceMMode1_Tx Mixer TX_CODEC_DMA_TX_3' 1"          # [NEW]
	]
	DisableSequence [
		cset "name='VoiceMMode1_Tx Mixer TX_CODEC_DMA_TX_3' 0"
		cset "name='TERT_MI2S_RX Voice Mixer VoiceMMode1' 0"
		cset "name='Top Speaker Gain' <default>"
		cset "name='Bottom Speaker Switch' 1"
		cset "name='ADC4_MIXER Switch' 0"
		cset "name='TX_AIF1_CAP Mixer DEC1' 0"
		cset "name='TX SMIC MUX1' ZERO"
		cset "name='ADC1_MIXER Switch' 0"
		cset "name='TX_AIF1_CAP Mixer DEC0' 0"
		cset "name='TX SMIC MUX0' ZERO"
		cset "name='ADC1 Volume' 12"
		cset "name='ADC4 Volume' 12"
	]
	ConflictingDevice [ "Speaker" ]
}
SectionDevice."Speaker" {
	EnableSequence [
		cset "name='TX DEC0 MUX' SWR_MIC"
		cset "name='TX SMIC MUX0' ADC3"             # top mic primary
		cset "name='TX_AIF1_CAP Mixer DEC0' 1"
		cset "name='ADC4 MUX' INP5"
		cset "name='ADC4_MIXER Switch' 1"
		cset "name='ADC4 Volume' 8"
		cset "name='TX DEC1 MUX' SWR_MIC"
		cset "name='TX SMIC MUX1' ADC0"
		cset "name='TX_AIF1_CAP Mixer DEC1' 1"
		cset "name='ADC1_MIXER Switch' 1"
		cset "name='ADC1 Volume' 8"
		# both amps, normal (speaker) gain: today's default on mainline
		cset "name='TERT_MI2S_RX Voice Mixer VoiceMMode1' 1"            # [NEW]
		cset "name='VoiceMMode1_Tx Mixer TX_CODEC_DMA_TX_3' 1"          # [NEW]
	]
	DisableSequence [ (mirror of the above, ADC volumes back to 12) ]
	ConflictingDevice [ "Earpiece" ]
}
# Headset (USB-C analog, not captured): from mixer_paths 'voicemmode1-call headset' + 'voice-headset' + 'voice-headset-mic':
#   RX_CODEC_DMA_RX_0 Voice Mixer VoiceMMode1 [NEW], VoiceMMode1_Tx Mixer TX_CODEC_DMA_TX_4 [NEW] (+ a TX4 DAI link), RX macro HPH path
#   (RX_MACRO RX0/RX1 MUX AIF1_PB, RX INT0/1_1 MIX1 INP0 RX0/RX1, HPHL/HPHR_RDAC Switch 1, RX_RX0/1 Digital Volume 81, HPHL/HPHR Volume 16,
#   stock 'RX HPH Mode CLS_H_LOHIFI'), mic TX SMIC MUX0=ADC1 + ADC2_MIXER 1 + ADC2 MUX INP2 on TX_AIF2_CAP DEC0; needs the wcd938x typec work.
```
Mute = `Voice Tx Mute 1 -1 20` / `0 -1 20` [NEW] (callaudiod mute). Volume = `Voice Rx Gain <0..8> -1 20` [NEW] (9 steps on stock).
Do not stop the voice session on a device change: mixers off -> device sequence -> mixers on (stock behaviour).
Controls not needed on mainline: TX_CDC_DMA_TX_3 Channels (fix 2 ch in the BE), App Type Cfg (ACDB), IIR sidetone (does not reach the TFA
earpiece), GSM mode Enable (WSA), WSA formats, `TFA Profile`/`TFA_CHIP_SELECTOR` (replace by per-amp switch + gain in tfa987x).

### 7b. Kernel pieces
1. **q6voice for APR CVD** (MVM/CVS/CVP): passive MVM session named "VoiceMMode1" (VSID 0x11C05000), `VSS_IMVM_CMD_SET_POLICY_DUAL_CONTROL`,
   vocproc on AFE 0x1004 (TERT_MI2S_RX) and 0xb037 (TX_CODEC_DMA_TX_3, 2 ch, 48 kHz; mono topology first, no ACDB), mute/gain commands,
   device switch (disable/enable vocproc without destroying the session). Starting point: the msm8916 out-of-tree q6voice (Gerhold), APR based.
2. **ASoC glue**: a hostless voice FE DAI "VoiceMMode1" (8/16 kHz mono, start session when both directions are prepared, as
   `msm-pcm-voice-v2.c`), q6routing voice mixers `<BE> Voice Mixer VoiceMMode1` and `VoiceMMode1_Tx Mixer <BE>` for TERT_MI2S_RX,
   TX_CODEC_DMA_TX_3 (later RX_CODEC_DMA_RX_0, TX_CODEC_DMA_TX_4, SLIMBUS_7), sm8250 machine DAI links for them, write-only voice controls.
3. **voice_mhi**: MHI client for offload channel 80 "AUDIO_VOICE_0" (add ch 80 + offload event rings to the bitra SDX55 table in
   `pci_generic.c`), `mailbox_region` reserved memory (128 KiB, no-map, 4 MiB aligned, below 4 GiB), map it for the ADSP (audio SMMU SID
   0x1801) and for the PCIe device, send `VSS_IPKTEXG_CMD_SET_MAILBOX_MEMORY_CONFIG` (0x0001333B) to MVM after ADSP and modem are up,
   hold an MHI device vote (no M3) for the whole call (stock: put exactly at call end).
4. **tfa987x**: per-amp enable and a gain/"receiver" setting so 0x34 alone can be the earpiece at low level.
5. Codec DT fixes (AMIC5/MIC BIAS3, 2.7 V biases, tx-port-mapping) from audio.md.
6. Userspace: ModemManager (QMI VOICE over QRTR) call state -> callaudiod -> UCM verb + open PCM 2 at **dialing** (ringback is in-band).
   VoLTE additionally needs IMS on the modem; the AP audio path is identical for VoLTE and CS (same VSID, SRVCC needed no reroute).
7. BT: stock carries call audio on SLIMbus SLIM_7 (16 kHz WB). Mainline has no btfm SLIMbus codec; HFP over HCI SCO would need the call
   audio to come out of the ADSP to the host (e.g. AFE proxy / in-call record+music paths), a separate project.

### 7c. Not captured / open
- No WB (AMR-WB) or EVS call, so the 16 kHz voice FE rate and any HD-voice controls are unverified; TTY, emergency call, incoming (MT) call,
  conference, call waiting, USB-C/analog headset, USB audio, in-call record/music, NB BT headset, dual-SIM (VoiceMMode2, PCM 15), VoWLAN.
- Write-only control values are inferred from the HAL source plus strace counts (not decoded): the exact `Voice Rx Gain` index used.
- The CVD command sequence and the vocoder/vocproc sample rates (pr_debug off); the mailbox traffic itself; MHI vote timing for calls 1-3
  (ipc log ring covered only call 4).
- Whether the codec IIR sidetone reaches anything on bitra (likely not); speaker-protection behaviour during speakerphone calls (V/I port
  not started in voice).
- Suggested next capture if needed: `echo 'file q6voice.c +p; file voice_mhi.c +p; file msm-pcm-voice-v2.c +p' > dynamic_debug/control`
  during one WB call and one MT call; tinymix-style decoder of ELEM_WRITE (strace `-e raw=ioctl -X verbose` + `-e write` dumps).

## Source pointers
- Capture: `scratchpad/call/{alsa.txt,logcat.txt,dmesg.txt,audio-hal.txt,incall/,ipc/mhi_0306_02.01.00.log}`; filtered HAL log
  `scratchpad/reports/hal-call.txt`.
- Paths: `scratchpad/survey/etc/mixer_paths.xml` (`voicemmode1-call*`, `voice-handset`, `voice-dmic-ef`, `voice-speaker-stereo`,
  `voice-speaker-dmic-ef`, `sidetone-handset`, `gsm-mode`).
- HAL: `hardware/qcom-caf/sm8250/audio/hal/voice.c` (`voice_start_usecase`, `pcm_config_voice_call`), `msm8974/platform.c`
  (`platform_set_voice_volume`, `platform_set_mic_mute`, ALL_SESSION_VSID 0xFFFFFFFF, ramps 20 ms).
- Kernel: `techpack/audio/asoc/msm-pcm-voice-v2.c` (controls, hw constraints, prepare -> `voc_start_voice_call`), `dsp/q6voice.c`
  (`voc_start_voice_call` -> `voice_mhi_start`), `dsp/voice_mhi.c` (ch "AUDIO_VOICE_0", 0x0001333B).
