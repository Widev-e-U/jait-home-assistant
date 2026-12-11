"""Tests for the Jait voice satellite client.

The wire test runs a minimal WebSocket server with stdlib sockets only, so it needs no
extra dependencies in CI and proves the client speaks Jait's live-call protocol.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import importlib.util
import json
import socket
import sys
import threading
import wave
from array import array
from pathlib import Path

import pytest

MODULE_PATH = Path(__file__).resolve().parents[1] / "satellite" / "jait_satellite.py"
SPEC = importlib.util.spec_from_file_location("jait_satellite", MODULE_PATH)
assert SPEC and SPEC.loader
sat = importlib.util.module_from_spec(SPEC)
sys.modules["jait_satellite"] = sat
SPEC.loader.exec_module(sat)

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


# ── minimal WebSocket helpers (stdlib only) ─────────────────────


def _recv_exact(conn: socket.socket, size: int) -> bytes:
    buffer = b""
    while len(buffer) < size:
        chunk = conn.recv(size - len(buffer))
        if not chunk:
            raise ConnectionError("peer closed")
        buffer += chunk
    return buffer


def _read_frame(conn: socket.socket) -> tuple[int, bytes]:
    first, second = _recv_exact(conn, 2)
    opcode = first & 0x0F
    masked = bool(second & 0x80)
    length = second & 0x7F
    if length == 126:
        length = int.from_bytes(_recv_exact(conn, 2), "big")
    elif length == 127:
        length = int.from_bytes(_recv_exact(conn, 8), "big")
    mask = _recv_exact(conn, 4) if masked else b""
    payload = _recv_exact(conn, length) if length else b""
    if masked:
        payload = bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))
    return opcode, payload


def _send_frame(conn: socket.socket, opcode: int, payload: bytes) -> None:
    header = bytes([0x80 | opcode])
    size = len(payload)
    if size < 126:
        header += bytes([size])
    elif size < 65536:
        header += bytes([126]) + size.to_bytes(2, "big")
    else:
        header += bytes([127]) + size.to_bytes(8, "big")
    conn.sendall(header + payload)


def _handshake(conn: socket.socket) -> None:
    request = b""
    while b"\r\n\r\n" not in request:
        request += conn.recv(1024)
    key = ""
    for line in request.decode("latin-1").split("\r\n"):
        if line.lower().startswith("sec-websocket-key:"):
            key = line.split(":", 1)[1].strip()
    accept = base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()
    conn.sendall(
        (
            "HTTP/1.1 101 Switching Protocols\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
        ).encode()
    )


class FakeGateway(threading.Thread):
    """Accepts one live-call connection and records what the satellite sends."""

    def __init__(self) -> None:
        super().__init__(daemon=True)
        self.server = socket.socket()
        self.server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.server.bind(("127.0.0.1", 0))
        self.server.listen(1)
        self.port = self.server.getsockname()[1]
        self.path = ""
        self.received: list[dict] = []
        self.reply_pcm = array("h", [4000] * sat.LIVE_CHUNK).tobytes()

    def run(self) -> None:
        try:
            conn, _ = self.server.accept()
        except OSError:
            return
        conn.settimeout(10)
        try:
            _handshake(conn)
            _send_frame(
                conn,
                1,
                json.dumps(
                    {"type": "audio", "data": base64.b64encode(self.reply_pcm).decode()}
                ).encode(),
            )
            _send_frame(conn, 1, json.dumps({"type": "audio.done"}).encode())
            _send_frame(
                conn,
                1,
                json.dumps(
                    {
                        "type": "tool_call",
                        "name": "homeassistant_assist",
                        "status": "completed",
                        "result": "Licht aus",
                    }
                ).encode(),
            )
            while True:
                try:
                    opcode, payload = _read_frame(conn)
                except (TimeoutError, ConnectionError):
                    break
                if opcode == 8:
                    _send_frame(conn, 8, payload)
                    break
                if opcode == 1:
                    self.received.append(json.loads(payload.decode()))
        finally:
            conn.close()
            self.server.close()

    def close(self) -> None:
        try:
            self.server.close()
        except OSError:
            pass


def _write_wav(path: Path, seconds: float = 0.3, rate: int = sat.MIC_RATE) -> None:
    samples = array("h", [2000] * int(rate * seconds))
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(samples.tobytes())


# ── pure helpers ────────────────────────────────────────────────


def test_resample_upsamples_16k_to_24k() -> None:
    pcm = array("h", range(1600)).tobytes()
    out = array("h")
    out.frombytes(sat.resample_pcm16(pcm))
    assert len(out) == 2400


def test_resample_passthrough_when_rates_match() -> None:
    pcm = array("h", [1, 2, 3]).tobytes()
    assert sat.resample_pcm16(pcm, 24000, 24000) is pcm


def test_audio_message_roundtrip() -> None:
    pcm = array("h", [-100, 0, 100]).tobytes()
    message = json.loads(sat.audio_message(pcm))
    assert message["type"] == "audio"
    assert sat.decode_audio(message) == pcm


def test_socket_url_switches_to_websocket_schemes() -> None:
    cfg = sat.Config(url="https://jait.example/")
    assert sat.socket_url(cfg, "a b").startswith(
        "wss://jait.example/ws/voice-assistant?token=a%20b"
    )
    cfg = sat.Config(url="http://192.168.178.60:8000")
    assert sat.socket_url(cfg, "t").startswith(
        "ws://192.168.178.60:8000/ws/voice-assistant?token=t"
    )


def test_chime_is_audible_and_short() -> None:
    pcm = sat.chime_pcm16()
    samples = array("h")
    samples.frombytes(pcm)
    assert len(samples) == sat.LIVE_RATE * 120 // 1000
    assert max(samples) > 1000


# ── playback buffer ─────────────────────────────────────────────


def test_playback_keeps_partial_frames() -> None:
    playback = sat.PlaybackBuffer()
    playback.push(b"abcdef")
    assert playback.pull(2) == b"ab"
    assert playback.pull(2) == b"cd"
    assert playback.pull(4) == b"ef"
    assert playback.idle()


def test_playback_interrupt_clears_everything() -> None:
    playback = sat.PlaybackBuffer()
    playback.push(b"abcdef")
    playback.pull(2)
    playback.interrupt()
    assert playback.pull(4) == b""
    assert playback.idle()


# ── message handling ────────────────────────────────────────────


def test_session_tracks_audio_tools_and_errors() -> None:
    async def scenario() -> None:
        playback = sat.PlaybackBuffer()
        session = sat.LiveSession(sat.Config(), "token", playback)
        pcm = array("h", [1] * 2400).tobytes()
        session.on_message(json.dumps({"type": "audio", "data": base64.b64encode(pcm).decode()}))
        session.on_message(
            json.dumps(
                {"type": "transcript", "role": "user", "text": "computer licht aus", "final": True}
            )
        )
        session.on_message(
            json.dumps(
                {
                    "type": "tool_call",
                    "name": "homeassistant_assist",
                    "status": "completed",
                    "result": "ok",
                }
            )
        )
        assert bytes(session.captured) == pcm
        assert playback.pull(4800) == pcm
        assert not session.hangup.is_set()
        session.on_message(json.dumps({"type": "audio.interrupt"}))
        assert playback.idle()
        session.on_message(json.dumps({"type": "error", "message": "boom"}))
        assert session.hangup.is_set()

    asyncio.run(scenario())


def test_session_ignores_malformed_frames() -> None:
    async def scenario() -> None:
        session = sat.LiveSession(sat.Config(), "token", sat.PlaybackBuffer())
        session.on_message("not json")
        assert not session.hangup.is_set()

    asyncio.run(scenario())


# ── end to end over the wire ───────────────────────────────────


def test_file_replay_against_fake_gateway(tmp_path: Path) -> None:
    gateway = FakeGateway()
    gateway.start()
    wav_in = tmp_path / "in.wav"
    wav_out = tmp_path / "out.wav"
    _write_wav(wav_in)

    cfg = sat.Config(
        url=f"http://127.0.0.1:{gateway.port}",
        wav=wav_in,
        wav_out=wav_out,
        idle_timeout=0.6,
        max_session=10,
    )
    satellite = sat.Satellite(cfg, "token")
    asyncio.run(asyncio.wait_for(satellite.stream_file(), timeout=15))
    gateway.join(timeout=5)
    gateway.close()

    audio_frames = [m for m in gateway.received if m.get("type") == "audio"]
    assert audio_frames, "satellite never streamed microphone audio"
    total = 0
    for frame in audio_frames:
        samples = array("h")
        samples.frombytes(sat.decode_audio(frame))
        assert len(samples) == sat.LIVE_CHUNK
        total += len(samples)
    assert total == pytest.approx(0.3 * sat.LIVE_RATE, rel=0.2)
    assert any(m.get("type") == "stop" for m in gateway.received)
    assert wav_out.exists()
    assert wav_out.read_bytes().endswith(gateway.reply_pcm)
