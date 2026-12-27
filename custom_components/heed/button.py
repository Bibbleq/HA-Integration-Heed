"""Reapply: put every room's select on its plan now, whatever was changed by hand."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import HeedCoordinator
from .entity import HeedEntity


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([ReapplyRoomPlansButton(entry.runtime_data)])


class ReapplyRoomPlansButton(HeedEntity, ButtonEntity):
    _attr_translation_key = "reapply_room_plans"

    def __init__(self, coordinator: HeedCoordinator) -> None:
        super().__init__(coordinator, "reapply_room_plans")

    async def async_press(self) -> None:
        await self.coordinator.async_reapply()
