"""Suggestions: offered by another calendar or by an agent, never added without a yes."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import async_capture_events

from custom_components.heed.const import EVENT_SUGGESTION_ADDED

from .conftest import CALENDAR, SHARED_CALENDAR, calendar_event, call, local, refresh, setup_entry


def suggestions(hass: HomeAssistant) -> list[dict]:
    return hass.states.get("sensor.heed_suggestions").attributes["suggestions"]


async def test_a_readable_title_in_the_family_calendar_is_offered_not_added(hass: HomeAssistant, site) -> None:
    await calendar_event(hass, SHARED_CALENDAR, "Adam - Out", "2027-01-14", "2027-01-16")
    await calendar_event(hass, SHARED_CALENDAR, "Swimming lesson", "2027-01-13T17:00:00", "2027-01-13T18:00:00")
    events = async_capture_events(hass, EVENT_SUGGESTION_ADDED)
    await setup_entry(hass)

    assert hass.states.get("sensor.heed_suggestions").state == "1"
    (suggestion,) = suggestions(hass)
    assert suggestion["title"] == "Adam - Out" and suggestion["all_day"] is True
    assert suggestion["source"] == SHARED_CALENDAR and suggestion["reason"] == "'Adam - Out' in Shared"
    assert len(events) == 1 and events[0].data["id"] == suggestion["id"]
    # Nothing has changed: the exceptions calendar is untouched.
    assert (await call(hass, "query"))["events"] == []
    # An unreadable title in a calendar we only take suggestions from is nobody's problem.
    assert hass.states.get("sensor.heed").attributes["unrecognised"] == []


async def test_accepting_adds_it_to_the_exceptions_calendar(hass: HomeAssistant, site) -> None:
    await calendar_event(hass, SHARED_CALENDAR, "Adam - Out", "2027-01-12", "2027-01-14")
    await setup_entry(hass)
    (suggestion,) = suggestions(hass)
    assert await call(hass, "accept_suggestion", suggestion_id=suggestion["id"]) == {"added": "Adam - Out"}

    assert suggestions(hass) == []
    result = await call(hass, "query")
    assert [e["title"] for e in result["events"]] == ["Adam - Out"]
    assert result["events"][0]["calendar"] == CALENDAR and result["events"][0]["all_day"] is True
    assert result["events"][0]["start"] == local("2027-01-12T00:00:00").isoformat()
    assert result["events"][0]["end"] == local("2027-01-14T00:00:00").isoformat()
    # It is not offered again now the calendar says it.
    await refresh(hass)
    assert suggestions(hass) == []


async def test_dismissing_is_remembered(hass: HomeAssistant, site, hass_storage) -> None:
    await calendar_event(hass, SHARED_CALENDAR, "Ivy - Out", "2027-01-13T09:00:00", "2027-01-13T19:00:00")
    coordinator = await setup_entry(hass)
    (suggestion,) = suggestions(hass)
    assert await call(hass, "dismiss_suggestion", suggestion_id=suggestion["id"]) == {"dismissed": "Ivy - Out"}
    await refresh(hass)
    assert suggestions(hass) == []

    # It survives a restart.
    entry = coordinator.config_entry
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert suggestions(hass) == []
    assert (await call(hass, "query"))["events"] == []


async def test_an_agent_can_suggest(hass: HomeAssistant, site) -> None:
    await setup_entry(hass)
    result = await call(
        hass,
        "suggest",
        subject="Adam",
        kind="Out",
        start_date="2027-02-03",
        end_date="2027-02-04",
        source="Assistant",
        reason="Flight on the 3rd",
    )
    assert result["filed"] is True and result["title"] == "Adam - Out"
    (suggestion,) = suggestions(hass)
    assert suggestion["source"] == "Assistant" and suggestion["reason"] == "Flight on the 3rd"
    assert "signature" not in suggestion

    again = await call(hass, "suggest", subject="Adam", kind="Out", start_date="2027-02-03", end_date="2027-02-04")
    assert again["filed"] is False
    assert len(suggestions(hass)) == 1


async def test_nothing_is_suggested_that_the_calendar_already_says(hass: HomeAssistant, site) -> None:
    await calendar_event(hass, CALENDAR, "Family - Out", "2027-01-12", "2027-01-15")
    await calendar_event(hass, SHARED_CALENDAR, "Ivy - Away", "2027-01-13", "2027-01-14")
    await setup_entry(hass)
    assert suggestions(hass) == []
    result = await call(hass, "suggest", subject="Adam", kind="Out", start_date="2027-01-13")
    assert result["filed"] is False


async def test_a_suggestion_whose_time_has_passed_is_dropped(hass: HomeAssistant, site, freezer) -> None:
    await setup_entry(hass)
    await call(hass, "suggest", subject="Ivy", kind="Up late", start="2027-01-11 20:00:00", end="2027-01-11 23:30:00")
    assert len(suggestions(hass)) == 1
    freezer.move_to("2027-01-12T08:00:00+00:00")
    await refresh(hass)
    assert suggestions(hass) == []


async def test_what_the_family_calendar_holds_today(hass: HomeAssistant, site) -> None:
    """Titles as they are written in the family calendar: some read by themselves, the looser ones need an agent."""
    await calendar_event(hass, SHARED_CALENDAR, "Jules Inset Day", "2027-01-15", "2027-01-16")
    await calendar_event(hass, SHARED_CALENDAR, "Ivy away?", "2027-01-18", "2027-01-19")
    await calendar_event(hass, SHARED_CALENDAR, "Ivy Away Work - Confirmed", "2027-01-20", "2027-01-21")
    await calendar_event(hass, SHARED_CALENDAR, "Julia - School trip", "2027-01-15", "2027-01-18")
    await setup_entry(hass)
    assert [s["title"] for s in suggestions(hass)] == ["Jules - Off"]

    # The agent reads the rest and files what it is sure of, with its reasoning.
    await call(
        hass,
        "suggest",
        subject="Jules",
        kind="Out",
        start_date="2027-01-15",
        end_date="2027-01-17",
        source="Agent",
        reason="'Julia - School trip' in Shared",
    )
    assert [s["title"] for s in suggestions(hass)] == ["Jules - Off", "Jules - Out"]


async def test_the_summary_counts_events_not_people(hass: HomeAssistant, site) -> None:
    await calendar_event(hass, CALENDAR, "Family - Out", "2027-01-11T06:00:00", "2027-01-14T17:30:00")
    await calendar_event(hass, CALENDAR, "Ivy - Holiday", "2027-01-08", "2027-01-20")
    await setup_entry(hass)
    summary = hass.states.get("sensor.heed")
    assert summary.state == "2"
    assert summary.attributes["now"] == ["adam:out", "dylan:out", "family:out", "ivy:off", "ivy:out", "jules:out"]
    assert hass.states.get("sensor.heed_ivy").state == "out"  # Out beats Off
