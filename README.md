# Heed

A Home Assistant integration that turns a calendar of exceptions to the normal week into facts your automations can act on.

You write short events in a calendar: `Ivy - Out`, `Kids - Inset day`, `Office - Guests`, `Conservatory - Off`. The integration reads them, works out who is out or off, how each room is to be used, and whether the place is empty by plan, and publishes that as entities, events and actions. Automations then act on one set of facts, where before each had its own way of reading the calendar.

It does not replace presence. A calendar says what is planned; presence says what is true right now. Automations decide how to weigh the two.

## What it does

- **Reads titles in plain words.** `<Subject> - <Kind>`, either way round, any case, any punctuation. `Ivy - Out`, `ivy out` and `Out: Ivy` are the same thing.
- **People, groups, rooms and systems are yours to define**, in the UI. `Family - Out` is an Out for every member of the group.
- **Rooms know who uses them.** The Office is Adam's, so `Adam - Off` makes the Office a home day and `Adam - Out` makes it empty. An event about the room itself (`Office - Guests`) always wins over what its people would give.
- **Applies room plans, if you turn that on.** Each room can point at a `select` (a heating profile, say) with the option to use for each case. The select is moved when the *plan changes*, never because it differs from the plan, so a change made by hand stays until the plan next changes.
- **Says so when it cannot read a title.** One repair per unreadable event, with the reason, cleared when the title is fixed or the event has passed. Titles starting with `Note` are skipped.
- **Takes suggestions, never orders.** A readable title in another calendar (a family calendar), or one filed by an agent, becomes a suggestion to accept or dismiss. Nothing is added without a yes. A title with a question mark is never offered.
- **Carries on when the calendar cannot be read.** It keeps the last events it read and reports `ok: false`.

## Titles

| Subject | Kinds | Meaning |
|---|---|---|
| A person or group | `Out` (also `Away`) | Away. Everyone who counts being out makes the place planned empty. |
| | `Off` (also `Holiday`, `Leave`, `Inset day`, `Sick`, `Off work`, `Off school`) | At home when they would normally be at work or school. |
| | `Up late` (also `Late night`) | Reported; nothing built in acts on it. |
| A room | `Guests` | Guests are staying in it. |
| | `In use` (also `Heat`) | Use it as normal, whatever its people are doing. |
| | `Not in use` (also `Off`, `Closed`) | Nobody is using it. |
| | Any option of the room's select | Put the room on exactly that option. |
| A system | `Off` (also `Paused`, `Disabled`) | Stand down. The automation that runs the system decides what that means. |

The words in brackets are the defaults and can all be changed under **Configure**. Extra kinds of your own (`Working late`) can be added; the integration reports them and gives them no meaning, so an automation decides.

**Times state facts.** An event runs from when the thing starts to when it ends: a trip's event ends when people are home, not when the heating should come on. Automations work out any lead time.

**Which day a part-day event belongs to.** An all-day event counts for every day it covers. A timed event counts for a day if it covers midday (the time is a setting).

## Room plans

For each room, in order:

1. An event about the room: `Guests`, then a named option, then `In use`, then `Not in use`. Two of the same rank: the one that started last.
2. Everyone who uses the room is out: **empty**.
3. Anyone who uses the room is off: **home day**.
4. Otherwise: **normal**.

A room with no users is only changed by events about the room.

## Entities

All on one **Heed** device.

| Entity | State | Useful attributes |
|---|---|---|
| `sensor.heed` | How many exceptions are running | `now`, `today`, `tomorrow` (lists of `subject:kind`), `events`, `unrecognised`, `ok` |
| `sensor.heed_<person>` | `normal`, `out`, `off` | `because`, `until`, `active`, `today`, `tomorrow` |
| `sensor.heed_<room>` | `normal`, `guests`, `in_use`, `not_in_use`, `empty`, `home_day`, `profile` | `because`, `until`, `wanted_option`, `current_option`, `in_force` |
| `sensor.heed_<system>` | `normal`, `off`, or an extra kind | `because`, `until` |
| `binary_sensor.heed_planned_empty` | On when everyone who counts is out | `planned_return`, `because` |
| `sensor.heed_planned_return` | When the first person is due back | Unknown when the last event is all-day (no time to go on) |
| `sensor.heed_suggestions` | How many are waiting | `suggestions` |
| `switch.heed_apply_room_plans` | Whether rooms' selects follow their plans | Off until you turn it on |
| `button.heed_reapply_room_plans` | Puts every room on its plan now | |

## Events

- `heed_changed`: `started`, `ended`, `now`. Fired when what is running changes.
- `heed_room_plan_applied`: `room`, `entity_id`, `option`, `previous_option`, `use`, `because`, `until`.
- `heed_suggestion_added`: the suggestion, with its `id`.

## Actions

| Action | What it does |
|---|---|
| `heed.add` | Adds an event. `subject`, `kind`, and either `start_date`/`end_date` (whole days, last day included) or `start`/`end`. |
| `heed.end` | Ends what is running now for a `subject` (and `kind`), or one event by `uid`. |
| `heed.remove` | Deletes one event by `uid`. |
| `heed.query` | Returns everything, now or `at` another time: people, rooms, systems, events with their ids, suggestions, and the vocabulary. |
| `heed.suggest` | Files a suggestion with a `source` and a `reason`. |
| `heed.accept_suggestion` / `dismiss_suggestion` | By `suggestion_id`. A dismissed suggestion is not offered again. |
| `heed.reapply_room_plans` | Puts `rooms` (or all rooms) on their plan now. |
| `heed.refresh` | Re-reads the calendars now. |

Subjects and kinds are given by name, as they would be written in a title, so the actions suit a voice assistant or an agent as well as an automation. A wrong name comes back with the list of names that are known.

## Set-up

1. Create a Local Calendar for exceptions if you do not have one.
2. Add the integration and pick that calendar. Optionally pick calendars to take suggestions from, and person entities to start the people from.
3. On the integration's page, add people, groups, rooms and systems. Each can be edited or removed there later.
4. For rooms that should follow their plan, pick the room's select and the option for each case, then turn on **Apply room plans** once the room sensors read as you expect.

The calendar used for writing must be one that allows events to be created, changed and deleted (Local Calendar does).

## Development

Pure logic lives in `custom_components/heed/core` and has no Home Assistant imports.

```
pip install -r requirements_test.txt
pytest -q
```

On Windows: `python -m pytest -p tests.winsock -q`.
