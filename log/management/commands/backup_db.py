import sqlite3
from datetime import date
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Write a consistent copy of the SQLite database to data/backups/ and prune old copies."

    def add_arguments(self, parser):
        parser.add_argument("--keep", type=int, default=14, help="How many daily copies to keep.")

    def handle(self, keep, **options):
        source = Path(settings.DATABASES["default"]["NAME"])
        folder = source.parent / "backups"
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"gym-{date.today().isoformat()}.sqlite3"

        # sqlite's online backup API: safe while the app is running.
        src = sqlite3.connect(source)
        dst = sqlite3.connect(target)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()

        copies = sorted(folder.glob("gym-*.sqlite3"))
        for old in copies[: max(0, len(copies) - keep)]:
            old.unlink()
        self.stdout.write(f"Backed up to {target} ({target.stat().st_size // 1024} KB)")
