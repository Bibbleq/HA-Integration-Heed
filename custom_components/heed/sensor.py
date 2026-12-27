"""Sensors: the summary, one per person, room and system, the planned return, and the suggestions waiting."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import SUBENTRY_PERSON, SUBENTRY_ROOM, SUBENTRY_SYSTEM
from .coordinator import HeedCoordinator
from .core.resolve import (
    STATUS_NORMAL,
    STATUS_OFF,
    STATUS_OUT,
    USE_EMPTY,
    USE_GUESTS,
    USE_HOME_DAY,
    USE_IN_USE,
    USE_NORMAL,
    USE_NOT_IN_USE,
    USE_PROFILE,
)
from .entity import HeedEntity
from .export import item_dict, plan_dict, status_dict


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    coordinator: HeedCoordinator = entry.runtime_data
    entities: list[SensorEntity] = [SummarySensor(coordinator), PlannedReturnSensor(coordinator), SuggestionsSensor(coordinator)]
    classes = {SUBENTRY_PERSON: PersonSensor, SUBENTRY_ROOM: RoomSensor, SUBENTRY_SYSTEM: SystemSensor}
    for subentry in entry.subentries.values():
        cls = classes.get(subentry.subentry_type)
        key = coordinator.subject_keys.get(subentry.subentry_id)
        if cls is not None and key is not None:
            entities.append(cls(coordinator, subentry.subentry_id, key, subentry.title))

    # Every entity sits on the one Heed device (a device can belong to only one subentry), so the
    # sensor of a person, room or system that has been removed is cleared out here.
    registry = er.async_get(hass)
    wanted = {entity.unique_id for entity in entities}
    for existing in er.async_entries_for_config_entry(registry, entry.entry_id):
        if existing.domain == "sensor" and existing.unique_id not in wanted:
            registry.async_remove(existing.entity_id)
    async_add_entities(entities)


class SummarySensor(HeedEntity, SensorEntity):
    """How many calendar events are running, with the whole picture in the attributes."""

    _attr_name = None
    _attr_translation_key = "summary"
    _unrecorded_attributes = frozenset({"events", "unrecognised", "today", "tomorrow"})

    def __init__(self, coordinator: HeedCoordinator) -> None:
        super().__init__(coordinator, "summary")

    @property
    def native_value(self) -> int:
        return len(self.coordinator.data.running())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data
        return {
            "now": data.now,
            "today": data.today,
            "tomorrow": data.tomorrow,
            "planned_empty": data.planned_empty,
            "planned_return": data.planned_return.isoformat() if data.planned_return else None,
            "events": [item_dict(item, data.at) for item in data.items],
            "unrecognised": [{"title": u.event.title, "start": u.event.start.isoformat(), "reason": u.reason} for u in data.unrecognised],
            "ok": self.coordinator.read_ok,
            "error": self.coordinator.read_error,
            "read_at": self.coordinator.resolved_at.isoformat() if self.coordinator.resolved_at else None,
        }


class _SubjectSensor(HeedEntity, SensorEntity):
    def __init__(self, coordinator: HeedCoordinator, subentry_id: str, key: str, name: str) -> None:
        super().__init__(coordinator, f"{subentry_id}_status")
        self._key = key
        self._attr_name = name


class PersonSensor(_SubjectSensor):
    """normal, out or off."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = [STATUS_NORMAL, STATUS_OUT, STATUS_OFF]
    _attr_translation_key = "person"

    @property
    def native_value(self) -> str | None:
        status = self.coordinator.data.people.get(self._key)
        return status.status if status else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        status = self.coordinator.data.people.get(self._key)
        return {k: v for k, v in status_dict(status).items() if k != "status"} if status else {}


class SystemSensor(_SubjectSensor):
    """normal, off, or the key of an extra kind."""

    _attr_translation_key = "system"

    @property
    def native_value(self) -> str | None:
        status = self.coordinator.data.systems.get(self._key)
        return status.status if status else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        status = self.coordinator.data.systems.get(self._key)
        return {k: v for k, v in status_dict(status).items() if k != "status"} if status else {}


class RoomSensor(_SubjectSensor):
    """How the room is to be used, and where its select stands against that."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = [USE_NORMAL, USE_GUESTS, USE_IN_USE, USE_NOT_IN_USE, USE_EMPTY, USE_HOME_DAY, USE_PROFILE]
    _attr_translation_key = "room"

    @property
    def native_value(self) -> str | None:
        plan = self.coordinator.data.rooms.get(self._key)
        return plan.use if plan else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        plan = self.coordinator.data.rooms.get(self._key)
        room = self.coordinator.rooms.get(self._key)
        if plan is None or room is None:
            return {}
        attrs = {k: v for k, v in plan_dict(plan).items() if k != "use"}
        if room.select_entity:
            state = self.hass.states.get(room.select_entity) if self.hass else None
            wanted = self.coordinator.wanted_option(room, plan)
            current = state.state if state else None
            attrs.update(
                {
                    "select": room.select_entity,
                    "wanted_option": wanted,
                    "current_option": current,
                    "in_force": current == wanted,
                    "applied_option": self.coordinator.applied.get(self._key),
                }
            )
        return attrs


class PlannedReturnSensor(HeedEntity, SensorEntity):
    """When the first person is due back when the place is planned empty. Unknown when not planned empty, or no time is set."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_translation_key = "planned_return"

    def __init__(self, coordinator: HeedCoordinator) -> None:
        super().__init__(coordinator, "planned_return")

    @property
    def native_value(self) -> datetime | None:
        return self.coordinator.data.planned_return


class SuggestionsSensor(HeedEntity, SensorEntity):
    """Exceptions offered by another calendar or an agent, waiting for a yes or a no."""

    _attr_translation_key = "suggestions"
    _unrecorded_attributes = frozenset({"suggestions"})

    def __init__(self, coordinator: HeedCoordinator) -> None:
        super().__init__(coordinator, "suggestions")

    @property
    def native_value(self) -> int:
        return len(self.coordinator.suggestions)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"suggestions": self.coordinator.public_suggestions()}
