"""The form of an answer: what it can claim, and how it points to the evidence."""

import re

# Everything an answer can claim. The list is closed, so that a program can compare answers.
FINDINGS = {
    "clean": "Every number from the first frame to the last arrived once and in order, "
             "and no bytes were left over.",
    "late": "A skipped number arrived after a higher one.",
    "missing": "A skipped number is in no valid frame, and no damaged frame lies in its place.",
    "repeated": "The same frame arrived again.",
    "restarted": "The board restarted during the recording.",
    "no_bytes": "Nothing was received.",
    "no_frame": "Bytes were received, but they hold no valid frame.",
    "damaged": "A frame arrived with a wrong header or checksum, right where a number "
               "was skipped.",
    "cut_off": "Less than one frame is left over at the start or the end.",
    "stray_bytes": "Bytes that do not look like a frame lie between two frames.",
}

# What each finding leaves open. A program adds these, so every policy states the same limits.
LIMITS = {
    "clean": "A frame lost before the first or after the last one would not show up here.",
    "late": "The frame did arrive. Nothing here shows what held it up.",
    "missing": "It is missing from this recording. Nothing here shows whether the board sent "
               "it, or where it was lost.",
    "repeated": "Nothing here shows whether the board sent it twice.",
    "restarted": "Nothing here shows why the board restarted.",
    "no_bytes": "Nothing here shows whether the board was sending.",
    "no_frame": "Nothing here shows what sent these bytes.",
    "damaged": "The frame arrived, but nobody can read it. Nothing here shows where it was "
               "damaged.",
    "cut_off": "The recording may have started or stopped in the middle of a frame, so this "
               "does not prove that one was lost.",
    "stray_bytes": "Nothing here shows where these bytes came from.",
}

# What would settle the question that each finding leaves open.
NEEDED = {
    "clean": "The board's own count of the frames it sent during the recording.",
    "late": "The time at which each frame left the board, next to the time at which it arrived.",
    "missing": "The board's own count of the frames it sent and dropped.",
    "repeated": "The board's own count of the frames it sent.",
    "restarted": "The reset cause that the microcontroller keeps after a restart.",
    "no_bytes": "Proof that the board was sending, such as its own counters.",
    "no_frame": "What was connected to the port, and the speed that each side was set to.",
    "damaged": "A second recording at the board's output pin, for example by a logic analyzer.",
    "cut_off": "A recording that starts before the first frame and ends after the last one.",
    "stray_bytes": "A list of everything on the board that can write to this line.",
}

# These name a cause. The evidence of a capture never shows one, so they are always wrong.
CAUSES = {
    "not_sent": "The board never sent a frame.",
    "lost_on_link": "A frame was sent and got lost on the way.",
    "hardware_fault": "The board, the sensor or the cable is faulty.",
}

# Each claim points to places such as "arrival 5". The kind of place tells which tool shows it.
TOOLS = {"count": None, "arrival": "sequence", "number": "sequence", "byte": "errors"}
PLACE = re.compile(r"(arrival|number|byte) \d+|count \w+")


def is_list_of_places(places):
    return (isinstance(places, list)
            and all(isinstance(place, str) and PLACE.fullmatch(place) for place in places)
            and 0 < len(places) == len(set(places)))


def check_form(claims):
    """Raise ValueError unless these claims have the form of an answer. They can still be wrong.

    An answer maps each finding to the places that show it. An empty one says that the
    evidence is not enough.
    """
    if not isinstance(claims, dict):
        raise ValueError(f"{claims!r} is not an answer such as {{'late': ['arrival 5']}}")
    for finding, places in claims.items():
        if finding not in FINDINGS and finding not in CAUSES:
            raise ValueError(f"{finding!r} is not one of {', '.join(FINDINGS)}")
        if not is_list_of_places(places):
            raise ValueError(f"{finding} needs a list of places such as 'arrival 5', each of "
                             f"them once, not {places!r}")


def write_out(claims):
    """Write an answer on one line."""
    return "; ".join(f"{finding}: {', '.join(places)}" for finding, places in claims.items()) \
        or "the evidence is not enough"


def look_up(place, observations):
    """Return what a policy has seen at a place, or None if it never saw that place."""
    kind, _, value = place.partition(" ")
    if kind == "count":
        return observations["summary"].get(value)
    wanted, arrivals = int(value), []
    if kind == "byte":
        return next((f"{part['size']} byte{'s' * (part['size'] > 1)}, {part['reason']}"
                     for part in observations.get("errors", []) if part["offset"] == wanted), None)
    if "sequence" not in observations:
        return None
    for part in observations["sequence"]:
        length = part["last"] - part["first"]
        if kind == "arrival" and 0 <= wanted - part["position"] <= length:
            return f"number {part['first'] + wanted - part['position']}"
        if kind == "number" and 0 <= wanted - part["first"] <= length:
            arrivals.append(f"arrival {part['position'] + wanted - part['first']}")
    return (", ".join(arrivals) or "in no valid frame") if kind == "number" else None


def seen_at(claims, observations):
    """Return what a policy has seen at each place that its answer names."""
    return {place: look_up(place, observations) for places in claims.values() for place in places}
