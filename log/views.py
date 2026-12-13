import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation

from django.contrib.auth.decorators import login_not_required
from django.contrib.staticfiles import finders
from django.db import transaction
from django.db.models import Count, F, Max, OuterRef, Prefetch, Q, Subquery
from django.http import Http404, HttpResponse, HttpResponseBadRequest, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.templatetags.static import static
from django.urls import reverse
from django.utils import timezone
from django.utils.http import urlencode
from django.views.decorators.http import require_GET, require_POST

from . import stats
from .models import Entry, Exercise, Routine, SetEntry
from .templatetags.gym import num

ASSETS = ["log/app.css", "log/htmx.min.js", "log/app.js", "log/icon.svg"]
RECENT_SESSIONS = 30


# --- helpers ------------------------------------------------------------------


def today():
    return timezone.localdate()


def parse_day(value, default=None):
    """ISO date from user input; refuses anything later than tomorrow (a
    phone slightly ahead of the server is fine, a typo in the year is not)."""
    if not value:
        return default
    try:
        d = date.fromisoformat(value)
    except ValueError:
        return None
    if d > today() + timedelta(days=1) or d.year < 2000:
        return None
    return d


def parse_decimal(value, places):
    """'' -> None, '23.8' -> Decimal. Raises ValueError on junk."""
    value = (value or "").strip().replace(",", ".")
    if not value:
        return None
    try:
        d = Decimal(value)
    except InvalidOperation:
        raise ValueError(value)
    if not d.is_finite() or d < 0 or d >= 10000:
        raise ValueError(value)
    return round(d, places)


def parse_moment(value):
    """When the phone logged a set, sent as milliseconds since 1970. A set
    can reach the server hours later, so any past moment is fine; nothing,
    junk or a clock running well ahead becomes now."""
    now = timezone.now()
    try:
        moment = datetime.fromtimestamp(int(value) / 1000, tz=UTC)
    except (TypeError, ValueError, OverflowError, OSError):
        return now
    if moment.year < 2000 or moment > now + timedelta(minutes=5):
        return now
    return moment


def gym_days():
    """Each day with a dated session, mapped to the names of the routines
    trained that day in routine order."""
    rows = (
        Entry.objects.filter(kind=Entry.SESSION, date__isnull=False)
        .values_list("date", "exercise__routine__name")
        .order_by("date", "exercise__routine__position", "exercise__routine_id")
    )
    days = {}
    for day, name in rows:
        names = days.setdefault(day, [])
        if name not in names:
            names.append(name)
    return days


def month_context(year, month):
    days = gym_days()
    now = today()
    prev_y, prev_m = stats.shift_month(year, month, -1)
    next_y, next_m = stats.shift_month(year, month, 1)
    return {
        "weeks": stats.month_grid(year, month, days, now),
        "month_start": date(year, month, 1),
        "month_count": sum(1 for d in days if d.year == year and d.month == month),
        "prev_month": f"{prev_y}-{prev_m:02d}",
        "next_month": f"{next_y}-{next_m:02d}" if (next_y, next_m) <= (now.year, now.month) else "",
    }


@dataclass(frozen=True)
class DayPanel:
    """One day under the calendar: what was logged, and the routines to log it with."""

    date: date
    entries: list[Entry]  # dated sessions that day, sets prefetched, in routine then exercise order
    routines: list[Routine]  # every Routine, each with .day_sets = number of sets logged that day
    is_today: bool
    loggable: bool  # the session page accepts the date (see parse_day), so a link never falls back to today


def day_panel(day):
    now = today()
    routines = list(Routine.objects.all())
    by_id = {r.id: r for r in routines}
    entries = list(
        Entry.objects.filter(kind=Entry.SESSION, date=day)
        .select_related("exercise")
        .prefetch_related("sets")
        .order_by("exercise__routine__position", "exercise__routine_id", "exercise__position")
    )
    for r in routines:
        r.day_sets = 0
    for e in entries:
        # The same Routine object as in `routines`, so the template's groups
        # carry day_sets too.
        e.exercise.routine = by_id[e.exercise.routine_id]
        e.exercise.routine.day_sets += len(e.sets.all())
    return DayPanel(
        date=day,
        entries=entries,
        routines=routines,
        is_today=day == now,
        loggable=date(2000, 1, 1) <= day <= now,
    )


def sets_response(request, entry):
    """The editable set list of one entry, or nothing if the entry is gone."""
    if entry is None:
        return HttpResponse("")
    return render(request, "log/_sets.html", {"entry": entry})


# --- pages --------------------------------------------------------------------


def home(request):
    now = today()
    picked = None
    if d := request.GET.get("d"):
        try:
            picked = date.fromisoformat(d)
        except ValueError:
            raise Http404
    # The grid shows this month unless another one is asked for (?m=2026-11),
    # or the month of the day that is open (?d=2026-11-03).
    year, month = (picked.year, picked.month) if picked else (now.year, now.month)
    if m := request.GET.get("m"):
        try:
            year, month = (int(x) for x in m.split("-"))
            date(year, month, 1)
        except ValueError:
            raise Http404
    ctx = month_context(year, month)
    if request.headers.get("HX-Request"):
        # The arrows on the grid swap only the grid.
        return render(request, "log/_month.html", ctx)
    last_done = dict(
        Entry.objects.filter(kind=Entry.SESSION, date__isnull=False)
        .values_list("exercise__routine")
        .annotate(m=Max("date"))
    )
    # What has been logged today, newest routine first: the home page offers
    # to continue it instead of starting again.
    today_rows = (
        Entry.objects.filter(kind=Entry.SESSION, date=now)
        .values("exercise__routine")
        .annotate(n_exercises=Count("exercise", distinct=True), n_sets=Count("sets"), newest=Max("sets__id"))
        .order_by("-newest")
    )
    in_progress = {row["exercise__routine"]: row for row in today_rows}
    exercise_counts = dict(
        Exercise.objects.filter(archived=False).values_list("routine").annotate(n=Count("id"))
    )
    routines = list(Routine.objects.all())
    for r in routines:
        r.last_done = last_done.get(r.id)
        r.today = in_progress.get(r.id)
        r.exercise_count = exercise_counts.get(r.id, 0)
    by_id = {r.id: r for r in routines}
    ctx["routines"] = routines
    ctx["current"] = [by_id[i] for i in in_progress if i in by_id]
    ctx["today"] = now
    ctx["panel"] = day_panel(picked) if picked else None
    return render(request, "log/home.html", ctx)


def routine(request, pk):
    routine = get_object_or_404(Routine, pk=pk)
    explicit = parse_day(request.GET.get("date"))
    day = explicit or today()

    # Latest session before the day being logged: dated ones first, then the
    # imported (undated) history in note order.
    previous = (
        Entry.objects.filter(exercise=OuterRef("pk"), kind=Entry.SESSION)
        .filter(Q(date__isnull=True) | Q(date__lt=day))
        .order_by(F("date").desc(nulls_last=True), "-position")
        .values("pk")[:1]
    )
    exercises = list(routine.exercises.filter(archived=False).annotate(previous_id=Subquery(previous)))
    ids = [e.id for e in exercises]

    previous_entries = Entry.objects.filter(pk__in=[e.previous_id for e in exercises if e.previous_id])
    previous_by_id = {e.id: e for e in previous_entries.prefetch_related("sets")}
    current = {
        e.exercise_id: e
        for e in Entry.objects.filter(exercise__in=ids, kind=Entry.SESSION, date=day).prefetch_related("sets")
    }
    # The +/- buttons step through the weights used in recent sessions, since
    # the machines do not move in round 2.5kg steps. Recent only, so weights
    # from an old gym or a one-off typo do not get in the way.
    recent = {}
    newest_first = (
        Entry.objects.filter(exercise__in=ids, kind=Entry.SESSION)
        .order_by(F("date").desc(nulls_last=True), "-position")
        .values_list("id", "exercise_id")
    )
    for entry_id, ex_id in newest_first:
        bucket = recent.setdefault(ex_id, [])
        if len(bucket) < RECENT_SESSIONS:
            bucket.append(entry_id)
    ladders = {}
    rows = (
        SetEntry.objects.filter(entry__in=[i for b in recent.values() for i in b], weight_kg__isnull=False)
        .values_list("entry__exercise_id", "weight_kg")
        .annotate(n=Count("id"))
        .filter(n__gte=2)
    )
    for ex_id, weight, _n in rows:
        ladders.setdefault(ex_id, set()).add(weight)

    try:
        open_id = int(request.GET.get("open") or 0)
    except ValueError:
        open_id = 0
    set_total = 0
    for ex in exercises:
        ex.previous = previous_by_id.get(ex.previous_id)
        ex.current = current.get(ex.id)
        ex.set_count = len(ex.current.sets.all()) if ex.current else 0
        set_total += ex.set_count
        last_sets = list(ex.previous.sets.all()) if ex.previous else []
        ex.last_json = json.dumps([[num(s.weight_kg), num(s.reps)] for s in last_sets])
        ladder = ladders.get(ex.id, set()) | {s.weight_kg for s in last_sets if s.weight_kg is not None}
        ex.ladder_json = json.dumps([num(w) for w in sorted(ladder)])

    # What has been done on this day comes first, newest on top, so the
    # exercise in hand is the first card after a reload. The rest keep the
    # routine's own order.
    done = sorted((ex for ex in exercises if ex.current), key=lambda ex: -ex.current.id)
    exercises = done + [ex for ex in exercises if not ex.current]
    # One card is open: the one asked for, else the exercise in hand.
    if open_id not in {ex.id for ex in exercises}:
        open_id = done[0].id if done else 0
    for ex in exercises:
        ex.is_open = ex.id == open_id

    # The rest timer counts from the last set of the day, which may belong to
    # another routine. This page's own sets carry their times themselves.
    elsewhere = (
        SetEntry.objects.filter(entry__date=day).exclude(entry__exercise__routine=routine)
        if day == today()
        else SetEntry.objects.none()
    )

    return render(
        request,
        "log/routine.html",
        {
            "routine": routine,
            "exercises": exercises,
            "done_count": len(done),
            "set_total": set_total,
            "last_set_elsewhere": elsewhere.aggregate(m=Max("logged_at"))["m"],
            "archived": routine.exercises.filter(archived=True),
            "day": day,
            "explicit": explicit,
            "is_today": day == today(),
        },
    )


def exercise(request, pk):
    exercise = get_object_or_404(Exercise.objects.select_related("routine"), pk=pk)
    entries = list(exercise.timeline().prefetch_related("sets"))
    entries.reverse()
    best = (
        SetEntry.objects.filter(entry__exercise=exercise, weight_kg__isnull=False, reps__isnull=False)
        .order_by("-weight_kg", "-reps")
        .first()
    )
    return render(
        request,
        "log/exercise.html",
        {
            "exercise": exercise,
            "entries": entries,
            "best": best,
            "session_count": sum(1 for e in entries if e.kind == Entry.SESSION),
        },
    )


def day_detail(request, iso):
    try:
        day = date.fromisoformat(iso)
    except ValueError:
        raise Http404
    return render(request, "log/_day.html", {"panel": day_panel(day)})


def review(request):
    entries = (
        Entry.objects.filter(needs_review=True)
        .select_related("exercise__routine")
        .prefetch_related("sets")
        .order_by("exercise__routine__position", "exercise__position", "position")
    )
    return render(request, "log/review.html", {"entries": entries})


# --- logging sets ---------------------------------------------------------------


@require_POST
def add_set(request):
    """Store one set for (exercise, date). Called by the phone's outbox, so it
    must be safe to call twice with the same client_id."""
    exercise = get_object_or_404(Exercise, pk=request.POST.get("exercise") or 0)
    day = parse_day(request.POST.get("date"), default=today())
    if day is None:
        return HttpResponseBadRequest("Bad date.")
    try:
        weight = parse_decimal(request.POST.get("weight"), 2)
        reps = parse_decimal(request.POST.get("reps"), 1)
        client_id = uuid.UUID(request.POST["client_id"]) if request.POST.get("client_id") else None
    except ValueError:
        return HttpResponseBadRequest("Weight and reps must be numbers.")
    if weight is None and reps is None:
        return HttpResponseBadRequest("Enter a weight or reps.")

    with transaction.atomic():
        already = SetEntry.objects.filter(client_id=client_id).first() if client_id else None
        if already is None:
            entry, _ = Entry.objects.get_or_create(
                exercise=exercise,
                kind=Entry.SESSION,
                date=day,
                defaults={"position": exercise.next_position()},
            )
            last = entry.sets.aggregate(m=Max("position"))["m"]
            SetEntry.objects.create(
                entry=entry,
                position=0 if last is None else last + 1,
                weight_kg=weight,
                reps=reps,
                note=(request.POST.get("note") or "").strip()[:300],
                client_id=client_id,
                logged_at=parse_moment(request.POST.get("at")),
            )
        else:
            entry = already.entry
    return render(request, "log/_sets.html", {"entry": entry})


def entry_sets(request, pk):
    return sets_response(request, get_object_or_404(Entry, pk=pk))


def set_edit(request, pk):
    s = get_object_or_404(SetEntry.objects.select_related("entry"), pk=pk)
    if request.method == "POST":
        try:
            s.weight_kg = parse_decimal(request.POST.get("weight"), 2)
            s.reps = parse_decimal(request.POST.get("reps"), 1)
        except ValueError:
            return HttpResponseBadRequest("Weight and reps must be numbers.")
        s.note = (request.POST.get("note") or "").strip()[:300]
        s.save()
        return sets_response(request, s.entry)
    return render(request, "log/_set_edit.html", {"s": s})


@require_POST
def set_delete(request, pk):
    s = get_object_or_404(SetEntry.objects.select_related("entry"), pk=pk)
    entry = s.entry
    s.delete()
    # A dated session with no sets left would still count as a gym day.
    if entry.date is not None and not entry.sets.exists():
        entry.delete()
        entry = None
    return sets_response(request, entry)


@require_POST
def entry_add_set(request, pk):
    """Add a set to an existing entry (used when fixing imported lines)."""
    entry = get_object_or_404(Entry, pk=pk, kind=Entry.SESSION)
    try:
        weight = parse_decimal(request.POST.get("weight"), 2)
        reps = parse_decimal(request.POST.get("reps"), 1)
    except ValueError:
        return HttpResponseBadRequest("Weight and reps must be numbers.")
    if weight is None and reps is None:
        return HttpResponseBadRequest("Enter a weight or reps.")
    last = entry.sets.aggregate(m=Max("position"))["m"]
    SetEntry.objects.create(
        entry=entry,
        position=0 if last is None else last + 1,
        weight_kg=weight,
        reps=reps,
        note=(request.POST.get("note") or "").strip()[:300],
    )
    return sets_response(request, entry)


@require_POST
def entry_confirm(request, pk):
    entry = get_object_or_404(Entry, pk=pk)
    entry.needs_review = False
    entry.save(update_fields=["needs_review"])
    return HttpResponse("")


@require_POST
def entry_delete(request, pk):
    entry = get_object_or_404(Entry, pk=pk)
    exercise_id = entry.exercise_id
    entry.delete()
    if request.headers.get("HX-Request"):
        return HttpResponse("")
    return redirect("exercise", pk=exercise_id)


# --- managing exercises -----------------------------------------------------------


def clean_name(value):
    return " ".join((value or "").split())[:200]


def clean_notes(value):
    return (value or "").replace("\r\n", "\n").strip()[:2000]


def session_url(exercise, day=None):
    """The session page with this exercise's card open."""
    params = {"date": day.isoformat()} if day else {}
    params["open"] = exercise.pk
    return f"{reverse('routine', args=[exercise.routine_id])}?{urlencode(params)}#ex-{exercise.pk}"


@require_POST
def exercise_create(request, pk):
    routine = get_object_or_404(Routine, pk=pk)
    name = clean_name(request.POST.get("name"))
    day = parse_day(request.POST.get("date"))
    if not name:
        target = reverse("routine", args=[routine.pk])
        return redirect(target + (f"?date={day.isoformat()}" if day else ""))
    # Typing a name that is already there picks that exercise (and brings it
    # back if it was archived) instead of making a second one.
    exercise = routine.exercises.filter(name__iexact=name).first()
    if exercise is None:
        # New exercises go on top, like in the notes.
        routine.exercises.update(position=F("position") + 1)
        exercise = Exercise.objects.create(
            routine=routine,
            name=name[:1].upper() + name[1:],
            notes=clean_notes(request.POST.get("note")),
            position=0,
        )
    elif exercise.archived:
        exercise.archived = False
        exercise.save(update_fields=["archived"])
    return redirect(session_url(exercise, day))


def exercise_edit(request, pk):
    """Name, note and day of one exercise. Reached from the session page
    (from=session, which is where saving goes back to) or the history page."""
    exercise = get_object_or_404(Exercise.objects.select_related("routine"), pk=pk)
    source = request.POST if request.method == "POST" else request.GET
    from_session = source.get("from") == "session"
    day = parse_day(source.get("date"))
    back = session_url(exercise, day) if from_session else reverse("exercise", args=[exercise.pk])
    error = ""
    if request.method == "POST":
        name = clean_name(request.POST.get("name"))
        notes = clean_notes(request.POST.get("notes"))
        target = Routine.objects.filter(pk=request.POST.get("routine") or 0).first() or exercise.routine
        if not name:
            error = "Give it a name."
        elif target.exercises.exclude(pk=exercise.pk).filter(name__iexact=name).exists():
            error = f"{target.name} already has an exercise called {name}."
        else:
            exercise.name, exercise.notes = name, notes
            if target.pk != exercise.routine_id:
                target.exercises.update(position=F("position") + 1)
                exercise.routine = target
                exercise.position = 0
            exercise.save()
            return redirect(session_url(exercise, day) if from_session else reverse("exercise", args=[exercise.pk]))
        # Show what was typed, not what is stored.
        exercise.name, exercise.notes, exercise.routine = name, notes, target
    return render(
        request,
        "log/exercise_edit.html",
        {
            "exercise": exercise,
            "routines": Routine.objects.all(),
            "error": error,
            "back": back,
            "from_session": from_session,
            "day": day,
        },
        status=400 if error else 200,
    )


@require_POST
def exercise_update(request, pk):
    exercise = get_object_or_404(Exercise, pk=pk)
    action = request.POST.get("action")
    if action == "archive":
        exercise.archived = not exercise.archived
    elif action in ("up", "down"):
        siblings = list(exercise.routine.exercises.filter(archived=False))
        if exercise in siblings:
            i = siblings.index(exercise)
            j = i - 1 if action == "up" else i + 1
            if 0 <= j < len(siblings):
                siblings[i], siblings[j] = siblings[j], siblings[i]
                for position, ex in enumerate(siblings):
                    if ex.position != position:
                        Exercise.objects.filter(pk=ex.pk).update(position=position)
                exercise.refresh_from_db()
    elif action == "note":
        text = (request.POST.get("text") or "").strip()
        if text:
            Entry.objects.create(
                exercise=exercise,
                kind=Entry.NOTE,
                date=today(),
                raw=text,
                position=exercise.next_position(),
            )
    exercise.save()
    return redirect("exercise", pk=exercise.pk)


# --- offline support ---------------------------------------------------------------


def asset_version():
    """Changes whenever a static file changes, so the service worker refreshes
    its cache."""
    h = hashlib.sha1()
    for path in ASSETS:
        found = finders.find(path)
        if found:
            with open(found, "rb") as f:
                h.update(f.read())
    return h.hexdigest()[:10]


@login_not_required
@require_GET
def service_worker(request):
    response = render(
        request,
        "log/sw.js",
        {"version": asset_version(), "assets_json": json.dumps([static(p) for p in ASSETS])},
        content_type="application/javascript",
    )
    response["Cache-Control"] = "no-cache"
    return response


@login_not_required
@require_GET
def manifest(request):
    return JsonResponse(
        {
            "name": "Gym log",
            "short_name": "Gym",
            "start_url": "/",
            "display": "standalone",
            "background_color": "#0f1215",
            "theme_color": "#0f1215",
            "icons": [{"src": static("log/icon.svg"), "sizes": "any", "type": "image/svg+xml", "purpose": "any"}],
        },
        content_type="application/manifest+json",
    )
