"""Resolving: what is in force, who is out, how each room is used, and when the place is empty by plan."""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from custom_components.heed.core.resolve import (
    USE_EMPTY,
    USE_GUESTS,
    USE_HOME_DAY,
    USE_IN_USE,
    USE_NORMAL,
    USE_NOT_IN_USE,
    USE_PROFILE,
    RawEvent,
    covered,
    resolve,
)

from .test_vocab import sample_vocab

TZ = ZoneInfo("Europe/London")


def at(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=TZ)


def all_day(title: str, first: str, last: str) -> RawEvent:
    """An all-day event from `first` to `last`, both included."""
    start = datetime.combine(date.fromisoformat(first), time(0), TZ)
    end = datetime.combine(date.fromisoformat(last) + timedelta(days=1), time(0), TZ)
    return RawEvent(title=title, start=start, end=end, all_day=True, uid=f"{title}-{first}")


def timed(title: str, start: str, end: str) -> RawEvent:
    return RawEvent(title=title, start=at(start), end=at(end), all_day=False, uid=f"{title}-{start}")


def test_a_holiday_and_a_family_trip_running_together():
    events = [all_day("Ivy - Holiday", "2027-12-23", "2028-01-09"), timed("Away - Family", "2027-12-29T06:00", "2028-01-05T17:30")]
    result = resolve(events, sample_vocab(), at("2028-01-01T20:00"))
    assert result.now == ["adam:out", "dylan:out", "family:out", "ivy:off", "ivy:out", "jules:out"]
    assert result.today == result.tomorrow == result.now
    assert result.planned_empty is True
    assert result.planned_return == at("2028-01-05T17:30")
    # Out beats Off for the same person.
    assert result.people["ivy"].status == "out"
    assert result.people["ivy"].active == ("off", "out")
    assert result.people["adam"].until == at("2028-01-05T17:30")
    assert result.rooms["office"].use == USE_EMPTY
    assert result.next_boundary == at("2028-01-02T00:00")


def test_nothing_in_the_calendar_is_a_normal_day():
    result = resolve([], sample_vocab(), at("2027-11-08T10:00"))
    assert result.now == result.today == result.tomorrow == []
    assert result.planned_empty is False and result.planned_return is None
    assert {p.status for p in result.people.values()} == {"normal"}
    assert {r.use for r in result.rooms.values()} == {USE_NORMAL}
    assert result.systems["conservatory"].status == "normal"


def test_all_day_out_gives_planned_empty_but_no_return_time():
    result = resolve([all_day("Family - Out", "2027-11-08", "2027-11-10")], sample_vocab(), at("2027-11-09T09:00"))
    assert result.planned_empty is True
    assert result.planned_return is None


def test_it_is_only_planned_empty_when_everyone_is_out():
    events = [all_day("Adam - Out", "2027-11-19", "2027-11-28"), all_day("Kids - Out", "2027-11-20", "2027-11-21")]
    result = resolve(events, sample_vocab(), at("2027-11-20T10:00"))
    assert result.planned_empty is False
    assert result.people["ivy"].status == "normal"
    assert result.rooms["office"].use == USE_EMPTY
    assert result.rooms["julia_bedroom"].use == USE_EMPTY
    assert result.rooms["living_room"].use == USE_NORMAL


def test_separate_events_that_add_up_to_everyone_out():
    events = [
        timed("Adults out", "2027-11-20T18:00", "2027-11-20T23:00"),  # not in this vocabulary: reported, not counted
        timed("Adam - Out", "2027-11-20T18:00", "2027-11-20T23:30"),
        timed("Ivy - Out", "2027-11-20T18:00", "2027-11-20T23:00"),
        timed("Kids - Out", "2027-11-20T17:00", "2027-11-21T10:00"),
    ]
    result = resolve(events, sample_vocab(), at("2027-11-20T19:00"))
    assert [u.event.title for u in result.unrecognised] == ["Adults out"]
    assert result.planned_empty is True
    assert result.planned_return == at("2027-11-20T23:00")  # Ivy is the first back


def test_back_to_back_events_run_as_one_absence():
    events = [timed("Family - Out", "2027-11-20T08:00", "2027-11-20T12:00"), timed("Family - Out", "2027-11-20T12:00", "2027-11-20T21:00")]
    result = resolve(events, sample_vocab(), at("2027-11-20T09:00"))
    assert result.planned_return == at("2027-11-20T21:00")
    assert result.people["adam"].until == at("2027-11-20T21:00")


def test_midday_rule_for_which_day_a_timed_event_counts():
    evening = timed("Ivy - Out", "2027-11-16T18:00", "2027-11-16T23:00")
    overnight = timed("Ivy - Out", "2027-11-17T08:00", "2027-11-18T15:00")
    result = resolve([evening, overnight], sample_vocab(), at("2027-11-16T09:00"))
    assert "ivy:out" not in result.today  # an evening out does not make it a day out
    assert "ivy:out" in result.tomorrow
    assert result.people["ivy"].tomorrow == ("out",)
    assert result.people["ivy"].status == "normal"


def test_a_person_off_makes_their_rooms_a_home_day():
    events = [all_day("Kids - Off", "2027-12-25", "2028-01-09")]
    result = resolve(events, sample_vocab(), at("2027-12-27T10:00"))
    assert result.rooms["julia_bedroom"].use == USE_HOME_DAY
    assert result.rooms["living_room"].use == USE_HOME_DAY
    assert result.rooms["living_room"].because == "Jules and Dylan off"
    assert result.rooms["office"].use == USE_NORMAL  # Adam is working


def test_a_deviation_beats_what_people_would_give():
    events = [
        all_day("Family - Off", "2027-12-25", "2028-01-09"),
        all_day("Office - In use", "2027-12-28", "2027-12-28"),
        all_day("Adam - Out", "2027-12-10", "2027-12-11"),
        timed("Guests - Office", "2027-12-10T20:00", "2027-12-12T14:00"),
    ]
    vocab = sample_vocab()
    assert resolve(events, vocab, at("2027-12-27T10:00")).rooms["office"].use == USE_HOME_DAY
    assert resolve(events, vocab, at("2027-12-28T10:00")).rooms["office"].use == USE_IN_USE
    assert resolve(events, vocab, at("2027-12-29T10:00")).rooms["office"].use == USE_HOME_DAY
    # Guests win over Adam being out, and the room goes back to empty or normal when they leave.
    guests = resolve(events, vocab, at("2027-12-11T10:00")).rooms["office"]
    assert (guests.use, guests.because, guests.until) == (USE_GUESTS, "Guests - Office", at("2027-12-12T14:00"))
    assert resolve(events, vocab, at("2027-12-10T10:00")).rooms["office"].use == USE_EMPTY
    assert resolve(events, vocab, at("2027-12-12T15:00")).rooms["office"].use == USE_NORMAL


def test_room_deviations_in_order_of_precedence():
    vocab = sample_vocab()
    now = at("2027-12-11T10:00")
    not_in_use = all_day("Office - Not in use", "2027-12-07", "2027-12-16")
    profile = all_day("Office - Holiday", "2027-12-09", "2027-12-14")
    guests = timed("Office - Guests", "2027-12-10T20:00", "2027-12-12T14:00")
    assert resolve([not_in_use], vocab, now).rooms["office"].use == USE_NOT_IN_USE
    plan = resolve([not_in_use, profile], vocab, now).rooms["office"]
    assert (plan.use, plan.profile) == (USE_PROFILE, "Holiday")
    assert resolve([not_in_use, profile, guests], vocab, now).rooms["office"].use == USE_GUESTS


def test_a_system_is_off_or_normal():
    events = [all_day("Conservatory off", "2027-11-02", "2027-11-03")]
    result = resolve(events, sample_vocab(), at("2027-11-02T18:00"))
    assert result.systems["conservatory"].status == "off"
    assert result.systems["conservatory"].tomorrow == ("off",)
    assert resolve(events, sample_vocab(), at("2027-11-04T08:00")).systems["conservatory"].status == "normal"


def test_up_late_is_listed_but_does_not_change_the_status():
    events = [timed("Kids - Up late", "2027-11-20T20:00", "2027-11-20T22:15")]
    result = resolve(events, sample_vocab(), at("2027-11-20T21:00"))
    assert result.people["jules"].status == "normal"
    assert result.people["jules"].active == ("up_late",)
    assert "dylan:up_late" in result.now
    assert result.next_boundary == at("2027-11-20T22:15")


def test_someone_who_does_not_count_does_not_hold_up_planned_empty():
    from custom_components.heed.core.vocab import PERSON, Subject, Vocabulary, builtin_kinds

    vocab = Vocabulary(
        [Subject.make("Adam", PERSON), Subject.make("Lodger", PERSON, counts_for_empty=False)],
        builtin_kinds(),
    )
    result = resolve([timed("Adam - Out", "2027-11-20T08:00", "2027-11-20T20:00")], vocab, at("2027-11-20T09:00"))
    assert result.planned_empty is True


def test_covered_spots_an_exception_that_is_already_there():
    vocab = sample_vocab()
    items = resolve([all_day("Family - Out", "2027-12-29", "2028-01-05")], vocab, at("2027-12-26T09:00")).items
    assert covered(items, vocab, "ivy:out", at("2027-12-30T00:00"), at("2028-01-01T00:00")) is True
    assert covered(items, vocab, "ivy:out", at("2027-12-28T00:00"), at("2028-01-01T00:00")) is False
    assert covered(items, vocab, "ivy:off", at("2027-12-30T00:00"), at("2028-01-01T00:00")) is False
