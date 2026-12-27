"""Plain-dict views of a Resolution, for entity attributes and action responses. No Home Assistant imports."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from .core.resolve import Item, Resolution, RoomPlan, SubjectStatus


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def item_dict(item: Item, now: datetime) -> dict[str, Any]:
    event = item.event
    return {
        "title": event.title,
        "key": item.key,
        "subject": item.subject.name,
        "subject_type": item.subject.type,
        "kind": item.kind.name,
        "start": _iso(event.start),
        "end": _iso(event.end),
        "all_day": event.all_day,
        "running": event.running(now),
        "calendar": event.calendar,
        "uid": event.uid,
    }


def status_dict(status: SubjectStatus) -> dict[str, Any]:
    return {
        "status": status.status,
        "active": list(status.active),
        "because": status.because,
        "until": _iso(status.until),
        "today": list(status.today),
        "tomorrow": list(status.tomorrow),
    }


def plan_dict(plan: RoomPlan) -> dict[str, Any]:
    return {"use": plan.use, "because": plan.because, "until": _iso(plan.until), "profile": plan.profile}


def resolution_dict(resolution: Resolution) -> dict[str, Any]:
    """Everything, for the `query` action and diagnostics."""
    return {
        "at": _iso(resolution.at),
        "now": resolution.now,
        "today": resolution.today,
        "tomorrow": resolution.tomorrow,
        "planned_empty": resolution.planned_empty,
        "planned_return": _iso(resolution.planned_return),
        "people": {key: status_dict(status) for key, status in resolution.people.items()},
        "rooms": {key: plan_dict(plan) for key, plan in resolution.rooms.items()},
        "systems": {key: status_dict(status) for key, status in resolution.systems.items()},
        "events": [item_dict(item, resolution.at) for item in resolution.items],
        "unrecognised": [
            {
                "title": u.event.title,
                "start": _iso(u.event.start),
                "end": _iso(u.event.end),
                "calendar": u.event.calendar,
                "reason": u.reason,
            }
            for u in resolution.unrecognised
        ],
    }
