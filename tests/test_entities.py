"""What the entities say for a given calendar."""

from __future__ import annotations

import asyncio
from datetime import timedelta

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_capture_events, async_fire_time_changed

from custom_components.heed.const import DOMAIN, EVENT_CHANGED

from .conftest import CALENDAR, calendar_event, local, refresh, setup_entry


async def test_an_empty_calendar_is_a_normal_day_for_everyone(hass: HomeAssistant, site) -> None:
    await setup_entry(hass)
    summary = hass.states.get("sensor.heed")
    assert summary.state == "0"
    assert summary.attributes["now"] == [] and summary.attributes["ok"] is True
    assert hass.states.get("sensor.heed_adam").state == "normal"
    assert hass.states.get("sensor.heed_office").state == "normal"
    assert hass.states.get("sensor.heed_conservatory").state == "normal"
    assert hass.states.get("binary_sensor.heed_planned_empty").state == "off"
    assert hass.states.get("sensor.heed_planned_return").state == "unknown"
    assert hass.states.get("sensor.heed_suggestions").state == "0"
    assert hass.states.get("switch.heed_apply_room_plans").state == "off"
    assert hass.states.get("button.heed_reapply_room_plans") is not None
    # Groups get no entity of their own: they only stand for their members.
    assert hass.states.get("sensor.heed_family") is None


async def test_everything_sits_on_one_device(hass: HomeAssistant, site, caplog) -> None:
    coordinator = await setup_entry(hass)
    entry = coordinator.config_entry
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert len(devices) == 1 and devices[0].name == "Heed"
    registry = er.async_get(hass)
    ours = er.async_entries_for_config_entry(registry, entry.entry_id)
    assert len(ours) == 15  # summary, return, suggestions, 4 people, 4 rooms, 1 system, planned empty, switch, button
    assert {e.device_id for e in ours} == {devices[0].id}
    assert "different config subentry" not in caplog.text


async def test_removing_a_person_removes_their_sensor(hass: HomeAssistant, site) -> None:
    coordinator = await setup_entry(hass)
    entry = coordinator.config_entry
    assert hass.states.get("sensor.heed_dylan") is not None
    hass.config_entries.async_remove_subentry(entry, "p_dylan")
    await hass.async_block_till_done()
    assert hass.states.get("sensor.heed_dylan") is None
    assert er.async_get(hass).async_get("sensor.heed_dylan") is None
    # The groups he was in carry on with whoever is left.
    assert entry.runtime_data.vocab.people_in(entry.runtime_data.vocab.find_subject("Kids")) == ("jules",)


async def test_people_rooms_and_systems_follow_the_calendar(hass: HomeAssistant, site) -> None:
    await calendar_event(hass, CALENDAR, "Ivy - Out", "2027-01-11", "2027-01-13")
    await calendar_event(hass, CALENDAR, "Adam - Holiday", "2027-01-11", "2027-01-12")
    await calendar_event(hass, CALENDAR, "Conservatory off", "2027-01-10", "2027-01-12")
    await calendar_event(hass, CALENDAR, "Guests - Lounge", "2027-01-11T09:00:00", "2027-01-11T22:00:00")
    await setup_entry(hass)

    summary = hass.states.get("sensor.heed")
    assert summary.state == "4"
    assert summary.attributes["now"] == ["adam:off", "conservatory:off", "ivy:out", "living_room:guests"]
    assert summary.attributes["tomorrow"] == ["ivy:out"]
    assert sorted(e["title"] for e in summary.attributes["events"]) == [
        "Adam - Holiday",
        "Conservatory off",
        "Guests - Lounge",
        "Ivy - Out",
    ]

    ivy = hass.states.get("sensor.heed_ivy")
    assert ivy.state == "out"
    assert ivy.attributes["because"] == "Ivy - Out"
    assert ivy.attributes["until"] == local("2027-01-13T00:00:00").isoformat()
    assert hass.states.get("sensor.heed_adam").state == "off"
    assert hass.states.get("sensor.heed_conservatory").state == "off"

    office = hass.states.get("sensor.heed_office")
    assert office.state == "home_day"
    assert office.attributes["wanted_option"] == "Holiday"
    assert office.attributes["current_option"] == "Normal"
    assert office.attributes["in_force"] is False
    lounge = hass.states.get("sensor.heed_living_room")
    assert lounge.state == "guests"
    assert "wanted_option" not in lounge.attributes  # the room drives no select
    assert hass.states.get("binary_sensor.heed_planned_empty").state == "off"


async def test_planned_empty_and_the_return_time(hass: HomeAssistant, site) -> None:
    await calendar_event(hass, CALENDAR, "Family - Out", "2027-01-11T06:00:00", "2027-01-14T17:30:00")
    await setup_entry(hass)
    empty = hass.states.get("binary_sensor.heed_planned_empty")
    assert empty.state == "on"
    assert empty.attributes["because"] == ["Family - Out"]
    returning = hass.states.get("sensor.heed_planned_return")
    assert dt_util.parse_datetime(returning.state) == local("2027-01-14T17:30:00")
    assert hass.states.get("sensor.heed_office").state == "empty"
    assert hass.states.get("sensor.heed_hall").state == "normal"  # nobody's room


async def test_an_event_ending_is_seen_at_once_not_at_the_next_tick(hass: HomeAssistant, site, freezer) -> None:
    await calendar_event(hass, CALENDAR, "Ivy - Out", "2027-01-11T08:00:00", "2027-01-11T10:30:00")
    await setup_entry(hass)
    changes = async_capture_events(hass, EVENT_CHANGED)
    assert hass.states.get("sensor.heed_ivy").state == "out"

    # The regular tick is five minutes; the end is at 10:30:00 and the refresh for it is booked a second later.
    freezer.move_to("2027-01-11T10:30:02+00:00")
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert hass.states.get("sensor.heed_ivy").state == "normal"
    assert len(changes) == 1
    assert changes[0].data["ended"] == ["ivy:out"] and changes[0].data["started"] == []


async def test_a_calendar_that_cannot_be_read_changes_nothing(hass: HomeAssistant, site, freezer) -> None:
    await calendar_event(hass, CALENDAR, "Ivy - Out", "2027-01-11", "2027-01-13")
    coordinator = await setup_entry(hass)
    assert hass.states.get("sensor.heed_ivy").state == "out"

    hass.states.async_remove(CALENDAR)  # the state going does not matter; the entity failing does
    entity = hass.data["calendar"].get_entity(CALENDAR)

    async def broken(*args, **kwargs):
        raise OSError("disk went away")

    original = entity.async_get_events
    entity.async_get_events = broken
    await refresh(hass)
    summary = hass.states.get("sensor.heed")
    assert summary.attributes["ok"] is False and "disk went away" in summary.attributes["error"]
    assert summary.state == "1"
    assert hass.states.get("sensor.heed_ivy").state == "out"
    assert coordinator.last_update_success is True

    entity.async_get_events = original
    freezer.tick(timedelta(minutes=6))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert hass.states.get("sensor.heed").attributes["ok"] is True


async def test_a_refresh_still_reading_when_the_entry_unloads_starts_nothing_new(hass: HomeAssistant, site) -> None:
    await calendar_event(hass, CALENDAR, "Ivy - Out", "2027-01-11", "2027-01-13")
    await calendar_event(hass, CALENDAR, "Whoever - Wherever", "2027-01-11", "2027-01-12")
    coordinator = await setup_entry(hass)
    assert len(ir.async_get(hass).issues) == 1
    entity = hass.data["calendar"].get_entity(CALENDAR)
    original = entity.async_get_events
    reading, release = asyncio.Event(), asyncio.Event()

    async def slow(*args, **kwargs):
        reading.set()
        await release.wait()
        return await original(*args, **kwargs)

    entity.async_get_events = slow
    task = hass.async_create_task(coordinator.async_refresh())
    await reading.wait()
    assert await hass.config_entries.async_unload(coordinator.config_entry.entry_id)
    release.set()
    await task
    await hass.async_block_till_done()

    # Nothing is left to fire on an entry that has gone, and its repair does not come back.
    assert coordinator._unsub_boundary is None
    assert not ir.async_get(hass).issues


async def test_setup_waits_when_the_calendar_is_not_there_yet(hass: HomeAssistant, site) -> None:
    from homeassistant.config_entries import ConfigEntryState

    from .conftest import make_entry

    entry = make_entry(options={"calendars": ["calendar.not_loaded_yet"]})
    entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert not hass.services.has_service(DOMAIN, "nonsense")
