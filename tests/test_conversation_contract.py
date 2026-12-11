"""Source-level checks for the conversation entity wiring.

The conversation entity cannot be imported without Home Assistant, so these checks read the
module instead. They guard the two things that broke the Assist pipeline once already: the entity
never registering itself as an agent, and ``supported_languages`` returning None.
"""

from __future__ import annotations

import ast
from pathlib import Path

CONVERSATION = (
    Path(__file__).resolve().parents[1]
    / "custom_components"
    / "jait"
    / "conversation.py"
)


def _module() -> ast.Module:
    return ast.parse(CONVERSATION.read_text(encoding="utf-8"))


def _calls(tree: ast.Module, name: str) -> list[ast.Call]:
    calls = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "attr", None) == name:
            calls.append(node)
    return calls


def test_entity_registers_and_unregisters_as_agent() -> None:
    """Home Assistant only lists registered agents in the pipeline dialog."""
    tree = _module()
    assert _calls(tree, "async_set_agent"), "the entity must call async_set_agent"
    assert _calls(tree, "async_unset_agent"), "the entity must call async_unset_agent"


def test_supported_languages_never_returns_none() -> None:
    """A None value crashes language matching in the pipeline."""
    tree = _module()
    returns = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Return) and isinstance(node.value, ast.Constant)
    ]
    assert not any(node.value.value is None for node in returns), (
        "supported_languages must return MATCH_ALL, not None"
    )
    assert "MATCH_ALL" in CONVERSATION.read_text(encoding="utf-8")
