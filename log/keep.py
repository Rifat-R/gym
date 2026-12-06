"""Read a Google Keep note exported as HTML and split it into exercises.

Layout of the notes: a header line ("triceps -") after a blank line, then
one line per session, oldest first, with marker lines in between
("--2 month break--", "uni-", "with rope-").
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from pathlib import Path

from .parsing import is_set_line

SESSION = "session"
NOTE = "note"

# Text lines that follow a blank line but are NOT a new exercise. Listed by
# hand rather than guessed: there is exactly one in the notes.
NOT_HEADERS = {"completely controlled reps:"}


@dataclass
class Item:
    kind: str  # SESSION or NOTE
    line_no: int
    text: str


@dataclass
class Section:
    name: str
    line_no: int
    items: list[Item] = field(default_factory=list)

    @property
    def sessions(self):
        return [i for i in self.items if i.kind == SESSION]


@dataclass
class Note:
    routine: str
    sections: list[Section]
    remarks: list[str]  # free-standing lines that belong to no exercise


def html_to_lines(source: str) -> list[str]:
    text = re.sub(r"<br\s*/?>", "\n", source)
    text = re.sub(r"</p>", "\n", text)
    text = re.sub(r"<[^>]+>", "", text)
    return [line.rstrip() for line in html.unescape(text).split("\n")]


def routine_name(path: Path) -> str:
    """'Arm day_2026-12-06_15-47.html' -> 'Arm day'."""
    return path.stem.split("_")[0].strip()


def clean_header(line: str) -> str:
    return line.strip().rstrip("-:").strip()


def split_sections(lines: list[str]) -> tuple[list[Section], list[str]]:
    sections: list[Section] = []
    remarks: list[str] = []
    current: Section | None = None
    after_blank = True

    for idx, line in enumerate(lines):
        if not line.strip():
            after_blank = True
            continue
        line_no = idx + 1
        if is_set_line(line):
            if current is None:
                current = Section("(untitled)", line_no)
                sections.append(current)
            # A set line after a blank with no header continues the section
            # above (second block of "dips").
            current.items.append(Item(SESSION, line_no, line.strip()))
        elif after_blank and line.strip() not in NOT_HEADERS:
            following = next((x for x in lines[idx + 1 :] if x.strip()), "")
            if is_set_line(following):
                current = Section(clean_header(line), line_no)
                sections.append(current)
            else:
                remarks.append(line.strip())
        elif current is not None:
            current.items.append(Item(NOTE, line_no, line.strip()))
        else:
            remarks.append(line.strip())
        after_blank = False
    return sections, remarks


def read_note(path: Path) -> Note:
    lines = html_to_lines(path.read_text(encoding="utf-8"))
    sections, remarks = split_sections(lines)
    return Note(routine_name(path), sections, remarks)
