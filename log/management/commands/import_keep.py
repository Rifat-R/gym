from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from log import keep
from log.models import Entry, Exercise, Routine, SetEntry
from log.parsing import parse_line, review_reason, sure_weights


def fmt(sets):
    parts = []
    for s in sets:
        w = "BW" if s.weight is None else f"{s.weight.normalize():f}"
        r = "?" if s.reps is None else f"{s.reps.normalize():f}"
        parts.append(f"{w}x{r}" + (f" [{s.note}]" if s.note else ""))
    return " | ".join(parts) or "(nothing)"


class Command(BaseCommand):
    help = "Import Google Keep notes (HTML export) as undated history."

    def add_arguments(self, parser):
        parser.add_argument("files", nargs="+", type=Path)
        parser.add_argument("--dry-run", action="store_true", help="Parse and report, store nothing.")
        parser.add_argument(
            "--replace",
            action="store_true",
            help="Delete previously imported (undated) lines of the same routine first.",
        )

    def handle(self, files, dry_run, replace, **options):
        notes = []
        for path in files:
            if not path.is_file():
                raise CommandError(f"No such file: {path}")
            notes.append(keep.read_note(path))

        totals = dict(exercises=0, sessions=0, sets=0, markers=0, flagged=0, no_reps=0)
        parsed_notes = []
        for note in notes:
            rows = []
            stats = dict(exercises=len(note.sections), sessions=0, sets=0, markers=0, flagged=0, no_reps=0)
            for section in note.sections:
                known = sure_weights(i.text for i in section.sessions)
                items = []
                for item in section.items:
                    if item.kind == keep.NOTE:
                        stats["markers"] += 1
                        items.append((item, None, ""))
                        continue
                    sets, flags = parse_line(item.text, known)
                    reason = review_reason(flags)
                    stats["sessions"] += 1
                    stats["sets"] += len(sets)
                    stats["no_reps"] += sum(1 for s in sets if s.reps is None)
                    stats["flagged"] += bool(reason)
                    items.append((item, sets, reason))
                rows.append((section, items))
            parsed_notes.append((note, rows, stats))
            for k in totals:
                totals[k] += stats[k]

        self.report(parsed_notes, totals)
        if dry_run:
            self.stdout.write("\nDry run: nothing stored.")
            return

        with transaction.atomic():
            for position, (note, rows, _stats) in enumerate(parsed_notes):
                self.store(note, rows, position, replace)
        self.stdout.write(self.style.SUCCESS("\nImported."))

    def report(self, parsed_notes, totals):
        w = self.stdout.write
        w(f"{'note':10} {'exercises':>9} {'sessions':>9} {'sets':>6} {'markers':>8} {'no reps':>8} {'flagged':>8}")
        for note, _rows, s in parsed_notes:
            w(
                f"{note.routine[:10]:10} {s['exercises']:>9} {s['sessions']:>9} {s['sets']:>6}"
                f" {s['markers']:>8} {s['no_reps']:>8} {s['flagged']:>8}"
            )
        w(
            f"{'TOTAL':10} {totals['exercises']:>9} {totals['sessions']:>9} {totals['sets']:>6}"
            f" {totals['markers']:>8} {totals['no_reps']:>8} {totals['flagged']:>8}"
        )
        for note, rows, _s in parsed_notes:
            if note.remarks:
                w(f"\n{note.routine}: free-standing remarks kept as routine notes:")
                for r in note.remarks:
                    w(f"  {r}")
            flagged = [(sec, item, sets, reason) for sec, items in rows for item, sets, reason in items if reason]
            if flagged:
                w(f"\n{note.routine}: lines to review")
                for sec, item, sets, reason in flagged:
                    w(f"  L{item.line_no} {sec.name[:28]}: {item.text}")
                    w(f"      read as: {fmt(sets)}   ({reason})")

    def store(self, note, rows, position, replace):
        routine, _ = Routine.objects.get_or_create(name=note.routine, defaults={"position": position})
        imported = Entry.objects.filter(exercise__routine=routine, date__isnull=True)
        if imported.exists():
            if not replace:
                raise CommandError(f"'{routine.name}' already has imported history. Use --replace to import it again.")
            imported.delete()
        if note.remarks:
            routine.notes = "\n".join(note.remarks)
            routine.save(update_fields=["notes"])

        for ex_position, (section, items) in enumerate(rows):
            exercise, created = Exercise.objects.get_or_create(
                routine=routine, name=section.name, defaults={"position": ex_position}
            )
            # Imported lines sit before anything logged in the app.
            entries, set_rows = [], []
            for n, (item, sets, reason) in enumerate(items):
                entry = Entry(
                    exercise=exercise,
                    position=n,
                    kind=Entry.NOTE if item.kind == keep.NOTE else Entry.SESSION,
                    raw=item.text,
                    needs_review=bool(reason),
                    review_reason=reason,
                )
                entries.append(entry)
                set_rows.append(sets or [])
            Entry.objects.bulk_create(entries)
            SetEntry.objects.bulk_create(
                SetEntry(entry=entry, position=i, weight_kg=s.weight, reps=s.reps, note=s.note[:300])
                for entry, sets in zip(entries, set_rows)
                for i, s in enumerate(sets)
            )
            if not created:
                # Keep app-logged entries after the re-imported ones.
                offset = len(entries)
                for e in exercise.entries.filter(date__isnull=False).order_by("date", "position"):
                    e.position = offset
                    e.save(update_fields=["position"])
                    offset += 1
