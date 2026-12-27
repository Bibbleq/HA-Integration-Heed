"""The actions a person, an automation or an agent uses, against a real local calendar."""

from __future__ import annotations

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import issue_registry as ir

from custom_components.heed.const import DOMAIN

from .conftest import CALENDAR, calendar_event, call, local, refresh, setup_entry


async def test_add_whole_days(hass: HomeAssistant, site) -> None:
    await setup_entry(hass)
    result = await call(hass, "add", subject="ivy", kind="away", start_date="2027-01-11", end_date="2027-01-12", note="Work trip")
    assert result["title"] == "Ivy - Out" and result["key"] == "ivy:out" and result["all_day"] is True
    assert result["calendar"] == CALENDAR

    ivy = hass.states.get("sensor.heed_ivy")
    assert ivy.state == "out"
    # Both days are covered: the last day given is included.
    assert ivy.attributes["until"] == local("2027-01-13T00:00:00").isoformat()
    assert ivy.attributes["tomorrow"] == ["out"]
    assert hass.states.get(CALENDAR).attributes["message"] == "Ivy - Out"


async def test_add_part_of_a_day_starts_now_when_no_start_is_given(hass: HomeAssistant, site) -> None:
    await setup_entry(hass)
    result = await call(hass, "add", subject="Office", kind="Guests", end="2027-01-11 21:00:00")
    assert result["title"] == "Office - Guests" and result["all_day"] is False
    assert result["start"] == local("2027-01-11T10:00:00").isoformat()
    office = hass.states.get("sensor.heed_office")
    assert office.state == "guests" and office.attributes["wanted_option"] == "Guests"


async def test_a_group_and_a_room_profile_can_be_added(hass: HomeAssistant, site) -> None:
    await setup_entry(hass)
    await call(hass, "add", subject="Family", kind="Out", start="2027-01-11 09:00:00", end="2027-01-11 18:00:00")
    assert hass.states.get("binary_sensor.heed_planned_empty").state == "on"
    # Holiday is one of the Office select's own options, so it is a kind the Office can take.
    await call(hass, "add", subject="Office", kind="Holiday", start_date="2027-01-11")
    office = hass.states.get("sensor.heed_office")
    assert office.state == "profile" and office.attributes["profile"] == "Holiday"


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({"subject": "Bob", "kind": "Out", "start_date": "2027-01-11"}, "'Bob' is not known. Known: Adam, Conservatory"),
        ({"subject": "Ivy", "kind": "Guests", "start_date": "2027-01-11"}, "is not a kind Ivy can take. It can take: Out, Off, Up late"),
        ({"subject": "Ivy", "kind": "Out"}, "Say when it ends"),
        ({"subject": "Ivy", "kind": "Out", "start_date": "2027-01-12", "end_date": "2027-01-11"}, "end date is before"),
        ({"subject": "Ivy", "kind": "Out", "start_date": "2027-01-12", "end": "2027-01-12 10:00:00"}, "not both"),
        ({"subject": "Ivy", "kind": "Out", "start": "2027-01-12 10:00:00", "end": "2027-01-12 09:00:00"}, "not after the start"),
    ],
)
async def test_add_says_what_is_wrong(hass: HomeAssistant, site, data, message) -> None:
    await setup_entry(hass)
    with pytest.raises(ServiceValidationError, match=message):
        await call(hass, "add", **data)
    assert hass.states.get("sensor.heed").state == "0"


async def test_query_gives_an_agent_everything_it_needs(hass: HomeAssistant, site) -> None:
    await setup_entry(hass)
    await call(hass, "add", subject="Adam", kind="Off", start_date="2027-01-12")
    result = await call(hass, "query")
    assert result["ok"] is True
    assert result["now"] == [] and result["tomorrow"] == ["adam:off"]
    assert result["people"]["adam"]["status"] == "normal"
    assert result["rooms"]["office"]["select"] == "input_select.office_profile"
    assert result["events"][0]["uid"]
    assert result["vocabulary"]["Office"] == {"type": "room", "kinds": ["Guests", "In use", "Not in use", "Normal", "Holiday"]}
    assert result["vocabulary"]["Family"]["type"] == "group"

    tomorrow = await call(hass, "query", at="2027-01-12 15:00:00")
    assert tomorrow["now"] == ["adam:off"]
    assert tomorrow["rooms"]["office"]["use"] == "home_day" and tomorrow["rooms"]["office"]["wanted_option"] == "Holiday"


async def test_end_stops_a_part_day_event_at_this_minute(hass: HomeAssistant, site) -> None:
    await calendar_event(hass, CALENDAR, "Ivy - Out", "2027-01-11T08:00:00", "2027-01-11T20:00:00")
    await setup_entry(hass)
    result = await call(hass, "end", subject="Ivy")
    assert result == {"ended": [{"title": "Ivy - Out", "result": "ended"}]}
    assert hass.states.get("sensor.heed_ivy").state == "normal"
    # The event is kept as a record of what happened, shortened to now.
    events = await hass.services.async_call(
        "calendar",
        "get_events",
        {"entity_id": CALENDAR, "start_date_time": local("2027-01-11T00:00:00"), "end_date_time": local("2027-01-12T00:00:00")},
        blocking=True,
        return_response=True,
    )
    (event,) = events[CALENDAR]["events"]
    assert (event["summary"], event["start"], event["end"]) == ("Ivy - Out", "2027-01-11T08:00:00+00:00", "2027-01-11T10:00:00+00:00")


async def test_end_of_whole_days_stops_covering_today(hass: HomeAssistant, site) -> None:
    await calendar_event(hass, CALENDAR, "Adam - Off", "2027-01-09", "2027-01-15")
    await calendar_event(hass, CALENDAR, "Ivy - Off", "2027-01-11", "2027-01-13")
    await setup_entry(hass)
    assert await call(hass, "end", subject="Adam", kind="Holiday") == {"ended": [{"title": "Adam - Off", "result": "ended"}]}
    # One that only started today has nothing left, so it goes.
    assert await call(hass, "end", subject="Ivy") == {"ended": [{"title": "Ivy - Off", "result": "removed"}]}
    summary = hass.states.get("sensor.heed")
    assert summary.state == "0" and summary.attributes["tomorrow"] == []


async def test_end_only_touches_the_kind_asked_for_and_a_group_event_ends_for_the_group(hass: HomeAssistant, site) -> None:
    await calendar_event(hass, CALENDAR, "Ivy - Up late", "2027-01-11T09:00:00", "2027-01-11T23:00:00")
    await calendar_event(hass, CALENDAR, "Family - Out", "2027-01-11T09:00:00", "2027-01-11T18:00:00")
    await setup_entry(hass)
    with pytest.raises(ServiceValidationError, match="Nothing matching is running"):
        await call(hass, "end", subject="Ivy", kind="Off")
    # Ivy has no Out of her own: the Out is the family's, and ends as the family's.
    with pytest.raises(ServiceValidationError, match="Nothing matching is running"):
        await call(hass, "end", subject="Ivy", kind="Out")
    await call(hass, "end", subject="Family", kind="Out")
    assert hass.states.get("sensor.heed").attributes["now"] == ["ivy:up_late"]
    with pytest.raises(ServiceValidationError, match="Give a uid, or a subject"):
        await call(hass, "end")


async def test_remove_and_end_by_uid(hass: HomeAssistant, site) -> None:
    await setup_entry(hass)
    await call(hass, "add", subject="Ivy", kind="Out", start_date="2027-01-20", end_date="2027-01-21")
    await call(hass, "add", subject="Adam", kind="Out", end="2027-01-11 19:00:00")
    by_title = {event["title"]: event["uid"] for event in (await call(hass, "query"))["events"]}
    assert await call(hass, "remove", uid=by_title["Ivy - Out"]) == {"removed": "Ivy - Out"}
    assert await call(hass, "end", uid=by_title["Adam - Out"]) == {"ended": [{"title": "Adam - Out", "result": "removed"}]}
    assert (await call(hass, "query"))["events"] == []
    with pytest.raises(ServiceValidationError, match="No event with uid nope"):
        await call(hass, "remove", uid="nope")


async def test_a_title_that_cannot_be_read_raises_a_repair_and_clears_when_fixed(hass: HomeAssistant, site) -> None:
    await calendar_event(hass, CALENDAR, "Grandma staying", "2027-01-11", "2027-01-13")
    await calendar_event(hass, CALENDAR, "Note - bins a day late", "2027-01-11", "2027-01-12")
    await calendar_event(hass, CALENDAR, "Ivy - Out", "2027-01-11", "2027-01-12")
    await setup_entry(hass)

    registry = ir.async_get(hass)
    issues = [issue for issue in registry.issues.values() if issue.domain == DOMAIN]
    assert len(issues) == 1
    assert issues[0].translation_key == "unrecognised_title"
    assert issues[0].translation_placeholders["title"] == "Grandma staying"
    assert issues[0].translation_placeholders["when"] == "Mon 11 Jan to Tue 12 Jan"
    summary = hass.states.get("sensor.heed")
    assert summary.attributes["now"] == ["ivy:out"]  # one bad title does not stop the others being read
    assert [u["title"] for u in summary.attributes["unrecognised"]] == ["Grandma staying"]

    # Someone fixes it in the calendar: the unreadable event goes and a readable one takes its place.
    entity = hass.data["calendar"].get_entity(CALENDAR)
    uid = next(e.uid for e in entity._calendar.events if e.summary == "Grandma staying")
    await entity.async_delete_event(uid)
    await call(hass, "add", subject="Living Room", kind="Guests", start_date="2027-01-11", end_date="2027-01-12")
    assert [issue for issue in registry.issues.values() if issue.domain == DOMAIN] == []


async def test_changing_the_words_needs_no_code(hass: HomeAssistant, site) -> None:
    await calendar_event(hass, CALENDAR, "Ivy - Poorly", "2027-01-11", "2027-01-12")
    coordinator = await setup_entry(hass)
    entry = coordinator.config_entry
    assert hass.states.get("sensor.heed_ivy").state == "normal"
    assert len(hass.states.get("sensor.heed").attributes["unrecognised"]) == 1

    hass.config_entries.async_update_entry(entry, options={**entry.options, "aliases_off": [*entry.options["aliases_off"], "poorly"]})
    await hass.async_block_till_done()
    assert hass.states.get("sensor.heed_ivy").state == "off"
    assert hass.states.get("sensor.heed").attributes["unrecognised"] == []
    assert [issue for issue in ir.async_get(hass).issues.values() if issue.domain == DOMAIN] == []


async def test_actions_say_so_when_the_integration_is_not_loaded(hass: HomeAssistant, site) -> None:
    coordinator = await setup_entry(hass)
    assert await hass.config_entries.async_unload(coordinator.config_entry.entry_id)
    with pytest.raises(ServiceValidationError, match="not set up"):
        await refresh(hass)
