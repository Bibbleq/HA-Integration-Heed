"""The actions: how a person, an automation or an agent adds, ends, removes and asks about exceptions."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import voluptuous as vol
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv

from .const import (
    ATTR_AT,
    ATTR_END,
    ATTR_END_DATE,
    ATTR_KIND,
    ATTR_NOTE,
    ATTR_REASON,
    ATTR_ROOMS,
    ATTR_SOURCE,
    ATTR_START,
    ATTR_START_DATE,
    ATTR_SUBJECT,
    ATTR_SUGGESTION_ID,
    ATTR_UID,
    DOMAIN,
    SERVICE_ACCEPT_SUGGESTION,
    SERVICE_ADD,
    SERVICE_DISMISS_SUGGESTION,
    SERVICE_END,
    SERVICE_QUERY,
    SERVICE_REAPPLY,
    SERVICE_REFRESH,
    SERVICE_REMOVE,
    SERVICE_SUGGEST,
)
from .export import resolution_dict

if TYPE_CHECKING:
    from .coordinator import HeedCoordinator

_SPAN = {
    vol.Optional(ATTR_START): cv.datetime,
    vol.Optional(ATTR_END): cv.datetime,
    vol.Optional(ATTR_START_DATE): cv.date,
    vol.Optional(ATTR_END_DATE): cv.date,
}
_WHAT = {vol.Required(ATTR_SUBJECT): cv.string, vol.Required(ATTR_KIND): cv.string}

ADD_SCHEMA = vol.Schema({**_WHAT, **_SPAN, vol.Optional(ATTR_NOTE): cv.string})
SUGGEST_SCHEMA = vol.Schema({**_WHAT, **_SPAN, vol.Optional(ATTR_SOURCE): cv.string, vol.Optional(ATTR_REASON): cv.string})
END_SCHEMA = vol.Schema({vol.Optional(ATTR_SUBJECT): cv.string, vol.Optional(ATTR_KIND): cv.string, vol.Optional(ATTR_UID): cv.string})
REMOVE_SCHEMA = vol.Schema({vol.Required(ATTR_UID): cv.string})
QUERY_SCHEMA = vol.Schema({vol.Optional(ATTR_AT): cv.datetime})
SUGGESTION_SCHEMA = vol.Schema({vol.Required(ATTR_SUGGESTION_ID): cv.string})
REAPPLY_SCHEMA = vol.Schema({vol.Optional(ATTR_ROOMS): vol.All(cv.ensure_list, [cv.string])})
REFRESH_SCHEMA = vol.Schema({})


def _coordinator(hass: HomeAssistant) -> HeedCoordinator:
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    if not entries:
        raise ServiceValidationError("Heed is not set up, or is still starting")
    return entries[0].runtime_data


@callback
def async_register_services(hass: HomeAssistant) -> None:
    async def add(call: ServiceCall) -> ServiceResponse:
        return await _coordinator(hass).async_add(dict(call.data))

    async def end(call: ServiceCall) -> ServiceResponse:
        return await _coordinator(hass).async_end(dict(call.data))

    async def remove(call: ServiceCall) -> ServiceResponse:
        return await _coordinator(hass).async_remove(call.data[ATTR_UID])

    async def query(call: ServiceCall) -> ServiceResponse:
        coordinator = _coordinator(hass)
        at = call.data.get(ATTR_AT)
        resolution = coordinator.resolve_at(at) if at else coordinator.data
        result: dict[str, Any] = resolution_dict(resolution)
        for key, plan in resolution.rooms.items():
            if (room := coordinator.rooms.get(key)) and room.select_entity:
                result["rooms"][key]["select"] = room.select_entity
                result["rooms"][key]["wanted_option"] = coordinator.wanted_option(room, plan)
        result["ok"] = coordinator.read_ok
        result["read_at"] = coordinator.resolved_at.isoformat() if coordinator.resolved_at else None
        result["suggestions"] = coordinator.public_suggestions()
        result["vocabulary"] = {
            subject.name: {"type": subject.type, "kinds": [kind.name for kind in coordinator.vocab.kinds_for(subject)]}
            for subject in coordinator.vocab.subjects.values()
        }
        return result

    async def suggest(call: ServiceCall) -> ServiceResponse:
        return await _coordinator(hass).async_suggest(dict(call.data))

    async def accept_suggestion(call: ServiceCall) -> ServiceResponse:
        return await _coordinator(hass).async_accept_suggestion(call.data[ATTR_SUGGESTION_ID])

    async def dismiss_suggestion(call: ServiceCall) -> ServiceResponse:
        return await _coordinator(hass).async_dismiss_suggestion(call.data[ATTR_SUGGESTION_ID])

    async def reapply(call: ServiceCall) -> ServiceResponse:
        return {"changed": await _coordinator(hass).async_reapply(call.data.get(ATTR_ROOMS))}

    async def refresh(call: ServiceCall) -> None:
        await _coordinator(hass).async_force_refresh()

    optional = SupportsResponse.OPTIONAL
    hass.services.async_register(DOMAIN, SERVICE_ADD, add, ADD_SCHEMA, supports_response=optional)
    hass.services.async_register(DOMAIN, SERVICE_END, end, END_SCHEMA, supports_response=optional)
    hass.services.async_register(DOMAIN, SERVICE_REMOVE, remove, REMOVE_SCHEMA, supports_response=optional)
    hass.services.async_register(DOMAIN, SERVICE_QUERY, query, QUERY_SCHEMA, supports_response=SupportsResponse.ONLY)
    hass.services.async_register(DOMAIN, SERVICE_SUGGEST, suggest, SUGGEST_SCHEMA, supports_response=optional)
    hass.services.async_register(DOMAIN, SERVICE_ACCEPT_SUGGESTION, accept_suggestion, SUGGESTION_SCHEMA, supports_response=optional)
    hass.services.async_register(DOMAIN, SERVICE_DISMISS_SUGGESTION, dismiss_suggestion, SUGGESTION_SCHEMA, supports_response=optional)
    hass.services.async_register(DOMAIN, SERVICE_REAPPLY, reapply, REAPPLY_SCHEMA, supports_response=optional)
    hass.services.async_register(DOMAIN, SERVICE_REFRESH, refresh, REFRESH_SCHEMA)
