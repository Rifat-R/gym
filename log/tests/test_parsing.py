"""Every case here is a real line from the notes (or a shortened one)."""

from decimal import Decimal

import pytest

from log.parsing import is_set_line, parse_line, review_reason, sure_weights


def show(sets):
    out = []
    for s in sets:
        w = "BW" if s.weight is None else f"{s.weight.normalize():f}"
        r = "?" if s.reps is None else f"{s.reps.normalize():f}"
        out.append(f"{w}x{r}")
    return " ".join(out)


CLEAN = [
    ("4kg15reps,10reps,11reps", "4x15 4x10 4x11"),
    ("66kg9reps,59kg10reps", "66x9 59x10"),
    ("12.5kg11reps,10.2kg12reps,", "12.5x11 10.2x12"),  # trailing comma
    ("59kg9reps,52kg8reps,45kg", "59x9 52x8 45x?"),  # reps not written
    ("73kg,66kg9reps", "73x? 66x9"),
    ("40kg", "40x?"),
    ("47kgish", "47x?"),
    ("80kg4reps,90kg1rep,80kg3reps,70kg7reps,7reps,6reps", "80x4 90x1 80x3 70x7 70x7 70x6"),
    ("60kg5reps🦍,3.5reps(it fell)", "60x5 60x3.5"),  # half rep
    ("66kg(2 week break)11reps,59kg10reps", "66x11 59x10"),
    ("62.3kg(3 extra 1.1kg smallweights)6reps,59kg7reps,5reps", "62.3x6 59x7 59x5"),
    ("90kg2reps(weakest ever, i must drink atleast 2 scoops),70kg7reps,7reps", "90x2 70x7 70x7"),
    ("59kg5reps52kg8reps,", "59x5 52x8"),  # missing comma, but unambiguous
    ("45kg10reps,,7reps", "45x10 45x7"),
    ("36kg6reps-27kg7reps", "36x6 27x7"),
    ("14kg12reps(couldnt find 16kg),10kg,8kg", "14x12 10x? 8x?"),
    ("9,6,4", "BWx9 BWx6 BWx4"),
    ("10,4,4,4,3 (25reps)", "BWx10 BWx4 BWx4 BWx4 BWx3"),
    ("9 reps,5reps,4reps", "BWx9 BWx5 BWx4"),
    ("no assis 10reps", "BWx10"),
    ("min assistance 14reps,7reps,", "BWx14 BWx7"),
    ("4kg assistance 12 reps,10reps,8reps", "4x12 4x10 4x8"),
    ("(just to ease into)30kg12reps,15reps,12reps", "30x12 30x15 30x12"),
    ("5kg 8reps very slow. should be 6kg", "5x8"),
    ("30kg20reps//bad form", "30x20"),
    ("10 reps each, left leg far worse", "BWx10"),
    # unit typos: obvious, not worth a review
    ("26.1lg5reps,21.6kg9reps", "26.1x5 21.6x9"),
    ("7.9kh13reps,10reps", "7.9x13 7.9x10"),
    ("50kg10reps,41k12reps", "50x10 41x12"),
    ("45kg8reps,41kg11repd", "45x8 41x11"),
    ("80kg10reps,70kg12rels,8reps", "80x10 70x12 70x8"),
    ("90kg5eps,5reps,7reps", "90x5 90x5 90x7"),
    ("86kg6reps,79kg7teps,73kg8reps", "86x6 79x7 73x8"),
    ("45kg14reps,11preps", "45x14 45x11"),
    ("35kg11reps,5repsaa", "35x11 35x5"),
    ("100kg8reps(really bad depth),6reps,90kg6goodreps", "100x8 100x6 90x6"),
]


@pytest.mark.parametrize("line,expected", CLEAN)
def test_lines_that_need_no_review(line, expected):
    sets, flags = parse_line(line)
    assert show(sets) == expected
    assert review_reason(flags) == ""


GUESSED = [
    ("73kg5kg,59kg12reps,52kg8reps", (), "73x5 59x12 52x8", "kg-as-reps"),
    ("54kg7reps,45kg10.5kg,41kg7reps", (), "54x7 45x10.5 41x7", "kg-as-reps"),
    ("75kg11reps,70reps8reps,65kg8reps", (70,), "75x11 70x8 65x8", "reps-as-kg"),
    ("26.1kg8reps,23.8reps8reps", (23.8,), "26.1x8 23.8x8", "reps-as-kg"),
    ("17kg8reps,14kg8reps,12reps10reps", (12.5,), "17x8 14x8 12x10", "reps-as-kg"),
    ("39.7kg11reps9reps", (), "39.7x11 39.7x9", "missing-comma"),
    ("32kg10reps8reps,25kg10reps", (), "32x10 32x8 25x10", "missing-comma"),
    ("20kg11reps🦍6reps,16kg8reps", (), "20x11 20x6 16x8", "missing-comma"),
    ("19kg9reps,5kg,17kg5reps", (), "19x9 19x5 17x5", "lone-kg-as-reps"),
    ("12kg7reps,5kg", (), "12x7 12x5", "lone-kg-as-reps"),
    ("59kg,11reps,7reps,52kg12reps", (), "59x11 59x7 52x12", "stray-comma"),
    ("100kg6(decent, not good depth),5reps,90kg6reps", (), "100x6 100x5 90x6", "missing-unit"),
    ("20kg16reps-14-11", (), "20x16 20x14 20x11", "missing-unit"),
    ("19.3 - 9reps", (), "19.3x9", "missing-unit"),
    ("23.8kg7reps,21.kg9reps", (), "23.8x7 21x9", "odd-number"),
    ("52kg10reps,8reps,45}^", (), "52x10 52x8", "garbled"),
    ("4/kg10reps", (), "", "garbled"),
]


@pytest.mark.parametrize("line,known,expected,flag", GUESSED)
def test_lines_that_are_guessed_and_flagged(line, known, expected, flag):
    sets, flags = parse_line(line, known)
    assert show(sets) == expected
    assert flag in flags
    assert review_reason(flags)


def test_small_lone_weight_stays_a_weight_when_the_exercise_uses_it():
    # "single hand cable tricep" really does use 2.5kg.
    sets, flags = parse_line("5kg7reps,6reps,2.5kg", known_weights=[5, Decimal("2.5")])
    assert show(sets) == "5x7 5x6 2.5x?"
    assert review_reason(flags) == ""


def test_two_rep_counts_without_comma_are_not_a_weight_when_unknown():
    sets, flags = parse_line("16kg2reps,10reps11reps", known_weights=[16])
    assert show(sets) == "16x2 16x10 16x11"
    assert "missing-comma" in flags


def test_notes_are_kept_on_the_right_set():
    sets, _ = parse_line("66kg7reps(sick),59kg11reps 🦍")
    assert [s.note for s in sets] == ["(sick)", "🦍"]
    sets, _ = parse_line("52kg(did other excercises before)7reps,45kg7reps")
    assert sets[0].note == "(did other excercises before)"
    sets, _ = parse_line("14kg12reps not clean")
    assert sets[0].note == "not clean"
    sets, _ = parse_line("no assistance 8reps")
    assert sets[0].note == "no assistance"
    sets, _ = parse_line("10kg8repsClean")
    assert sets[0].note == "Clean"
    sets, _ = parse_line("5kg 8reps very slow. should be 6kg")
    assert sets[0].note == "very slow. should be 6kg"


@pytest.mark.parametrize(
    "line",
    ["66kg9reps,59kg10reps", "40kg", "9,6,4", "no assis 10reps", "(just to ease into)30kg12reps", "47kgish"],
)
def test_set_lines(line):
    assert is_set_line(line)


@pytest.mark.parametrize(
    "line",
    [
        "triceps -",
        "cable wrist curls:",
        "uni-",
        "thegym",
        "-- giga portugal break --",
        "1 MONTH BREAK ------",
        "0proper form and no rope-",
        "1qarm curl-",
        "---25reps atleast---",
        "proper form(hold 1s at top no knee bend)",
        "Do reverse curl, do forearms 1 set 6-20 reps every gym sesh",
        "",
    ],
)
def test_lines_that_are_not_sets(line):
    assert not is_set_line(line)


def test_sure_weights_ignores_ambiguous_numbers():
    found = sure_weights(["73kg5kg,59kg12reps", "62.3kg(3 extra 1.1kg smallweights)6reps", "45kg"])
    assert found == {Decimal("73"), Decimal("59"), Decimal("62.3")}
