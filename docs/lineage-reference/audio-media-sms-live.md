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
