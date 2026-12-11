"""Tests for the speech cleanup helpers."""

from __future__ import annotations

from custom_components.jait.speech import (
    prepare_speech,
    strip_markdown,
    truncate_for_speech,
)


def test_strips_headings_and_emphasis() -> None:
    assert strip_markdown("## Title\nSome **bold** and *soft* words") == (
        "Title\nSome bold and soft words"
    )


def test_strips_links_but_keeps_text() -> None:
    assert strip_markdown("See [the docs](https://example.com) now") == "See the docs now"


def test_keeps_fenced_code_contents() -> None:
    text = "Run this:\n```bash\nls -la\n```\nDone"
    assert strip_markdown(text) == "Run this:\nls -la\nDone"


def test_keeps_snake_case_identifiers() -> None:
    assert strip_markdown("Call `session_id` and __init__ carefully") == (
        "Call session_id and __init__ carefully"
    )


def test_strips_bullets_quotes_and_rules() -> None:
    text = "> quoted\n\n---\n\n- first\n- second"
    assert strip_markdown(text) == "quoted\n\nfirst\nsecond"


def test_collapses_extra_blank_lines() -> None:
    assert strip_markdown("a\n\n\n\nb") == "a\n\nb"


def test_truncate_keeps_short_text() -> None:
    assert truncate_for_speech("Short answer.", 100) == "Short answer."


def test_truncate_zero_limit_means_no_limit() -> None:
    long_text = "word " * 500
    assert truncate_for_speech(long_text, 0) == long_text


def test_truncate_prefers_sentence_boundary() -> None:
    text = "First sentence is here. Second sentence runs on and on."
    assert truncate_for_speech(text, 30) == "First sentence is here."


def test_truncate_falls_back_to_word_boundary() -> None:
    text = "alpha beta gamma delta epsilon"
    assert truncate_for_speech(text, 18) == "alpha beta gamma …"


def test_prepare_speech_combines_both_steps() -> None:
    text = "## Answer\n**Yes**, the [lamp](https://example.com) is on."
    assert prepare_speech(text, 200) == "Answer\nYes, the lamp is on."
