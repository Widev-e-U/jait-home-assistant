"""Async client for the Jait gateway API."""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import aiohttp

from .const import DEFAULT_TIMEOUT
from .sse import (
    APPROVAL_EVENTS,
    TERMINAL_EVENTS,
    TEXT_EVENTS,
    event_error_message,
    event_text,
    parse_event_line,
)

_LOGGER = logging.getLogger(__name__)

REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=30, connect=10)


class JaitError(Exception):
    """Base class for Jait errors."""


class JaitAuthError(JaitError):
    """Raised when Jait rejects the configured credentials."""


class JaitConnectionError(JaitError):
    """Raised when the Jait gateway cannot be reached."""


class JaitSessionNotFound(JaitError):
    """Raised when the referenced Jait thread no longer exists."""


class JaitApiError(JaitError):
    """Raised when Jait answers with an error."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


@dataclass(slots=True)
class JaitAnswer:
    """A single Jait answer."""

    text: str
    session_id: str
    needs_approval: bool = False


def normalize_base_url(url: str) -> str:
    """Normalise the gateway URL and make sure it has a scheme."""
    value = url.strip().rstrip("/")
    if not value:
        return value
    if "://" not in value:
        value = f"http://{value}"
    parsed = urlparse(value)
    if parsed.scheme not in ("http", "https"):
        raise ValueError("URL must start with http:// or https://")
    if not parsed.netloc:
        raise ValueError("URL must include a host")
    return value


async def _async_json(response: aiohttp.ClientResponse) -> Any:
    """Decode a JSON body, tolerating non-JSON error pages."""
    text = await response.text()
    if not text:
        return {}
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return {"error": text[:500]}


def _error_message(body: Any, fallback: str) -> str:
    """Pull a readable message out of an error body."""
    if isinstance(body, dict):
        for key in ("details", "error", "message"):
            value = body.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return fallback


class JaitClient:
    """Talk to one Jait gateway on behalf of a Home Assistant config entry."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        base_url: str,
        username: str,
        password: str,
        verify_ssl: bool = True,
    ) -> None:
        self._session = session
        self.base_url = normalize_base_url(base_url)
        self._username = username
        self._password = password
        self._verify_ssl = verify_ssl
        self._token: str | None = None
        self._auth_lock = asyncio.Lock()

    @property
    def _ssl(self) -> bool | None:
        """Return the aiohttp ssl argument for this gateway."""
        return None if self._verify_ssl else False

    async def async_login(self) -> None:
        """Exchange username and password for a bearer token."""
        try:
            async with self._session.post(
                f"{self.base_url}/api/auth/login",
                json={"username": self._username, "password": self._password},
                timeout=REQUEST_TIMEOUT,
                ssl=self._ssl,
            ) as response:
                if response.status in (400, 401, 403):
                    raise JaitAuthError("Jait rejected the username or password")
                body = await _async_json(response)
                if response.status >= 400:
                    raise JaitApiError(
                        _error_message(body, "Jait rejected the login"), response.status
                    )
        except TimeoutError as err:
            raise JaitConnectionError("Timed out logging in to Jait") from err
        except aiohttp.ClientError as err:
            raise JaitConnectionError(str(err)) from err

        token = body.get("access_token") if isinstance(body, dict) else None
        if not isinstance(token, str) or not token:
            raise JaitApiError("Jait login did not return an access token")
        self._token = token

    async def _async_headers(self) -> dict[str, str]:
        """Return auth headers, logging in first if needed."""
        if self._token is None:
            async with self._auth_lock:
                if self._token is None:
                    await self.async_login()
        return {"Authorization": f"Bearer {self._token}"}

    async def _async_json_request(
        self, method: str, path: str, payload: dict[str, Any] | None = None
    ) -> Any:
        """Perform a JSON request, re-authenticating once on 401."""
        for attempt in range(2):
            headers = await self._async_headers()
            try:
                async with self._session.request(
                    method,
                    f"{self.base_url}{path}",
                    json=payload,
                    headers=headers,
                    timeout=REQUEST_TIMEOUT,
                    ssl=self._ssl,
                ) as response:
                    if response.status == 401 and attempt == 0:
                        self._token = None
                        continue
                    body = await _async_json(response)
                    if response.status >= 400:
                        raise JaitApiError(
                            _error_message(body, f"Jait returned HTTP {response.status}"),
                            response.status,
                        )
                    return body
            except TimeoutError as err:
                raise JaitConnectionError(f"Timed out calling {path}") from err
            except aiohttp.ClientError as err:
                raise JaitConnectionError(str(err)) from err
        raise JaitAuthError("Jait rejected the stored credentials")

    async def async_create_session(self, name: str) -> str:
        """Create a Jait thread and return its id."""
        body = await self._async_json_request("POST", "/api/sessions", {"name": name})
        session_id = body.get("id") if isinstance(body, dict) else None
        if not isinstance(session_id, str):
            nested = body.get("session") if isinstance(body, dict) else None
            session_id = nested.get("id") if isinstance(nested, dict) else None
        if not isinstance(session_id, str) or not session_id:
            raise JaitApiError("Jait did not return a session id")
        return session_id

    async def async_ask(
        self,
        text: str,
        *,
        session_id: str,
        mode: str = "agent",
        timeout: float = DEFAULT_TIMEOUT,  # noqa: ASYNC109 - caller sets the budget
    ) -> JaitAnswer:
        """Send a message to a Jait thread and collect the streamed answer."""
        payload = {"content": text, "sessionId": session_id, "mode": mode}

        for attempt in range(2):
            headers = await self._async_headers()
            headers["Accept"] = "text/event-stream"
            try:
                async with asyncio.timeout(timeout):
                    async with self._session.post(
                        f"{self.base_url}/api/chat",
                        json=payload,
                        headers=headers,
                        ssl=self._ssl,
                    ) as response:
                        if response.status == 401 and attempt == 0:
                            self._token = None
                            continue
                        if response.status == 404:
                            body = await _async_json(response)
                            raise JaitSessionNotFound(
                                _error_message(body, "Jait session not found")
                            )
                        if response.status >= 400:
                            body = await _async_json(response)
                            raise JaitApiError(
                                _error_message(body, "Jait could not handle the request"),
                                response.status,
                            )
                        return await self._async_read_stream(response, session_id)
            except TimeoutError as err:
                raise JaitApiError("Jait did not answer in time") from err
            except aiohttp.ClientError as err:
                raise JaitConnectionError(str(err)) from err

        raise JaitAuthError("Jait rejected the stored credentials")

    async def _async_read_stream(
        self, response: aiohttp.ClientResponse, session_id: str
    ) -> JaitAnswer:
        """Consume the SSE stream until the turn ends."""
        chunks: list[str] = []
        async for raw_line in response.content:
            event = parse_event_line(raw_line.decode("utf-8", "replace").strip())
            if event is None:
                continue
            kind = event.get("type")
            if not isinstance(kind, str):
                continue
            if kind in TEXT_EVENTS:
                chunks.append(event_text(event))
            elif kind in TERMINAL_EVENTS:
                break
            elif kind in APPROVAL_EVENTS:
                return JaitAnswer(
                    text="".join(chunks).strip(), session_id=session_id, needs_approval=True
                )
            elif kind == "error":
                raise JaitApiError(event_error_message(event))
        return JaitAnswer(text="".join(chunks).strip(), session_id=session_id)
