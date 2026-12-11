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

DEFAULT_URL: Final = "http://192.168.178.60:8000"
DEFAULT_MODE: Final = "agent"
DEFAULT_TIMEOUT: Final = 60

MIN_TIMEOUT: Final = 5
MAX_TIMEOUT: Final = 300

CHAT_MODES: Final = ["agent", "ask", "plan"]
