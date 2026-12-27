"""Reading and writing calendar entities.

Reads go through the calendar entity itself, not the `calendar.get_events` action, because the action's response has
no uid and ending or removing an event needs one.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any

from homeassistant.components.calendar import CalendarEntity, CalendarEntityFeature
from homeassistant.components.calendar.const import DATA_COMPONENT
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from .core.resolve import RawEvent


class CalendarUnavailable(HomeAssistantError):
    """The calendar entity is not there to be read."""


def _entity(hass: HomeAssistant, entity_id: str) -> CalendarEntity:
    component = hass.data.get(DATA_COMPONENT)
    entity = component.get_entity(entity_id) if component else None
    if entity is None:
        raise CalendarUnavailable(f"Calendar {entity_id} is not available")
    return entity


def _aware(value: date | datetime) -> datetime:
    """A date becomes local midnight; a datetime is put in local time."""
    if isinstance(value, datetime):
        return dt_util.as_local(value)
    return datetime.combine(value, time(0), dt_util.get_default_time_zone())


async def async_read(hass: HomeAssistant, entity_id: str, start: datetime, end: datetime) -> list[RawEvent]:
    entity = _entity(hass, entity_id)
    events = await entity.async_get_events(hass, start, end)
    return [
        RawEvent(
            title=event.summary or "",
            start=_aware(event.start),
            end=_aware(event.end),
            all_day=event.all_day,
            calendar=entity_id,
            uid=event.uid,
            recurrence_id=event.recurrence_id,
            description=event.description,
        )
        for event in events
    ]


def _supports(entity: CalendarEntity, feature: CalendarEntityFeature, entity_id: str, what: str) -> None:
    if not (entity.supported_features or 0) & feature:
        raise HomeAssistantError(f"Calendar {entity_id} does not allow events to be {what}")


async def async_create(
    hass: HomeAssistant, entity_id: str, title: str, start: date | datetime, end: date | datetime, description: str | None = None
) -> None:
    """Add an event. Dates make an all-day event (end not included); datetimes a timed one."""
    entity = _entity(hass, entity_id)
    _supports(entity, CalendarEntityFeature.CREATE_EVENT, entity_id, "added")
    params: dict[str, Any] = {"summary": title, "dtstart": start, "dtend": end}
    if description:
        params["description"] = description
    await entity.async_create_event(**params)


async def async_delete(hass: HomeAssistant, event: RawEvent) -> None:
    entity = _entity(hass, event.calendar)
    _supports(entity, CalendarEntityFeature.DELETE_EVENT, event.calendar, "removed")
    if not event.uid:
        raise HomeAssistantError(f"'{event.title}' has no id, so it cannot be removed from here")
    await entity.async_delete_event(event.uid, recurrence_id=event.recurrence_id)


async def async_end(hass: HomeAssistant, event: RawEvent, now: datetime) -> str:
    """End a running event now. Returns "ended" or "removed" (an event that would have no length left is removed)."""
    entity = _entity(hass, event.calendar)
    if not event.uid:
        raise HomeAssistantError(f"'{event.title}' has no id, so it cannot be ended from here")
    if event.all_day:
        # An all-day event cannot stop part-way through a day: it stops covering today.
        start, new_end = event.start.date(), now.date()
    else:
        start, new_end = event.start, now.replace(second=0, microsecond=0)
    if new_end <= start:
        await async_delete(hass, event)
        return "removed"
    _supports(entity, CalendarEntityFeature.UPDATE_EVENT, event.calendar, "changed")
    changed: dict[str, Any] = {"summary": event.title, "dtstart": start, "dtend": new_end}
    if event.description:
        changed["description"] = event.description
    await entity.async_update_event(event.uid, changed, recurrence_id=event.recurrence_id)
    return "ended"


def all_day_span(first: date, last: date) -> tuple[date, date]:
    """Calendar dates for an all-day event covering `first` to `last`, both included."""
    return first, last + timedelta(days=1)
