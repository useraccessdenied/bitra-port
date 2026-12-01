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


## SMS and IMS, third capture: QMI decoded (2026-11-29, all threads traced)
Runs: `trc.sh air` (airplane mode on, 8 s, off; 50 s window) and `trc.sh sms` (one send, one receive; 50 s). `strace -f` with one `-p` per thread id (qcrild 88 + 74 threads, imsdatadaemon 15, qti 3, imsqmidaemon 2; all attached). Decoded with `tools/qrtr-strace-decode.py` (QRTR address and QMI header from the syscalls). QRTR node 3 is the SDX55M.

**The SMS is plain QMI WMS (service 5, port 0x45); "over IMS" is just a flag.** The modem runs the IMS stack; the AP only hands it a PDU.
| step | QMI message | content |
|---|---|---|
| send | WMS `GET_SMSC_ADDRESS` (0x0034) | response TLV 0x01: `"145\r+<smsc>"` |
| send | WMS `RAW_SEND` (0x0020), request | TLV 0x01 = format 6 (3GPP) + length + SMS-SUBMIT PDU with SMSC prefix; **TLV 0x13 = 1 ("SMS on IMS")** |
| send | `RAW_SEND` response (1.5-2.6 s later) | TLV 0x02 result = 0, TLV 0x01 = message id (Android's `mMessageRef`) |
| receive | WMS event report indication (0x0001) | **TLV 0x11 = MT message**: transaction id u32 + format 6 + length + SMS-DELIVER PDU; TLV 0x19 present |
| receive | WMS `SEND_ACK` (0x0037), request | TLV 0x01 {transaction id u32, 1, 1}; **TLV 0x12 = 1 (SMS on IMS)**; ack is 40 ms after the indication |

Mainline relevance: libqmi has `Raw Send` and the event report, so the data path needs no IMS client on the AP. Check that ModemManager (a) sets the "SMS on IMS" TLV 0x13 on send, (b) puts TLV 0x12 on the ACK, (c) registers for WMS event reports and the "IMS" route. If MM does neither, a small patch or a direct libqmi sender is enough. Not tested on mainline.

**What the modem needs from the AP so that IMS is registered** (`air` run, after airplane off at t=13 s):
1. Network registration (NAS, port 0x3a) comes back, about 8 s after airplane off.
2. The **modem asks the AP for the IMS data connection**: `imsdatadaemon` hosts a QMI server on the AP, answering the modem's client (correction 2026-12-01, ims-pdn-rs: 0x44 is the **modem's** client port on node 3, not the AP's port; the AP service ID is still unknown): request 0x21 (bind/enable), then request 0x20 with TLV 0x01 containing APN `ims` (length-prefixed), profile id 0x64 (100), ip family and so on. This is not a standard modem-hosted service; the AP provides it.
3. `imsdatadaemon` sets up QoS (service 4, port 0x40, requests 0x2b and 0x2d) and WDS (service 1, port 0x3f): `0xa2`, `0xaf` (indication registration), `0x4d`, then **WDS `START_NETWORK` (0x20) with TLV 0x14 = APN `ims`, TLV 0x19 = 6 (IPv4v6 family pref), TLV 0x31 = 2, TLV 0x35 = 1**; then `GET_CURRENT_SETTINGS` (0x2d) gives the IPv6 address.
4. It reports to the modem with indication 0x20 on its own port 0x44, TLV 0x11 = the IP string (the address is per-session; not recorded here), TLV 0x10 = 0x64 (profile id), TLV 0x12 = 1.
5. In parallel the Android data stack (`DPM-0`/`DNC-0` logs) sets up the IMS APN network (profile `IMS`, APN `ims`, IPv4v6) and the default internet APN with `qcrild` doing `START_NETWORK` (0x20) on the same WDS port.
6. The whole airplane toggle to IMS data call took 8 s; SMS works once that is up.

So for mainline SMS over IMS on Airtel there are two routes: (A) ModemManager sets up the `ims` APN bearer itself and sends WMS RAW_SEND with the IMS flag, if the modem's IMS stack registers without the AP-side `imsdatadaemon` service on port 0x44 (untested, the modem asked for it, so probably not); or (B) write a small daemon that hosts that QMI service (messages 0x21 and 0x20/0x20-ind above) and does the WDS `ims` bearer. The request/response layouts are in the capture (`/tmp` scratchpad, raw data not committed). The IMS service ID of the port-0x44 server was registered before the capture window; read it with `qrtr-lookup` on stock or from a strace that starts before `imsdatadaemon`.

Other observed in the capture: other QMI ports on node 3 are NAS (0x3a: 0x43 signal info, 0x44, 0x4d, 0x6c...), WDS (0x3f), QOS (0x40), WMS (0x45), VOICE (0x48/0x49), and two services on nodes 7 and 9 (0x3a inst 1 and 0x38 inst 1) that appear after each airplane toggle. A WMS send at t=20 s and a receive at t=38 s in the `air` run were not triggered by the script: the Messaging app retried or a delayed incoming message arrived.
