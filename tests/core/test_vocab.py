"""Title parsing against a sample vocabulary and the kinds of title people write."""

import pytest

from custom_components.heed.core.vocab import (
    GROUP,
    IGNORED,
    OK,
    PERSON,
    ROLE_OFF,
    ROLE_OUT,
    ROLE_PROFILE,
    ROLE_SYSTEM_OFF,
    ROOM,
    SYSTEM,
    UNRECOGNISED,
    Kind,
    Subject,
    Vocabulary,
    builtin_kinds,
    normalise,
)


def sample_vocab(extra_kinds=(), **alias_overrides) -> Vocabulary:
    subjects = [
        Subject.make("Adam", PERSON),
        Subject.make("Ivy", PERSON),
        Subject.make("Jules", PERSON, ["Julia"]),
        Subject.make("Dylan", PERSON),
        Subject.make("Kids", GROUP, members=("jules", "dylan")),
        Subject.make("Family", GROUP, members=("adam", "ivy", "jules", "dylan")),
        Subject.make("Office", ROOM, users=("adam",), profiles=("Normal", "Holiday", "Guests")),
        Subject.make("Living Room", ROOM, ["Lounge"], users=("adam", "ivy", "jules", "dylan"), profiles=("Normal", "Holiday")),
        Subject.make("Julia Bedroom", ROOM, ["Jules room", "Julia's room"], users=("jules",), profiles=("Normal", "Holiday")),
        Subject.make("Conservatory", SYSTEM),
    ]
    return Vocabulary(subjects, [*builtin_kinds(alias_overrides or None), *extra_kinds])


def test_normalise():
    assert normalise("Ivy - Out") == normalise("IVY-OUT") == normalise("  ivy   out ") == "ivy out"
    assert normalise("Julia's room") == "julia room"


@pytest.mark.parametrize(
    ("title", "key", "role"),
    [
        ("Adam - Out", "adam:out", ROLE_OUT),
        ("Ivy - Out", "ivy:out", ROLE_OUT),
        ("Ivy - Holiday", "ivy:off", ROLE_OFF),
        ("Guests - Office", "office:guests", "guests"),
        ("Conservatory off", "conservatory:off", ROLE_SYSTEM_OFF),
        ("Away - Family", "family:out", ROLE_OUT),
    ],
)
def test_common_titles_read(title, key, role):
    parsed = sample_vocab().parse(title)
    assert parsed.status == OK
    assert parsed.key == key
    assert parsed.kind.role == role


def test_either_order_and_any_punctuation():
    vocab = sample_vocab()
    assert {vocab.parse(t).key for t in ("Ivy - Out", "ivy out", "Out - Ivy", "OUT: ivy", "Ivy — out")} == {"ivy:out"}


def test_longest_subject_wins_so_a_room_named_after_a_person_is_a_room():
    vocab = sample_vocab()
    assert vocab.parse("Julia - Off").key == "jules:off"
    assert vocab.parse("Julia Bedroom - Off").key == "julia_bedroom:not_in_use"
    assert vocab.parse("Jules's room - Guests").key == "julia_bedroom:guests"


def test_off_means_different_things_for_a_person_a_room_and_a_system():
    vocab = sample_vocab()
    assert vocab.parse("Adam - Off").kind.role == ROLE_OFF
    assert vocab.parse("Office - Off").kind.role == "not_in_use"
    assert vocab.parse("Conservatory - Off").kind.role == ROLE_SYSTEM_OFF


def test_a_room_takes_its_profile_names_as_kinds():
    vocab = sample_vocab()
    parsed = vocab.parse("Office - Holiday")
    assert (parsed.key, parsed.kind.role, parsed.kind.name) == ("office:holiday", ROLE_PROFILE, "Holiday")
    # The built-in Guests kind is used even though a profile has the same name.
    assert vocab.parse("Office - Guests").kind.role == "guests"
    # A profile the room does not have is not a kind for it.
    assert vocab.parse("Living Room - Guests").kind.role == "guests"
    assert vocab.parse("Lounge - Sick day").status == UNRECOGNISED


def test_a_group_takes_a_persons_kinds():
    vocab = sample_vocab()
    assert vocab.parse("Kids - Up late").key == "kids:up_late"
    assert vocab.parse("Kids - Inset day").key == "kids:off"
    assert vocab.people_in(vocab.subjects["kids"]) == ("jules", "dylan")


def test_unreadable_titles_say_why():
    vocab = sample_vocab()
    typo = vocab.parse("Jenn - Out")
    assert typo.status == UNRECOGNISED and "No known" in typo.reason
    wrong_kind = vocab.parse("Ivy - Dentist")
    assert wrong_kind.status == UNRECOGNISED and "'dentist'" in wrong_kind.reason
    bare = vocab.parse("Ivy")
    assert bare.status == UNRECOGNISED and "Nothing after" in bare.reason
    assert vocab.parse("   ").status == UNRECOGNISED


def test_notes_are_ignored():
    vocab = sample_vocab()
    assert vocab.parse("Note: boiler service Tuesday").status == IGNORED
    assert vocab.parse("note").status == IGNORED
    # "Notes from Ivy - Out" does not start with the word note on its own.
    assert vocab.parse("Notebook - Out").status == UNRECOGNISED


def test_aliases_can_be_changed_without_code():
    vocab = sample_vocab(off=["off", "annual leave"])
    assert vocab.parse("Ivy - Annual leave").key == "ivy:off"
    assert vocab.parse("Ivy - Holiday").status == UNRECOGNISED


def test_a_custom_kind_is_one_more_entry():
    wfh = Kind.custom("Working from home", [PERSON], ["WFH"])
    vocab = sample_vocab(extra_kinds=[wfh])
    assert vocab.parse("Ivy - WFH").key == "ivy:working_from_home"
    assert vocab.parse("Office - WFH").status == UNRECOGNISED


def test_title_for_round_trips():
    vocab = sample_vocab()
    for subject in vocab.subjects.values():
        for kind in vocab.kinds_for(subject):
            parsed = vocab.parse(vocab.title_for(subject, kind))
            assert (parsed.subject.key, parsed.kind.key) == (subject.key, kind.key)
