"""Shared fixtures for the HA-level tests: a real local calendar (kept in memory) and a small household."""

from __future__ import annotations

import importlib.util
from datetime import datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

HA_AVAILABLE = importlib.util.find_spec("homeassistant") is not None

if not HA_AVAILABLE:
    # Plain-Python run (no HA installed): only the pure core tests are collected.
    collect_ignore_glob = ["test_*.py"]
else:
    from homeassistant.components.local_calendar.store import LocalCalendarStore
    from homeassistant.core import HomeAssistant
    from homeassistant.setup import async_setup_component
    from homeassistant.util import dt as dt_util
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.heed.const import (
        CONF_ALIASES,
        CONF_CALENDARS,
        CONF_COUNTS_FOR_EMPTY,
        CONF_MEMBERS,
        CONF_NAME,
        CONF_OPTION_GUESTS,
        CONF_OPTION_HOME_DAY,
        CONF_OPTION_NORMAL,
        CONF_SELECT_ENTITY,
        CONF_SUGGEST_CALENDARS,
        CONF_USERS,
        DEFAULTS,
        DOMAIN,
        SUBENTRY_GROUP,
        SUBENTRY_PERSON,
        SUBENTRY_ROOM,
        SUBENTRY_SYSTEM,
    )

CALENDAR = "calendar.exceptions"
SHARED_CALENDAR = "calendar.shared"
OFFICE_SELECT = "input_select.office_profile"
JULES_SELECT = "input_select.julia_bedroom_profile"
HALL_SELECT = "input_select.hall_profile"

# Monday 11 January 2027, mid-morning. January keeps local time and UTC the same.
NOW = "2027-01-11T10:00:00+00:00"


if HA_AVAILABLE:

    class MemoryStore(LocalCalendarStore):
        """The local calendar's file, kept in memory."""

        def __init__(self, hass: HomeAssistant, path: Path) -> None:
            super().__init__(hass, path)
            self.content = ""

        def _load(self) -> str:
            return self.content

        def _store(self, ics_content: str) -> None:
            self.content = ics_content

    @pytest.fixture(autouse=True)
    def auto_enable_custom_integrations(enable_custom_integrations):
        """Enable loading custom_components in every test."""
        yield

    @pytest.fixture(autouse=True)
    def memory_calendar_store():
        with patch("homeassistant.components.local_calendar.LocalCalendarStore", new=MemoryStore):
            yield

    @pytest.fixture
    async def site(hass: HomeAssistant, freezer) -> None:
        """Two local calendars, three profile selects, and the clock on a Monday morning in London."""
        freezer.move_to(NOW)
        await hass.config.async_set_time_zone("Europe/London")
        for name in ("Exceptions", "Shared"):
            entry = MockConfigEntry(domain="local_calendar", data={"calendar_name": name, "storage_key": name.lower().replace(" ", "_")})
            entry.add_to_hass(hass)
            assert await hass.config_entries.async_setup(entry.entry_id)
        assert await async_setup_component(
            hass,
            "input_select",
            {
                "input_select": {
                    "office_profile": {"options": ["Normal", "Holiday", "Guests"], "initial": "Normal"},
                    "julia_bedroom_profile": {"options": ["Normal", "Holiday"], "initial": "Normal"},
                    "hall_profile": {"options": ["Normal"], "initial": "Normal"},
                }
            },
        )
        await hass.async_block_till_done()
        assert hass.states.get(CALENDAR) is not None
        assert hass.states.get(SHARED_CALENDAR) is not None


def _sub(subentry_id: str, subentry_type: str, name: str, **data: Any) -> dict[str, Any]:
    return {
        "subentry_id": subentry_id,
        "subentry_type": subentry_type,
        "title": name,
        "unique_id": None,
        "data": {CONF_NAME: name, CONF_ALIASES: data.pop("aliases", []), **data},
    }


def sample_subentries() -> list[dict[str, Any]]:
    return [
        _sub("p_adam", SUBENTRY_PERSON, "Adam", **{CONF_COUNTS_FOR_EMPTY: True}),
        _sub("p_ivy", SUBENTRY_PERSON, "Ivy", **{CONF_COUNTS_FOR_EMPTY: True}),
        _sub("p_jules", SUBENTRY_PERSON, "Jules", aliases=["Julia"], **{CONF_COUNTS_FOR_EMPTY: True}),
        _sub("p_dylan", SUBENTRY_PERSON, "Dylan", **{CONF_COUNTS_FOR_EMPTY: True}),
        _sub("g_family", SUBENTRY_GROUP, "Family", **{CONF_MEMBERS: ["p_adam", "p_ivy", "p_jules", "p_dylan"]}),
        _sub("g_kids", SUBENTRY_GROUP, "Kids", aliases=["Children"], **{CONF_MEMBERS: ["p_jules", "p_dylan"]}),
        _sub(
            "r_office",
            SUBENTRY_ROOM,
            "Office",
            **{
                CONF_USERS: ["p_adam"],
                CONF_SELECT_ENTITY: OFFICE_SELECT,
                CONF_OPTION_NORMAL: "Normal",
                CONF_OPTION_GUESTS: "Guests",
                CONF_OPTION_HOME_DAY: "Holiday",
            },
        ),
        _sub(
            "r_jules",
            SUBENTRY_ROOM,
            "Julia Bedroom",
            aliases=["Julia's room"],
            **{CONF_USERS: ["p_jules"], CONF_SELECT_ENTITY: JULES_SELECT, CONF_OPTION_NORMAL: "Normal", CONF_OPTION_HOME_DAY: "Holiday"},
        ),
        _sub("r_hall", SUBENTRY_ROOM, "Hall", **{CONF_USERS: [], CONF_SELECT_ENTITY: HALL_SELECT, CONF_OPTION_NORMAL: "Normal"}),
        _sub("r_lounge", SUBENTRY_ROOM, "Living Room", aliases=["Lounge"], **{CONF_USERS: []}),
        _sub("s_cons", SUBENTRY_SYSTEM, "Conservatory"),
    ]


def make_entry(options: dict | None = None, subentries: list | None = None) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title="Heed",
        data={},
        options={**DEFAULTS, CONF_CALENDARS: [CALENDAR], CONF_SUGGEST_CALENDARS: [SHARED_CALENDAR], **(options or {})},
        subentries_data=sample_subentries() if subentries is None else subentries,
    )


async def setup_entry(hass: HomeAssistant, entry: MockConfigEntry | None = None):
    """Set the integration up and hand back its coordinator."""
    entry = entry or make_entry()
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry.runtime_data


def local(text: str) -> datetime:
    return dt_util.parse_datetime(text).replace(tzinfo=dt_util.get_default_time_zone())


async def calendar_event(hass: HomeAssistant, calendar: str, title: str, start: str, end: str) -> None:
    """Add an event the way a person would, straight into a calendar. Dates make it all-day (end not included)."""
    if "T" in start:
        data = {"start_date_time": local(start), "end_date_time": local(end)}
    else:
        data = {"start_date": start, "end_date": end}
    await hass.services.async_call("calendar", "create_event", {"entity_id": calendar, "summary": title, **data}, blocking=True)
    await hass.async_block_till_done()


async def refresh(hass: HomeAssistant) -> None:
    await hass.services.async_call(DOMAIN, "refresh", {}, blocking=True)
    await hass.async_block_till_done()


async def call(hass: HomeAssistant, service: str, **data: Any) -> dict[str, Any]:
    result = await hass.services.async_call(DOMAIN, service, data, blocking=True, return_response=True)
    await hass.async_block_till_done()
    return result
