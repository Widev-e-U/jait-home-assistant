"""Diagnostics support for Jait."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from . import JaitConfigEntry
from .const import CONF_PASSWORD, CONF_URL, CONF_USERNAME


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: JaitConfigEntry
) -> dict[str, Any]:
    """Return config entry diagnostics without the password."""
    return {
        "entry": {
            "url": entry.data.get(CONF_URL),
            "username": entry.data.get(CONF_USERNAME),
            "password": "**REDACTED**" if entry.data.get(CONF_PASSWORD) else None,
        },
        "options": dict(entry.options),
    }
