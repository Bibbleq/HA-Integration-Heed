"""Shared entity base: everything hangs off one Heed service device."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import HeedCoordinator


class HeedEntity(CoordinatorEntity[HeedCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: HeedCoordinator, key: str) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="Heed",
            manufacturer="Bibbleq",
            model="Calendar resolver",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def available(self) -> bool:
        # A failed calendar read keeps the last answer on show (and says so in `ok`), so entities stay available.
        return self.coordinator.data is not None
