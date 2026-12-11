# Jait for Home Assistant

<img src="custom_components/jait/brand/icon.png" alt="Jait" width="96" align="right">

Everything here serves one path: **you talk to a speaker, Jait answers and controls the house.**

There is **no Assist conversation agent and no voice pipeline** in this integration. Jait's live-call
session does the listening, the thinking and the acting, and it calls Home Assistant's own services
directly. Home Assistant stays the executor, not the router.

```
"Computer, Licht aus und Türe zu"
   │
   ▼
ThirdReality speaker ── satellite client ──▶ Jait gateway ── live session (OpenAI Realtime)
                                                  │
                                                  └──▶ homeassistant_assist ──▶ Home Assistant
```

## What you get

- `jait.ask` — send a prompt and get the answer as service response data (announcements, TTS,
  notifications, template sensors).
- `jait.new_session` — create a Jait thread and get its id.
- A config flow with re-authentication and options, plus redacted diagnostics.

## What it deliberately does not do

- **No `conversation.jait` entity.** Jait is not selectable as an Assist agent, so no pipeline can route
  to it by accident.
- **No speech-to-text or text-to-speech entities.** Audio never passes through Home Assistant.
- **No wake word in Home Assistant.** Waking happens on the speaker itself (openWakeWord,
  `okay_computer`), before any audio is sent.

If you want Jait inside Assist pipelines, that is a different design with real trade-offs (STT quality,
pipeline latency, approval handling). This repo intentionally is not it.

## Requirements

- Home Assistant **2024.12** or newer.
- A reachable Jait gateway (default `http://192.168.178.60:8000`) with a user account.
- A default provider/model configured **in Jait** — the integration does not choose a model.
- For voice control of the house: `HA_URL` and `HA_TOKEN` set in Jait's settings so its
  `homeassistant_*` tools can reach your instance.
- Jait's chat API (`POST /api/chat`) reachable from Home Assistant for the `jait.ask` service. It is an
  internal API and can change between Jait versions; this integration targets the streaming
  `/api/chat` contract.

## Installation

### HACS

1. HACS → Integrations → ⋮ → **Custom repositories**.
2. Add `https://github.com/Widev-e-U/jait-home-assistant`, category **Integration**.
3. Install **Jait**, then restart Home Assistant.

### Manual

Copy `custom_components/jait` into your Home Assistant `config/custom_components/` directory and
restart.

## Configuration

Settings → Devices & services → **Add integration** → **Jait**.

| Field | Meaning |
| --- | --- |
| Gateway URL | Base URL including scheme and port, e.g. `http://192.168.178.60:8000` |
| Username / Password | A Jait account. Credentials are stored in the config entry and refreshed on 401 |
| Verify SSL | Turn off only for a self-signed certificate on your own network |

Then open the integration's **Configure** dialog:

| Option | Default | Meaning |
| --- | --- | --- |
| Chat mode | `agent` | `agent` can use tools, `ask` only answers, `plan` drafts a plan |
| Answer timeout | `60` s | How long Home Assistant waits for a service answer |

## Voice control

The speaker runs the satellite client in [`satellite/`](satellite/README.md). It listens for
**"Computer"**, opens a live call to Jait, and streams microphone audio both ways as PCM16 24 kHz. Jait's
session already owns the Home Assistant tools:

| Tool | Purpose |
| --- | --- |
| `homeassistant_assist` | Natural-language request, e.g. "Licht aus" |
| `homeassistant_states` | Read entity states |
| `homeassistant_services` | List available services |
| `homeassistant_call_service` | Call a specific service with data |

Set `HA_URL` and `HA_TOKEN` under Jait → Settings → API keys. Ask for a light change in a live call and
the satellite log shows the matching `tool` line.

Wake word models on the device (`okay_computer` is the one matching "Computer") live in the satellite's
openWakeWord set. A literal "Hey Jait" needs a custom model pair, `hey_jait.tflite` and `hey_jait.json`,
in the device's `wakewords/custom/` directory; no published model exists, so it has to be trained and
checked for false accepts first.

## Services

### `jait.ask`

```yaml
script:
  ask_jait_out_loud:
    fields:
      question:
        selector:
          text:
    sequence:
      - action: jait.ask
        data:
          message: "{{ question }}"
          mode: ask
        response_variable: jait_answer
      - action: assist_satellite.announce
        target:
          entity_id: assist_satellite.kitchen
        data:
          message: "{{ jait_answer.response }}"
```

Response data: `response` (the answer text), `session_id` (thread used, created if omitted),
`needs_approval` (true when Jait is waiting for a tool approval).

Pass an existing `session_id` to continue a conversation. When a stored thread no longer exists, the
integration creates a fresh one and retries once.

### `jait.new_session`

```yaml
- action: jait.new_session
  data:
    name: Evening check
  response_variable: thread
- action: jait.ask
  data:
    message: "Anything on the calendar tomorrow?"
    session_id: "{{ thread.session_id }}"
```

## How `jait.ask` works

1. The service posts to `POST /api/chat` and reads Jait's server-sent events until `done`.
2. The answer is returned as response data — Home Assistant does not speak it by itself.
3. Calls are serialised per config entry: if a second question arrives while Jait is answering, the
   caller gets a short "still working" response instead of two interleaved streams.

## Deliberate limits

- **No streaming to TTS.** A service answer is complete when it returns. Talking to a speaker is the
  satellite's job, and it streams audio natively.
- **No approval bypass.** If Jait asks for approval before running a tool, the service reports
  `needs_approval` instead of hanging.
- **Threads are in-memory.** Restarting Home Assistant starts new Jait threads. Existing threads in Jait
  are untouched and can be reused by passing `session_id`.
- **The password is stored in Home Assistant's config entry.** Prefer HTTPS or a trusted LAN, and use a
  dedicated Jait account if your gateway supports several users.

## Troubleshooting

| Symptom | Likely cause |
| --- | --- |
| `jait.ask` says it cannot reach Jait | Wrong URL/port, Jait down, or a firewall between Home Assistant and the gateway |
| "Jait rejected the stored credentials" | Password changed; Home Assistant should prompt to re-authenticate |
| Voice answer says it cannot control devices | `HA_URL`/`HA_TOKEN` missing or wrong in Jait's settings |
| `conversation.jait` is gone | Intended. The entity was removed; use the satellite or `jait.ask` |
| Answers take too long | Raise **Answer timeout**; agent mode with tools is slower than `ask` |

Diagnostics redact the password and show the URL, username, and options only.

## Development

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements_test.txt
.venv/bin/python -m pytest
.venv/bin/ruff check .
.venv/bin/ruff format --check .
```

The SSE helpers, the API client and the satellite client are pure Python and are tested without a Home
Assistant install — the satellite tests include a stdlib WebSocket gateway, so the live-call protocol is
covered in CI. The config flow is exercised against a real Home Assistant instance in manual testing; CI
runs `hassfest` and the HACS validation action.

## License

MIT — see [LICENSE](LICENSE).
