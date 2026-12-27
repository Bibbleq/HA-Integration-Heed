"""Set-up, settings and the vocabulary (people, groups, rooms, systems and extra kinds as subentries)."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentry,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import (
    CONF_ALIASES,
    CONF_APPLIES_TO,
    CONF_CALENDARS,
    CONF_COUNTS_FOR_EMPTY,
    CONF_IGNORE_PREFIXES,
    CONF_LOOKAHEAD_DAYS,
    CONF_MEMBERS,
    CONF_MIDDAY,
    CONF_NAME,
    CONF_OPTION_NORMAL,
    CONF_PEOPLE_ENTITIES,
    CONF_PERSON_ENTITY,
    CONF_REFRESH_MIN,
    CONF_SELECT_ENTITY,
    CONF_SUGGEST_CALENDARS,
    CONF_USERS,
    DEFAULT_OPTION_NORMAL,
    DEFAULTS,
    DOMAIN,
    ROOM_OPTION_FIELDS,
    SUBENTRY_GROUP,
    SUBENTRY_KIND,
    SUBENTRY_PERSON,
    SUBENTRY_ROOM,
    SUBENTRY_SYSTEM,
    SUBJECT_SUBENTRIES,
    alias_option,
)
from .core.vocab import BUILTIN_KINDS, BUILTIN_ROLES, PERSON, ROOM, SYSTEM, normalise

TITLE = "Heed"


def _words(default: list[str] | None = None) -> selector.SelectSelector:
    """A box of free-text chips: type a word, press Enter."""
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=list(default or []), multiple=True, custom_value=True, mode=selector.SelectSelectorMode.DROPDOWN
        )
    )


def _clean(words: list[str] | None) -> list[str]:
    seen: dict[str, str] = {}
    for word in words or []:
        if (norm := normalise(word)) and norm not in seen:
            seen[norm] = str(word).strip()
    return list(seen.values())


def _calendar_fields(current: dict[str, Any]) -> dict:
    return {
        vol.Required(CONF_CALENDARS, default=list(current.get(CONF_CALENDARS) or [])): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="calendar", multiple=True)
        ),
        vol.Optional(CONF_SUGGEST_CALENDARS, default=list(current.get(CONF_SUGGEST_CALENDARS) or [])): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="calendar", multiple=True)
        ),
    }


def _check_calendars(user_input: dict[str, Any]) -> dict[str, str]:
    return {} if user_input.get(CONF_CALENDARS) else {CONF_CALENDARS: "no_calendar"}


class HeedConfigFlow(ConfigFlow, domain=DOMAIN):
    """One step: which calendar, and which people to start with."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = _check_calendars(user_input)
            if not errors:
                options = {
                    **DEFAULTS,
                    CONF_CALENDARS: list(user_input[CONF_CALENDARS]),
                    CONF_SUGGEST_CALENDARS: list(user_input.get(CONF_SUGGEST_CALENDARS) or []),
                }
                people = []
                names: set[str] = set()
                for entity_id in user_input.get(CONF_PEOPLE_ENTITIES) or []:
                    state = self.hass.states.get(entity_id)
                    name = (state.name if state else entity_id.split(".", 1)[1].replace("_", " ").title()).split(" ")[0]
                    if normalise(name) in names:
                        continue
                    names.add(normalise(name))
                    people.append(
                        {
                            "subentry_type": SUBENTRY_PERSON,
                            "title": name,
                            "unique_id": None,
                            "data": {CONF_NAME: name, CONF_ALIASES: [], CONF_PERSON_ENTITY: entity_id, CONF_COUNTS_FOR_EMPTY: True},
                        }
                    )
                return self.async_create_entry(title=TITLE, data={}, options=options, subentries=people)
        current = user_input or {CONF_CALENDARS: [], CONF_SUGGEST_CALENDARS: []}
        schema = vol.Schema(
            {
                **_calendar_fields(current),
                vol.Optional(CONF_PEOPLE_ENTITIES, default=list(current.get(CONF_PEOPLE_ENTITIES) or [])): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="person", multiple=True)
                ),
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> HeedOptionsFlow:
        return HeedOptionsFlow()

    @classmethod
    @callback
    def async_get_supported_subentry_types(cls, config_entry: ConfigEntry) -> dict[str, type[ConfigSubentryFlow]]:
        return {
            SUBENTRY_PERSON: PersonSubentryFlow,
            SUBENTRY_GROUP: GroupSubentryFlow,
            SUBENTRY_ROOM: RoomSubentryFlow,
            SUBENTRY_SYSTEM: SystemSubentryFlow,
            SUBENTRY_KIND: KindSubentryFlow,
        }


class HeedOptionsFlow(OptionsFlow):
    """Settings: calendars, timing, and the words each built-in kind answers to."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = _check_calendars(user_input)
            if not errors:
                options = {**self.config_entry.options, **user_input}
                options[CONF_SUGGEST_CALENDARS] = list(user_input.get(CONF_SUGGEST_CALENDARS) or [])
                options[CONF_IGNORE_PREFIXES] = _clean(user_input.get(CONF_IGNORE_PREFIXES))
                for role in BUILTIN_ROLES:
                    options[alias_option(role)] = _clean(user_input.get(alias_option(role)))
                return self.async_create_entry(title="", data=options)
        current = {**DEFAULTS, **self.config_entry.options, **(user_input or {})}
        fields: dict = {
            **_calendar_fields(current),
            vol.Required(CONF_LOOKAHEAD_DAYS, default=int(current[CONF_LOOKAHEAD_DAYS])): selector.NumberSelector(
                selector.NumberSelectorConfig(min=2, max=60, step=1, unit_of_measurement="days", mode=selector.NumberSelectorMode.BOX)
            ),
            vol.Required(CONF_REFRESH_MIN, default=int(current[CONF_REFRESH_MIN])): selector.NumberSelector(
                selector.NumberSelectorConfig(min=1, max=60, step=1, unit_of_measurement="min", mode=selector.NumberSelectorMode.BOX)
            ),
            vol.Required(CONF_MIDDAY, default=str(current[CONF_MIDDAY])): selector.TimeSelector(),
            vol.Optional(CONF_IGNORE_PREFIXES, default=list(current[CONF_IGNORE_PREFIXES])): _words(current[CONF_IGNORE_PREFIXES]),
        }
        for role in BUILTIN_ROLES:
            key = alias_option(role)
            fields[vol.Optional(key, default=list(current[key]))] = _words([*BUILTIN_KINDS[role][3], *current[key]])
        return self.async_show_form(step_id="init", data_schema=vol.Schema(fields), errors=errors)


class _VocabularySubentryFlow(ConfigSubentryFlow):
    """Shared by every vocabulary item: add and edit use the same form, and names must not collide."""

    def _others(self, editing_id: str | None, types: tuple[str, ...]) -> list:
        return [s for s in self._get_entry().subentries.values() if s.subentry_type in types and s.subentry_id != editing_id]

    def _people(self) -> list[selector.SelectOptionDict]:
        return [
            selector.SelectOptionDict(value=s.subentry_id, label=s.data[CONF_NAME])
            for s in self._get_entry().subentries.values()
            if s.subentry_type == SUBENTRY_PERSON
        ]

    def _people_selector(self) -> selector.SelectSelector:
        return selector.SelectSelector(
            selector.SelectSelectorConfig(options=self._people(), multiple=True, mode=selector.SelectSelectorMode.LIST)
        )

    def _name_errors(self, user_input: dict[str, Any], editing_id: str | None, types: tuple[str, ...]) -> dict[str, str]:
        """A name or alias already used by another item of these types would make titles ambiguous."""
        name = normalise(user_input.get(CONF_NAME, ""))
        if not name:
            return {CONF_NAME: "name_empty"}
        taken: set[str] = set()
        for other in self._others(editing_id, types):
            taken.add(normalise(other.data[CONF_NAME]))
            taken.update(normalise(a) for a in other.data.get(CONF_ALIASES, []))
        if name in taken:
            return {CONF_NAME: "name_taken"}
        if any(normalise(alias) in taken for alias in user_input.get(CONF_ALIASES) or []):
            return {CONF_ALIASES: "alias_taken"}
        return {}

    def _schema(self, current: dict[str, Any]) -> vol.Schema:
        raise NotImplementedError

    def _data(self, user_input: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    def _errors(self, user_input: dict[str, Any], editing_id: str | None) -> dict[str, str]:
        return self._name_errors(user_input, editing_id, SUBJECT_SUBENTRIES)

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        return await self._step("user", user_input)

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        return await self._step("reconfigure", user_input)

    async def _step(self, step_id: str, user_input: dict[str, Any] | None) -> SubentryFlowResult:
        editing = self._get_reconfigure_subentry() if step_id == "reconfigure" else None
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = self._errors(user_input, editing.subentry_id if editing else None)
            if not errors:
                data = self._data(user_input)
                if editing is not None:
                    return self.async_update_and_abort(self._get_entry(), editing, title=data[CONF_NAME], data=data)
                return self.async_create_entry(title=data[CONF_NAME], data=data)
        current = user_input if user_input is not None else (dict(editing.data) if editing else {})
        return self.async_show_form(step_id=step_id, data_schema=self._schema(current), errors=errors)


def _name_fields(current: dict[str, Any]) -> dict:
    return {
        vol.Required(CONF_NAME, default=current.get(CONF_NAME, "")): selector.TextSelector(),
        vol.Optional(CONF_ALIASES, default=list(current.get(CONF_ALIASES) or [])): _words(current.get(CONF_ALIASES)),
    }


def _name_data(user_input: dict[str, Any]) -> dict[str, Any]:
    return {CONF_NAME: user_input[CONF_NAME].strip(), CONF_ALIASES: _clean(user_input.get(CONF_ALIASES))}


class PersonSubentryFlow(_VocabularySubentryFlow):
    def _schema(self, current: dict[str, Any]) -> vol.Schema:
        return vol.Schema(
            {
                **_name_fields(current),
                vol.Optional(CONF_PERSON_ENTITY, description={"suggested_value": current.get(CONF_PERSON_ENTITY)}): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="person")
                ),
                vol.Required(CONF_COUNTS_FOR_EMPTY, default=bool(current.get(CONF_COUNTS_FOR_EMPTY, True))): selector.BooleanSelector(),
            }
        )

    def _data(self, user_input: dict[str, Any]) -> dict[str, Any]:
        data = {**_name_data(user_input), CONF_COUNTS_FOR_EMPTY: bool(user_input.get(CONF_COUNTS_FOR_EMPTY, True))}
        if user_input.get(CONF_PERSON_ENTITY):
            data[CONF_PERSON_ENTITY] = user_input[CONF_PERSON_ENTITY]
        return data


class GroupSubentryFlow(_VocabularySubentryFlow):
    def _schema(self, current: dict[str, Any]) -> vol.Schema:
        return vol.Schema(
            {**_name_fields(current), vol.Required(CONF_MEMBERS, default=list(current.get(CONF_MEMBERS) or [])): self._people_selector()}
        )

    def _errors(self, user_input: dict[str, Any], editing_id: str | None) -> dict[str, str]:
        errors = super()._errors(user_input, editing_id)
        if not errors and not user_input.get(CONF_MEMBERS):
            errors[CONF_MEMBERS] = "no_members"
        return errors

    def _data(self, user_input: dict[str, Any]) -> dict[str, Any]:
        return {**_name_data(user_input), CONF_MEMBERS: list(user_input[CONF_MEMBERS])}


class RoomSubentryFlow(_VocabularySubentryFlow):
    """A room: who uses it, and (optionally) the select it drives.

    When a select is picked, a second page asks which of that select's own options to use for each way the room can be
    used, so nothing has to be typed from memory.
    """

    _pending: dict[str, Any]

    def _schema(self, current: dict[str, Any]) -> vol.Schema:
        return vol.Schema(
            {
                **_name_fields(current),
                vol.Optional(CONF_USERS, default=list(current.get(CONF_USERS) or [])): self._people_selector(),
                vol.Optional(CONF_SELECT_ENTITY, description={"suggested_value": current.get(CONF_SELECT_ENTITY)}): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain=["select", "input_select"])
                ),
            }
        )

    def _data(self, user_input: dict[str, Any]) -> dict[str, Any]:
        data = {**_name_data(user_input), CONF_USERS: list(user_input.get(CONF_USERS) or [])}
        if user_input.get(CONF_SELECT_ENTITY):
            data[CONF_SELECT_ENTITY] = user_input[CONF_SELECT_ENTITY]
        return data

    def _editing(self) -> ConfigSubentry | None:
        return self._get_reconfigure_subentry() if self.source == SOURCE_RECONFIGURE else None

    def _finish(self, data: dict[str, Any]) -> SubentryFlowResult:
        if (editing := self._editing()) is not None:
            return self.async_update_and_abort(self._get_entry(), editing, title=data[CONF_NAME], data=data)
        return self.async_create_entry(title=data[CONF_NAME], data=data)

    async def _step(self, step_id: str, user_input: dict[str, Any] | None) -> SubentryFlowResult:
        editing = self._editing()
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = self._errors(user_input, editing.subentry_id if editing else None)
            if not errors:
                self._pending = self._data(user_input)
                if CONF_SELECT_ENTITY in self._pending:
                    return await self.async_step_options()
                return self._finish(self._pending)
        current = user_input if user_input is not None else (dict(editing.data) if editing else {})
        return self.async_show_form(step_id=step_id, data_schema=self._schema(current), errors=errors)

    async def async_step_options(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Which option of the select to use for each way the room can be used."""
        select = self._pending[CONF_SELECT_ENTITY]
        if user_input is not None:
            chosen = {key: str(user_input[key]).strip() for key in ROOM_OPTION_FIELDS if user_input.get(key)}
            return self._finish({**self._pending, **chosen})
        editing = self._editing()
        # Keep what was chosen before only when it is still the same select.
        previous = dict(editing.data) if editing and editing.data.get(CONF_SELECT_ENTITY) == select else {}
        state = self.hass.states.get(select)
        options = list(state.attributes.get("options") or []) if state else []
        # A select that is not up yet has no options to list: take typed values, so the room can still be saved.
        chooser = selector.SelectSelector(
            selector.SelectSelectorConfig(options=options, custom_value=not options, mode=selector.SelectSelectorMode.DROPDOWN)
        )
        fields: dict = {}
        for key in ROOM_OPTION_FIELDS:
            suggested = previous.get(key)
            if suggested is None and key == CONF_OPTION_NORMAL and (not options or DEFAULT_OPTION_NORMAL in options):
                suggested = DEFAULT_OPTION_NORMAL
            if suggested is not None and options and suggested not in options:
                suggested = None  # the select no longer has it
            fields[vol.Optional(key, description={"suggested_value": suggested})] = chooser
        return self.async_show_form(
            step_id="options",
            data_schema=vol.Schema(fields),
            description_placeholders={"room": self._pending[CONF_NAME], "select": select, "options": ", ".join(options) or "none yet"},
        )


class SystemSubentryFlow(_VocabularySubentryFlow):
    def _schema(self, current: dict[str, Any]) -> vol.Schema:
        return vol.Schema(_name_fields(current))

    def _data(self, user_input: dict[str, Any]) -> dict[str, Any]:
        return _name_data(user_input)


class KindSubentryFlow(_VocabularySubentryFlow):
    """An extra kind. The integration reports it and gives it no meaning of its own; automations decide."""

    def _schema(self, current: dict[str, Any]) -> vol.Schema:
        return vol.Schema(
            {
                **_name_fields(current),
                vol.Required(CONF_APPLIES_TO, default=list(current.get(CONF_APPLIES_TO) or [PERSON])): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[PERSON, ROOM, SYSTEM], multiple=True, translation_key="applies_to", mode=selector.SelectSelectorMode.LIST
                    )
                ),
            }
        )

    def _errors(self, user_input: dict[str, Any], editing_id: str | None) -> dict[str, str]:
        errors = self._name_errors(user_input, editing_id, (SUBENTRY_KIND,))
        if not errors and not user_input.get(CONF_APPLIES_TO):
            errors[CONF_APPLIES_TO] = "no_applies_to"
        return errors

    def _data(self, user_input: dict[str, Any]) -> dict[str, Any]:
        return {**_name_data(user_input), CONF_APPLIES_TO: list(user_input[CONF_APPLIES_TO])}
