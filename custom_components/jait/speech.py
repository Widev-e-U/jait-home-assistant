"""Turn Jait's Markdown answers into something worth reading out loud."""

from __future__ import annotations

import re

_FENCE_RE = re.compile(r"```[a-zA-Z0-9_+-]*\n?(.*?)```", re.DOTALL)
_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_INLINE_CODE_RE = re.compile(r"`([^`]*)`")
_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s*", re.MULTILINE)
_STRONG_RE = re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*")
_EM_RE = re.compile(r"(?<![\w*])\*(?=\S)([^*\n]+?)(?<=\S)\*(?![\w*])")
_BULLET_RE = re.compile(r"^\s{0,3}[-*+]\s+", re.MULTILINE)
_QUOTE_RE = re.compile(r"^\s{0,3}>\s?", re.MULTILINE)
_RULE_RE = re.compile(r"^\s{0,3}([-*_])\1{2,}\s*$", re.MULTILINE)
_INLINE_WHITESPACE_RE = re.compile(r"[ \t]+")
_EXTRA_NEWLINES_RE = re.compile(r"\n{3,}")


def strip_markdown(text: str) -> str:
    """Remove the Markdown that sounds wrong when spoken."""
    if not text:
        return ""
    result = _FENCE_RE.sub(lambda match: match.group(1).rstrip("\n"), text)
    result = _IMAGE_RE.sub(lambda match: match.group(1), result)
    result = _LINK_RE.sub(lambda match: match.group(1), result)
    result = _INLINE_CODE_RE.sub(lambda match: match.group(1), result)
    result = _HEADING_RE.sub("", result)
    result = _BULLET_RE.sub("", result)
    result = _QUOTE_RE.sub("", result)
    result = _RULE_RE.sub("", result)
    for pattern in (_STRONG_RE, _EM_RE):
        result = pattern.sub(lambda match: match.group(1), result)
    result = _INLINE_WHITESPACE_RE.sub(" ", result)
    result = _EXTRA_NEWLINES_RE.sub("\n\n", result)
    return result.strip()


def truncate_for_speech(text: str, limit: int) -> str:
    """Shorten a long answer at a sentence boundary so TTS stays bearable."""
    if limit <= 0 or len(text) <= limit:
        return text
    window = text[:limit]
    for separator in (". ", "? ", "! ", "\n"):
        index = window.rfind(separator)
        if index >= limit // 2:
            return window[: index + 1].strip()
    index = window.rfind(" ")
    if index >= limit // 2:
        return f"{window[:index].strip()} …"
    return f"{window.strip()} …"


def prepare_speech(text: str, limit: int) -> str:
    """Clean up an answer and cap its spoken length."""
    return truncate_for_speech(strip_markdown(text), limit)
