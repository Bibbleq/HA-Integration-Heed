"""Diagnostics: the settings, the vocabulary and the last resolution. Event notes are left out."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .coordinator import HeedCoordinator
from .export import resolution_dict


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    coordinator: HeedCoordinator = entry.runtime_data
    return {
        "options": dict(entry.options),
        "subentries": [
            {"type": subentry.subentry_type, "title": subentry.title, "data": dict(subentry.data)} for subentry in entry.subentries.values()
        ],
        "read_ok": coordinator.read_ok,
        "read_error": coordinator.read_error,
        "read_at": coordinator.resolved_at.isoformat() if coordinator.resolved_at else None,
        "apply_room_plans": coordinator.apply_enabled,
        "applied": dict(coordinator.applied),
        "known_profiles": dict(coordinator.known_profiles),
        "suggestions": coordinator.public_suggestions(),
        "dismissed": len(coordinator.dismissed),
        "resolution": resolution_dict(coordinator.data) if coordinator.data else None,
    }
