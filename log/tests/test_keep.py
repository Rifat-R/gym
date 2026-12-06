from pathlib import Path

import pytest
from django.core.management import CommandError, call_command

from log import keep
from log.models import Entry, Exercise, Routine, SetEntry

P = '<p dir="ltr" style="line-height:1.38;"><span style="font-size:11.0pt;">{}</span></p>'
BR = "<br />"


def export(*lines):
    """Build a file shaped like the Google Keep HTML export."""
    return "<html>" + "".join(BR if line == "" else P.format(line) for line in lines) + "</html>"


SAMPLE = export(
    "Cable wrist curl https://youtu.be/dh3lXJxqLeE-",
    "7.9kg12reps,14reps",
    "10.2kg8reps,7.9kg17reps",
    "",
    "Do reverse curl, do forearms 1 set 6-20 reps every gym sesh",
    "",
    "dips -",
    "no assis 10reps",
    "7reps",
    "",
    "4kg assistance 12 reps,10reps,8reps",
    "",
    "chest press setting 5 (now 3, not 5)(now 4)",
    "45kg6reps",
    "",
    "completely controlled reps:",
    "45kg8reps(I realised I wasnt controlled beforehand)",
    "uni-",
    "60kg13reps,65kg12reps,5reps",
    "--2 week break--",
    "73kg5kg,59kg12reps &amp; done",
    "",
    "retard machine",
    "36kg12reps",
)


def test_html_is_reduced_to_lines():
    lines = keep.html_to_lines(export("a &amp; b", "", "c"))
    assert [x for x in lines if x] == ["a & b", "c"]
    assert "" in lines


def test_sections_follow_the_shape_of_the_notes():
    sections, remarks = keep.split_sections(keep.html_to_lines(SAMPLE))
    assert [s.name for s in sections] == [
        "Cable wrist curl https://youtu.be/dh3lXJxqLeE",
        "dips",
        "chest press setting 5 (now 3, not 5)(now 4)",
        "retard machine",
    ]
    assert remarks == ["Do reverse curl, do forearms 1 set 6-20 reps every gym sesh"]

    dips = sections[1]
    # the block after the blank line still belongs to dips
    assert [i.text for i in dips.items] == ["no assis 10reps", "7reps", "4kg assistance 12 reps,10reps,8reps"]

    chest = sections[2]
    assert [(i.kind, i.text) for i in chest.items][:4] == [
        ("session", "45kg6reps"),
        ("note", "completely controlled reps:"),  # follows a blank but is not a new exercise
        ("session", "45kg8reps(I realised I wasnt controlled beforehand)"),
        ("note", "uni-"),
    ]


def test_routine_name_comes_from_the_file_name():
    assert keep.routine_name(Path("Arm day_2026-12-06_15-47.html")) == "Arm day"


@pytest.fixture
def note_file(tmp_path):
    path = tmp_path / "Push day_2026-10-13_13-20.html"
    path.write_text(SAMPLE, encoding="utf-8")
    return path


@pytest.mark.django_db
def test_import_stores_history_in_order(note_file):
    call_command("import_keep", str(note_file))

    routine = Routine.objects.get()
    assert routine.name == "Push day"
    assert "reverse curl" in routine.notes
    assert list(routine.exercises.values_list("name", flat=True))[1] == "dips"

    chest = Exercise.objects.get(name__startswith="chest press")
    kinds = list(chest.entries.values_list("kind", "raw"))
    assert kinds[1] == ("note", "completely controlled reps:")
    assert kinds[-2] == ("note", "--2 week break--")
    assert all(e.date is None for e in chest.entries.all())

    guessed = chest.entries.get(needs_review=True)
    assert guessed.raw.startswith("73kg5kg")
    assert [(s.weight_kg, s.reps) for s in guessed.sets.all()] == [(73, 5), (59, 12)]

    dips = Exercise.objects.get(name="dips")
    first = dips.entries.first().sets.get()
    assert first.weight_kg is None and first.reps == 10 and first.note == "no assis"


@pytest.mark.django_db
def test_dry_run_stores_nothing(note_file):
    call_command("import_keep", str(note_file), "--dry-run")
    assert not Routine.objects.exists()


@pytest.mark.django_db
def test_second_import_needs_replace_and_keeps_app_entries(note_file):
    call_command("import_keep", str(note_file))
    dips = Exercise.objects.get(name="dips")
    logged = Entry.objects.create(exercise=dips, kind=Entry.SESSION, date="2026-12-06", position=99)
    SetEntry.objects.create(entry=logged, weight_kg=None, reps=12)
    before = Entry.objects.filter(date__isnull=True).count()

    with pytest.raises(CommandError):
        call_command("import_keep", str(note_file))

    call_command("import_keep", str(note_file), "--replace")
    assert Entry.objects.filter(date__isnull=True).count() == before
    assert Exercise.objects.filter(name="dips").count() == 1
    assert Entry.objects.filter(pk=logged.pk).exists()
    assert list(dips.timeline())[-1].pk == logged.pk
