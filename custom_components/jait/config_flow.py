"""Config flow for the Jait integration."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import (
    JaitApiError,
    JaitAuthError,
    JaitClient,
    JaitConnectionError,
    normalize_base_url,
)
from .const import (
    CHAT_MODES,
    CONF_MAX_SPEECH_CHARS,
    CONF_MODE,
    CONF_PASSWORD,
    CONF_PER_DEVICE_SESSIONS,
    CONF_SESSION_PREFIX,
    CONF_TIMEOUT,
    CONF_URL,
    CONF_USERNAME,
    CONF_VERIFY_SSL,
    DEFAULT_MAX_SPEECH_CHARS,
    DEFAULT_MODE,
    DEFAULT_PER_DEVICE_SESSIONS,
    DEFAULT_SESSION_PREFIX,
    DEFAULT_TIMEOUT,
    DEFAULT_URL,
    DOMAIN,
    MAX_SPEECH_CHARS_LIMIT,
    MAX_TIMEOUT,
    MIN_TIMEOUT,
)

_LOGGER = logging.getLogger(__name__)


async def _async_validate(hass, data: dict[str, Any]) -> None:
    """Log in to Jait to prove the URL and credentials work."""
    client = JaitClient(
        async_get_clientsession(hass),
        base_url=data[CONF_URL],
        username=data[CONF_USERNAME],
        password=data[CONF_PASSWORD],
        verify_ssl=data.get(CONF_VERIFY_SSL, True),
    )
    await client.async_login()


class JaitConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the Jait config flow."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for the gateway URL and credentials."""
        errors: dict[str, str] = {}

        if user_input is not None:
            try:
                user_input[CONF_URL] = normalize_base_url(user_input[CONF_URL])
                await _async_validate(self.hass, user_input)
            except JaitAuthError:
                errors["base"] = "invalid_auth"
            except JaitConnectionError:
                errors["base"] = "cannot_connect"
            except (JaitApiError, ValueError):
                errors["base"] = "unknown"
            except Exception:
                _LOGGER.exception("Unexpected error validating Jait")
                errors["base"] = "unknown"
            else:
                await self.async_set_unique_id(
                    f"{user_input[CONF_URL]}|{user_input[CONF_USERNAME]}".lower()
                )
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=f"Jait ({user_input[CONF_URL]})", data=user_input
                )

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_URL, default=(user_input or {}).get(CONF_URL, DEFAULT_URL)
                    ): TextSelector(TextSelectorConfig(type=TextSelectorType.URL)),
                    vol.Required(CONF_USERNAME): TextSelector(),
                    vol.Required(CONF_PASSWORD): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    ),
                    vol.Optional(CONF_VERIFY_SSL, default=True): BooleanSelector(),
                }
            ),
            errors=errors,
        )

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> ConfigFlowResult:
        """Start re-authentication after Jait rejected the stored password."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for a new password."""
        entry = self.hass.config_entries.async_get_entry(self.context["entry_id"])
        assert entry is not None
        errors: dict[str, str] = {}

        if user_input is not None:
            data = {**entry.data, CONF_PASSWORD: user_input[CONF_PASSWORD]}
            try:
                await _async_validate(self.hass, data)
            except JaitAuthError:
                errors["base"] = "invalid_auth"
            except JaitConnectionError:
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected error validating Jait")
                errors["base"] = "unknown"
            else:
                self.hass.config_entries.async_update_entry(entry, data=data)
                await self.hass.config_entries.async_reload(entry.entry_id)
                return self.async_abort(reason="reauth_successful")

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_PASSWORD): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    )
                }
            ),
            description_placeholders={
                CONF_URL: entry.data[CONF_URL],
                CONF_USERNAME: entry.data[CONF_USERNAME],
            },
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> OptionsFlow:
        """Return the options flow."""
        return JaitOptionsFlow()


class JaitOptionsFlow(OptionsFlow):
    """Tune how the conversation agent talks to Jait."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show the options."""
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        options = self.config_entry.options
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_MODE, default=options.get(CONF_MODE, DEFAULT_MODE)
                    ): SelectSelector(
                        SelectSelectorConfig(
                            options=CHAT_MODES,
                            translation_key="chat_mode",
                            mode="dropdown",
                        )
                    ),
                    vol.Optional(
                        CONF_TIMEOUT, default=options.get(CONF_TIMEOUT, DEFAULT_TIMEOUT)
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=MIN_TIMEOUT, max=MAX_TIMEOUT, unit_of_measurement="s"
                        )
                    ),
                    vol.Optional(
                        CONF_MAX_SPEECH_CHARS,
                        default=options.get(CONF_MAX_SPEECH_CHARS, DEFAULT_MAX_SPEECH_CHARS),
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=0,
                            max=MAX_SPEECH_CHARS_LIMIT,
                            step=50,
                            mode=NumberSelectorMode.BOX,
                        )
                    ),
                    vol.Optional(
                        CONF_PER_DEVICE_SESSIONS,
                        default=options.get(CONF_PER_DEVICE_SESSIONS, DEFAULT_PER_DEVICE_SESSIONS),
                    ): BooleanSelector(),
                    vol.Optional(
                        CONF_SESSION_PREFIX,
                        default=options.get(CONF_SESSION_PREFIX, DEFAULT_SESSION_PREFIX),
                    ): TextSelector(),
                }
            ),
        )
