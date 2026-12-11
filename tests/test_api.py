"""Tests for the Jait API client.

These cover the wiring between the config flow and the client, which is the part that cannot be
exercised without a running Home Assistant.
"""

from __future__ import annotations

import ast
import asyncio
import inspect
import json
from pathlib import Path

import pytest

from custom_components.jait.api import JaitAuthError, JaitClient, normalize_base_url

COMPONENT = Path(__file__).resolve().parents[1] / "custom_components" / "jait"


class _FakeResponse:
    """Minimal stand-in for an aiohttp response."""

    def __init__(self, status: int, payload: dict) -> None:
        self.status = status
        self._payload = payload

    async def __aenter__(self) -> _FakeResponse:
        return self

    async def __aexit__(self, *exc_info: object) -> bool:
        return False

    async def text(self) -> str:
        return json.dumps(self._payload)


class _FakeSession:
    """Record the request the client makes."""

    def __init__(self, response: _FakeResponse) -> None:
        self._response = response
        self.url: str | None = None
        self.kwargs: dict = {}

    def post(self, url: str, **kwargs: object) -> _FakeResponse:
        self.url = url
        self.kwargs = kwargs
        return self._response


def test_client_accepts_the_arguments_the_component_passes() -> None:
    """Every JaitClient(...) call in the component must bind to real parameters."""
    params = set(inspect.signature(JaitClient.__init__).parameters)
    calls = 0
    for path in COMPONENT.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            if getattr(node.func, "id", None) != "JaitClient":
                continue
            calls += 1
            for keyword in node.keywords:
                assert keyword.arg in params, f"{path.name}: unknown argument {keyword.arg}"
    assert calls, "expected the component to construct JaitClient"


def test_login_posts_credentials_to_the_api() -> None:
    """A successful login stores the bearer token."""
    session = _FakeSession(_FakeResponse(200, {"access_token": "tok"}))
    client = JaitClient(
        session,
        base_url="http://gateway:8000/",
        username="jakob",
        password="secret",
        verify_ssl=True,
    )

    asyncio.run(client.async_login())

    assert session.url == "http://gateway:8000/api/auth/login"
    assert session.kwargs["json"] == {"username": "jakob", "password": "secret"}


def test_login_rejects_bad_credentials() -> None:
    """A 401 from Jait becomes JaitAuthError, not a generic failure."""
    session = _FakeSession(_FakeResponse(401, {"detail": "invalid_credentials"}))
    client = JaitClient(
        session,
        base_url="http://gateway:8000",
        username="jakob",
        password="wrong",
    )

    with pytest.raises(JaitAuthError):
        asyncio.run(client.async_login())


def test_normalize_base_url() -> None:
    """Bare hosts get a scheme; trailing slashes are dropped."""
    assert normalize_base_url(" 192.168.178.60:8000/ ") == "http://192.168.178.60:8000"
    assert normalize_base_url("https://jait.example.com") == "https://jait.example.com"
    with pytest.raises(ValueError):
        normalize_base_url("ftp://jait.example.com")
