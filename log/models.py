from django.db import models
from django.db.models import F, Q


class Routine(models.Model):
    """A training day: Arm, Push, Pull, Leg."""

    name = models.CharField(max_length=100, unique=True)
    position = models.PositiveIntegerField(default=0)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["position", "id"]

    def __str__(self):
        return self.name


class Exercise(models.Model):
    routine = models.ForeignKey(Routine, related_name="exercises", on_delete=models.CASCADE)
    name = models.CharField(max_length=200)
    # Reminders for yourself: seat, setting, a video link.
    notes = models.TextField(blank=True)
    position = models.PositiveIntegerField(default=0)
    archived = models.BooleanField(default=False)
    # Headers this exercise had in the Keep notes, so a re-import finds it
    # again after it has been renamed.
    imported_names = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ["position", "id"]

    def __str__(self):
        return self.name

    def timeline(self):
        """Oldest first: imported lines in note order, then dated entries."""
        return self.entries.order_by(F("date").asc(nulls_first=True), "position", "id")

    def next_position(self):
        last = self.entries.aggregate(m=models.Max("position"))["m"]
        return 0 if last is None else last + 1


class Entry(models.Model):
    """One line in an exercise's history: a session (with sets) or a note
    such as "--2 week break--". Imported lines have no date."""

    SESSION = "session"
    NOTE = "note"
    KINDS = [(SESSION, "Session"), (NOTE, "Note")]

    exercise = models.ForeignKey(Exercise, related_name="entries", on_delete=models.CASCADE)
    position = models.PositiveIntegerField(default=0)
    kind = models.CharField(max_length=10, choices=KINDS, default=SESSION)
    date = models.DateField(null=True, blank=True, db_index=True)
    raw = models.TextField(blank=True, help_text="Original line from the notes, or the text of a note.")
    needs_review = models.BooleanField(default=False, db_index=True)
    review_reason = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["position", "id"]
        verbose_name_plural = "entries"
        constraints = [
            models.UniqueConstraint(
                fields=["exercise", "date"],
                condition=Q(kind="session", date__isnull=False),
                name="one_session_per_exercise_per_day",
            )
        ]

    def __str__(self):
        return f"{self.exercise}: {self.date or 'imported'} #{self.position}"

    @property
    def imported(self):
        return self.date is None


class SetEntry(models.Model):
    entry = models.ForeignKey(Entry, related_name="sets", on_delete=models.CASCADE)
    position = models.PositiveIntegerField(default=0)
    # NULL weight = bodyweight, NULL reps = not written down.
    weight_kg = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    reps = models.DecimalField(max_digits=5, decimal_places=1, null=True, blank=True)
    note = models.CharField(max_length=300, blank=True)
    # Set by the phone so a retried upload is stored once.
    client_id = models.UUIDField(null=True, blank=True, unique=True)
    # When "Log set" was tapped, by the phone's clock: a set can wait in the
    # outbox long after that. NULL for imported sets.
    logged_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["position", "id"]

    def __str__(self):
        return f"{self.weight_kg}kg x {self.reps}"
