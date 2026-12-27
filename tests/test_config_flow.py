"""Set-up, settings, and adding and editing the vocabulary from the UI."""

from __future__ import annotations

import json
from pathlib import Path

from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.heed.const import DOMAIN, ROOM_OPTION_FIELDS
from custom_components.heed.core.vocab import BUILTIN_ROLES
from custom_components.heed.diagnostics import async_get_config_entry_diagnostics

from .conftest import CALENDAR, OFFICE_SELECT, SHARED_CALENDAR, calendar_event, call, make_entry, setup_entry


async def test_first_set_up_takes_a_calendar_and_starts_people_from_person_entities(hass: HomeAssistant, site) -> None:
    hass.states.async_set("person.adam_smith", "home", {"friendly_name": "Adam Smith"})
    hass.states.async_set("person.ivy", "home", {"friendly_name": "Ivy"})
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"calendars": [], "suggestion_calendars": []})
    assert result["type"] is FlowResultType.FORM and result["errors"] == {"calendars": "no_calendar"}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"calendars": [CALENDAR], "suggestion_calendars": [SHARED_CALENDAR], "person_entities": ["person.adam_smith", "person.ivy"]},
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry = result["result"]
    assert entry.options["calendars"] == [CALENDAR] and entry.options["lookahead_days"] == 14
    assert sorted(s.title for s in entry.subentries.values()) == ["Adam", "Ivy"]
    assert hass.states.get("sensor.heed_adam").state == "normal"

    # Only one Heed.
    again = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert again["type"] is FlowResultType.ABORT and again["reason"] == "single_instance_allowed"


async def test_settings_change_the_words_and_the_timing(hass: HomeAssistant, site) -> None:
    await calendar_event(hass, CALENDAR, "Ivy - Poorly", "2027-01-11", "2027-01-12")
    await calendar_event(hass, CALENDAR, "FYI plumber at 2", "2027-01-11", "2027-01-12")
    coordinator = await setup_entry(hass)
    entry = coordinator.config_entry
    assert len(hass.states.get("sensor.heed").attributes["unrecognised"]) == 2

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "init"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "calendars": [CALENDAR],
            "suggestion_calendars": [],
            "lookahead_days": 30,
            "refresh_minutes": 10,
            "midday": "13:00:00",
            "ignore_prefixes": ["Note", "FYI"],
            "aliases_out": ["out", "away"],
            "aliases_off": ["off", "holiday", "Poorly", "poorly "],
            "aliases_up_late": ["up late"],
            "aliases_guests": ["guests"],
            "aliases_in_use": ["in use"],
            "aliases_not_in_use": ["not in use"],
            "aliases_system_off": ["off"],
        },
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["aliases_off"] == ["off", "holiday", "Poorly"]  # repeats dropped
    assert entry.options["lookahead_days"] == 30

    assert hass.states.get("sensor.heed_ivy").state == "off"
    assert hass.states.get("sensor.heed").attributes["unrecognised"] == []
    assert entry.runtime_data.update_interval.total_seconds() == 600
    assert entry.runtime_data.midday.hour == 13


async def test_adding_a_person_and_a_room_from_the_ui(hass: HomeAssistant, site) -> None:
    coordinator = await setup_entry(hass, make_entry(subentries=[]))
    entry = coordinator.config_entry

    result = await hass.config_entries.subentries.async_init((entry.entry_id, "person"), context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "user"
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"name": "  ", "aliases": [], "counts_for_empty": True}
    )
    assert result["errors"] == {"name": "name_empty"}
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"name": "Jules", "aliases": ["Julia"], "counts_for_empty": True}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    person_id = next(s.subentry_id for s in entry.subentries.values() if s.title == "Jules")
    assert hass.states.get("sensor.heed_jules").state == "normal"

    # A room may not take a name a person answers to: titles would be ambiguous.
    result = await hass.config_entries.subentries.async_init((entry.entry_id, "room"), context={"source": SOURCE_USER})
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {"name": "Julia", "aliases": [], "users": []})
    assert result["errors"] == {"name": "name_taken"}
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"name": "Den", "aliases": ["jules"], "users": [person_id]}
    )
    assert result["errors"] == {"aliases": "alias_taken"}

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {"name": "Julia Bedroom", "aliases": ["Julia's room"], "users": [person_id], "select_entity": OFFICE_SELECT},
    )
    # A select was picked, so a second page offers that select's own options.
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "options"
    assert result["description_placeholders"]["options"] == "Normal, Holiday, Guests"
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"option_normal": "Normal", "option_home_day": "Holiday"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["option_home_day"] == "Holiday" and "option_guests" not in result["data"]
    await hass.async_block_till_done()

    # "Julia Bedroom" is longer than "Julia", so this is about the room, and the room is hers.
    await call(hass, "add", subject="Jules", kind="Inset day", start_date="2027-01-11")
    room = hass.states.get("sensor.heed_julia_bedroom")
    assert room.state == "home_day" and room.attributes["wanted_option"] == "Holiday"


async def test_editing_a_room_changes_who_uses_it(hass: HomeAssistant, site) -> None:
    await calendar_event(hass, CALENDAR, "Ivy - Off", "2027-01-11", "2027-01-12")
    coordinator = await setup_entry(hass)
    entry = coordinator.config_entry
    assert hass.states.get("sensor.heed_office").state == "normal"

    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "room"), context={"source": "reconfigure", "subentry_id": "r_office"}
    )
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "reconfigure"
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"name": "Office", "aliases": ["Study"], "users": ["p_adam", "p_ivy"], "select_entity": OFFICE_SELECT}
    )
    assert result["step_id"] == "options"
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"option_normal": "Normal", "option_guests": "Guests", "option_home_day": "Holiday"}
    )
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert entry.subentries["r_office"].data["users"] == ["p_adam", "p_ivy"]
    assert hass.states.get("sensor.heed_office").state == "home_day"
    # Its own name is not a clash with itself, and the new alias reads.
    assert entry.runtime_data.vocab.parse("Study - Guests").key == "office:guests"


async def test_a_group_needs_members_and_an_extra_kind_is_only_reported(hass: HomeAssistant, site) -> None:
    coordinator = await setup_entry(hass)
    entry = coordinator.config_entry

    result = await hass.config_entries.subentries.async_init((entry.entry_id, "group"), context={"source": SOURCE_USER})
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {"name": "Grown-ups", "aliases": [], "members": []})
    assert result["errors"] == {"members": "no_members"}
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"name": "Grown-ups", "aliases": ["Adults"], "members": ["p_adam", "p_ivy"]}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY

    result = await hass.config_entries.subentries.async_init((entry.entry_id, "kind"), context={"source": SOURCE_USER})
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"name": "Working late", "aliases": ["WFH late"], "applies_to": ["person"]}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()

    await call(hass, "add", subject="Adults", kind="Working late", end="2027-01-11 23:00:00")
    summary = hass.states.get("sensor.heed")
    assert summary.attributes["now"] == ["adam:working_late", "grown_ups:working_late", "ivy:working_late"]
    adam = hass.states.get("sensor.heed_adam")
    assert adam.state == "normal" and adam.attributes["active"] == ["working_late"]


async def test_diagnostics(hass: HomeAssistant, site) -> None:
    await calendar_event(hass, CALENDAR, "Ivy - Out", "2027-01-11", "2027-01-12")
    coordinator = await setup_entry(hass)
    result = await async_get_config_entry_diagnostics(hass, coordinator.config_entry)
    json.dumps(result)  # must be plain data
    assert result["read_ok"] is True and result["resolution"]["now"] == ["ivy:out"]
    assert len(result["subentries"]) == 11


def test_every_field_and_error_has_its_words() -> None:
    """A field with no label shows its raw key in the UI. Catch that here, since hassfest only runs in CI."""
    root = Path(__file__).parent.parent / "custom_components" / DOMAIN
    words = json.loads((root / "translations" / "en.json").read_text(encoding="utf-8"))
    assert words == json.loads((root / "strings.json").read_text(encoding="utf-8"))

    options = words["options"]["step"]["init"]["data"]
    for role in BUILTIN_ROLES:
        assert f"aliases_{role}" in options
    assert {"calendars", "suggestion_calendars", "lookahead_days", "refresh_minutes", "midday", "ignore_prefixes"} <= set(options)

    fields = {
        "person": {"name", "aliases", "person_entity", "counts_for_empty"},
        "group": {"name", "aliases", "members"},
        "room": {"name", "aliases", "users", "select_entity"},
        "system": {"name", "aliases"},
        "kind": {"name", "aliases", "applies_to"},
    }
    for subentry_type, wanted in fields.items():
        section = words["config_subentries"][subentry_type]
        for step in ("user", "reconfigure"):
            assert set(section["step"][step]["data"]) == wanted, (subentry_type, step)
        assert {"name_empty", "name_taken", "alias_taken"} <= set(section["error"])
        assert "reconfigure_successful" in section["abort"]

    assert set(words["config_subentries"]["room"]["step"]["options"]["data"]) == set(ROOM_OPTION_FIELDS)

    import yaml

    services = yaml.safe_load((root / "services.yaml").read_text(encoding="utf-8"))
    assert set(services) == set(words["services"])
    for name, spec in services.items():
        assert set((spec or {}).get("fields", {})) == set(words["services"][name].get("fields", {})), name
    assert set(json.loads((root / "icons.json").read_text(encoding="utf-8"))["services"]) == set(services)


async def test_a_room_with_no_select_is_one_page_and_only_reports(hass: HomeAssistant, site) -> None:
    coordinator = await setup_entry(hass)
    entry = coordinator.config_entry
    result = await hass.config_entries.subentries.async_init((entry.entry_id, "room"), context={"source": SOURCE_USER})
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"name": "Playroom", "aliases": [], "users": ["p_dylan"]}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    await call(hass, "add", subject="Dylan", kind="Out", start_date="2027-01-11")
    playroom = hass.states.get("sensor.heed_playroom")
    assert playroom.state == "empty" and "wanted_option" not in playroom.attributes


async def test_moving_a_room_to_another_select_does_not_carry_old_options_over(hass: HomeAssistant, site) -> None:
    from .conftest import HALL_SELECT

    coordinator = await setup_entry(hass)
    entry = coordinator.config_entry
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "room"), context={"source": "reconfigure", "subentry_id": "r_office"}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"name": "Office", "aliases": [], "users": ["p_adam"], "select_entity": HALL_SELECT}
    )
    assert result["step_id"] == "options" and result["description_placeholders"]["options"] == "Normal"
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {"option_normal": "Normal"})
    assert result["type"] is FlowResultType.ABORT
    assert entry.subentries["r_office"].data == {
        "name": "Office",
        "aliases": [],
        "users": ["p_adam"],
        "select_entity": HALL_SELECT,
        "option_normal": "Normal",
    }
