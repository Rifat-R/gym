from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from log import keep
from log.models import Entry, Exercise, Routine, SetEntry
from log.parsing import parse_line, review_reason, sure_weights
from log.tidy import tidy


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
            names = {tidy(section.name)[0].lower() for section in note.sections}
            stats = dict(exercises=len(names), sessions=0, sets=0, markers=0, flagged=0, no_reps=0)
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
            renamed = [(sec.name, *tidy(sec.name)) for sec, _items in rows if tidy(sec.name)[0] != sec.name]
            if renamed:
                w(f"\n{note.routine}: names tidied")
                for header, name, remark in renamed:
                    w(f"  {header}  ->  {name}" + (f"   [note: {remark}]" if remark else ""))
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

        # Headers with the same clean name are one exercise. The notes list
        # the newest exercise first, so the block further down is the older
        # one and its lines go first.
        groups = {}
        for section, items in rows:
            name, remark = tidy(section.name)
            group = groups.setdefault(name.lower(), {"name": name, "notes": remark, "headers": [], "blocks": []})
            group["headers"].append(section.name)
            group["blocks"].insert(0, items)
            group["notes"] = group["notes"] or remark

        existing = list(routine.exercises.all())
        for ex_position, group in enumerate(groups.values()):
            headers = group["headers"]
            # Find the exercise by the headers it was imported from, so a
            # rename in the app survives a re-import. Rows from before the
            # names were tidied have no stored headers and still carry the
            # header as their name.
            matches = [
                ex for ex in existing
                if set(ex.imported_names) & set(headers) or (not ex.imported_names and ex.name in headers)
            ]
            exercise = matches[0] if matches else next(
                (ex for ex in existing if ex.name.lower() == group["name"].lower()), None
            )
            if exercise is None:
                exercise = Exercise(routine=routine, name=group["name"], notes=group["notes"], position=ex_position)
            elif exercise.name in headers:
                # Never renamed by hand: take the clean name and note.
                exercise.name = group["name"]
                exercise.notes = exercise.notes or group["notes"]
            exercise.imported_names = headers
            exercise.save()
            for other in matches[1:]:
                absorb(exercise, other)
                existing.remove(other)

            # Imported lines sit before anything logged in the app.
            entries, set_rows = [], []
            for n, (item, sets, reason) in enumerate(i for block in group["blocks"] for i in block):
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
            # Keep app-logged entries after the re-imported ones.
            offset = len(entries)
            for e in exercise.entries.filter(date__isnull=False).order_by("date", "position"):
                e.position = offset
                e.save(update_fields=["position"])
                offset += 1


def absorb(exercise, other):
    """Move what was logged in the app under `other` to `exercise`, then
    remove `other`. Two sessions on the same day become one."""
    for entry in other.entries.filter(date__isnull=False).order_by("date", "position"):
        same_day = (
            exercise.entries.filter(kind=Entry.SESSION, date=entry.date).first()
            if entry.kind == Entry.SESSION
            else None
        )
        if same_day is None:
            entry.exercise = exercise
            entry.save(update_fields=["exercise"])
            continue
        position = same_day.sets.count()
        for s in entry.sets.all():
            s.entry = same_day
            s.position = position
            s.save(update_fields=["entry", "position"])
            position += 1
        entry.delete()
    other.delete()
