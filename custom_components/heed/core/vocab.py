"""Vocabulary and title parsing. Pure Python: nothing here imports Home Assistant.

A title is `<Subject> - <Kind>` in either order. Case and punctuation are ignored, so `Ivy - Out`, `ivy out` and
`Out - Ivy` are the same thing. The subject is a person, a group of people, a room or a system; the kind says what is
different about it. Which words mean what is data (the Vocabulary), never code.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

PERSON = "person"
GROUP = "group"
ROOM = "room"
SYSTEM = "system"
SUBJECT_TYPES = (PERSON, GROUP, ROOM, SYSTEM)

# What a kind means to the resolver. A custom kind means nothing to it and is only reported.
ROLE_OUT = "out"
ROLE_OFF = "off"
ROLE_UP_LATE = "up_late"
ROLE_GUESTS = "guests"
ROLE_IN_USE = "in_use"
ROLE_NOT_IN_USE = "not_in_use"
ROLE_SYSTEM_OFF = "system_off"
ROLE_PROFILE = "profile"
ROLE_CUSTOM = "custom"

BUILTIN_ROLES = (ROLE_OUT, ROLE_OFF, ROLE_UP_LATE, ROLE_GUESTS, ROLE_IN_USE, ROLE_NOT_IN_USE, ROLE_SYSTEM_OFF)

# role -> (key used in `subject:kind`, display name, subject type it applies to, default aliases)
BUILTIN_KINDS: dict[str, tuple[str, str, str, tuple[str, ...]]] = {
    ROLE_OUT: ("out", "Out", PERSON, ("out", "away")),
    ROLE_OFF: ("off", "Off", PERSON, ("off", "holiday", "leave", "inset", "inset day", "sick", "off work", "off school")),
    ROLE_UP_LATE: ("up_late", "Up late", PERSON, ("up late", "late night", "late")),
    ROLE_GUESTS: ("guests", "Guests", ROOM, ("guests", "guest")),
    ROLE_IN_USE: ("in_use", "In use", ROOM, ("in use", "heat", "heated")),
    ROLE_NOT_IN_USE: ("not_in_use", "Not in use", ROOM, ("not in use", "off", "closed", "out of use")),
    ROLE_SYSTEM_OFF: ("off", "Off", SYSTEM, ("off", "paused", "disabled")),
}

OK = "ok"
IGNORED = "ignored"
UNRECOGNISED = "unrecognised"


def normalise(text: str) -> str:
    """Lower-case, drop possessives, and turn every run of punctuation or spaces into one space."""
    text = re.sub(r"[’']s\b", "", str(text).lower())
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def slug(text: str) -> str:
    return normalise(text).replace(" ", "_")


def _aliases(name: str, aliases: Iterable[str]) -> tuple[str, ...]:
    """The name plus its aliases, normalised, in order, without blanks or repeats."""
    seen: dict[str, None] = {}
    for alias in (name, *aliases):
        if norm := normalise(alias):
            seen.setdefault(norm)
    return tuple(seen)


@dataclass(frozen=True)
class Subject:
    """A person, a group, a room or a system."""

    key: str
    name: str
    type: str
    aliases: tuple[str, ...] = ()
    members: tuple[str, ...] = ()  # group: the people in it
    users: tuple[str, ...] = ()  # room: the people who use it
    profiles: tuple[str, ...] = ()  # room: names its target select offers, usable as kinds
    counts_for_empty: bool = True  # person: must be out for the place to count as empty

    @classmethod
    def make(cls, name: str, type: str, aliases: Iterable[str] = (), **extra) -> Subject:
        return cls(key=slug(name), name=name.strip(), type=type, aliases=_aliases(name, aliases), **extra)


@dataclass(frozen=True)
class Kind:
    """What is different. `applies_to` holds subject types; a group takes a person's kinds."""

    key: str
    name: str
    role: str
    applies_to: frozenset[str]
    aliases: tuple[str, ...] = ()

    @classmethod
    def custom(cls, name: str, applies_to: Iterable[str], aliases: Iterable[str] = ()) -> Kind:
        return cls(key=slug(name), name=name.strip(), role=ROLE_CUSTOM, applies_to=frozenset(applies_to), aliases=_aliases(name, aliases))


def builtin_kinds(alias_overrides: dict[str, Iterable[str]] | None = None) -> list[Kind]:
    """The kinds the resolver understands. `alias_overrides` replaces a role's aliases (its name always stays one)."""
    kinds = []
    for role, (key, name, subject_type, defaults) in BUILTIN_KINDS.items():
        aliases = (alias_overrides or {}).get(role)
        kinds.append(
            Kind(
                key=key,
                name=name,
                role=role,
                applies_to=frozenset({subject_type}),
                aliases=_aliases(name, defaults if aliases is None else aliases),
            )
        )
    return kinds


@dataclass(frozen=True)
class Parsed:
    status: str  # OK, IGNORED or UNRECOGNISED
    subject: Subject | None = None
    kind: Kind | None = None
    reason: str | None = None

    @property
    def key(self) -> str | None:
        return f"{self.subject.key}:{self.kind.key}" if self.subject and self.kind else None


class Vocabulary:
    """Every subject and kind that is known, and the one parser that reads titles with them."""

    def __init__(self, subjects: Iterable[Subject], kinds: Iterable[Kind], ignore_prefixes: Iterable[str] = ("note",)) -> None:
        self.subjects: dict[str, Subject] = {s.key: s for s in subjects}
        self.kinds: list[Kind] = list(kinds)
        self.ignore_prefixes = tuple(p for p in (normalise(p) for p in ignore_prefixes) if p)
        # Longest alias first, so "julia bedroom" (a room) is tried before "julia" (a person).
        self._subject_aliases = sorted(
            ((alias, subject) for subject in self.subjects.values() for alias in subject.aliases),
            key=lambda pair: (-len(pair[0]), pair[0]),
        )

    def people(self) -> list[Subject]:
        return [s for s in self.subjects.values() if s.type == PERSON]

    def of_type(self, subject_type: str) -> list[Subject]:
        return [s for s in self.subjects.values() if s.type == subject_type]

    def people_in(self, subject: Subject) -> tuple[str, ...]:
        """The person keys a person or group stands for. Empty for rooms and systems."""
        if subject.type == PERSON:
            return (subject.key,)
        if subject.type == GROUP:
            return tuple(m for m in subject.members if m in self.subjects)
        return ()

    def kinds_for(self, subject: Subject) -> list[Kind]:
        subject_type = PERSON if subject.type == GROUP else subject.type
        kinds = [k for k in self.kinds if subject_type in k.applies_to]
        if subject.type == ROOM:
            taken = {alias for k in kinds for alias in k.aliases}
            for profile in subject.profiles:
                if (norm := normalise(profile)) and norm not in taken:
                    kinds.append(Kind(key=slug(profile), name=profile, role=ROLE_PROFILE, applies_to=frozenset({ROOM}), aliases=(norm,)))
                    taken.add(norm)
        return kinds

    def find_subject(self, text: str) -> Subject | None:
        norm = normalise(text)
        return next((subject for alias, subject in self._subject_aliases if alias == norm), None)

    def find_kind(self, subject: Subject, text: str) -> Kind | None:
        norm = normalise(text)
        return next((k for k in self.kinds_for(subject) if norm in k.aliases), None)

    def title_for(self, subject: Subject, kind: Kind) -> str:
        return f"{subject.name} - {kind.name}"

    def parse(self, title: str) -> Parsed:
        text = normalise(title)
        if not text:
            return Parsed(UNRECOGNISED, reason="The title is empty")
        if any(text == prefix or text.startswith(prefix + " ") for prefix in self.ignore_prefixes):
            return Parsed(IGNORED)
        reason: str | None = None
        for alias, subject in self._subject_aliases:
            for rest in _rests(text, alias):
                if kind := (self.find_kind(subject, rest) if rest else None):
                    return Parsed(OK, subject=subject, kind=kind)
                if reason is None:
                    reason = (
                        f"'{rest}' is not a kind {subject.name} can take"
                        if rest
                        else f"Nothing after '{subject.name}' says what is different"
                    )
        return Parsed(UNRECOGNISED, reason=reason or "No known person, group, room or system in the title")


def _rests(text: str, alias: str) -> list[str]:
    """What is left of the title once the subject is taken off its start or its end."""
    if text == alias:
        return [""]
    rests = []
    if text.startswith(alias + " "):
        rests.append(text[len(alias) + 1 :])
    if text.endswith(" " + alias):
        rests.append(text[: -len(alias) - 1])
    return rests
