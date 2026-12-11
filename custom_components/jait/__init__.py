"""The Jait integration."""

from __future__ import annotations

import logging
from dataclasses import dataclass

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import (
    JaitApiError,
    JaitAuthError,
    JaitClient,
    JaitConnectionError,
    JaitSessionNotFound,
)
from .const import (
    CHAT_MODES,
    CONF_MODE,
    CONF_PASSWORD,
    CONF_TIMEOUT,
    CONF_URL,
    CONF_USERNAME,
    CONF_VERIFY_SSL,
    DEFAULT_MODE,
    DEFAULT_TIMEOUT,
    DOMAIN,
    MAX_TIMEOUT,
    MIN_TIMEOUT,
)

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.CONVERSATION]

SERVICE_ASK = "ask"
SERVICE_NEW_SESSION = "new_session"

ASK_SCHEMA = vol.Schema(
    {
        vol.Required("message"): cv.string,
        vol.Optional("session_id"): cv.string,
        vol.Optional("mode"): vol.In(CHAT_MODES),
        vol.Optional("timeout"): vol.All(
            vol.Coerce(int), vol.Range(min=MIN_TIMEOUT, max=MAX_TIMEOUT)
        ),
    }
)

NEW_SESSION_SCHEMA = vol.Schema({vol.Optional("name"): cv.string})


@dataclass(slots=True)
class JaitRuntimeData:
    """Runtime objects for one Jait gateway."""

    client: JaitClient


JaitConfigEntry = ConfigEntry[JaitRuntimeData]


async def async_setup_entry(hass: HomeAssistant, entry: JaitConfigEntry) -> bool:
    """Set up Jait from a config entry."""
    client = JaitClient(
        async_get_clientsession(hass),
        base_url=entry.data[CONF_URL],
        username=entry.data[CONF_USERNAME],
        password=entry.data[CONF_PASSWORD],
        verify_ssl=entry.data.get(CONF_VERIFY_SSL, True),
    )
    entry.runtime_data = JaitRuntimeData(client=client)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_reload_entry))
    _async_register_services(hass)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: JaitConfigEntry) -> bool:
    """Unload a Jait config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _async_reload_entry(hass: HomeAssistant, entry: JaitConfigEntry) -> None:
    """Reload the entry when its options change."""
    await hass.config_entries.async_reload(entry.entry_id)


def _async_loaded_entry(hass: HomeAssistant) -> JaitConfigEntry | None:
    """Return the first loaded Jait entry."""
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    return entries[0] if entries else None


def _async_register_services(hass: HomeAssistant) -> None:
    """Register the Jait services once."""
    if hass.services.has_service(DOMAIN, SERVICE_ASK):
        return

    async def _async_ask(call: ServiceCall) -> ServiceResponse:
        entry = _async_loaded_entry(hass)
        if entry is None:
            raise HomeAssistantError("Jait is not configured")
        client = entry.runtime_data.client
        mode = call.data.get("mode", entry.options.get(CONF_MODE, DEFAULT_MODE))
        timeout = call.data.get("timeout", entry.options.get(CONF_TIMEOUT, DEFAULT_TIMEOUT))
        session_id = call.data.get("session_id")

        try:
            if not session_id:
                session_id = await client.async_create_session("Home Assistant automation")
                answer = await client.async_ask(
                    call.data["message"], session_id=session_id, mode=mode, timeout=timeout
                )
            else:
                try:
                    answer = await client.async_ask(
                        call.data["message"], session_id=session_id, mode=mode, timeout=timeout
                    )
                except JaitSessionNotFound:
                    session_id = await client.async_create_session("Home Assistant automation")
                    answer = await client.async_ask(
                        call.data["message"], session_id=session_id, mode=mode, timeout=timeout
                    )
        except JaitAuthError as err:
            entry.async_start_reauth(hass)
            raise HomeAssistantError("Jait rejected the stored credentials") from err
        except JaitConnectionError as err:
            raise HomeAssistantError(f"Could not reach Jait: {err}") from err
        except JaitApiError as err:
            raise HomeAssistantError(f"Jait could not answer: {err}") from err

        return {
            "response": answer.text,
            "session_id": answer.session_id,
            "needs_approval": answer.needs_approval,
        }

    async def _async_new_session(call: ServiceCall) -> ServiceResponse:
        entry = _async_loaded_entry(hass)
        if entry is None:
            raise HomeAssistantError("Jait is not configured")
        name = call.data.get("name") or "Home Assistant"
        try:
            session_id = await entry.runtime_data.client.async_create_session(name)
        except JaitAuthError as err:
            entry.async_start_reauth(hass)
            raise HomeAssistantError("Jait rejected the stored credentials") from err
        except (JaitConnectionError, JaitApiError) as err:
            raise HomeAssistantError(f"Could not create a Jait session: {err}") from err
        return {"session_id": session_id}

    hass.services.async_register(
        DOMAIN,
        SERVICE_ASK,
        _async_ask,
        schema=ASK_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_NEW_SESSION,
        _async_new_session,
        schema=NEW_SESSION_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
