# Jait for Home Assistant

<img src="custom_components/jait/brand/icon.png" alt="Jait" width="96" align="right">

Use Jait as a conversation agent in Home Assistant Assist, and as a service you can call from
automations.

**Quick start:** HACS → custom repository → add this repo → install **Jait** → restart → Settings →
Devices & services → **Add integration** → **Jait** → enter URL, user, password → pick *Jait* as the
conversation agent in your voice pipeline.

Home Assistant keeps doing what it is good at — fast local intents, device control, timers — and hands
the open-ended questions to Jait when those intents do not match. Your house does not depend on the Jait
gateway being up: if Jait is unreachable, Assist says so and normal local intents keep working.

## What you get

- A **conversation agent** (`conversation.jait`) that you can pick per Assist pipeline, so one satellite
  can use Jait while the rest stay fully local.
- `jait.ask` — send a prompt, get the answer back as service response data (for announcements, TTS,
  notifications, template sensors).
- `jait.new_session` — create a Jait thread and get its id.
- **Per-satellite threads**, so the kitchen and the office do not share context (optional).
- **Spoken-length answers**: Markdown is stripped and long answers are cut at a sentence boundary.
- Config flow with re-authentication and options, plus redacted diagnostics.

## Requirements

- Home Assistant **2024.12** or newer.
- A reachable Jait gateway (default `http://192.168.178.60:8000`) with a user account.
- A default provider/model configured **in Jait**. The integration does not choose a model; Jait uses
  whatever its own settings say.
- Jait's chat API (`POST /api/chat`) must be reachable from Home Assistant. It is an internal API and can
  change between Jait versions; this integration targets the streaming `/api/chat` contract.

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

Then open the integration's **Configure** dialog for the options:

| Option | Default | Meaning |
| --- | --- | --- |
| Chat mode | `agent` | `agent` can use tools, `ask` only answers, `plan` drafts a plan |
| Answer timeout | `60` s | How long Assist waits before giving up |
| Maximum spoken characters | `900` | Long answers are shortened; `0` speaks everything |
| One thread per satellite | on | Off shares a single Jait thread between all satellites |
| Thread name prefix | `Home Assistant` | Prefix for the Jait thread names this integration creates |

Now pick the agent in your pipeline: Settings → Voice assistants → your pipeline → **Conversation agent**
→ **Jait**. Keep the pipeline's **Speech-to-text** and **Text-to-speech** as they are; only the
conversation step changes.

## Wake words

This integration has no wake word. Waking happens on the satellite, before any audio reaches Jait, and
Jait's own wake word in the web app is a transcript matcher rather than an audio model, so it cannot run
on a speaker.

Satellites that speak Home Assistant's voice-satellite protocol (ESPHome devices and Linux Voice
Assistant builds such as the ThirdReality speaker) report their own wake-word models to Home Assistant.
Open the device page and pick one; Home Assistant sends the choice to the device:

| Pick | Model | Notes |
| --- | --- | --- |
| `okay computer` | `okay_computer` | Already on the device, matches Jait's "Computer" phrase |
| `hey jarvis` | `hey_jarvis` | Already on the device, matches Jait's "Jarvis" phrase |
| `okay nabu`, `hey home assistant`, `hey mycroft`, `hey luna`, `alexa`, `choo choo homie` | built in | Any is fine; the wake word is unrelated to the agent |

A literal "Hey Jait" needs an openWakeWord model pair, `hey_jait.tflite` and `hey_jait.json`, placed in
the device's `wakewords/custom/` directory followed by a device restart. It then shows up in the same
picker. No published `hey_jait` model exists, so it has to be trained and checked for false accepts
first.

Either way the satellite only streams audio after it wakes, so Jait normally receives just your command.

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

## How a turn works

1. The satellite detects its wake word locally and records your sentence.
2. Home Assistant's speech-to-text turns it into text.
3. The pipeline tries local intents first. Whatever is left reaches this integration.
4. The integration posts to `POST /api/chat` and reads Jait's server-sent events until `done`.
5. Markdown is stripped, the answer is shortened if needed, and returned as speech for TTS.

The integration serialises turns per agent instance: if a second question arrives while Jait is still
answering, Assist gets a short "still working" reply instead of two interleaved streams.

## Deliberate limits

- **No token streaming to TTS.** The answer is spoken once it is complete. Sentence-by-sentence speech
  would need pipeline changes on the Home Assistant side.
- **No approval bypass.** If Jait asks for approval before running a tool, the agent says so instead of
  waiting forever. Use `ask` mode for voice, or enable auto-approval for the tools you trust in Jait.
- **No device control through this integration.** Jait can only touch your home through its own tools,
  and only if you expose them. Home Assistant's local intents remain the fast path.
- **Threads are in-memory.** Restarting Home Assistant starts new Jait threads. Existing threads in Jait
  are untouched and can be reused by passing `session_id`.
- **The password is stored in Home Assistant's config entry.** Prefer HTTPS or a trusted LAN, and use a
  dedicated Jait account if your gateway supports several users.

## Troubleshooting

| Symptom | Likely cause |
| --- | --- |
| "I can't reach Jait right now" | Wrong URL/port, Jait down, or a firewall between Home Assistant and the gateway |
| "I can't log in to Jait" | Password changed; Home Assistant should prompt to re-authenticate |
| "Jait is waiting for my approval" | The agent tried a tool that needs approval. Switch the pipeline to `ask` mode |
| Answers are cut off | Raise **Maximum spoken characters** or set it to `0` |
| Answers take too long | Raise **Answer timeout**; agent mode with tools is slower than `ask` |
| Nothing uses the agent | The pipeline still points at Home Assistant's built-in agent |

Diagnostics redact the password and show the URL, username, and options only.

## Development

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements_test.txt
.venv/bin/python -m pytest
.venv/bin/ruff check .
.venv/bin/ruff format --check .
```

The SSE and speech helpers are pure Python and are tested without a Home Assistant install. The entity
and config flow are exercised against a real Home Assistant instance in manual testing; CI runs
`hassfest` and the HACS validation action.

## License

MIT — see [LICENSE](LICENSE).
