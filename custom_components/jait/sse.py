"""Helpers for reading Jait's Server-Sent Events chat stream."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

# Events that end a turn.
TERMINAL_EVENTS = frozenset({"done", "complete", "finished", "end"})
# Events that carry answer text.
TEXT_EVENTS = frozenset({"token", "text", "delta", "message"})
# Events that mean Jait is waiting for a human in the chat UI.
APPROVAL_EVENTS = frozenset({"approval_required", "approval", "tool_approval"})


def parse_event_line(line: str) -> dict[str, Any] | None:
    """Parse one SSE line into a payload, ignoring anything that is not data."""
    if not line.startswith("data:"):
        return None
    payload = line[len("data:") :].strip()
    if not payload or payload == "[DONE]":
        return None
    try:
        event = json.loads(payload)
    except json.JSONDecodeError:
        return None
    return event if isinstance(event, dict) else None


def event_text(event: Mapping[str, Any]) -> str:
    """Return the text carried by a stream event, if any."""
    for key in ("content", "text", "delta"):
        value = event.get(key)
        if isinstance(value, str):
            return value
    return ""


def event_error_message(event: Mapping[str, Any]) -> str:
    """Return a human-readable error for an error event."""
    for key in ("message", "error", "detail", "details"):
        value = event.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return "Jait reported an error"
