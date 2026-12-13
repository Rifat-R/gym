import uuid
from datetime import date, timedelta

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


@pytest.mark.parametrize("url", ["/", "/review/", "/r/1/", "/e/1/", "/e/1/edit/"])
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
    for url in ["/", "/review/", f"/r/{exercise.routine_id}/", f"/e/{exercise.pk}/"]:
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
    assert "went" in auth.get("/").content.decode()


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
    auth.post(url, {"action": "note", "text": "2 week break"})
    auth.post(url, {"action": "archive"})
    exercise.refresh_from_db()
    assert exercise.archived
    note = exercise.entries.get(kind=Entry.NOTE)
    assert note.raw == "2 week break" and note.date == today()
    assert "Archived exercises (1)" in auth.get(f"/r/{exercise.routine_id}/").content.decode()


def test_typing_a_new_exercise_adds_it_on_top_and_opens_it(auth, exercise):
    url = f"/r/{exercise.routine_id}/exercises/"
    response = auth.post(url, {"name": "  incline   bench ", "note": " seat 4 "})
    new = Exercise.objects.get(name="Incline bench")  # first letter capitalised
    assert new.position == 0 and new.notes == "seat 4"
    assert response.url == f"/r/{exercise.routine_id}/?open={new.pk}#ex-{new.pk}"
    html = auth.get(response.url).content.decode()
    assert f'id="ex-{new.pk}" data-exercise="{new.pk}" data-name="incline bench" open' in html
    assert "New exercise" in html
    assert '<p class="setup">seat 4</p>' in html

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


def test_edit_changes_name_note_and_day(auth, exercise):
    legs = Routine.objects.create(name="Leg day", position=1)
    url = f"/e/{exercise.pk}/edit/"
    page = auth.get(url + "?from=session").content.decode()
    assert 'value="chest press"' in page and 'name="from" value="session"' in page

    response = auth.post(url, {"name": " Chest  press ", "notes": "Setting 4\r\nhttps://example.com/form", "routine": exercise.routine_id})
    assert response.url == f"/e/{exercise.pk}/"
    exercise.refresh_from_db()
    assert (exercise.name, exercise.notes) == ("Chest press", "Setting 4\nhttps://example.com/form")
    card = auth.get(f"/r/{exercise.routine_id}/").content.decode()
    assert 'Setting 4<br><a href="https://example.com/form"' in card
    assert "Edit name or note" in card

    # From the session page, saving goes back to the card, on the day it moved to.
    response = auth.post(url, {"name": "Chest press", "notes": "", "routine": legs.pk, "from": "session"})
    assert response.url == f"/r/{legs.pk}/?open={exercise.pk}#ex-{exercise.pk}"
    exercise.refresh_from_db()
    assert exercise.routine_id == legs.pk and exercise.notes == ""


def test_edit_refuses_an_empty_or_taken_name(auth, exercise):
    other = Exercise.objects.create(routine=exercise.routine, name="Dips", position=1)
    url = f"/e/{other.pk}/edit/"

    response = auth.post(url, {"name": "CHEST PRESS", "notes": "keep me", "routine": exercise.routine_id})
    assert response.status_code == 400
    html = response.content.decode()
    assert "already has an exercise called CHEST PRESS" in html and "keep me" in html
    assert auth.post(url, {"name": "  ", "routine": exercise.routine_id}).status_code == 400
    other.refresh_from_db()
    assert other.name == "Dips" and other.notes == ""

    # Its own name in another letter case is fine.
    assert auth.post(url, {"name": "dips", "routine": exercise.routine_id}).status_code == 302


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
    assert '<dd id="session-exercises">0</dd>' in html and '<dd id="session-sets">0</dd>' in html
    assert " open>" not in html
    assert html.index("chest press") < html.index("incline bench") < html.index("cable fly")

    auth.post("/sets/", {"exercise": second.pk, "weight": "20", "reps": "8"})
    auth.post("/sets/", {"exercise": third.pk, "weight": "14", "reps": "12"})
    auth.post("/sets/", {"exercise": third.pk, "weight": "14", "reps": "10"})
    html = auth.get(f"/r/{routine.pk}/").content.decode()
    assert '<dd id="session-exercises">2</dd>' in html and '<dd id="session-sets">3</dd>' in html
    assert html.index('data-name="cable fly"') < html.index('data-name="incline bench"') < html.index('data-name="chest press"')
    assert f'data-name="cable fly" open>' in html and html.count(" open>") == 1
    assert "Today 14×12 · 14×10" in html and ">2 sets</span>" in html

    # ?open= wins over the exercise in hand; a bad value is ignored.
    html = auth.get(f"/r/{routine.pk}/?open={exercise.pk}").content.decode()
    assert 'data-name="chest press" open>' in html and html.count(" open>") == 1
    assert auth.get(f"/r/{routine.pk}/?open=abc").status_code == 200


def test_home_is_the_only_page_and_shows_just_the_grid(auth, exercise):
    html = auth.get("/").content.decode()
    assert 'id="month"' in html and "Start session" in html
    assert "in a row" not in html and "This week" not in html and "Activity" not in html
    assert auth.get("/activity/").status_code == 404


def test_grid_arrows_show_another_month_without_reloading_the_page(auth, exercise):
    old = Entry.objects.create(exercise=exercise, kind=Entry.SESSION, date="2026-03-10", position=9)
    SetEntry.objects.create(entry=old, weight_kg=60, reps=8)

    part = auth.get("/?m=2026-03", headers={"HX-Request": "true"}).content.decode()
    assert part.lstrip().startswith('<section class="month"') and "March 2026" in part
    assert 'aria-label="10 March: Push day"' in part and "1 gym day in March" in part
    assert "?m=2026-02" in part and "?m=2026-04" in part

    # Without htmx the same link is a normal page with that month on it.
    page = auth.get("/?m=2026-03").content.decode()
    assert "March 2026" in page and "Start session" in page
    assert auth.get("/?m=nonsense").status_code == 404


def test_a_gym_day_on_the_grid_names_each_routine_once_in_routine_order(auth, exercise):
    Routine.objects.filter(pk=exercise.routine_id).update(position=3)
    shoulders = Routine.objects.create(name="Shoulder day", position=1)
    dips = Exercise.objects.create(routine=exercise.routine, name="dips", position=1)
    press = Exercise.objects.create(routine=shoulders, name="overhead press")
    for ex in (exercise, dips, press):
        entry = Entry.objects.create(exercise=ex, kind=Entry.SESSION, date="2026-03-10", position=9)
        SetEntry.objects.create(entry=entry, weight_kg=20, reps=8)
    part = auth.get("/?m=2026-03", headers={"HX-Request": "true"}).content.decode()
    assert 'aria-label="10 March: Shoulder day, Push day"' in part
    assert part.count('<span class="cell-r">') == 2


def test_any_day_up_to_today_on_the_grid_opens_it_but_a_future_day_does_not(auth, exercise):
    part = auth.get("/?m=2026-03", headers={"HX-Request": "true"}).content.decode()
    assert 'hx-get="/day/2026-03-11/"' in part and 'href="/?d=2026-03-11"' in part
    assert 'aria-label="11 March"' in part

    assert f'hx-get="/day/{today().isoformat()}/"' in auth.get("/").content.decode()
    tomorrow = today() + timedelta(days=1)
    part = auth.get(f"/?m={tomorrow:%Y-%m}", headers={"HX-Request": "true"}).content.decode()
    assert f"/day/{tomorrow.isoformat()}/" not in part and f"?d={tomorrow.isoformat()}" not in part


def test_an_empty_past_day_offers_every_routine_on_that_day(auth, exercise):
    legs = Routine.objects.create(name="Leg day", position=1)
    day = (today() - timedelta(days=3)).isoformat()
    html = auth.get(f"/day/{day}/").content.decode()
    assert "Nothing logged." in html and "Log a session on this day" in html
    assert f'href="/r/{exercise.routine_id}/?date={day}"' in html
    assert f'href="/r/{legs.pk}/?date={day}"' in html


def test_today_offers_the_routines_as_start_session_does(auth, exercise):
    html = auth.get(f"/day/{today().isoformat()}/").content.decode()
    assert f'href="/r/{exercise.routine_id}/"' in html and "?date=" not in html
    assert '<span class="tag">Today</span>' in html


def test_a_gym_day_shows_what_was_done_and_offers_to_add_to_it(auth, exercise):
    legs = Routine.objects.create(name="Leg day", position=1)
    day = (today() - timedelta(days=2)).isoformat()
    for weight, reps in [("66", "9"), ("59", "10")]:
        auth.post("/sets/", {"exercise": exercise.pk, "date": day, "weight": weight, "reps": reps})
    html = auth.get(f"/day/{day}/").content.decode()
    assert "Push day" in html and "chest press" in html
    assert '<ol class="done-sets"><li>66kg × 9</li><li>59kg × 10</li></ol>' in html
    assert "Add to this day" in html and "Nothing logged" not in html
    push, leg = html.split('<a class="day"')[1:]
    assert f'href="/r/{exercise.routine_id}/?date={day}"' in push and "2 sets logged" in push
    assert f'href="/r/{legs.pk}/?date={day}"' in leg and "logged" not in leg


def test_no_logging_on_a_day_the_session_page_would_refuse(auth, exercise):
    for day in [date(1999, 12, 31), today() + timedelta(days=1)]:
        html = auth.get(f"/day/{day.isoformat()}/").content.decode()
        assert "Nothing logged." in html and f"/r/{exercise.routine_id}/" not in html
    html = auth.get("/day/2000-01-01/").content.decode()
    assert f'href="/r/{exercise.routine_id}/?date=2000-01-01"' in html


def test_a_day_opens_from_its_address_on_the_home_page(auth, exercise):
    assert "Pick a day" in auth.get("/").content.decode()

    old = Entry.objects.create(exercise=exercise, kind=Entry.SESSION, date="2026-03-10", position=9)
    SetEntry.objects.create(entry=old, weight_kg=60, reps=8)
    page = auth.get("/?d=2026-03-10").content.decode()
    assert "<h2>March 2026</h2>" in page and "Start session" in page
    assert 'data-day="2026-03-10"' in page and "Tuesday 10 March 2026" in page and "60kg × 8" in page
    assert "Pick a day" not in page

    page = auth.get("/?d=2026-03-10&m=2026-02").content.decode()
    assert "<h2>February 2026</h2>" in page and "Tuesday 10 March 2026" in page
    assert auth.get("/?d=junk").status_code == 404


def test_finishing_a_backdated_session_opens_that_day_on_the_home_page(auth, exercise):
    day = (today() - timedelta(days=4)).isoformat()
    html = auth.get(f"/r/{exercise.routine_id}/?date={day}").content.decode()
    # The button, and the one in the sheet that confirms it.
    assert html.count(f'href="/?d={day}">Finish session') == 2
    for url in [f"/r/{exercise.routine_id}/", f"/r/{exercise.routine_id}/?date={today().isoformat()}"]:
        assert auth.get(url).content.decode().count('href="/">Finish session') == 2


def test_a_set_keeps_the_moment_the_phone_logged_it(auth, exercise):
    tapped = timezone.now().replace(microsecond=0) - timedelta(hours=3)  # sent once there was signal

    def log(at):
        data = {"exercise": exercise.pk, "weight": "66", "reps": "9"} | ({} if at is None else {"at": at})
        assert auth.post("/sets/", data).status_code == 200
        return SetEntry.objects.latest("id").logged_at

    ms = int(tapped.timestamp() * 1000)
    assert log(str(ms)) == tapped
    assert f'data-at="{ms}"' in auth.get(f"/r/{exercise.routine_id}/").content.decode()
    # Nothing, junk and a clock far ahead all become the time it arrived.
    ahead = int((timezone.now() + timedelta(days=2)).timestamp() * 1000)
    for at in [None, "", "soon", "1e400", "-5", str(ahead)]:
        assert abs(log(at) - timezone.now()) < timedelta(seconds=5), at
    assert "Logged " in auth.get(f"/sets/{SetEntry.objects.latest('id').pk}/").content.decode()
    # Imported sets have no time, and say nothing about one.
    old = SetEntry.objects.filter(entry__date__isnull=True).first()
    assert old.logged_at is None and "Logged " not in auth.get(f"/sets/{old.pk}/").content.decode()


def test_rest_counts_from_a_set_logged_today_in_another_routine(auth, exercise):
    legs = Routine.objects.create(name="Leg day", position=1)
    squat = Exercise.objects.create(routine=legs, name="squat")
    assert "data-last-at" not in auth.get(f"/r/{exercise.routine_id}/").content.decode()

    auth.post("/sets/", {"exercise": squat.pk, "weight": "80", "reps": "5", "at": "1765600000000"})
    assert 'data-last-at="1765600000000"' in auth.get(f"/r/{exercise.routine_id}/").content.decode()
    # Its own page reads the time from the set itself, and a day logged afterwards has no rest.
    assert "data-last-at" not in auth.get(f"/r/{legs.pk}/").content.decode()
    yesterday = (today() - timedelta(days=1)).isoformat()
    assert "data-last-at" not in auth.get(f"/r/{exercise.routine_id}/?date={yesterday}").content.decode()
