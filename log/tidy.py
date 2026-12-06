"""Clean names for the exercises in the Keep notes.

The headers in the notes mix the exercise with how the machine is set up
("Legpress 4 holes visible"). Each one listed here becomes a plain name plus
a note. Two headers with the same name in one note are one exercise, and
their lines are joined, older block first. Anything not listed only gets a
capital letter.

Written by hand from the real notes, not guessed by a rule: a number at the
end of a name can be a seat, a pulley height or part of the name.
"""

TIDY = {
    # Push day
    "incline bench 4": ("Incline bench", "Setting 4"),
    "facepull": ("Face pull", ""),
    "chest press setting 5 (now 3, not 5)(now 4)": ("Chest press", "Setting 4 (was 5, then 3)"),
    "incline dumbell bench 3": ("Incline dumbbell bench", "Setting 3"),
    "pec fly single cable 19": ("Pec fly single cable", "Setting 19"),
    # "--Setting 3--" appears later in this exercise's lines.
    "pec fly machine (setting 2)(seat 4)": ("Pec fly machine", "Setting 3 (was 2), seat 4"),
    "benchpress": ("Bench press", ""),
    # Pull day
    # "-- chest support now 3 --" appears later in this exercise's lines.
    "Seated machine row palm down (4, 4)": ("Seated machine row palm down", "4, 4. Chest support 3"),
    "Seated machine row (4, 4)": ("Seated machine row", "4, 4"),
    "pullups-be": ("Pullups", ""),
    "uni pulldown machine set 8": ("Uni pulldown machine", "Set 8"),
    "widegrip rows 2": ("Wide grip rows", "Setting 2"),
    "facepulls": ("Face pulls", ""),
    "1qarm curl": ("1 arm curl", ""),
    # Leg day
    "Legpress 4 holes visible": ("Leg press", "4 holes visible"),
    "Kettleball no touch feet lift tib raise": ("Kettlebell tib raise", "No touch feet lift"),
    "Poloquin step ups": ("Poliquin step ups", ""),
    "Legpress upside down one": ("Leg press (upside down one)", ""),
    "Hacksquat": ("Hack squat", ""),
    "leg extension front 1 back 5": ("Leg extension", "Front 1, back 5"),
    "hip abduction going outward comfortable": ("Hip abduction outward", "Comfortable"),
    "hip abduction going inward comfortable": ("Hip abduction inward", "Comfortable"),
    # Arm day
    "Cable wrist curl https://youtu.be/dh3lXJxqLeE": ("Cable wrist curl", "https://youtu.be/dh3lXJxqLeE"),
    "Arm curl machine bicep (setting 3)": ("Arm curl machine bicep", "Setting 3"),
    "Tricep machine (Seat 6)": ("Tricep machine", "Seat 6"),
    "Lateral raise machine (Seat 4)": ("Lateral raise machine", "Seat 4"),
    "Rope hammer bicep cable (hammer)": ("Rope hammer bicep cable", ""),
    "Singlearm bicep with handle": ("Single arm bicep with handle", ""),
    # "--- SETTING 6 ---" appears later in this exercise's lines.
    "Preacher curl setting 5": ("Preacher curl", "Setting 6 (was 5)"),
    "overheard cable triceps": ("Overhead cable triceps", ""),
    "overheard rope triceps": ("Overhead rope triceps", ""),
    "shoulder press machine no seat change lift": ("Shoulder press machine", "No seat change lift"),
    "reverse bicep cable curl (for forearm)": ("Reverse bicep cable curl", "For forearm"),
}


def tidy(header: str) -> tuple[str, str]:
    """(name, note) for a header as written in the notes."""
    if header in TIDY:
        return TIDY[header]
    return header[:1].upper() + header[1:], ""
