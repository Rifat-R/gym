import uuid
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone

from log.models import Entry, Exercise, Routine, SetEntry


@pytest.fixture
def user(db):
    return get_user_model().objects.create_user("me", password="a long password")


@pytest.fixture
def auth(client, user):
    client.force_login(user)
    return client


@pytest.fixture
def exercise(db):
    routine = Routine.objects.create(name="Push day")
    ex = Exercise.objects.create(routine=routine, name="chest press")
    old = Entry.objects.create(exercise=ex, position=0, raw="66kg9reps,59kg10reps")
    SetEntry.objects.create(entry=old, position=0, weight_kg=66, reps=9)
    SetEntry.objects.create(entry=old, position=1, weight_kg=59, reps=10)
    return ex


def today():
    return timezone.localdate()


@pytest.mark.parametrize("url", ["/", "/activity/", "/review/", "/r/1/", "/e/1/"])
def test_pages_need_login(client, db, url):
    response = client.get(url)
    assert response.status_code == 302
    assert response["Location"].startswith("/login/")


def test_adding_a_set_needs_login(client, exercise):
    response = client.post("/sets/", {"exercise": exercise.pk, "weight": "66", "reps": "9"})
    assert response.status_code == 302
    assert not SetEntry.objects.filter(entry__date__isnull=False).exists()


def test_service_worker_and_manifest_are_public(client, db):
    sw = client.get("/sw.js")
    assert sw.status_code == 200
    assert "javascript" in sw["Content-Type"]
    assert "/static/log/app.js" in sw.content.decode()
    assert client.get("/manifest.webmanifest").status_code == 200


def test_pages_render(auth, exercise):
    for url in ["/", "/activity/", "/review/", f"/r/{exercise.routine_id}/", f"/e/{exercise.pk}/"]:
        assert auth.get(url).status_code == 200, url


def test_routine_page_shows_last_session_and_prefill_data(auth, exercise):
    html = auth.get(f"/r/{exercise.routine_id}/").content.decode()
    assert "66×9 · 59×10" in html
    assert "from your notes" in html
    assert "[[&quot;66&quot;, &quot;9&quot;], [&quot;59&quot;, &quot;10&quot;]]" in html


def test_add_set_creates_one_session_per_day(auth, exercise):
    day = today().isoformat()
    for weight, reps in [("66", "10"), ("59", "11")]:
        r = auth.post("/sets/", {"exercise": exercise.pk, "date": day, "weight": weight, "reps": reps,
                                 "client_id": str(uuid.uuid4())})
        assert r.status_code == 200
    entry = Entry.objects.get(exercise=exercise, date=today())
    assert [(s.weight_kg, s.reps) for s in entry.sets.all()] == [(66, 10), (59, 11)]
    assert "59kg × 11" in r.content.decode()
    # it is now what "last time" shows tomorrow, and the day counts on the grid
    assert list(exercise.timeline())[-1] == entry
    assert "went" in auth.get("/activity/").content.decode()


def test_same_client_id_is_stored_once(auth, exercise):
    data = {"exercise": exercise.pk, "date": today().isoformat(), "weight": "66", "reps": "10",
            "client_id": str(uuid.uuid4())}
    assert auth.post("/sets/", data).status_code == 200
    assert auth.post("/sets/", data).status_code == 200
    assert SetEntry.objects.filter(entry__date=today()).count() == 1


def test_bodyweight_and_half_reps(auth, exercise):
    auth.post("/sets/", {"exercise": exercise.pk, "weight": "", "reps": "3.5"})
    s = SetEntry.objects.get(entry__date=today())
    assert s.weight_kg is None and str(s.reps) == "3.5"


@pytest.mark.parametrize(
    "data",
    [
        {"weight": "", "reps": ""},
        {"weight": "abc", "reps": "5"},
        {"weight": "60", "reps": "5", "date": "not-a-date"},
        {"weight": "60", "reps": "5", "date": "2999-01-01"},
        {"weight": "60", "reps": "5", "client_id": "nope"},
    ],
)
def test_bad_input_is_refused(auth, exercise, data):
    r = auth.post("/sets/", {"exercise": exercise.pk, **data})
    assert r.status_code == 400
    assert not SetEntry.objects.filter(entry__date__isnull=False).exists()


def test_backfilling_yesterday(auth, exercise):
    yesterday = today() - timedelta(days=1)
    auth.post("/sets/", {"exercise": exercise.pk, "date": yesterday.isoformat(), "weight": "66", "reps": "8"})
    assert Entry.objects.filter(exercise=exercise, date=yesterday).exists()
    html = auth.get(f"/r/{exercise.routine_id}/").content.decode()
    assert "66×8" in html  # yesterday is now "last time"


def test_edit_and_delete_set(auth, exercise):
    auth.post("/sets/", {"exercise": exercise.pk, "weight": "66", "reps": "10"})
    s = SetEntry.objects.get(entry__date=today())
    assert 'name="weight"' in auth.get(f"/sets/{s.pk}/").content.decode()
    auth.post(f"/sets/{s.pk}/", {"weight": "68.3", "reps": "5", "note": "small plate"})
    s.refresh_from_db()
    assert (str(s.weight_kg), s.reps, s.note) == ("68.30", 5, "small plate")

    r = auth.post(f"/sets/{s.pk}/delete/")
    assert r.status_code == 200 and r.content == b""
    # a day with no sets left is not a gym day
    assert not Entry.objects.filter(date=today()).exists()


def test_deleting_a_set_of_imported_history_keeps_the_line(auth, exercise):
    old = exercise.entries.get(date__isnull=True)
    for s in old.sets.all():
        auth.post(f"/sets/{s.pk}/delete/")
    assert Entry.objects.filter(pk=old.pk).exists()


def test_review_confirm_and_fix(auth, exercise):
    entry = exercise.entries.get()
    entry.needs_review = True
    entry.review_reason = "kg typed where reps was meant"
    entry.save()
    assert "kg typed where reps was meant" in auth.get("/review/").content.decode()
    auth.post(f"/entries/{entry.pk}/sets/add/", {"weight": "52", "reps": "8"})
    assert entry.sets.count() == 3
    auth.post(f"/entries/{entry.pk}/confirm/")
    entry.refresh_from_db()
    assert not entry.needs_review


def test_manage_exercise(auth, exercise):
    url = f"/e/{exercise.pk}/update/"
    auth.post(url, {"action": "rename", "name": "chest press (seat 4)"})
    auth.post(url, {"action": "note", "text": "2 week break"})
    auth.post(url, {"action": "archive"})
    exercise.refresh_from_db()
    assert exercise.name == "chest press (seat 4)" and exercise.archived
    note = exercise.entries.get(kind=Entry.NOTE)
    assert note.raw == "2 week break" and note.date == today()
    assert "Archived exercises (1)" in auth.get(f"/r/{exercise.routine_id}/").content.decode()


def test_typing_a_new_exercise_adds_it_on_top_and_opens_it(auth, exercise):
    url = f"/r/{exercise.routine_id}/exercises/"
    response = auth.post(url, {"name": "  incline   bench "})
    new = Exercise.objects.get(name="incline bench")
    assert new.position == 0
    assert response.url == f"/r/{exercise.routine_id}/?open={new.pk}#ex-{new.pk}"
    html = auth.get(response.url).content.decode()
    assert f'id="ex-{new.pk}" data-exercise="{new.pk}" data-name="incline bench" open' in html
    assert "New exercise" in html

    # The day being backfilled is kept.
    day = (today() - timedelta(days=1)).isoformat()
    response = auth.post(url, {"name": "cable fly", "date": day})
    assert f"date={day}" in response.url and "open=" in response.url


def test_typing_an_existing_name_picks_it_instead_of_adding_a_second(auth, exercise):
    url = f"/r/{exercise.routine_id}/exercises/"
    response = auth.post(url, {"name": "Chest Press"})
    assert Exercise.objects.count() == 1
    assert f"open={exercise.pk}" in response.url

    exercise.archived = True
    exercise.save()
    auth.post(url, {"name": "chest press"})
    exercise.refresh_from_db()
    assert Exercise.objects.count() == 1 and not exercise.archived

    assert auth.post(url, {"name": "   "}).url == f"/r/{exercise.routine_id}/"
    assert Exercise.objects.count() == 1


def test_home_offers_to_start_then_to_continue(auth, exercise):
    html = auth.get("/").content.decode()
    assert "Start session" in html and "Continue" not in html
    assert f'href="/r/{exercise.routine_id}/"' in html
    assert "1 exercise" in html  # nothing dated yet, so the day shows its size

    auth.post("/sets/", {"exercise": exercise.pk, "weight": "66", "reps": "9"})
    auth.post("/sets/", {"exercise": exercise.pk, "weight": "59", "reps": "10"})
    html = auth.get("/").content.decode()
    assert "Continue Push day" in html
    assert "1 exercise · 2 sets" in html
    assert "Start another day" in html and "Start session" not in html
    assert "2 sets today" in html


def test_session_page_puts_the_exercise_in_hand_first_and_open(auth, exercise):
    routine = exercise.routine
    second = Exercise.objects.create(routine=routine, name="incline bench", position=1)
    third = Exercise.objects.create(routine=routine, name="cable fly", position=2)
    html = auth.get(f"/r/{routine.pk}/").content.decode()
    assert "No sets yet" in html and " open>" not in html
    assert html.index("chest press") < html.index("incline bench") < html.index("cable fly")

    auth.post("/sets/", {"exercise": second.pk, "weight": "20", "reps": "8"})
    auth.post("/sets/", {"exercise": third.pk, "weight": "14", "reps": "12"})
    auth.post("/sets/", {"exercise": third.pk, "weight": "14", "reps": "10"})
    html = auth.get(f"/r/{routine.pk}/").content.decode()
    assert "2 exercises · 3 sets" in html
    assert html.index('data-name="cable fly"') < html.index('data-name="incline bench"') < html.index('data-name="chest press"')
    assert f'data-name="cable fly" open>' in html and html.count(" open>") == 1
    assert "Today 14×12 · 14×10" in html and ">2 sets</span>" in html

    # ?open= wins over the exercise in hand; a bad value is ignored.
    html = auth.get(f"/r/{routine.pk}/?open={exercise.pk}").content.decode()
    assert 'data-name="chest press" open>' in html and html.count(" open>") == 1
    assert auth.get(f"/r/{routine.pk}/?open=abc").status_code == 200


def test_weekly_target_can_be_changed(auth, db):
    auth.post("/prefs/", {"weekly_target": "4"})
    assert "of 4 gym days" in auth.get("/activity/").content.decode()
