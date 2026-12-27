"""The coordinator: reads the calendars, resolves them, and looks after suggestions, repairs and room plans."""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import async_track_point_in_time, async_track_state_change_event
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from . import calendar_io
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
    CONF_OPTION_EMPTY,
    CONF_OPTION_GUESTS,
    CONF_OPTION_HOME_DAY,
    CONF_OPTION_NORMAL,
    CONF_OPTION_NOT_IN_USE,
    CONF_REFRESH_MIN,
    CONF_SELECT_ENTITY,
    CONF_SUGGEST_CALENDARS,
    CONF_USERS,
    DEFAULT_OPTION_NORMAL,
    DEFAULTS,
    DOMAIN,
    EVENT_CHANGED,
    EVENT_ROOM_PLAN_APPLIED,
    EVENT_SUGGESTION_ADDED,
    MAX_DISMISSED,
    STORE_VERSION,
    SUBENTRY_GROUP,
    SUBENTRY_KIND,
    SUBENTRY_PERSON,
    SUBENTRY_ROOM,
    SUBENTRY_SYSTEM,
    alias_option,
)
from .core.resolve import (
    USE_EMPTY,
    USE_GUESTS,
    USE_HOME_DAY,
    USE_NOT_IN_USE,
    USE_PROFILE,
    RawEvent,
    Resolution,
    RoomPlan,
    covered,
    resolve,
)
from .core.vocab import BUILTIN_ROLES, GROUP, OK, PERSON, ROOM, SYSTEM, Kind, Subject, Vocabulary, builtin_kinds, normalise, slug

_LOGGER = logging.getLogger(__name__)

SUGGESTION_SCAN = timedelta(minutes=60)
_USE_OPTION = {
    USE_GUESTS: CONF_OPTION_GUESTS,
    USE_EMPTY: CONF_OPTION_EMPTY,
    USE_HOME_DAY: CONF_OPTION_HOME_DAY,
    USE_NOT_IN_USE: CONF_OPTION_NOT_IN_USE,
}


@dataclass
class RoomConfig:
    """What a room's subentry says about the select it drives."""

    key: str
    name: str
    subentry_id: str
    select_entity: str | None = None
    options: dict[str, str] = field(default_factory=dict)


class HeedCoordinator(DataUpdateCoordinator[Resolution]):
    """One per config entry."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(minutes=max(1, int(self._option_of(entry, CONF_REFRESH_MIN)))),
        )
        self._store: Store[dict[str, Any]] = Store(hass, STORE_VERSION, f"{DOMAIN}.{entry.entry_id}")
        self.apply_enabled = False
        self.applied: dict[str, str] = {}
        self.known_profiles: dict[str, list[str]] = {}  # select entity -> its options when last seen
        self.suggestions: list[dict[str, Any]] = []
        self.dismissed: list[str] = []
        self.vocab = Vocabulary([], [])
        self.rooms: dict[str, RoomConfig] = {}
        self.subject_keys: dict[str, str] = {}  # subentry id -> subject key
        self.events: list[RawEvent] = []
        self.read_ok = True
        self.read_error: str | None = None
        self.resolved_at: datetime | None = None
        self._issues: set[str] = set()
        self._unsub_boundary: CALLBACK_TYPE | None = None
        self._stopped = False
        self._last_suggestion_scan: datetime | None = None

    # ---- settings -------------------------------------------------------------------------------------------------

    @staticmethod
    def _option_of(entry: ConfigEntry, key: str) -> Any:
        return entry.options.get(key, DEFAULTS.get(key))

    def option(self, key: str) -> Any:
        return self._option_of(self.config_entry, key)

    @property
    def calendars(self) -> list[str]:
        return list(self.option(CONF_CALENDARS) or [])

    @property
    def suggestion_calendars(self) -> list[str]:
        return [c for c in (self.option(CONF_SUGGEST_CALENDARS) or []) if c not in self.calendars]

    @property
    def write_calendar(self) -> str:
        if not self.calendars:
            raise HomeAssistantError("No calendar is set for Heed")
        return self.calendars[0]

    @property
    def midday(self) -> time:
        return dt_util.parse_time(str(self.option(CONF_MIDDAY))) or time(12, 0)

    def build_vocabulary(self) -> None:
        """Read the vocabulary from the entry's subentries and options. Cheap, so it is rebuilt on every refresh."""
        by_type: dict[str, list] = {}
        for sub in self.config_entry.subentries.values():
            by_type.setdefault(sub.subentry_type, []).append(sub)

        subjects: list[Subject] = []
        keys: dict[str, str] = {}
        for sub in by_type.get(SUBENTRY_PERSON, []):
            person = Subject.make(
                sub.data[CONF_NAME],
                PERSON,
                sub.data.get(CONF_ALIASES, []),
                counts_for_empty=bool(sub.data.get(CONF_COUNTS_FOR_EMPTY, True)),
            )
            subjects.append(person)
            keys[sub.subentry_id] = person.key

        def people(ids: list[str] | None) -> tuple[str, ...]:
            return tuple(keys[i] for i in ids or [] if i in keys)

        for sub in by_type.get(SUBENTRY_GROUP, []):
            group = Subject.make(sub.data[CONF_NAME], GROUP, sub.data.get(CONF_ALIASES, []), members=people(sub.data.get(CONF_MEMBERS)))
            subjects.append(group)
            keys[sub.subentry_id] = group.key

        rooms: dict[str, RoomConfig] = {}
        for sub in by_type.get(SUBENTRY_ROOM, []):
            select = sub.data.get(CONF_SELECT_ENTITY)
            profiles = self._profiles(select) if select else ()
            room = Subject.make(
                sub.data[CONF_NAME], ROOM, sub.data.get(CONF_ALIASES, []), users=people(sub.data.get(CONF_USERS)), profiles=profiles
            )
            subjects.append(room)
            keys[sub.subentry_id] = room.key
            rooms[room.key] = RoomConfig(
                key=room.key,
                name=room.name,
                subentry_id=sub.subentry_id,
                select_entity=select,
                options={
                    field_key: sub.data[field_key]
                    for field_key in (
                        CONF_OPTION_NORMAL,
                        CONF_OPTION_GUESTS,
                        CONF_OPTION_EMPTY,
                        CONF_OPTION_HOME_DAY,
                        CONF_OPTION_NOT_IN_USE,
                    )
                    if sub.data.get(field_key)
                },
            )

        for sub in by_type.get(SUBENTRY_SYSTEM, []):
            system = Subject.make(sub.data[CONF_NAME], SYSTEM, sub.data.get(CONF_ALIASES, []))
            subjects.append(system)
            keys[sub.subentry_id] = system.key

        kinds = builtin_kinds({role: self.option(alias_option(role)) for role in BUILTIN_ROLES})
        for sub in by_type.get(SUBENTRY_KIND, []):
            kinds.append(Kind.custom(sub.data[CONF_NAME], sub.data.get(CONF_APPLIES_TO) or [PERSON], sub.data.get(CONF_ALIASES, [])))

        self.vocab = Vocabulary(subjects, kinds, ignore_prefixes=self.option(CONF_IGNORE_PREFIXES) or [])
        self.rooms = rooms
        self.subject_keys = keys

    def _profiles(self, select: str) -> tuple[str, ...]:
        """The select's options. Remembered, so a title naming a profile still reads while the select is starting up."""
        state = self.hass.states.get(select)
        options = list(state.attributes.get("options") or []) if state else []
        if options and self.known_profiles.get(select) != options:
            self.known_profiles[select] = options
            self._save()
        return tuple(options or self.known_profiles.get(select, ()))

    # ---- lifecycle ------------------------------------------------------------------------------------------------

    async def async_load(self) -> None:
        stored = await self._store.async_load() or {}
        self.apply_enabled = bool(stored.get("apply", False))
        self.applied = dict(stored.get("applied", {}))
        self.known_profiles = {k: list(v) for k, v in stored.get("profiles", {}).items()}
        self.suggestions = list(stored.get("suggestions", []))
        self.dismissed = list(stored.get("dismissed", []))

    def _stored(self) -> dict[str, Any]:
        return {
            "apply": self.apply_enabled,
            "applied": self.applied,
            "profiles": self.known_profiles,
            "suggestions": self.suggestions,
            "dismissed": self.dismissed,
        }

    def _save(self) -> None:
        self._store.async_delay_save(self._stored, 1)

    async def async_flush(self) -> None:
        """Write now. Called on unload, so a reload straight after a change does not read stale storage."""
        await self._store.async_save(self._stored())

    @callback
    def async_start(self) -> None:
        """Refresh when a calendar or a room's select changes, on top of the regular tick and the next boundary."""
        self.build_vocabulary()
        watched = {*self.calendars, *(room.select_entity for room in self.rooms.values() if room.select_entity)}

        @callback
        def _changed(_event: Event) -> None:
            self.hass.async_create_task(self.async_request_refresh())

        if watched:
            self.config_entry.async_on_unload(async_track_state_change_event(self.hass, list(watched), _changed))
        self.config_entry.async_on_unload(self._stop)

    @callback
    def _stop(self) -> None:
        """The entry is unloading: a refresh still reading the calendar must not start anything new."""
        self._stopped = True
        self._cancel_boundary()

    @callback
    def _cancel_boundary(self) -> None:
        if self._unsub_boundary:
            self._unsub_boundary()
            self._unsub_boundary = None

    @callback
    def async_clear_issues(self) -> None:
        for issue_id in self._issues:
            ir.async_delete_issue(self.hass, DOMAIN, issue_id)
        self._issues.clear()

    # ---- the refresh ----------------------------------------------------------------------------------------------

    async def _async_update_data(self) -> Resolution:
        self.build_vocabulary()
        now = dt_util.now()
        window_start = dt_util.start_of_local_day(now)
        window_end = now + timedelta(days=int(self.option(CONF_LOOKAHEAD_DAYS)))
        try:
            events: list[RawEvent] = []
            for calendar in self.calendars:
                events.extend(await calendar_io.async_read(self.hass, calendar, window_start, window_end))
        except Exception as err:  # noqa: BLE001 - any calendar fault is handled the same way
            # A failed read changes nothing: carry on from the events last read, and say so.
            self.read_ok = False
            self.read_error = str(err) or type(err).__name__
            if self.data is None:
                raise UpdateFailed(f"Could not read the calendar: {self.read_error}") from err
        else:
            self.read_ok = True
            self.read_error = None
            self.events = events
            self.resolved_at = now

        resolution = resolve(self.events, self.vocab, now, midday=self.midday)
        if self._stopped:
            # Unloaded while the calendar was being read: no events, repairs, room changes or timers from here.
            return resolution
        previous = self.data
        if previous is not None and previous.now != resolution.now:
            self.hass.bus.async_fire(
                EVENT_CHANGED,
                {
                    "started": sorted(set(resolution.now) - set(previous.now)),
                    "ended": sorted(set(previous.now) - set(resolution.now)),
                    "now": resolution.now,
                },
            )
        self._sync_issues(resolution)
        await self._scan_suggestion_calendars(resolution, now)
        self._prune_suggestions(resolution, now)
        await self._apply_room_plans(resolution)
        self._schedule_boundary(resolution)
        return resolution

    def _schedule_boundary(self, resolution: Resolution) -> None:
        """Refresh the moment the next event starts or ends, so nothing waits for the tick."""
        self._cancel_boundary()
        if resolution.next_boundary is None:
            return

        @callback
        def _due(_now: datetime) -> None:
            self._unsub_boundary = None
            self.hass.async_create_task(self.async_refresh())

        self._unsub_boundary = async_track_point_in_time(self.hass, _due, resolution.next_boundary + timedelta(seconds=1))

    def _sync_issues(self, resolution: Resolution) -> None:
        """One repair per title that could not be read, gone again once the title is fixed or the event has passed."""
        wanted: dict[str, Any] = {}
        for unread in resolution.unrecognised:
            event = unread.event
            if event.end <= resolution.at:
                continue
            wanted[f"unrecognised_{slug(event.uid or event.title)}_{event.start:%Y%m%d%H%M}"] = unread
        for issue_id in self._issues - set(wanted):
            ir.async_delete_issue(self.hass, DOMAIN, issue_id)
        for issue_id, unread in wanted.items():
            if issue_id in self._issues:
                continue
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                issue_id,
                is_fixable=False,
                is_persistent=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key="unrecognised_title",
                translation_placeholders={
                    "title": unread.event.title or "(no title)",
                    "when": _when(unread.event),
                    "reason": unread.reason,
                },
            )
        self._issues = set(wanted)

    # ---- room plans -----------------------------------------------------------------------------------------------

    def wanted_option(self, room: RoomConfig, plan: RoomPlan) -> str | None:
        """The option the room's select should be on for this plan. None when the room drives no select."""
        if not room.select_entity:
            return None
        state = self.hass.states.get(room.select_entity)
        available = list(state.attributes.get("options") or []) if state else []
        normal = room.options.get(CONF_OPTION_NORMAL, DEFAULT_OPTION_NORMAL)
        if plan.use == USE_PROFILE and plan.profile:
            wanted = plan.profile
        elif plan.use in _USE_OPTION:
            wanted = room.options.get(_USE_OPTION[plan.use], normal)
        elif plan.kind and plan.use not in ("normal", "in_use"):
            wanted = plan.kind  # a custom kind: use an option of the same name if the select has one
        else:
            wanted = normal
        match = next((option for option in available if normalise(option) == normalise(wanted)), None)
        if match is None and available:
            match = next((option for option in available if normalise(option) == normalise(normal)), None)
        return match if available else wanted

    async def _apply_room_plans(self, resolution: Resolution, *, force: bool = False, only: set[str] | None = None) -> list[str]:
        """Move a room's select when its plan changes. Never because the select differs from the plan.

        A change made by hand therefore stays until the plan next changes. `force` (the Reapply button) puts every
        room on its plan now.
        """
        if not (self.apply_enabled or force):
            return []
        changed: list[str] = []
        dirty = False
        for key, plan in resolution.rooms.items():
            room = self.rooms.get(key)
            if room is None or not room.select_entity or (only is not None and key not in only):
                continue
            state = self.hass.states.get(room.select_entity)
            if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
                continue  # try again on the next refresh
            wanted = self.wanted_option(room, plan)
            if wanted is None or wanted not in (state.attributes.get("options") or []):
                continue
            previous = self.applied.get(key)
            if previous is None and not force:
                # First sight of this room: note where the plan stands and wait for it to change.
                self.applied[key] = wanted
                dirty = True
                continue
            if previous == wanted and not force:
                continue
            if state.state != wanted:
                try:
                    # select and input_select both take select_option
                    await self.hass.services.async_call(
                        room.select_entity.split(".", 1)[0],
                        "select_option",
                        {"entity_id": room.select_entity, "option": wanted},
                        blocking=True,
                    )
                except Exception as err:  # noqa: BLE001 - one room failing must not stop the others
                    _LOGGER.warning("Could not set %s to %s: %s", room.select_entity, wanted, err)
                    continue
                changed.append(key)
                self.hass.bus.async_fire(
                    EVENT_ROOM_PLAN_APPLIED,
                    {
                        "room": room.name,
                        "room_key": key,
                        "entity_id": room.select_entity,
                        "option": wanted,
                        "previous_option": state.state,
                        "use": plan.use,
                        "because": plan.because,
                        "until": plan.until.isoformat() if plan.until else None,
                    },
                )
            self.applied[key] = wanted
            dirty = True
        if dirty:
            self._save()
        return changed

    async def async_set_apply(self, enabled: bool) -> None:
        self.apply_enabled = enabled
        self._save()
        if enabled and self.data is not None:
            await self._apply_room_plans(self.data)
        self.async_update_listeners()

    async def async_reapply(self, rooms: list[str] | None = None) -> list[str]:
        if self.data is None:
            return []
        only = None
        if rooms:
            only = {self._subject(name, ROOM).key for name in rooms}
        changed = await self._apply_room_plans(self.data, force=True, only=only)
        self.async_update_listeners()
        return changed

    # ---- adding, ending and removing ------------------------------------------------------------------------------

    def _subject(self, text: str, subject_type: str | None = None) -> Subject:
        subject = self.vocab.find_subject(text)
        if subject is None or (subject_type and subject.type != subject_type):
            known = ", ".join(sorted(s.name for s in self.vocab.subjects.values() if not subject_type or s.type == subject_type))
            raise ServiceValidationError(f"'{text}' is not known. Known: {known or 'nothing yet'}")
        return subject

    def _kind(self, subject: Subject, text: str) -> Kind:
        kind = self.vocab.find_kind(subject, text)
        if kind is None:
            known = ", ".join(k.name for k in self.vocab.kinds_for(subject))
            raise ServiceValidationError(f"'{text}' is not a kind {subject.name} can take. It can take: {known}")
        return kind

    def _span(self, data: dict[str, Any]) -> tuple[date | datetime, date | datetime, datetime, datetime, bool]:
        """Work out the span an action asked for. Returns what the calendar takes, the aware span, and all-day."""
        start, end = data.get("start"), data.get("end")
        first, last = data.get("start_date"), data.get("end_date")
        if (first or last) and (start or end):
            raise ServiceValidationError("Give dates for whole days or times for part of a day, not both")
        if first or last:
            first = first or dt_util.now().date()
            last = last or first
            if last < first:
                raise ServiceValidationError("The end date is before the start date")
            cal_start, cal_end = calendar_io.all_day_span(first, last)
            tz = dt_util.get_default_time_zone()
            return cal_start, cal_end, datetime.combine(cal_start, time(0), tz), datetime.combine(cal_end, time(0), tz), True
        if end is None:
            raise ServiceValidationError("Say when it ends: an end time, or dates for whole days")
        start = dt_util.as_local(start) if start else dt_util.now().replace(second=0, microsecond=0)
        end = dt_util.as_local(end)
        if end <= start:
            raise ServiceValidationError("The end is not after the start")
        return start, end, start, end, False

    async def async_add(self, data: dict[str, Any]) -> dict[str, Any]:
        subject = self._subject(data["subject"])
        kind = self._kind(subject, data["kind"])
        cal_start, cal_end, start, end, all_day = self._span(data)
        title = self.vocab.title_for(subject, kind)
        parsed = self.vocab.parse(title)
        if parsed.status != OK or parsed.key != f"{subject.key}:{kind.key}":
            raise ServiceValidationError(f"'{title}' would not read back as {subject.name} {kind.name}; rename one of them")
        await calendar_io.async_create(self.hass, self.write_calendar, title, cal_start, cal_end, data.get("note"))
        await self.async_refresh()
        return {
            "title": title,
            "key": parsed.key,
            "start": start.isoformat(),
            "end": end.isoformat(),
            "all_day": all_day,
            "calendar": self.write_calendar,
        }

    def _own_events(self) -> list[RawEvent]:
        return [e for e in self.events if e.calendar in self.calendars]

    async def async_end(self, data: dict[str, Any]) -> dict[str, Any]:
        """End what is running now: one event by uid, or every running event for a subject and kind."""
        now = dt_util.now()
        if uid := data.get("uid"):
            targets = [e for e in self._own_events() if e.uid == uid and e.running(now)]
        else:
            if not data.get("subject"):
                raise ServiceValidationError("Give a uid, or a subject (and a kind to narrow it)")
            subject = self._subject(data["subject"])
            kind = self._kind(subject, data["kind"]) if data.get("kind") else None
            resolution = resolve(self._own_events(), self.vocab, now, midday=self.midday)
            targets = [
                item.event
                for item in resolution.running()
                if item.subject.key == subject.key and (kind is None or item.kind.key == kind.key)
            ]
        if not targets:
            raise ServiceValidationError("Nothing matching is running now")
        done = [{"title": event.title, "result": await calendar_io.async_end(self.hass, event, now)} for event in targets]
        await self.async_refresh()
        return {"ended": done}

    async def async_remove(self, uid: str) -> dict[str, Any]:
        targets = [e for e in self._own_events() if e.uid == uid]
        if not targets:
            raise ServiceValidationError(f"No event with uid {uid} in the next {self.option(CONF_LOOKAHEAD_DAYS)} days")
        await calendar_io.async_delete(self.hass, targets[0])
        await self.async_refresh()
        return {"removed": targets[0].title}

    # ---- suggestions ----------------------------------------------------------------------------------------------

    @staticmethod
    def _signature(key: str, start: datetime, end: datetime) -> str:
        return f"{key}|{start.isoformat()}|{end.isoformat()}"

    def _suggest(
        self, subject: Subject, kind: Kind, start: datetime, end: datetime, all_day: bool, source: str, reason: str | None
    ) -> dict | None:
        """File a suggestion unless it is already there, was dismissed, or the calendar already says it."""
        key = f"{subject.key}:{kind.key}"
        signature = self._signature(key, start, end)
        if signature in self.dismissed or any(s["signature"] == signature for s in self.suggestions):
            return None
        if self.data is not None and covered(self.data.items, self.vocab, key, start, end):
            return None
        suggestion = {
            "id": uuid.uuid4().hex[:8],
            "signature": signature,
            "key": key,
            "subject": subject.name,
            "kind": kind.name,
            "title": self.vocab.title_for(subject, kind),
            "start": start.isoformat(),
            "end": end.isoformat(),
            "all_day": all_day,
            "source": source,
            "reason": reason,
            "created": dt_util.now().isoformat(),
        }
        self.suggestions.append(suggestion)
        self._save()
        self.hass.bus.async_fire(EVENT_SUGGESTION_ADDED, {k: v for k, v in suggestion.items() if k != "signature"})
        return suggestion

    async def async_suggest(self, data: dict[str, Any]) -> dict[str, Any]:
        subject = self._subject(data["subject"])
        kind = self._kind(subject, data["kind"])
        _cal_start, _cal_end, start, end, all_day = self._span(data)
        suggestion = self._suggest(subject, kind, start, end, all_day, data.get("source") or "agent", data.get("reason"))
        self.async_update_listeners()
        if suggestion is None:
            return {"filed": False, "why": "Already suggested, dismissed before, or already in the calendar"}
        return {"filed": True, "suggestion_id": suggestion["id"], "title": suggestion["title"]}

    def _find_suggestion(self, suggestion_id: str) -> dict[str, Any]:
        for suggestion in self.suggestions:
            if suggestion["id"] == suggestion_id:
                return suggestion
        raise ServiceValidationError(f"No suggestion with id {suggestion_id}")

    async def async_accept_suggestion(self, suggestion_id: str) -> dict[str, Any]:
        suggestion = self._find_suggestion(suggestion_id)
        start, end = dt_util.parse_datetime(suggestion["start"]), dt_util.parse_datetime(suggestion["end"])
        cal_start, cal_end = (start.date(), end.date()) if suggestion["all_day"] else (start, end)
        note = f"Suggested by {suggestion['source']}" + (f": {suggestion['reason']}" if suggestion.get("reason") else "")
        await calendar_io.async_create(self.hass, self.write_calendar, suggestion["title"], cal_start, cal_end, note)
        # The calendar changing may already have refreshed and pruned it, so drop it by id.
        self.suggestions = [s for s in self.suggestions if s["id"] != suggestion_id]
        self._save()
        await self.async_refresh()
        return {"added": suggestion["title"]}

    async def async_dismiss_suggestion(self, suggestion_id: str) -> dict[str, Any]:
        suggestion = self._find_suggestion(suggestion_id)
        self.suggestions = [s for s in self.suggestions if s["id"] != suggestion_id]
        self.dismissed = [*self.dismissed, suggestion["signature"]][-MAX_DISMISSED:]
        self._save()
        self.async_update_listeners()
        return {"dismissed": suggestion["title"]}

    async def _scan_suggestion_calendars(self, resolution: Resolution, now: datetime, *, force: bool = False) -> None:
        """A title in another calendar that reads under the grammar is offered, never added."""
        calendars = self.suggestion_calendars
        if not calendars or (not force and self._last_suggestion_scan and now - self._last_suggestion_scan < SUGGESTION_SCAN):
            return
        self._last_suggestion_scan = now
        end = now + timedelta(days=int(self.option(CONF_LOOKAHEAD_DAYS)))
        for calendar in calendars:
            try:
                events = await calendar_io.async_read(self.hass, calendar, now, end)
            except Exception as err:  # noqa: BLE001 - a calendar we only take suggestions from must never stop anything else
                _LOGGER.debug("Could not read %s for suggestions: %s", calendar, err)
                continue
            state = self.hass.states.get(calendar)
            name = state.name if state else calendar
            for event in events:
                # A question mark means the plan is not settled, so it is not offered.
                if "?" in event.title:
                    continue
                parsed = self.vocab.parse(event.title)
                if parsed.status != OK or event.end <= now:
                    continue
                key = parsed.key
                if covered(resolution.items, self.vocab, key, event.start, event.end):
                    continue
                self._suggest(parsed.subject, parsed.kind, event.start, event.end, event.all_day, calendar, f"'{event.title}' in {name}")

    def _prune_suggestions(self, resolution: Resolution, now: datetime) -> None:
        """Drop suggestions that have passed or that the calendar now covers."""
        keep = []
        for suggestion in self.suggestions:
            start, end = dt_util.parse_datetime(suggestion["start"]), dt_util.parse_datetime(suggestion["end"])
            if end is None or start is None or end <= now or covered(resolution.items, self.vocab, suggestion["key"], start, end):
                continue
            keep.append(suggestion)
        if len(keep) != len(self.suggestions):
            self.suggestions = keep
            self._save()

    def resolve_at(self, at: datetime) -> Resolution:
        """What the events last read say about another moment (inside the look-ahead window)."""
        return resolve(self.events, self.vocab, dt_util.as_local(at), midday=self.midday)

    def public_suggestions(self) -> list[dict[str, Any]]:
        return [{k: v for k, v in suggestion.items() if k != "signature"} for suggestion in self.suggestions]

    async def async_force_refresh(self) -> None:
        self._last_suggestion_scan = None
        await self.async_refresh()


def _when(event: RawEvent) -> str:
    if event.all_day:
        last = (event.end - timedelta(days=1)).date()
        first = event.start.date()
        return f"{first:%a %d %b}" if first == last else f"{first:%a %d %b} to {last:%a %d %b}"
    return f"{event.start:%a %d %b %H:%M} to {event.end:%a %d %b %H:%M}"
