"""Conversation agent that delegates Assist turns to Jait."""

from __future__ import annotations

import logging

from homeassistant.components import conversation
from homeassistant.components.conversation import (
    ConversationEntity,
    ConversationEntityFeature,
    ConversationInput,
    ConversationResult,
)
from homeassistant.const import MATCH_ALL
from homeassistant.core import HomeAssistant
from homeassistant.helpers import intent
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import JaitConfigEntry
from .api import (
    JaitAnswer,
    JaitApiError,
    JaitAuthError,
    JaitClient,
    JaitConnectionError,
    JaitSessionNotFound,
)
from .const import (
    CONF_MAX_SPEECH_CHARS,
    CONF_MODE,
    CONF_PER_DEVICE_SESSIONS,
    CONF_SESSION_PREFIX,
    CONF_TIMEOUT,
    DEFAULT_MAX_SPEECH_CHARS,
    DEFAULT_MODE,
    DEFAULT_PER_DEVICE_SESSIONS,
    DEFAULT_SESSION_PREFIX,
    DEFAULT_TIMEOUT,
    MAX_SESSION_NAME_LENGTH,
)
from .speech import prepare_speech

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: JaitConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the Jait conversation agent."""
    async_add_entities([JaitConversationEntity(entry)])


class JaitConversationEntity(ConversationEntity):
    """Ask Jait when Home Assistant's local intents are not enough."""

    _attr_should_poll = False
    _attr_supported_features = ConversationEntityFeature(0)
    _attr_name = "Jait"

    def __init__(self, entry: JaitConfigEntry) -> None:
        self._entry = entry
        self._client: JaitClient = entry.runtime_data.client
        self._sessions: dict[str, str] = {}
        self._busy = False
        self._attr_unique_id = f"{entry.entry_id}_conversation"

    @property
    def supported_languages(self) -> list[str] | str:
        """Jait itself is language agnostic, so accept anything Assist sends."""
        return MATCH_ALL

    async def async_added_to_hass(self) -> None:
        """Make this entity selectable as a conversation agent."""
        await super().async_added_to_hass()
        conversation.async_set_agent(self.hass, self._entry, self)

    async def async_will_remove_from_hass(self) -> None:
        """Stop advertising the agent once the entry is unloaded."""
        conversation.async_unset_agent(self.hass, self._entry)
        await super().async_will_remove_from_hass()

    @property
    def _mode(self) -> str:
        return self._entry.options.get(CONF_MODE, DEFAULT_MODE)

    @property
    def _timeout(self) -> int:
        return self._entry.options.get(CONF_TIMEOUT, DEFAULT_TIMEOUT)

    @property
    def _max_speech_chars(self) -> int:
        return self._entry.options.get(CONF_MAX_SPEECH_CHARS, DEFAULT_MAX_SPEECH_CHARS)

    @property
    def _per_device_sessions(self) -> bool:
        return self._entry.options.get(CONF_PER_DEVICE_SESSIONS, DEFAULT_PER_DEVICE_SESSIONS)

    @property
    def _session_prefix(self) -> str:
        return self._entry.options.get(CONF_SESSION_PREFIX, DEFAULT_SESSION_PREFIX)

    async def async_process(self, user_input: ConversationInput) -> ConversationResult:
        """Send the spoken text to Jait and speak the answer."""
        text = (user_input.text or "").strip()
        if not text:
            return self._respond(user_input, "I didn't catch that.")

        if self._busy:
            return self._respond(
                user_input, "Jait is still working on the previous request. Try again in a moment."
            )

        self._busy = True
        try:
            answer = await self._async_ask(user_input, text)
        except JaitAuthError:
            self._entry.async_start_reauth(self.hass)
            return self._error(
                user_input, "I can't log in to Jait. Please check the integration settings."
            )
        except JaitConnectionError:
            return self._error(user_input, "I can't reach Jait right now.")
        except JaitApiError as err:
            _LOGGER.warning("Jait request failed: %s", err)
            return self._error(user_input, "Jait ran into a problem with that request.")
        finally:
            self._busy = False

        if answer.needs_approval:
            return self._respond(
                user_input,
                "Jait is waiting for my approval in the chat before it can do that.",
            )
        if not answer.text:
            return self._respond(user_input, "Jait didn't have an answer for that.")

        return self._respond(user_input, prepare_speech(answer.text, self._max_speech_chars))

    async def _async_ask(self, user_input: ConversationInput, text: str) -> JaitAnswer:
        """Ask Jait, recreating the thread once if it disappeared server-side."""
        key = self._session_key(user_input)
        session_id = await self._async_session_id(key)
        try:
            return await self._client.async_ask(
                text, session_id=session_id, mode=self._mode, timeout=self._timeout
            )
        except JaitSessionNotFound:
            _LOGGER.debug("Jait session %s is gone, creating a new one", session_id)
            self._sessions.pop(key, None)
            session_id = await self._async_session_id(key)
            return await self._client.async_ask(
                text, session_id=session_id, mode=self._mode, timeout=self._timeout
            )

    def _session_key(self, user_input: ConversationInput) -> str:
        """Keep one Jait thread per satellite, or a single shared thread."""
        if not self._per_device_sessions:
            return "shared"
        return user_input.device_id or "shared"

    async def _async_session_id(self, key: str) -> str:
        """Return the Jait thread for a key, creating it on first use."""
        session_id = self._sessions.get(key)
        if session_id is not None:
            return session_id
        name = f"{self._session_prefix}: {key}"[:MAX_SESSION_NAME_LENGTH]
        session_id = await self._client.async_create_session(name)
        self._sessions[key] = session_id
        _LOGGER.debug("Created Jait session %s for %s", session_id, key)
        return session_id

    def _respond(self, user_input: ConversationInput, speech: str) -> ConversationResult:
        """Build a normal spoken answer."""
        response = intent.IntentResponse(language=user_input.language)
        response.async_set_speech(speech)
        return ConversationResult(conversation_id=user_input.conversation_id, response=response)

    def _error(self, user_input: ConversationInput, speech: str) -> ConversationResult:
        """Build a failed answer that Home Assistant can log."""
        response = intent.IntentResponse(language=user_input.language)
        response.async_set_speech(speech)
        response.async_set_error(intent.IntentResponseErrorCode.FAILED_TO_HANDLE, speech)
        return ConversationResult(conversation_id=user_input.conversation_id, response=response)
