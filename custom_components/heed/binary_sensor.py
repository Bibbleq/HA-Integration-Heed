"""Planned empty: the calendar says everyone who counts is out."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import HeedCoordinator
from .entity import HeedEntity


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([PlannedEmptySensor(entry.runtime_data)])


class PlannedEmptySensor(HeedEntity, BinarySensorEntity):
    """A plan, not a measurement: presence still decides whether anyone is in."""

    _attr_translation_key = "planned_empty"

    def __init__(self, coordinator: HeedCoordinator) -> None:
        super().__init__(coordinator, "planned_empty")

    @property
    def is_on(self) -> bool:
        return self.coordinator.data.planned_empty

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data
        out = sorted({status.because or key for key, status in data.people.items() if status.status == "out"})
        return {"planned_return": data.planned_return.isoformat() if data.planned_return else None, "because": out}
