"""Sensor entities for the custom Nintendo Switch Online integration."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import NintendoSwitchConfigEntry
from .api import NintendoSnapshot, _ts_to_iso
from .const import DOMAIN
from .coordinator import NintendoSwitchCoordinator


def build_device_info(snapshot: NintendoSnapshot) -> DeviceInfo:
    """Build shared DeviceInfo for a Nintendo Switch Online account."""
    return DeviceInfo(
        identifiers={(DOMAIN, snapshot.user.nsa_id)},
        name=f"Nintendo Switch ({snapshot.user.name})",
        manufacturer="Nintendo",
        model="Nintendo Switch Online",
        sw_version=f"NSO {snapshot.znca_version}",
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: NintendoSwitchConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Nintendo Switch Online sensors."""
    coordinator = entry.runtime_data
    if coordinator is None:
        return

    async_add_entities(
        [
            NintendoStatusSensor(coordinator),
            NintendoCurrentGameSensor(coordinator),
            NintendoOnlineFriendsSensor(coordinator),
            NintendoPlayLogSensor(coordinator),
        ]
    )


class _BaseNintendoSensor(
    CoordinatorEntity[NintendoSwitchCoordinator], SensorEntity
):
    """Base entity for Nintendo Switch Online sensors."""

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: NintendoSwitchCoordinator, suffix: str
    ) -> None:
        super().__init__(coordinator)
        nsa_id = coordinator.data.user.nsa_id
        self._attr_unique_id = f"{nsa_id}_{suffix}"

    @property
    def device_info(self) -> DeviceInfo:
        return build_device_info(self.coordinator.data)


class NintendoStatusSensor(_BaseNintendoSensor):
    """Main presence status sensor (playing / online / inactive / offline)."""

    _attr_translation_key = "status"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["playing", "online", "inactive", "offline"]
    _attr_icon = "mdi:nintendo-switch"

    def __init__(self, coordinator: NintendoSwitchCoordinator) -> None:
        super().__init__(coordinator, "status")

    @property
    def native_value(self) -> str:
        state = self.coordinator.data.user.presence.state.lower()
        return state if state in self._attr_options else "offline"

    @property
    def entity_picture(self) -> str | None:
        user = self.coordinator.data.user
        if user.presence.is_online and user.presence.game and user.presence.game.image_uri:
            return user.presence.game.image_uri
        return user.image_uri

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        snap = self.coordinator.data
        user = snap.user
        presence = user.presence
        game = presence.game
        online_friends = snap.online_friends
        return {
            "nickname": user.name,
            "friend_code": user.friend_code,
            "nsa_id": user.nsa_id,
            "presence_state": presence.state,
            "platform": presence.platform_name,
            "avatar": user.image_uri,
            "game": game.name if game else None,
            "game_cover": game.image_uri if game else None,
            "game_play_time_hours": game.total_play_time_hours if game else None,
            "game_sys_description": game.sys_description if game else None,
            "updated_at": _ts_to_iso(presence.updated_at),
            "logout_at": _ts_to_iso(presence.logout_at),
            "friends_online_count": len(online_friends),
            "friends_total": len(snap.friends),
            "friends_online": [f.to_summary_dict() for f in online_friends],
            "recent_games": [g.to_dict() for g in snap.play_log[:10]],
            "znca_version": snap.znca_version,
        }


class NintendoCurrentGameSensor(_BaseNintendoSensor):
    """Currently played Nintendo Switch / Switch 2 game sensor."""

    _attr_translation_key = "current_game"
    _attr_icon = "mdi:gamepad-variant"

    def __init__(self, coordinator: NintendoSwitchCoordinator) -> None:
        super().__init__(coordinator, "current_game")

    @property
    def native_value(self) -> str | None:
        presence = self.coordinator.data.user.presence
        if presence.is_online and presence.game:
            return presence.game.name
        return None

    @property
    def entity_picture(self) -> str | None:
        presence = self.coordinator.data.user.presence
        if presence.is_online and presence.game:
            return presence.game.image_uri
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        presence = self.coordinator.data.user.presence
        game = presence.game if presence.is_online else None
        return {
            "presence_state": presence.state,
            "platform": presence.platform_name,
            "cover": game.image_uri if game else None,
            "shop_uri": game.shop_uri if game else None,
            "play_time_minutes": game.total_play_time_minutes if game else None,
            "play_time_hours": game.total_play_time_hours if game else None,
            "first_played_at": _ts_to_iso(game.first_played_at) if game else None,
            "sys_description": game.sys_description if game else None,
        }


class NintendoOnlineFriendsSensor(_BaseNintendoSensor):
    """Number of currently online Nintendo Switch friends."""

    _attr_translation_key = "online_friends"
    _attr_icon = "mdi:account-group"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: NintendoSwitchCoordinator) -> None:
        super().__init__(coordinator, "online_friends")

    @property
    def native_value(self) -> int:
        return len(self.coordinator.data.online_friends)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        snap = self.coordinator.data
        return {
            "total_friends": len(snap.friends),
            "online_friends": [f.to_summary_dict() for f in snap.online_friends],
            "all_friends": [f.to_summary_dict() for f in snap.friends],
        }


class NintendoPlayLogSensor(_BaseNintendoSensor):
    """Most recently played game + full recent play log."""

    _attr_translation_key = "play_log"
    _attr_icon = "mdi:history"

    def __init__(self, coordinator: NintendoSwitchCoordinator) -> None:
        super().__init__(coordinator, "play_log")

    @property
    def native_value(self) -> str | None:
        play_log = self.coordinator.data.play_log
        if play_log:
            return play_log[0].name
        return None

    @property
    def entity_picture(self) -> str | None:
        play_log = self.coordinator.data.play_log
        if play_log:
            return play_log[0].image_uri
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        play_log = self.coordinator.data.play_log
        return {
            "games_count": len(play_log),
            "games": [g.to_dict() for g in play_log],
        }
