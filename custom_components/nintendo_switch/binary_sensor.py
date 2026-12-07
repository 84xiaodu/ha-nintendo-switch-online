"""Binary sensor entities for the custom Nintendo Switch Online integration."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import NintendoSwitchConfigEntry
from .api import FriendInfo, _ts_to_iso
from .const import CONF_CREATE_FRIEND_SENSORS, DEFAULT_CREATE_FRIEND_SENSORS
from .coordinator import NintendoSwitchCoordinator
from .sensor import build_device_info


async def async_setup_entry(
    hass: HomeAssistant,
    entry: NintendoSwitchConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Nintendo Switch Online binary sensors (self + friends)."""
    coordinator = entry.runtime_data
    if coordinator is None:
        return

    entities: list[BinarySensorEntity] = [NintendoSelfOnlineBinarySensor(coordinator)]

    create_friends = bool(
        entry.options.get(
            CONF_CREATE_FRIEND_SENSORS, DEFAULT_CREATE_FRIEND_SENSORS
        )
    )
    known_friend_ids: set[str] = set()

    if create_friends:
        for friend in coordinator.data.friends:
            known_friend_ids.add(friend.nsa_id)
            entities.append(NintendoFriendBinarySensor(coordinator, friend.nsa_id))

    async_add_entities(entities)

    if create_friends:

        @callback
        def _async_discover_new_friends() -> None:
            new_entities: list[BinarySensorEntity] = []
            for friend in coordinator.data.friends:
                if friend.nsa_id not in known_friend_ids:
                    known_friend_ids.add(friend.nsa_id)
                    new_entities.append(
                        NintendoFriendBinarySensor(coordinator, friend.nsa_id)
                    )
            if new_entities:
                async_add_entities(new_entities)

        entry.async_on_unload(
            coordinator.async_add_listener(_async_discover_new_friends)
        )


class NintendoSelfOnlineBinarySensor(
    CoordinatorEntity[NintendoSwitchCoordinator], BinarySensorEntity
):
    """Binary sensor indicating whether the user is online on Switch / Switch 2."""

    _attr_has_entity_name = True
    _attr_translation_key = "online"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_icon = "mdi:nintendo-switch"

    def __init__(self, coordinator: NintendoSwitchCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.data.user.nsa_id}_online"

    @property
    def device_info(self) -> DeviceInfo:
        return build_device_info(self.coordinator.data)

    @property
    def is_on(self) -> bool:
        return self.coordinator.data.user.presence.is_online

    @property
    def entity_picture(self) -> str | None:
        user = self.coordinator.data.user
        if user.presence.is_online and user.presence.game and user.presence.game.image_uri:
            return user.presence.game.image_uri
        return user.image_uri

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        presence = self.coordinator.data.user.presence
        game = presence.game
        return {
            "presence_state": presence.state,
            "platform": presence.platform_name,
            "game": game.name if game else None,
            "game_cover": game.image_uri if game else None,
            "game_play_time_hours": game.total_play_time_hours if game else None,
            "updated_at": _ts_to_iso(presence.updated_at),
        }


class NintendoFriendBinarySensor(
    CoordinatorEntity[NintendoSwitchCoordinator], BinarySensorEntity
):
    """Binary sensor for a single Nintendo Switch Online friend."""

    _attr_has_entity_name = True
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_icon = "mdi:account"

    def __init__(
        self, coordinator: NintendoSwitchCoordinator, friend_nsa_id: str
    ) -> None:
        super().__init__(coordinator)
        self._friend_nsa_id = friend_nsa_id
        self._attr_unique_id = (
            f"{coordinator.data.user.nsa_id}_friend_{friend_nsa_id}"
        )

    def _get_friend(self) -> FriendInfo | None:
        for friend in self.coordinator.data.friends:
            if friend.nsa_id == self._friend_nsa_id:
                return friend
        return None

    @property
    def device_info(self) -> DeviceInfo:
        return build_device_info(self.coordinator.data)

    @property
    def available(self) -> bool:
        return super().available and self._get_friend() is not None

    @property
    def name(self) -> str:
        friend = self._get_friend()
        return friend.name if friend else self._friend_nsa_id

    @property
    def is_on(self) -> bool:
        friend = self._get_friend()
        return friend.is_online if friend else False

    @property
    def entity_picture(self) -> str | None:
        friend = self._get_friend()
        if not friend:
            return None
        if friend.is_online and friend.presence.game and friend.presence.game.image_uri:
            return friend.presence.game.image_uri
        return friend.image_uri

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        friend = self._get_friend()
        if not friend:
            return {"nsa_id": self._friend_nsa_id}
        game = friend.presence.game
        return {
            "name": friend.name,
            "nsa_id": friend.nsa_id,
            "presence_state": friend.presence.state,
            "platform": friend.presence.platform_name,
            "is_favorite": friend.is_favorite,
            "note": friend.note,
            "avatar": friend.image_uri,
            "game": game.name if game else None,
            "game_cover": game.image_uri if game else None,
            "game_play_time_hours": game.total_play_time_hours if game else None,
            "game_sys_description": game.sys_description if game else None,
            "updated_at": _ts_to_iso(friend.presence.updated_at),
            "logout_at": _ts_to_iso(friend.presence.logout_at),
        }
