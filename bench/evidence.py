"""What a rule or a model may see of one run: its counts, the order of arrival, the errors.

Nothing here gives away a run key, a file, a source group or a board ID.
"""

from sensorbench.decoder import FRAME_SIZE

QUESTION = "Did the data arrive complete and in order?"  # The same for every capture.

# A rule gets the same names for every source. A different format would give the source
# away. Each name lists the counts that may hold it, and no source states two of them.
PLACES = {
    "raw_bytes": [("capture", "raw_bytes")],
    "frames": [("capture", "frames"), ("window", "delivered")],
    "missing_seq": [("capture", "missing_seq"), ("window", "missing_seq")],
    "excluded": [("capture", "excluded"), ("window", "excluded")],
    "bad_crc": [("capture", "bad_crc"), ("session", "bad_crc")],
    "unparsed_bytes": [("capture", "unparsed_bytes"), ("session", "unparsed_bytes")],
}


def visible_counts(run):
    """Return the counts a rule may see, each with its scope and the place it came from."""
    counts, seen = run["counts"], {}
    for name, keys in PLACES.items():
        seen[name] = {"value": None, "scope": "", "place": "not stated by the source"}
        for scope, source_name in keys:
            count = counts.get((scope, source_name))
            if count is not None:
                seen[name] = {"value": count["value"], "scope": scope, "role": count["role"],
                              "place": f"{count['role']}: {count['pointer']}"}

    # Only the recorder of Days 7 and 8 counts "incomplete". It expects data frames and
    # nothing else, so every other byte is left over. Its own error counts miss bytes
    # that do not look like the start of a frame.
    raw_bytes, frames = seen["raw_bytes"]["value"], seen["frames"]["value"]
    if ("capture", "incomplete") in counts and None not in (raw_bytes, frames):
        seen["unparsed_bytes"] = {"value": raw_bytes - FRAME_SIZE * frames, "scope": "capture",
                                  "place": f"raw_bytes - {FRAME_SIZE} * frames"}
    return seen


def sequence(run):
    """Return the segments of consecutive numbers in the order they arrived.

    A position counts arrivals from 1. A new boot number means that the board restarted.
    """
    boots = list(dict.fromkeys(part["boot_id"] for part in run["sequence"]))
    return [{"boot": boots.index(part["boot_id"]) + 1, "position": part["position"],
             "first": part["first_seq"], "last": part["last_seq"]} for part in run["sequence"]]


def errors(run):
    """Return every range of bytes outside a valid record, with its first bytes in hex.

    A range lies between arrival number after and the next one.
    """
    return [dict(part) for part in run["errors"]]
