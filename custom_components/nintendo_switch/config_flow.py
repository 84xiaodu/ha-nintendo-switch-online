"""Config flow and options flow for custom Nintendo Switch Online integration."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import (
    NintendoAccountAuth,
    NintendoAuthError,
    NintendoConnectionError,
    NintendoNoNsaError,
    NintendoSwitchOnlineClient,
)
from .const import (
    CONF_CREATE_FRIEND_SENSORS,
    CONF_NICKNAME,
    CONF_NSA_ID,
    CONF_REDIRECT_URL,
    CONF_SCAN_INTERVAL,
    CONF_SESSION_TOKEN,
    DEFAULT_CREATE_FRIEND_SENSORS,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)


class NintendoSwitchConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Nintendo Switch Online."""

    VERSION = 2

    def __init__(self) -> None:
        self._auth_url: str | None = None
        self._state: str | None = None
        self._verifier: str | None = None
        self._reauth_entry: ConfigEntry | None = None

    def _ensure_auth_challenge(self, force_new: bool = False) -> str:
        if force_new or not self._auth_url or not self._verifier:
            self._auth_url, self._state, self._verifier = (
                NintendoAccountAuth.generate_auth_url()
            )
        return self._auth_url

    async def _async_validate_callback(
        self, redirect_url: str
    ) -> tuple[str, str, str]:
        """Validate redirect URL and return (session_token, nsa_id, nickname)."""
        code = NintendoAccountAuth.parse_callback_url(
            redirect_url, expected_state=self._state
        )
        client = NintendoSwitchOnlineClient()
        try:
            session_token = await client.async_exchange_session_token(
                code, self._verifier or ""
            )
            self_user = await client.async_login()
            return session_token, self_user.nsa_id, self_user.name
        finally:
            await client.async_close()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial Nintendo Account login step."""
        errors: dict[str, str] = {}
        auth_url = self._ensure_auth_challenge()

        if user_input is not None:
            redirect_url = str(user_input.get(CONF_REDIRECT_URL, "")).strip()
            scan_interval = int(
                user_input.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
            )
            try:
                session_token, nsa_id, nickname = await self._async_validate_callback(
                    redirect_url
                )
            except NintendoNoNsaError as err:
                _LOGGER.warning("Nintendo account has no linked Switch user: %s", err)
                errors["base"] = "nsa_not_linked"
                auth_url = self._ensure_auth_challenge(force_new=True)
            except NintendoAuthError as err:
                _LOGGER.warning("Nintendo Switch auth failed: %s", err)
                errors["base"] = "invalid_auth"
                auth_url = self._ensure_auth_challenge(force_new=True)
            except NintendoConnectionError as err:
                _LOGGER.warning("Nintendo Switch connection error: %s", err)
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected error during Nintendo Switch config flow")
                errors["base"] = "unknown"
            else:
                await self.async_set_unique_id(nsa_id)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=f"Nintendo Switch ({nickname})",
                    data={
                        CONF_SESSION_TOKEN: session_token,
                        CONF_NSA_ID: nsa_id,
                        CONF_NICKNAME: nickname,
                    },
                    options={
                        CONF_SCAN_INTERVAL: scan_interval,
                        CONF_CREATE_FRIEND_SENSORS: DEFAULT_CREATE_FRIEND_SENSORS,
                    },
                )

        schema = vol.Schema(
            {
                vol.Required(CONF_REDIRECT_URL): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.TEXT)
                ),
                vol.Optional(
                    CONF_SCAN_INTERVAL, default=DEFAULT_SCAN_INTERVAL
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=MIN_SCAN_INTERVAL,
                        max=MAX_SCAN_INTERVAL,
                        step=10,
                        mode=NumberSelectorMode.BOX,
                        unit_of_measurement="s",
                    )
                ),
            }
        )

        return self.async_show_form(
            step_id="user",
            data_schema=schema,
            errors=errors,
            description_placeholders={"auth_url": auth_url},
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Handle reauthentication when Nintendo revokes the session token."""
        self._reauth_entry = self.hass.config_entries.async_get_entry(
            self.context["entry_id"]
        )
        self._ensure_auth_challenge(force_new=True)
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm reauthentication by pasting a fresh callback URL."""
        errors: dict[str, str] = {}
        auth_url = self._ensure_auth_challenge()

        if user_input is not None:
            redirect_url = str(user_input.get(CONF_REDIRECT_URL, "")).strip()
            try:
                session_token, nsa_id, nickname = await self._async_validate_callback(
                    redirect_url
                )
            except NintendoNoNsaError:
                errors["base"] = "nsa_not_linked"
                auth_url = self._ensure_auth_challenge(force_new=True)
            except NintendoAuthError as err:
                _LOGGER.warning("Nintendo Switch reauth failed: %s", err)
                errors["base"] = "invalid_auth"
                auth_url = self._ensure_auth_challenge(force_new=True)
            except NintendoConnectionError as err:
                _LOGGER.warning("Nintendo Switch reauth connection error: %s", err)
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected error during Nintendo Switch reauth")
                errors["base"] = "unknown"
            else:
                if self._reauth_entry is not None:
                    return self.async_update_reload_and_abort(
                        self._reauth_entry,
                        data_updates={
                            CONF_SESSION_TOKEN: session_token,
                            CONF_NSA_ID: nsa_id,
                            CONF_NICKNAME: nickname,
                        },
                    )
                return self.async_abort(reason="reauth_successful")

        schema = vol.Schema(
            {
                vol.Required(CONF_REDIRECT_URL): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.TEXT)
                ),
            }
        )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=schema,
            errors=errors,
            description_placeholders={"auth_url": auth_url},
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow handler."""
        return NintendoSwitchOptionsFlow()


class NintendoSwitchOptionsFlow(OptionsFlow):
    """Options flow for Nintendo Switch Online."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage polling interval and per-friend binary sensors."""
        if user_input is not None:
            return self.async_create_entry(
                data={
                    CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL]),
                    CONF_CREATE_FRIEND_SENSORS: bool(
                        user_input[CONF_CREATE_FRIEND_SENSORS]
                    ),
                }
            )

        current_interval = int(
            self.config_entry.options.get(
                CONF_SCAN_INTERVAL,
                self.config_entry.data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
            )
        )
        current_friends = bool(
            self.config_entry.options.get(
                CONF_CREATE_FRIEND_SENSORS, DEFAULT_CREATE_FRIEND_SENSORS
            )
        )

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_SCAN_INTERVAL, default=current_interval
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=MIN_SCAN_INTERVAL,
                        max=MAX_SCAN_INTERVAL,
                        step=10,
                        mode=NumberSelectorMode.BOX,
                        unit_of_measurement="s",
                    )
                ),
                vol.Required(
                    CONF_CREATE_FRIEND_SENSORS, default=current_friends
                ): BooleanSelector(),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
