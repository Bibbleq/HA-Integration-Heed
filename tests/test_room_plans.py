"""Applying room plans: opt-in, on a change of plan only, and a change made by hand stays."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import async_capture_events, async_mock_service

from custom_components.heed.const import EVENT_ROOM_PLAN_APPLIED

from .conftest import CALENDAR, HALL_SELECT, JULES_SELECT, OFFICE_SELECT, calendar_event, call, make_entry, refresh, setup_entry

SWITCH = "switch.heed_apply_room_plans"


async def turn(hass: HomeAssistant, on: bool) -> None:
    await hass.services.async_call("switch", "turn_on" if on else "turn_off", {"entity_id": SWITCH}, blocking=True)
    await hass.async_block_till_done()


async def set_select(hass: HomeAssistant, entity_id: str, option: str) -> None:
    await hass.services.async_call("input_select", "select_option", {"entity_id": entity_id, "option": option}, blocking=True)
    await hass.async_block_till_done()


async def test_nothing_is_written_until_the_switch_is_on(hass: HomeAssistant, site) -> None:
    await calendar_event(hass, CALENDAR, "Adam - Off", "2027-01-11", "2027-01-12")
    await setup_entry(hass)
    office = hass.states.get("sensor.heed_office")
    assert office.state == "home_day" and office.attributes["wanted_option"] == "Holiday"
    assert hass.states.get(OFFICE_SELECT).state == "Normal"
    assert office.attributes["in_force"] is False


async def test_turning_it_on_takes_stock_and_waits_for_the_plan_to_change(hass: HomeAssistant, site) -> None:
    await calendar_event(hass, CALENDAR, "Adam - Off", "2027-01-11", "2027-01-12")
    await setup_entry(hass)
    await turn(hass, True)
    # The plan was already Holiday when the switch went on, so the room is left as it was found.
    assert hass.states.get(OFFICE_SELECT).state == "Normal"
    assert hass.states.get("sensor.heed_office").attributes["applied_option"] == "Holiday"


async def test_a_change_of_plan_moves_the_select_and_back_again(hass: HomeAssistant, site, freezer) -> None:
    await setup_entry(hass)
    await turn(hass, True)
    applied = async_capture_events(hass, EVENT_ROOM_PLAN_APPLIED)

    await call(hass, "add", subject="Adam", kind="Off", start_date="2027-01-11")
    assert hass.states.get(OFFICE_SELECT).state == "Holiday"
    assert hass.states.get(JULES_SELECT).state == "Normal"  # not Adam's room
    assert len(applied) == 1
    assert applied[0].data["room"] == "Office" and applied[0].data["option"] == "Holiday" and applied[0].data["previous_option"] == "Normal"
    assert applied[0].data["use"] == "home_day" and applied[0].data["because"] == "Adam off"
    assert hass.states.get("sensor.heed_office").attributes["in_force"] is True

    await call(hass, "end", subject="Adam")
    assert hass.states.get(OFFICE_SELECT).state == "Normal"
    assert len(applied) == 2 and applied[1].data["use"] == "normal"


async def test_a_change_made_by_hand_stays_until_the_plan_next_changes(hass: HomeAssistant, site) -> None:
    await setup_entry(hass)
    await turn(hass, True)
    await call(hass, "add", subject="Adam", kind="Off", start_date="2027-01-11")
    assert hass.states.get(OFFICE_SELECT).state == "Holiday"

    await set_select(hass, OFFICE_SELECT, "Normal")  # Adam decides to work after all
    await refresh(hass)
    await refresh(hass)
    assert hass.states.get(OFFICE_SELECT).state == "Normal"
    assert hass.states.get("sensor.heed_office").attributes["in_force"] is False

    # Guests arriving is a new plan, so the room follows again.
    await call(hass, "add", subject="Office", kind="Guests", end="2027-01-11 22:00:00")
    assert hass.states.get(OFFICE_SELECT).state == "Guests"


async def test_reapply_puts_rooms_back_on_their_plan(hass: HomeAssistant, site) -> None:
    await calendar_event(hass, CALENDAR, "Kids - Inset day", "2027-01-11", "2027-01-12")
    await calendar_event(hass, CALENDAR, "Adam - Off", "2027-01-11", "2027-01-12")
    await setup_entry(hass)
    # Works with the switch off: pressing the button is the person saying so.
    await hass.services.async_call("button", "press", {"entity_id": "button.heed_reapply_room_plans"}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get(OFFICE_SELECT).state == "Holiday"
    assert hass.states.get(JULES_SELECT).state == "Holiday"

    await set_select(hass, OFFICE_SELECT, "Normal")
    await set_select(hass, JULES_SELECT, "Normal")
    assert await call(hass, "reapply_room_plans", rooms=["Julia's room"]) == {"changed": ["julia_bedroom"]}
    assert hass.states.get(JULES_SELECT).state == "Holiday"
    assert hass.states.get(OFFICE_SELECT).state == "Normal"


async def test_precedence_a_deviation_for_the_room_beats_its_people(hass: HomeAssistant, site) -> None:
    await setup_entry(hass)
    await turn(hass, True)
    await call(hass, "add", subject="Adam", kind="Out", start_date="2027-01-11")
    # No option is set for an empty Office, so it stays on Normal.
    assert hass.states.get("sensor.heed_office").state == "empty"
    assert hass.states.get(OFFICE_SELECT).state == "Normal"
    await call(hass, "add", subject="Office", kind="Guests", start_date="2027-01-11")
    assert hass.states.get("sensor.heed_office").state == "guests"
    assert hass.states.get(OFFICE_SELECT).state == "Guests"


async def test_an_option_the_select_does_not_have_falls_back_to_normal(hass: HomeAssistant, site) -> None:
    await setup_entry(hass)
    await turn(hass, True)
    # The Hall has only Normal. Guests there is recorded, and the select is left on Normal.
    await call(hass, "add", subject="Hall", kind="Guests", start_date="2027-01-11")
    hall = hass.states.get("sensor.heed_hall")
    assert hall.state == "guests" and hall.attributes["wanted_option"] == "Normal" and hall.attributes["in_force"] is True
    assert hass.states.get(HALL_SELECT).state == "Normal"


async def test_the_switch_and_what_was_applied_survive_a_restart(hass: HomeAssistant, site) -> None:
    coordinator = await setup_entry(hass)
    await turn(hass, True)
    await call(hass, "add", subject="Adam", kind="Off", start_date="2027-01-11")
    await set_select(hass, OFFICE_SELECT, "Normal")  # by hand

    await hass.config_entries.async_reload(coordinator.config_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(SWITCH).state == "on"
    # The plan has not changed across the restart, so the hand-made change is still respected.
    assert hass.states.get(OFFICE_SELECT).state == "Normal"


async def test_a_real_select_entity_is_written_through_the_select_domain(hass: HomeAssistant, site) -> None:
    from .conftest import sample_subentries

    subentries = sample_subentries()
    office = next(s for s in subentries if s["subentry_id"] == "r_office")
    office["data"]["select_entity"] = "select.hearth_office_profile"
    hass.states.async_set("select.hearth_office_profile", "Normal", {"options": ["Normal", "Holiday"]})
    calls = async_mock_service(hass, "select", "select_option")
    await setup_entry(hass, make_entry(subentries=subentries))
    await turn(hass, True)
    await call(hass, "add", subject="Adam", kind="Off", start_date="2027-01-11")
    assert [(c.data["entity_id"], c.data["option"]) for c in calls] == [("select.hearth_office_profile", "Holiday")]


async def test_a_profile_title_still_reads_while_the_select_is_starting_up(hass: HomeAssistant, site) -> None:
    await calendar_event(hass, CALENDAR, "Office - Holiday", "2027-01-11", "2027-01-12")
    coordinator = await setup_entry(hass)
    assert hass.states.get("sensor.heed_office").state == "profile"
    entry = coordinator.config_entry
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()

    hass.states.async_remove(OFFICE_SELECT)  # as at start-up, before the select's integration is ready
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    office = hass.states.get("sensor.heed_office")
    assert office.state == "profile" and office.attributes["profile"] == "Holiday"
    assert hass.states.get("sensor.heed").attributes["unrecognised"] == []
