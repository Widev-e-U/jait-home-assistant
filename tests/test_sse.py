"""Tests for the Jait SSE helpers."""

from __future__ import annotations

from custom_components.jait.sse import (
    event_error_message,
    event_text,
    parse_event_line,
)


def test_parses_token_event() -> None:
    event = parse_event_line('data: {"type": "token", "content": "Hello"}')
    assert event == {"type": "token", "content": "Hello"}
    assert event_text(event) == "Hello"


def test_ignores_non_data_lines() -> None:
    assert parse_event_line("event: message") is None
    assert parse_event_line(": keep-alive") is None
    assert parse_event_line("") is None


def test_ignores_done_marker() -> None:
    assert parse_event_line("data: [DONE]") is None


def test_ignores_invalid_json() -> None:
    assert parse_event_line("data: {not json}") is None


def test_ignores_non_object_payload() -> None:
    assert parse_event_line('data: "just a string"') is None
    assert parse_event_line("data: [1, 2, 3]") is None


def test_event_text_falls_back_to_text_key() -> None:
    assert event_text({"type": "text", "text": "Hi"}) == "Hi"
    assert event_text({"type": "token"}) == ""


def test_event_error_message_uses_message() -> None:
    assert event_error_message({"type": "error", "message": "Provider missing"}) == (
        "Provider missing"
    )


def test_event_error_message_falls_back() -> None:
    assert event_error_message({"type": "error"}) == "Jait reported an error"
