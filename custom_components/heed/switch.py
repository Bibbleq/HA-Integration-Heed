"""The one switch: whether room plans are applied to the rooms' selects. Off until someone turns it on."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import HeedCoordinator
from .entity import HeedEntity


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([ApplyRoomPlansSwitch(entry.runtime_data)])


class ApplyRoomPlansSwitch(HeedEntity, SwitchEntity):
    """Off: the integration only reports. On: a room's select follows its plan each time the plan changes."""

    _attr_translation_key = "apply_room_plans"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: HeedCoordinator) -> None:
        super().__init__(coordinator, "apply_room_plans")

    @property
    def is_on(self) -> bool:
        return self.coordinator.apply_enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_apply(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_apply(False)
