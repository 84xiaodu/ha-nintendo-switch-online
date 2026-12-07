"""Custom Nintendo Switch Online (NSO 3.6.0 / Coral v4) integration."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import CoreState, Event, HomeAssistant

from .const import PLATFORMS
from .coordinator import NintendoSwitchCoordinator

_LOGGER = logging.getLogger(__name__)

type NintendoSwitchConfigEntry = ConfigEntry[NintendoSwitchCoordinator | None]


async def async_setup_entry(
    hass: HomeAssistant, entry: NintendoSwitchConfigEntry
) -> bool:
    """Set up Nintendo Switch Online from a config entry (deferred during boot)."""
    if hass.state is not CoreState.running:
        _LOGGER.debug(
            "Deferring Nintendo Switch Online setup (%s) until Home Assistant starts",
            entry.entry_id,
        )
        entry.runtime_data = None

        def _schedule_reload(_event: Event) -> None:
            hass.config_entries.async_schedule_reload(entry.entry_id)

        unsub = hass.bus.async_listen_once(
            EVENT_HOMEASSISTANT_STARTED, _schedule_reload
        )
        entry.async_on_unload(unsub)
        return True

    coordinator = NintendoSwitchCoordinator(hass, entry)
    try:
        await coordinator.async_config_entry_first_refresh()
    except Exception:
        await coordinator.client.async_close()
        raise

    entry.runtime_data = coordinator
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _async_options_updated(
    hass: HomeAssistant, entry: NintendoSwitchConfigEntry
) -> None:
    """Reload entry when options change."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(
    hass: HomeAssistant, entry: NintendoSwitchConfigEntry
) -> bool:
    """Unload a config entry cleanly."""
    coordinator = entry.runtime_data
    if coordinator is None:
        return True

    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    await coordinator.client.async_close()
    entry.runtime_data = None
    return unload_ok
