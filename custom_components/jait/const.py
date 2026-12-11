"""Constants for the Jait integration."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "jait"

CONF_URL: Final = "url"
CONF_USERNAME: Final = "username"
CONF_PASSWORD: Final = "password"
CONF_VERIFY_SSL: Final = "verify_ssl"
CONF_MODE: Final = "mode"
CONF_TIMEOUT: Final = "timeout"
CONF_MAX_SPEECH_CHARS: Final = "max_speech_chars"
CONF_PER_DEVICE_SESSIONS: Final = "per_device_sessions"
CONF_SESSION_PREFIX: Final = "session_prefix"

DEFAULT_URL: Final = "http://192.168.178.60:8000"
DEFAULT_MODE: Final = "agent"
DEFAULT_TIMEOUT: Final = 60
DEFAULT_MAX_SPEECH_CHARS: Final = 900
DEFAULT_PER_DEVICE_SESSIONS: Final = True
DEFAULT_SESSION_PREFIX: Final = "Home Assistant"

MIN_TIMEOUT: Final = 5
MAX_TIMEOUT: Final = 300
MAX_SPEECH_CHARS_LIMIT: Final = 4000

CHAT_MODES: Final = ["agent", "ask", "plan"]

# Assist turns are spoken, so an answer that runs for minutes is useless.
MAX_SESSION_NAME_LENGTH: Final = 80
