#!/usr/bin/env python3
"""Jait voice satellite.

Listens for a wake word, opens a Jait live-call session, and streams audio both ways.
Jait's live session already exposes Home Assistant tools, so "Computer, Licht aus" ends up
calling ``homeassistant.assist`` inside the running session.

Protocol (see packages/shared/src/types/voice-assistant.ts in the Jait repo):
  client → gateway: audio (base64 PCM16 24 kHz mono), initial_text, commit, interrupt, stop
  gateway → client: session.started, audio, audio.done, audio.interrupt, transcript,
                    tool_call, status, error

Examples:
  python3 jait_satellite.py --list-devices
  python3 jait_satellite.py --wake-model okay_computer
  python3 jait_satellite.py --wav sample.wav --wav-out reply.wav   # no microphone needed
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import logging
import math
import os
import queue
import sys
import urllib.error
import urllib.parse
import urllib.request
from array import array
from dataclasses import dataclass, field
from pathlib import Path

LOG = logging.getLogger("jait-satellite")

MIC_RATE = 16_000
LIVE_RATE = 24_000
CHUNK_MS = 100
MIC_CHUNK = MIC_RATE * CHUNK_MS // 1000  # 1600 samples
LIVE_CHUNK = LIVE_RATE * CHUNK_MS // 1000  # 2400 samples

DEFAULT_URL = "http://192.168.178.60:8000"
DEFAULT_WAKE_MODEL = "okay_computer"


# ── audio helpers ────────────────────────────────────────────────


def resample_pcm16(data: bytes, src_rate: int = MIC_RATE, dst_rate: int = LIVE_RATE) -> bytes:
    """Linear-interpolate mono PCM16 between sample rates."""
    if src_rate == dst_rate:
        return data
    src = array("h")
    src.frombytes(data[: len(data) - (len(data) % 2)])
    if not src:
        return b""
    n_out = len(src) * dst_rate // src_rate
    out = array("h", bytes(2 * n_out))
    step = src_rate / dst_rate
    last = len(src) - 1
    for i in range(n_out):
        pos = i * step
        i0 = int(pos)
        frac = pos - i0
        s0 = src[i0] if i0 <= last else src[last]
        s1 = src[i0 + 1] if i0 + 1 <= last else s0
        out[i] = int(s0 + (s1 - s0) * frac)
    return out.tobytes()


def decode_audio(message: dict) -> bytes:
    """Decode a base64 PCM16 payload from the gateway."""
    return base64.b64decode(message.get("data") or "")


def audio_message(pcm16: bytes) -> str:
    """Build an outgoing audio frame."""
    return json.dumps({"type": "audio", "data": base64.b64encode(pcm16).decode("ascii")})


def chime_pcm16(rate: int = LIVE_RATE, ms: int = 120, freq: float = 880.0) -> bytes:
    """Short sine beep so the user hears that the wake word fired."""
    n = rate * ms // 1000
    fade = max(1, n // 8)
    out = array("h", bytes(2 * n))
    for i in range(n):
        env = min(1.0, i / fade, (n - i) / fade)
        out[i] = int(0.18 * 32767 * env * math.sin(2 * math.pi * freq * i / rate))
    return out.tobytes()


@dataclass
class PlaybackBuffer:
    """Thread-safe queue of assistant audio waiting to reach the speaker."""

    frames: queue.Queue[bytes] = field(default_factory=queue.Queue)
    pending: bytearray = field(default_factory=bytearray)
    speaking: bool = True

    def push(self, pcm16: bytes) -> None:
        if pcm16:
            self.frames.put(pcm16)

    def pull(self, max_bytes: int) -> bytes:
        while len(self.pending) < max_bytes:
            try:
                self.pending.extend(self.frames.get_nowait())
            except queue.Empty:
                break
        chunk = bytes(self.pending[:max_bytes])
        del self.pending[: len(chunk)]
        return chunk

    def done(self) -> None:
        self.speaking = False

    def interrupt(self) -> None:
        self.speaking = False
        self.pending.clear()
        while True:
            try:
                self.frames.get_nowait()
            except queue.Empty:
                break

    def idle(self) -> bool:
        return self.frames.empty()


# ── configuration ────────────────────────────────────────────────


@dataclass
class Config:
    url: str = DEFAULT_URL
    username: str = ""
    password: str = ""
    token: str = ""
    wake_model: str = DEFAULT_WAKE_MODEL
    input_device: str | int | None = None
    output_device: str | int | None = None
    barge_in: bool = False
    chime: bool = True
    idle_timeout: float = 25.0
    max_session: float = 180.0
    wav: Path | None = None
    wav_out: Path | None = None
    initial_text: str = ""


def config_from_env() -> Config:
    cfg = Config()
    cfg.url = os.environ.get("JAIT_URL", cfg.url)
    cfg.username = os.environ.get("JAIT_USER", cfg.username)
    cfg.password = os.environ.get("JAIT_PASSWORD", cfg.password)
    cfg.token = os.environ.get("JAIT_TOKEN", cfg.token)
    cfg.wake_model = os.environ.get("JAIT_WAKE_MODEL", cfg.wake_model)
    if os.environ.get("JAIT_INPUT_DEVICE"):
        cfg.input_device = os.environ["JAIT_INPUT_DEVICE"]
    if os.environ.get("JAIT_OUTPUT_DEVICE"):
        cfg.output_device = os.environ["JAIT_OUTPUT_DEVICE"]
    return cfg


# ── authentication ───────────────────────────────────────────────


def login(url: str, username: str, password: str, timeout: float = 15.0) -> str:
    """Exchange credentials for a Jait access token."""
    body = json.dumps({"username": username, "password": password}).encode()
    request = urllib.request.Request(
        f"{url.rstrip('/')}/api/auth/login",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:200]
        raise SystemExit(f"Jait rejected the login ({exc.code}): {detail}") from exc
    except urllib.error.URLError as exc:
        raise SystemExit(f"Jait at {url} is unreachable: {exc.reason}") from exc
    token = payload.get("access_token") or payload.get("accessToken") or payload.get("token")
    if not token:
        raise SystemExit("Jait login succeeded but returned no access token")
    return token


def resolve_token(cfg: Config) -> str:
    if cfg.token:
        return cfg.token
    if cfg.username and cfg.password:
        return login(cfg.url, cfg.username, cfg.password)
    raise SystemExit(
        "Set JAIT_TOKEN, or JAIT_USER and JAIT_PASSWORD, to connect to the Jait gateway"
    )


def socket_url(cfg: Config, token: str) -> str:
    base = cfg.url.rstrip("/")
    if base.startswith("https://"):
        base = "wss://" + base[len("https://") :]
    elif base.startswith("http://"):
        base = "ws://" + base[len("http://") :]
    return f"{base}/ws/voice-assistant?token={urllib.parse.quote(token)}"


# ── live session ────────────────────────────────────────────────


class LiveSession:
    """One Jait live call: pumps microphone audio out, assistant audio back."""

    def __init__(self, cfg: Config, token: str, playback: PlaybackBuffer) -> None:
        self.cfg = cfg
        self.token = token
        self.playback = playback
        self.outgoing: asyncio.Queue[bytes | None] = asyncio.Queue(maxsize=64)
        self.captured = bytearray()
        self.last_activity = 0.0
        self.started = 0.0
        self.hangup = asyncio.Event()
        self.mic_muted = False

    # -- protocol -------------------------------------------------

    def on_message(self, raw: str) -> None:
        try:
            message = json.loads(raw)
        except json.JSONDecodeError:
            LOG.warning("ignoring malformed frame: %s", raw[:120])
            return
        kind = message.get("type")
        loop_time = asyncio.get_running_loop().time()
        if kind == "audio":
            self.last_activity = loop_time
            pcm = decode_audio(message)
            self.captured.extend(pcm)
            self.playback.push(pcm)
        elif kind == "audio.done":
            self.last_activity = loop_time
            self.playback.done()
        elif kind == "audio.interrupt":
            self.playback.interrupt()
        elif kind == "transcript":
            self.last_activity = loop_time
            role = message.get("role")
            text = (message.get("text") or "").strip()
            if text and (message.get("final") or role == "user"):
                LOG.info("%s: %s", "you" if role == "user" else "jait", text)
        elif kind == "tool_call":
            name = message.get("name")
            status = message.get("status")
            result = (message.get("result") or "").strip()
            if status == "completed":
                LOG.info("tool %s → %s", name, result[:160] or "ok")
            else:
                LOG.info("tool %s …", name)
            self.last_activity = loop_time
        elif kind == "error":
            LOG.error("Jait error: %s", message.get("message"))
            self.hangup.set()
        elif kind == "status":
            LOG.debug("status: %s", message.get("status"))

    # -- loops ----------------------------------------------------

    async def send_loop(self, ws) -> None:
        while True:
            chunk = await self.outgoing.get()
            if chunk is None:
                return
            try:
                await ws.send(audio_message(chunk))
            except Exception as exc:
                LOG.debug("send failed: %s", exc)
                self.hangup.set()
                return

    async def receive_loop(self, ws) -> None:
        try:
            async for raw in ws:
                self.on_message(raw if isinstance(raw, str) else raw.decode())
        except Exception as exc:
            LOG.debug("receive failed: %s", exc)
        finally:
            self.hangup.set()

    async def watchdog(self) -> None:
        """End the call when nobody is talking, or when it has run too long."""
        while not self.hangup.is_set():
            await asyncio.sleep(1.0)
            now = asyncio.get_running_loop().time()
            quiet = now - max(self.last_activity, self.started)
            if quiet > self.cfg.idle_timeout:
                LOG.info("ending session after %.0fs of silence", quiet)
                self.hangup.set()
            elif now - self.started > self.cfg.max_session:
                LOG.info("ending session after the %.0fs limit", self.cfg.max_session)
                self.hangup.set()

    async def run(self) -> None:
        import websockets

        uri = socket_url(self.cfg, self.token)
        LOG.info("connecting to %s", self.cfg.url)
        async with websockets.connect(uri, max_size=None, ping_interval=20) as ws:
            self.started = asyncio.get_running_loop().time()
            self.last_activity = self.started
            if self.cfg.initial_text:
                await ws.send(json.dumps({"type": "initial_text", "text": self.cfg.initial_text}))
            LOG.info("live session open — speak")
            send = asyncio.create_task(self.send_loop(ws))
            receive = asyncio.create_task(self.receive_loop(ws))
            guard = asyncio.create_task(self.watchdog())
            await self.hangup.wait()
            for task in (send, receive, guard):
                task.cancel()
            await asyncio.gather(send, receive, guard, return_exceptions=True)
            try:
                await ws.send(json.dumps({"type": "stop"}))
            except Exception:
                pass
        LOG.info("live session closed")


# ── audio devices ───────────────────────────────────────────────


def list_devices() -> None:
    import sounddevice as sd

    print(sd.query_devices())


class Speaker:
    """Pulls assistant audio from the playback buffer into an output stream."""

    def __init__(self, cfg: Config, playback: PlaybackBuffer) -> None:
        self.cfg = cfg
        self.playback = playback
        self.stream = None

    def start(self) -> None:
        import sounddevice as sd

        self.stream = sd.RawOutputStream(
            samplerate=LIVE_RATE,
            channels=1,
            dtype="int16",
            device=self.cfg.output_device,
            blocksize=LIVE_CHUNK,
            callback=self._callback,
        )
        self.stream.start()

    def _callback(self, outdata, frames, _time, status) -> None:
        if status:
            LOG.debug("output status: %s", status)
        data = self.playback.pull(len(outdata))
        outdata[: len(data)] = data
        if len(data) < len(outdata):
            outdata[len(data) :] = b"\x00" * (len(outdata) - len(data))

    def stop(self) -> None:
        if self.stream is not None:
            self.stream.stop()
            self.stream.close()
            self.stream = None


def microphone_frames(cfg: Config) -> queue.Queue[bytes]:
    """Capture 100 ms PCM16 frames from the microphone into a thread-safe queue."""
    import sounddevice as sd

    frames: queue.Queue[bytes] = queue.Queue(maxsize=256)

    def _callback(indata, _frames, _time, status) -> None:
        if status:
            LOG.debug("input status: %s", status)
        try:
            frames.put_nowait(bytes(indata))
        except queue.Full:
            pass

    stream = sd.RawInputStream(
        samplerate=MIC_RATE,
        channels=1,
        dtype="int16",
        device=cfg.input_device,
        blocksize=MIC_CHUNK,
        callback=_callback,
    )
    stream.start()
    return frames, stream


# ── wake word ───────────────────────────────────────────────────


class WakeWord:
    """openWakeWord detector fed with 16 kHz PCM16 frames."""

    def __init__(self, model: str) -> None:
        import numpy as np
        from openwakeword.model import Model

        self._np = np
        self._model = Model(wakeword_models=[model], inference_framework="onnx")
        self._buffer = np.zeros(0, dtype=np.int16)

    def score(self, pcm16: bytes) -> float:
        np = self._np
        samples = np.frombuffer(pcm16, dtype=np.int16)
        self._buffer = np.concatenate([self._buffer, samples])[-MIC_RATE * 2 :]
        if len(self._buffer) < 1280:
            return 0.0
        predictions = self._model.predict(self._buffer[-1280:])
        return max(predictions.values()) if predictions else 0.0


# ── satellite loop ──────────────────────────────────────────────


class Satellite:
    def __init__(self, cfg: Config, token: str) -> None:
        self.cfg = cfg
        self.token = token
        self.playback = PlaybackBuffer()

    async def stream_file(self) -> None:
        """Feed a WAV file through the session instead of a microphone."""
        import wave

        with wave.open(str(self.cfg.wav), "rb") as handle:
            if handle.getnchannels() != 1 or handle.getsampwidth() != 2:
                raise SystemExit("WAV must be mono 16-bit")
            rate = handle.getframerate()
            pcm = handle.readframes(handle.getnframes())
        pcm = resample_pcm16(pcm, rate, LIVE_RATE)
        session = LiveSession(self.cfg, self.token, self.playback)
        session_task = asyncio.create_task(session.run())
        for offset in range(0, len(pcm), LIVE_CHUNK * 2):
            if session.hangup.is_set():
                break
            await session.outgoing.put(pcm[offset : offset + LIVE_CHUNK * 2])
            await asyncio.sleep(CHUNK_MS / 1000)
        await session.outgoing.put(None)
        await asyncio.wait([session_task], timeout=self.cfg.idle_timeout + 5)
        if self.cfg.wav_out:
            with wave.open(str(self.cfg.wav_out), "wb") as handle:
                handle.setnchannels(1)
                handle.setsampwidth(2)
                handle.setframerate(LIVE_RATE)
                handle.writeframes(bytes(session.captured))
            LOG.info("wrote %s (%d bytes)", self.cfg.wav_out, len(session.captured))
        LOG.info("file replay finished")

    async def conversation(self, frames: queue.Queue[bytes], detector: WakeWord | None) -> None:
        loop = asyncio.get_running_loop()
        speaker = Speaker(self.cfg, self.playback)
        speaker.start()
        try:
            while True:
                pcm = await loop.run_in_executor(None, frames.get)
                if detector is not None and detector.score(pcm) < 0.5:
                    continue
                if detector is not None:
                    LOG.info("wake word detected")
                if self.cfg.chime:
                    self.playback.push(chime_pcm16())
                    await asyncio.sleep(0.15)
                session = LiveSession(self.cfg, self.token, self.playback)
                session.outgoing.put_nowait(resample_pcm16(pcm))
                task = asyncio.create_task(self._drain_mic(session, frames, loop))
                await session.run()
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
                LOG.info("listening for the wake word again")
        finally:
            speaker.stop()

    async def _drain_mic(
        self, session: LiveSession, frames: queue.Queue[bytes], loop: asyncio.AbstractEventLoop
    ) -> None:
        while not session.hangup.is_set():
            pcm = await loop.run_in_executor(None, frames.get)
            if not self.cfg.barge_in and not self.playback.idle():
                continue  # half duplex: don't feed the mic while Jait is talking
            if session.outgoing.full():
                continue
            session.outgoing.put_nowait(resample_pcm16(pcm))
        await session.outgoing.put(None)


# ── entrypoint ──────────────────────────────────────────────────


def parse_args(argv: list[str] | None = None) -> tuple[Config, argparse.Namespace]:
    cfg = config_from_env()
    parser = argparse.ArgumentParser(description="Jait voice satellite")
    parser.add_argument("--url", default=cfg.url, help=f"Jait gateway URL (default {DEFAULT_URL})")
    parser.add_argument("--user", default=cfg.username)
    parser.add_argument("--password", default=cfg.password)
    parser.add_argument("--token", default=cfg.token)
    parser.add_argument("--wake-model", default=cfg.wake_model)
    parser.add_argument(
        "--no-wake", action="store_true", help="start a session without a wake word"
    )
    parser.add_argument("--input-device", default=cfg.input_device)
    parser.add_argument("--output-device", default=cfg.output_device)
    parser.add_argument(
        "--barge-in", action="store_true", help="keep the mic open while Jait speaks"
    )
    parser.add_argument("--no-chime", action="store_true")
    parser.add_argument("--idle-timeout", type=float, default=cfg.idle_timeout)
    parser.add_argument("--max-session", type=float, default=cfg.max_session)
    parser.add_argument("--initial-text", default="", help="text to seed the live session with")
    parser.add_argument("--wav", type=Path, help="replay a WAV file instead of using a microphone")
    parser.add_argument("--wav-out", type=Path, help="save the assistant's audio to a WAV file")
    parser.add_argument("--list-devices", action="store_true")
    parser.add_argument("--verbose", "-v", action="store_true")
    args = parser.parse_args(argv)

    cfg.url = args.url
    cfg.username = args.user
    cfg.password = args.password
    cfg.token = args.token
    cfg.wake_model = args.wake_model
    cfg.input_device = args.input_device
    cfg.output_device = args.output_device
    cfg.barge_in = args.barge_in
    cfg.chime = not args.no_chime
    cfg.idle_timeout = args.idle_timeout
    cfg.max_session = args.max_session
    cfg.initial_text = args.initial_text
    cfg.wav = args.wav
    cfg.wav_out = args.wav_out
    return cfg, args


async def main_async(cfg: Config, args: argparse.Namespace) -> None:
    token = resolve_token(cfg)
    satellite = Satellite(cfg, token)
    if cfg.wav:
        await satellite.stream_file()
        return

    import sounddevice as sd  # noqa: F401 - fail fast when audio support is missing

    detector = None if args.no_wake else WakeWord(cfg.wake_model)
    frames, stream = microphone_frames(cfg)
    if detector is None:
        LOG.info("ready — microphone live, first sound starts the call")
    else:
        LOG.info("ready — say the wake word (%s)", cfg.wake_model)
    try:
        await satellite.conversation(frames, detector)
    finally:
        stream.stop()
        stream.close()


def main(argv: list[str] | None = None) -> int:
    cfg, args = parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
        datefmt="%H:%M:%S",
    )
    if args.list_devices:
        list_devices()
        return 0
    try:
        asyncio.run(main_async(cfg, args))
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
