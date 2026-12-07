"""DataUpdateCoordinator for the custom Nintendo Switch Online integration."""

from __future__ import annotations

from datetime import timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    NintendoAuthError,
    NintendoError,
    NintendoSnapshot,
    NintendoSwitchOnlineClient,
)
from .const import (
    CONF_SCAN_INTERVAL,
    CONF_SESSION_TOKEN,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)


class NintendoSwitchCoordinator(DataUpdateCoordinator[NintendoSnapshot]):
    """Coordinate polling of Nintendo Switch Online Coral v4 API."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        scan_interval = int(
            entry.options.get(
                CONF_SCAN_INTERVAL,
                entry.data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
            )
        )
        self.client = NintendoSwitchOnlineClient(
            session_token=entry.data[CONF_SESSION_TOKEN]
        )
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{entry.entry_id}",
            config_entry=entry,
            update_interval=timedelta(seconds=scan_interval),
        )

    async def _async_update_data(self) -> NintendoSnapshot:
        try:
            return await self.client.async_get_snapshot()
        except NintendoAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except NintendoError as err:
            raise UpdateFailed(str(err)) from err
        except Exception as err:
            raise UpdateFailed(f"Unexpected Nintendo Switch error: {err}") from err
