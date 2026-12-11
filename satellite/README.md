# Jait voice satellite

Say **"Computer …"** and the room speaker opens a Jait live call (OpenAI Realtime audio,
`gpt-realtime-2.1-mini`). Jait already exposes Home Assistant tools inside that session —
`homeassistant_assist`, `homeassistant_states`, `homeassistant_services`,
`homeassistant_call_service` — so *"Computer, Licht aus und Türe zu"* is executed by the
gateway in the same turn, without Home Assistant's own pipeline being involved.

```
mic ─▶ wake word ─▶ WS /ws/voice-assistant ─▶ Jait live session ─▶ OpenAI Realtime
                        ▲                          │
                        └──── PCM16 24 kHz ◀───────┴──▶ homeassistant_assist ─▶ HA
```

## Requirements

* Python 3.11+ on the device that owns the microphone
* `pip install -r satellite/requirements.txt`
  (`sounddevice` needs the PortAudio system library, `openwakeword` runs on ONNX Runtime)
* A reachable Jait gateway and a user account with a configured OpenAI key

## Find the box on the network

A speaker that has never been on your network announces nothing, so plug it in first,
give it a minute, then look for it:

```bash
pip install zeroconf               # only used for the mDNS pass
python3 satellite/discover.py      # mDNS plus a TCP sweep of this host's /24
```

The script prints mDNS service records and every host that answers on
22/80/443/6053/3232/8080, with the HTTP title of port 80 as a hint. An ESPHome
satellite appears as `*._esphomelib._tcp`; the Buildroot dev kit shows an open SSH
port instead. Use `--subnet 192.168.x.0/24` when the speaker lives somewhere else.

## Run it

```bash
export JAIT_URL=http://192.168.178.60:8000
export JAIT_USER=jakob
export JAIT_PASSWORD=...

python3 satellite/jait_satellite.py --list-devices          # find mic/speaker indexes
python3 satellite/jait_satellite.py --input-device 2 --output-device 3
```

Useful flags:

| Flag | Purpose |
| --- | --- |
| `--wake-model` | openWakeWord model name or `.onnx` path (default `okay_computer`) |
| `--no-wake` | skip the wake word, first sound starts the call |
| `--barge-in` | keep the mic open while Jait speaks (needs good echo cancellation) |
| `--no-chime` | silence the confirmation beep |
| `--idle-timeout` | seconds of silence before the session closes (default 25) |
| `--wav in.wav --wav-out out.wav` | replay a file instead of using a microphone |

Without a token: `JAIT_TOKEN` skips the login round trip.

## Testing without a microphone

```bash
python3 satellite/jait_satellite.py --wav sample.wav --wav-out reply.wav --verbose
```

The WAV must be mono 16-bit; it is resampled to 24 kHz and streamed in 100 ms frames,
exactly like live audio. `reply.wav` contains whatever Jait answered.

Unit and protocol tests (including a stdlib-only fake gateway) run with the repo suite:

```bash
python3 -m pytest tests/test_satellite.py -q
```

## Home Assistant settings

The gateway needs these before voice can touch the house:

* `HA_URL` — e.g. `http://192.168.178.53:8123`
* `HA_TOKEN` — a long-lived access token from the HA profile page

Set them in the Jait web UI under Settings → API keys. Verify by asking in a live call:
*"Schalte das Licht im Wohnzimmer ein."* The log should show a
`tool homeassistant_assist → …` line from the satellite.

## Notes for the ThirdReality dev kit

The dev kit is a Buildroot image: there is no `pip` and no PortAudio by default. Two options:

1. **Flash a normal Linux image** (Raspberry Pi OS / Armbian class) and run this script as a
   `systemd` service — simplest and most maintainable.
2. **Keep the vendor image** and cross-compile a static bundle: Python 3.11, PortAudio,
   `sounddevice`, `numpy`, `openwakeword` + ONNX Runtime, `websockets`. Larger effort, but
   no image flashing.

Either way the audio device names differ from a desktop — run `--list-devices` on the box and
pin `--input-device` / `--output-device` in the unit file.

Example `systemd` unit:

```ini
[Unit]
Description=Jait voice satellite
After=network-online.target sound.target

[Service]
Environment=JAIT_URL=http://192.168.178.60:8000
Environment=JAIT_USER=jakob
Environment=JAIT_PASSWORD=change-me
ExecStart=/usr/bin/python3 /opt/jait-satellite/jait_satellite.py --input-device 1 --output-device 0
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
```

Wake-word model: `okay_computer` is the model that listens for the word "computer". Copy
`okay_computer.onnx` to the device and pass its path to `--wake-model` if the preinstalled
openWakeWord set does not include it.

## Half duplex by default

Echo from the speaker into the microphone makes the Realtime model interrupt itself. The
client therefore stops sending microphone audio while Jait is speaking unless you pass
`--barge-in`. Enable it only on hardware with real acoustic echo cancellation.
