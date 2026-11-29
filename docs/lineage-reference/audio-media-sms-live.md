# Non-call audio and SMS: live capture on the LineageOS A16 debug build (2026-11-28)

Method: scripted run with notifications; ALSA PCM states and hw_params, ASoC DAPM, the audio HAL log (logcat) and a trace of the telephony stack while the owner played music, a video, recorded voice and video. Raw logs stay on the workstation. Stock stack; nothing tested on mainline. The SMS half of the run is incomplete (see below).

## Audio (speaker playback, recording)
| scenario | audio HAL use case | snd device | PCM (card 0) | format |
|---|---|---|---|---|
| music / video / ringtone-style sounds, normal | `low-latency-playback` | `speaker` (id 2) + `vi-feedback` (id 217) | `pcm9p` = **MultiMedia5** playback | S16, 2 ch, 48 kHz |
| long music / video, battery-friendly | `deep-buffer-playback` | same | `pcm0p` = **MultiMedia1** playback, period 1920, buffer 3840 | S16, 2 ch, 48 kHz |
| speaker protection feedback, every speaker playback | (HAL internal) | `vi-feedback` | `pcm32c` = **Tertiary MI2S_TX Hostless Capture** | 8 kHz in the ACDB for the VI path (ACDB id 102) |
| voice recorder, video recording | `audio-record` | `handset-stereo-dmic-ef` (id 215): the two digital microphones, stereo | `pcm0c` = **MultiMedia1** capture | S16, 2 ch, 44.1 kHz, period 888, buffer 1776 |

- The speaker amplifiers (2 x TFA9874, chips 0x34 and 0x35) sit on the **Tertiary MI2S** interface: AFE port 0x1004 for playback and 0x1005 for the V/I-sense capture. Every speaker stream also starts the V/I capture; the HAL sends the per-unit TFA calibration values to the DSP at the start of each playback (`tfa98xx_adsp_send_calib_values`, one value per chip). Those calibration values are per unit: read them from the unit, never commit them.
- The speaker snd-device ACDB id is 15, app type 69937 (0x11131) at 48 kHz.
- Streams start and stop with every sound (standby after a few seconds of silence), which is the pattern to copy for power: no stream, no clocks.
- Recording uses both DMICs together as one stereo capture; the earlier finding (docs/40 `audio.md`) that mainline's second channel is silent therefore means the second DMIC path is not routed on mainline, not that the second microphone is absent.
- No earpiece, headset or Bluetooth stream was exercised in this run (the owner has no Bluetooth earbuds; USB-C audio is postponed).
- The front-camera video clip left no extra audio use case in the log: it used the same `audio-record` path.

## SMS
- SMS on this build goes **over IMS** (`SMS: true` in the MmTel capabilities, `ImsSmsDispatcher` available): the Android messaging service calls `QImsService` → `IImsRadio` `REQUEST_SEND_IMS_SMS` with a 3GPP PDU, not the classic QMI WMS path. The SMSC number is read with `GET_SMSC_ADDRESS` first.
- The one SMS the owner sent (to the phone's own number) **failed**: the IMS radio answered `mSendSmsResult = 2`, reason 16, which Android reports as `RESULT_MODEM_ERROR` (RAT LTE), and the messaging app set it to manual retry. No successful send and no received SMS were captured. The likely cause is sending to the own number or the IMS registration state on a SIM without a data pack; it is not determined.
- The QMI/IMS-daemon traces of this run are empty: stale `strace` processes from earlier captures were still attached to the telephony daemons, so the new attach failed. A rerun needs those killed first.
- Consequence for mainline: if the carrier delivers SMS only over IMS, ModemManager's QMI/MBIM path alone will not send or receive SMS; an IMS client (VoLTE stack) would be needed. Whether this carrier also supports SMS over the circuit-switched or SGs path is still to be shown by a successful capture (the CS domain was registered HOME in the same log).

## Still to capture
SMS send and receive that actually succeeds (to another number, with the stale tracers removed), then decode the QMI/IMS exchange.


## SMS, second capture (2026-11-29, SIM with an active plan, Airtel LTE)
Replaces the failed self-send above. Setup: stale `strace` instances killed by PID first; then two SMS sent to another number and two received from another phone. Registered `airtel` LTE, voice and data IN_SERVICE, IMS registered (`ImsSmsDispatcher isAvailable: up=true, reg=true, cap=true`, IMS registration technology LTE).

| step | result |
|---|---|
| send 1 (short) | `REQUEST_SEND_IMS_SMS` -> `mSendSmsResult = 1` (OK), `mNetworkErrorCode = -1`, answer after 2.6 s; Messaging app `SUCCEEDED` |
| send 2 (about 160 chars, still one part) | same, answer after 1.5 s |
| receive 1 and 2 | `UNSOL_INCOMING_IMS_SMS` -> `onSmsReceived format=3gpp` -> `injectSmsPdu` -> `GsmInboundSmsHandler` -> app; `REQUEST_ACK_IMS_SMS` sent 18 ms after the indication |
| SMS database | 2 sent rows (type 2) and 2 received rows (type 1) in the window |

Flow: Messaging app -> `SmsController.sendTextForSubscriber` -> `RILJ GET_SMSC_ADDRESS` (SIM value) -> `ImsSmsDispatcher.sendSms` (3GPP PDU, `Is Over Ims = true`, sms_tech 3) -> `QImsService ImsSmsImpl` -> `IImsRadio` (`vendor.qti.hardware.radio.ims@1.x`, hosted by `qcrild`, one instance per slot: `imsradio0` pid 1826, `imsradio1` pid 1862) -> QMI over QRTR to the modem (node 3, ports 0x3f/0x4b/...). The SMS goes over **IMS only**; the legacy path (`SEND_SMS` over CS or `qmi_wms`) was not used on this network.

What this means for mainline:
- ModemManager's SMS support is QMI WMS/CS or 3GPP SMS over a registered IMS stack the **modem** runs. On this phone the IMS client (Android `QImsService` + `qcrild` IImsRadio + `imsqmidaemon`/`imsdatadaemon`) configures the modem's IMS stack over QMI (IMS settings, IMS PDN) before any SMS goes out. Without that client the modem's IMS stack is not up, so mainline will only get SMS if (a) the network still offers SMS over SGs/CS fallback, or (b) we reproduce that QMI IMS setup. That has to be decided from a trace of the setup (below).
- Delivery of the PDU is simple once IMS is registered: the send is one `REQUEST_SEND_IMS_SMS` carrying the 3GPP PDU and the answer is a result struct; receive is an unsolicited indication with the PDU and an ACK.

Not decoded (capture gap): the QMI payloads. `strace -p <pid>` attached only to qcrild's first threads (88 threads, `-f` does not add existing siblings), so only 39 QRTR syscalls were recorded; the kernel has no `qrtr` trace event; the MHI IPC log holds ring addresses only. To decode: rerun with one `-p` per thread id (`/proc/PID/task/*`) on `qcrild`, `imsqmidaemon`, `imsdatadaemon` and also trace the IMS registration at boot or after toggling airplane mode (that is where the IMS settings/PDN QMI calls happen).
