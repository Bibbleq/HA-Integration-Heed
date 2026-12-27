"""Constants for Heed."""

from __future__ import annotations

from .core.vocab import BUILTIN_KINDS, BUILTIN_ROLES

DOMAIN = "heed"
PLATFORMS = ["sensor", "binary_sensor", "switch", "button"]

# Entry options (the settings that apply to everything)
CONF_CALENDARS = "calendars"
CONF_SUGGEST_CALENDARS = "suggestion_calendars"
CONF_LOOKAHEAD_DAYS = "lookahead_days"
CONF_REFRESH_MIN = "refresh_minutes"
CONF_MIDDAY = "midday"
CONF_IGNORE_PREFIXES = "ignore_prefixes"
CONF_PEOPLE_ENTITIES = "person_entities"  # first set-up only: person entities to seed people from


def alias_option(role: str) -> str:
    """The option key holding the aliases of a built-in kind."""
    return f"aliases_{role}"


DEFAULTS = {
    CONF_LOOKAHEAD_DAYS: 14,
    CONF_REFRESH_MIN: 5,
    CONF_MIDDAY: "12:00:00",
    CONF_IGNORE_PREFIXES: ["Note"],
    CONF_SUGGEST_CALENDARS: [],
    **{alias_option(role): list(BUILTIN_KINDS[role][3]) for role in BUILTIN_ROLES},
}

# Subentry types: the vocabulary, each item added, edited and removed in the UI
SUBENTRY_PERSON = "person"
SUBENTRY_GROUP = "group"
SUBENTRY_ROOM = "room"
SUBENTRY_SYSTEM = "system"
SUBENTRY_KIND = "kind"
SUBJECT_SUBENTRIES = (SUBENTRY_PERSON, SUBENTRY_GROUP, SUBENTRY_ROOM, SUBENTRY_SYSTEM)

CONF_NAME = "name"
CONF_ALIASES = "aliases"
CONF_PERSON_ENTITY = "person_entity"
CONF_COUNTS_FOR_EMPTY = "counts_for_empty"
CONF_MEMBERS = "members"
CONF_USERS = "users"
CONF_SELECT_ENTITY = "select_entity"
CONF_OPTION_NORMAL = "option_normal"
CONF_OPTION_GUESTS = "option_guests"
CONF_OPTION_EMPTY = "option_empty"
CONF_OPTION_HOME_DAY = "option_home_day"
CONF_OPTION_NOT_IN_USE = "option_not_in_use"
CONF_APPLIES_TO = "applies_to"

ROOM_OPTION_FIELDS = (CONF_OPTION_NORMAL, CONF_OPTION_GUESTS, CONF_OPTION_EMPTY, CONF_OPTION_HOME_DAY, CONF_OPTION_NOT_IN_USE)
DEFAULT_OPTION_NORMAL = "Normal"

# Events on the bus
EVENT_CHANGED = f"{DOMAIN}_changed"
EVENT_ROOM_PLAN_APPLIED = f"{DOMAIN}_room_plan_applied"
EVENT_SUGGESTION_ADDED = f"{DOMAIN}_suggestion_added"

# Services
SERVICE_ADD = "add"
SERVICE_END = "end"
SERVICE_REMOVE = "remove"
SERVICE_QUERY = "query"
SERVICE_SUGGEST = "suggest"
SERVICE_ACCEPT_SUGGESTION = "accept_suggestion"
SERVICE_DISMISS_SUGGESTION = "dismiss_suggestion"
SERVICE_REAPPLY = "reapply_room_plans"
SERVICE_REFRESH = "refresh"

ATTR_SUBJECT = "subject"
ATTR_KIND = "kind"
ATTR_START = "start"
ATTR_END = "end"
ATTR_START_DATE = "start_date"
ATTR_END_DATE = "end_date"
ATTR_NOTE = "note"
ATTR_UID = "uid"
ATTR_AT = "at"
ATTR_SOURCE = "source"
ATTR_REASON = "reason"
ATTR_SUGGESTION_ID = "suggestion_id"
ATTR_ROOMS = "rooms"

STORE_VERSION = 1
MAX_DISMISSED = 300
