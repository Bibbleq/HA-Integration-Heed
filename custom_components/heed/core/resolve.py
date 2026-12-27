"""Turn calendar events into what is in force. Pure Python: nothing here imports Home Assistant.

The resolver states facts and one derived plan per room. It never acts.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, tzinfo

from .vocab import (
    GROUP,
    IGNORED,
    OK,
    PERSON,
    ROLE_GUESTS,
    ROLE_IN_USE,
    ROLE_NOT_IN_USE,
    ROLE_OFF,
    ROLE_OUT,
    ROLE_PROFILE,
    ROLE_SYSTEM_OFF,
    ROOM,
    SYSTEM,
    Kind,
    Subject,
    Vocabulary,
)

STATUS_NORMAL = "normal"
STATUS_OUT = "out"
STATUS_OFF = "off"

USE_NORMAL = "normal"
USE_GUESTS = "guests"
USE_IN_USE = "in_use"
USE_NOT_IN_USE = "not_in_use"
USE_EMPTY = "empty"
USE_HOME_DAY = "home_day"
USE_PROFILE = "profile"

# A deviation naming the room wins over anything worked out from people. Among deviations: lower number first.
_ROOM_PRIORITY = {ROLE_GUESTS: 0, ROLE_PROFILE: 1, ROLE_IN_USE: 2, ROLE_NOT_IN_USE: 3}
_ROOM_USE = {ROLE_GUESTS: USE_GUESTS, ROLE_PROFILE: USE_PROFILE, ROLE_IN_USE: USE_IN_USE, ROLE_NOT_IN_USE: USE_NOT_IN_USE}


@dataclass(frozen=True)
class RawEvent:
    """A calendar event as read. `start` and `end` are aware; an all-day event runs local midnight to local midnight."""

    title: str
    start: datetime
    end: datetime
    all_day: bool
    calendar: str = ""
    uid: str | None = None
    recurrence_id: str | None = None
    description: str | None = None

    def running(self, now: datetime) -> bool:
        return self.start <= now < self.end

    def counts_for(self, day: date, tz: tzinfo, midday: time) -> bool:
        """An all-day event counts for every day it covers; a timed one for a day whose midday it covers."""
        if self.all_day:
            return self.start.astimezone(tz).date() <= day < self.end.astimezone(tz).date()
        return self.start <= datetime.combine(day, midday, tz) < self.end


@dataclass(frozen=True)
class Item:
    """An event the vocabulary could read."""

    event: RawEvent
    subject: Subject
    kind: Kind

    @property
    def key(self) -> str:
        return f"{self.subject.key}:{self.kind.key}"


@dataclass(frozen=True)
class Unrecognised:
    event: RawEvent
    reason: str


@dataclass(frozen=True)
class SubjectStatus:
    """A person or a system right now."""

    status: str
    active: tuple[str, ...] = ()  # kind keys running now
    because: str | None = None
    until: datetime | None = None
    today: tuple[str, ...] = ()
    tomorrow: tuple[str, ...] = ()


@dataclass(frozen=True)
class RoomPlan:
    """How a room is being used right now, and why."""

    use: str
    because: str | None = None
    until: datetime | None = None
    profile: str | None = None  # the name asked for, when use is USE_PROFILE
    kind: str | None = None  # the kind key of the deviation, when one decides


@dataclass
class Resolution:
    at: datetime
    items: list[Item] = field(default_factory=list)
    unrecognised: list[Unrecognised] = field(default_factory=list)
    now: list[str] = field(default_factory=list)
    today: list[str] = field(default_factory=list)
    tomorrow: list[str] = field(default_factory=list)
    people: dict[str, SubjectStatus] = field(default_factory=dict)
    systems: dict[str, SubjectStatus] = field(default_factory=dict)
    rooms: dict[str, RoomPlan] = field(default_factory=dict)
    planned_empty: bool = False
    planned_return: datetime | None = None
    next_boundary: datetime | None = None

    def running(self) -> list[Item]:
        return [item for item in self.items if item.event.running(self.at)]


def classify(events: Iterable[RawEvent], vocab: Vocabulary) -> tuple[list[Item], list[Unrecognised]]:
    items: list[Item] = []
    unrecognised: list[Unrecognised] = []
    for event in sorted(events, key=lambda e: (e.start, e.end, e.title)):
        parsed = vocab.parse(event.title)
        if parsed.status == OK:
            items.append(Item(event, parsed.subject, parsed.kind))
        elif parsed.status != IGNORED:
            unrecognised.append(Unrecognised(event, parsed.reason or "Could not be read"))
    return items, unrecognised


def _keys(items: Iterable[Item], vocab: Vocabulary) -> list[str]:
    """`subject:kind` for each item, plus one per person when the subject is a group."""
    keys: dict[str, None] = {}
    for item in items:
        keys.setdefault(item.key)
        if item.subject.type == GROUP:
            for person in vocab.people_in(item.subject):
                keys.setdefault(f"{person}:{item.kind.key}")
    return sorted(keys)


def _for_person(items: Iterable[Item], vocab: Vocabulary, person: str) -> list[Item]:
    return [i for i in items if i.subject.type in (PERSON, GROUP) and person in vocab.people_in(i.subject)]


def _chain_end(items: Iterable[Item], now: datetime) -> tuple[datetime, Item] | None:
    """Follow events that run now and then hand over to one another. Returns when the run ends and its last event."""
    pool = list(items)
    point, last = now, None
    while True:
        cover = [i for i in pool if i.event.start <= point < i.event.end]
        if not cover:
            break
        last = max(cover, key=lambda i: i.event.end)
        point = last.event.end
    return (point, last) if last else None


def _names(vocab: Vocabulary, people: Iterable[str]) -> str:
    names = [vocab.subjects[p].name for p in people]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _day_kinds(items: Iterable[Item], day: date, tz: tzinfo, midday: time) -> tuple[str, ...]:
    return tuple(sorted({i.kind.key for i in items if i.event.counts_for(day, tz, midday)}))


def _status(
    items: list[Item], now: datetime, day: date, tz: tzinfo, midday: time, order: tuple[str, ...], *, other_kinds_count: bool = False
) -> SubjectStatus:
    """A subject's status: the first role in `order` that is running, else normal.

    Every running kind is listed in `active` either way. With `other_kinds_count` (systems), a running kind outside
    `order` becomes the status too, because a system has no other way to say what is different about it.
    """
    running = [i for i in items if i.event.running(now)]
    today = _day_kinds(items, day, tz, midday)
    tomorrow = _day_kinds(items, day + timedelta(days=1), tz, midday)
    active = tuple(sorted({i.kind.key for i in running}))
    lead = next((i for role in order for i in running if i.kind.role == role), None)
    if lead is None and other_kinds_count:
        lead = max(running, key=lambda i: i.event.start, default=None)
    if lead is None:
        return SubjectStatus(STATUS_NORMAL, active=active, today=today, tomorrow=tomorrow)
    end = _chain_end([i for i in items if i.kind.key == lead.kind.key], now)
    return SubjectStatus(
        lead.kind.key, active=active, because=lead.event.title, until=end[0] if end else lead.event.end, today=today, tomorrow=tomorrow
    )


def _room_plan(room: Subject, items: list[Item], vocab: Vocabulary, now: datetime) -> RoomPlan:
    named = [i for i in items if i.subject.key == room.key and i.event.running(now)]
    if named:
        # Most specific first; between equals the one that started last is the latest instruction.
        lead = min(named, key=lambda i: (_ROOM_PRIORITY.get(i.kind.role, 1), -i.event.start.timestamp()))
        use = _ROOM_USE.get(lead.kind.role, lead.kind.key)
        return RoomPlan(
            use=use,
            because=lead.event.title,
            until=lead.event.end,
            profile=lead.kind.name if lead.kind.role == ROLE_PROFILE else None,
            kind=lead.kind.key,
        )
    users = [u for u in room.users if u in vocab.subjects]
    if not users:
        return RoomPlan(USE_NORMAL)
    out: dict[str, datetime] = {}
    off: dict[str, datetime] = {}
    for user in users:
        mine = _for_person(items, vocab, user)
        if end := _chain_end([i for i in mine if i.kind.role == ROLE_OUT], now):
            out[user] = end[0]
        elif end := _chain_end([i for i in mine if i.kind.role == ROLE_OFF], now):
            off[user] = end[0]
    if len(out) == len(users):
        return RoomPlan(USE_EMPTY, because=f"{_names(vocab, users)} out", until=min(out.values()))
    if off:
        return RoomPlan(USE_HOME_DAY, because=f"{_names(vocab, off)} off", until=max(off.values()))
    return RoomPlan(USE_NORMAL)


def resolve(events: Iterable[RawEvent], vocab: Vocabulary, now: datetime, *, midday: time = time(12, 0)) -> Resolution:
    """What is in force at `now`, given every event in the window."""
    tz = now.tzinfo
    day = now.date()
    items, unrecognised = classify(events, vocab)
    result = Resolution(at=now, items=items, unrecognised=unrecognised)
    result.now = _keys((i for i in items if i.event.running(now)), vocab)
    result.today = _keys((i for i in items if i.event.counts_for(day, tz, midday)), vocab)
    result.tomorrow = _keys((i for i in items if i.event.counts_for(day + timedelta(days=1), tz, midday)), vocab)

    for person in vocab.people():
        result.people[person.key] = _status(_for_person(items, vocab, person.key), now, day, tz, midday, (ROLE_OUT, ROLE_OFF))
    for system in vocab.of_type(SYSTEM):
        result.systems[system.key] = _status(
            [i for i in items if i.subject.key == system.key], now, day, tz, midday, (ROLE_SYSTEM_OFF,), other_kinds_count=True
        )
    for room in vocab.of_type(ROOM):
        result.rooms[room.key] = _room_plan(room, items, vocab, now)

    # The place is empty by plan when everyone who counts is out. The return is the first of them back, and only
    # known when that person's last event is timed: an all-day event ends at midnight, which is not a return time.
    household = [p.key for p in vocab.people() if p.counts_for_empty]
    ends = {p: _chain_end([i for i in _for_person(items, vocab, p) if i.kind.role == ROLE_OUT], now) for p in household}
    if household and all(ends.values()):
        result.planned_empty = True
        first_back, last = min(ends.values(), key=lambda pair: pair[0])
        result.planned_return = None if last.event.all_day else first_back

    edges = {t for i in items for t in (i.event.start, i.event.end) if t > now}
    edges.add(datetime.combine(day + timedelta(days=1), time(0, 0), tz))
    result.next_boundary = min(edges)
    return result


def covered(items: Iterable[Item], vocab: Vocabulary, key: str, start: datetime, end: datetime) -> bool:
    """True when an event already says `key` for the whole of start to end (a group event covers its people)."""
    for item in items:
        if key in _keys([item], vocab) and item.event.start <= start and item.event.end >= end:
            return True
    return False
