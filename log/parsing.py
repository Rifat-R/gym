"""Parse one session line from the gym notes into sets.

The normal shape is ``66kg9reps,59kg10reps,8reps``: comma separated sets, a
set without a weight reuses the previous weight. The notes also contain a
fair number of real-world deviations (missing commas, ``kg`` typed for
``reps``, bracketed remarks, emoji, bodyweight sets). Each rule below exists
because a specific line in the notes needs it; anything that had to be
guessed is reported in ``flags`` so the line can be reviewed.

No Django imports: this module is pure and unit tested on its own.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal

# Flags that mean "a human should look at this line".
REVIEW_REASONS = {
    "kg-as-reps": "kg typed where reps was meant",
    "reps-as-kg": "reps typed where kg was meant",
    "lone-kg-as-reps": "small lone kg value read as reps",
    "missing-comma": "missing comma between sets",
    "stray-comma": "comma between weight and reps",
    "missing-unit": "number without kg or reps",
    "odd-number": "malformed number",
    "garbled": "part of the line could not be read",
    "no-sets": "no sets could be read",
}


@dataclass
class ParsedSet:
    weight: Decimal | None = None  # None = bodyweight
    reps: Decimal | None = None  # None = not written down
    notes: list[str] = field(default_factory=list)

    @property
    def note(self) -> str:
        return " ".join(n for n in self.notes if n)


# "no assis 10reps", "min assistance 14reps,7reps": dips done on bodyweight.
_LEAD_WORDS = re.compile(r"^(no assis\w*|min assistance)\s+", re.I)

_TOKEN = re.compile(
    r"""
      (?P<paren>\([^)]*\)?)                      # (remark), possibly unclosed
    | (?P<num>\d+(?:\.\d*)?)[ ]?(?P<unit>[A-Za-z]*)
    | (?P<dash>-+)
    | (?P<ws>\s+)
    | (?P<emoji>[^\x00-\x7f]+)
    | (?P<word>[A-Za-z']+)
    | (?P<sym>.)
    """,
    re.X,
)
_KG_UNITS = {"kg", "lg", "kh", "k"}
_REPS_UNIT = re.compile(r"^(good)?(repas|reps|repd|repa|rels|reos|rep|preps|teps|eps)(.*)$", re.I)
_PARENS = re.compile(r"\([^)]*\)?")
_BARE_CHUNK = re.compile(r"^\s*\d+(?:\.\d+)?\s*$")
# An ASCII symbol glued to a digit ("45}^", "4/kg") means a slipped key.
_GARBLED = re.compile(r"\d[^\w\s.,()\-\x80-\U0010ffff]")
# A weight we can be sure about: "<n>kg" directly followed by reps or a remark.
_SURE_WEIGHT = re.compile(r"(\d+(?:\.\d+)?)\s*kg(?=\s*[\d(])", re.I)


def is_set_line(text: str) -> bool:
    """True for a session line, False for headers, markers and remarks."""
    t = _LEAD_WORDS.sub("", text.strip())
    while t.startswith("("):
        end = t.find(")")
        if end < 0:
            return False
        t = t[end + 1 :].lstrip()
    if not t or not t[0].isdigit():
        return False
    return not t.endswith(("-", ":"))


def sure_weights(lines) -> set[Decimal]:
    """Weights that appear unambiguously in a block of lines. Used to tell
    ``70reps8reps`` (70kg x 8) from two rep counts with a missing comma."""
    found = set()
    for line in lines:
        for m in _SURE_WEIGHT.finditer(_PARENS.sub(" ", line)):
            found.add(Decimal(m.group(1)))
    return found


def _split_chunks(line: str) -> list[str]:
    """Split on commas that are not inside brackets."""
    chunks, depth, start = [], 0, 0
    for i, ch in enumerate(line):
        if ch == "(":
            depth += 1
        elif ch == ")" and depth:
            depth -= 1
        elif ch == "," and depth == 0:
            chunks.append(line[start:i])
            start = i + 1
    chunks.append(line[start:])
    return chunks


def _tokens(chunk: str, flags: list[str]):
    """Yield (kind, value, position). kind is one of
    kg, reps, bare, paren, emoji, dash, word, sym."""
    out = []
    for m in _TOKEN.finditer(chunk):
        kind = m.lastgroup
        if kind == "ws":
            continue
        if kind in ("num", "unit"):
            num, unit = m.group("num"), m.group("unit")
            if num.endswith("."):
                flags.append("odd-number")
                num = num[:-1]
            value = Decimal(num)
            low = unit.lower()
            if not unit:
                out.append(("bare", value, m.start()))
            elif low in _KG_UNITS:
                out.append(("kg", value, m.start()))
            elif low.startswith("kg"):  # "47kgish"
                out.append(("kg", value, m.start()))
                out.append(("word", unit[2:], m.start("unit") + 2))
            elif r := _REPS_UNIT.match(unit):
                out.append(("reps", value, m.start()))
                if r.group(1):  # "6goodreps"
                    out.append(("paren", r.group(1), m.start("unit")))
                rest = r.group(3)
                if rest and not (len(rest) <= 2 and rest.islower()):  # "repsClean", not "repsaa"
                    out.append(("word", rest, m.end() - len(rest)))
            else:
                out.append(("bare", value, m.start()))
                out.append(("word", unit, m.start("unit")))
        else:
            out.append((kind, m.group(), m.start()))
    return out


def parse_line(text: str, known_weights=()) -> tuple[list[ParsedSet], list[str]]:
    """Return (sets, flags) for one session line.

    ``known_weights`` are weights seen elsewhere for the same exercise (see
    ``sure_weights``); they only matter for ambiguous lines.
    """
    known = {Decimal(str(w)) for w in known_weights}
    flags: list[str] = []
    sets: list[ParsedSet] = []
    line = text.strip()

    pending_notes: list[str] = []
    if lead := _LEAD_WORDS.match(line):
        pending_notes.append(lead.group(1))
        line = line[lead.end() :]

    chunks = [c for c in _split_chunks(line) if c.strip()]
    # "9,6,4" or "10,4,4,4,3 (25reps)": plain rep counts, bodyweight.
    pure_bare = bool(chunks) and all(_BARE_CHUNK.match(_PARENS.sub("", c)) for c in chunks)

    def near_known(v: Decimal) -> bool:
        return any(abs(k - v) <= Decimal("0.75") for k in known)

    def new_set(weight=None, reps=None) -> ParsedSet:
        s = ParsedSet(weight, reps, list(pending_notes))
        pending_notes.clear()
        sets.append(s)
        return s

    def settle(lone: ParsedSet):
        """A chunk that was only "<n>kg". Usually a set whose reps were not
        written ("59kg9reps,52kg8reps,45kg"), but "19kg9reps,5kg" is 5 reps."""
        i = sets.index(lone)
        prev = sets[i - 1] if i else None
        w = lone.weight
        if (
            prev is not None
            and prev.weight is not None
            and prev.reps is not None
            and w == w.to_integral_value()
            and w <= prev.weight / 2
            and w <= 20
            and w not in known
        ):
            lone.weight, lone.reps = prev.weight, w
            flags.append("lone-kg-as-reps")

    cur_weight: Decimal | None = None
    lone: ParsedSet | None = None  # weight-only set from the previous chunk

    for chunk in chunks:
        if _GARBLED.search(_PARENS.sub("", chunk)):
            flags.append("garbled")
            continue
        toks = _tokens(chunk, flags)
        significant = [i for i, t in enumerate(toks) if t[0] in ("kg", "reps", "bare")]
        open_set: ParsedSet | None = None  # has a weight, waiting for reps
        first = True
        last = sets[-1] if sets else None

        for i, (kind, value, pos) in enumerate(toks):
            if kind in ("paren", "emoji"):
                target = open_set or last
                (target.notes if target else pending_notes).append(value)
                continue
            if kind == "dash":
                continue
            if kind in ("word", "sym"):
                if open_set is not None:  # "4kg assistance 12 reps"
                    open_set.notes.append(value)
                    continue
                rest = chunk[pos:].strip()  # "not clean", "//bad form"
                (last.notes if last else pending_notes).append(rest)
                break

            nxt = next((toks[j][0] for j in significant if j > i), None)
            if first and lone is not None and kind != "reps":
                settle(lone)
                lone = None

            if kind == "kg":
                if open_set is not None:  # "73kg5kg"
                    open_set.reps = value
                    open_set = None
                    flags.append("kg-as-reps")
                else:
                    cur_weight = value
                    open_set = last = new_set(weight=value)
            elif kind == "reps":
                if open_set is not None:
                    open_set.reps = value
                    open_set = None
                elif first and lone is not None:  # "59kg,11reps"
                    lone.reps = value
                    last, lone = lone, None
                    flags.append("stray-comma")
                elif first and nxt == "reps" and near_known(value):  # "70reps8reps"
                    cur_weight = value
                    open_set = last = new_set(weight=value)
                    flags.append("reps-as-kg")
                else:
                    if not first:  # "11reps9reps"
                        flags.append("missing-comma")
                    last = new_set(cur_weight, value)
            else:  # bare number
                if open_set is not None:  # "100kg6(decent)"
                    open_set.reps = value
                    open_set = None
                    flags.append("missing-unit")
                elif pure_bare:
                    last = new_set(cur_weight, value)
                elif first and nxt == "reps":  # "19.3 - 9reps"
                    cur_weight = value
                    open_set = last = new_set(weight=value)
                    flags.append("missing-unit")
                else:  # "20kg16reps-14-11"
                    last = new_set(cur_weight, value)
                    flags.append("missing-unit")
            first = False

        if open_set is not None:
            lone = open_set

    if lone is not None:
        settle(lone)
    if pending_notes and sets:
        sets[-1].notes.extend(pending_notes)
    if not sets:
        flags.append("no-sets")
    return sets, list(dict.fromkeys(flags))


def review_reason(flags) -> str:
    """Human text for the flags that need review, or '' if none do."""
    return "; ".join(REVIEW_REASONS[f] for f in flags if f in REVIEW_REASONS)
