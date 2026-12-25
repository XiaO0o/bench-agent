"""Lead each place that an answer names back to the bytes or the file it came from."""

from evidence import visible_counts
from sensorbench.decoder import FRAME_SIZE


def offset_of(arrival, sequence, errors):
    """Return the byte of the raw file at which a frame starts, or None if it never arrived.

    arrival counts the frames from 1, in the order they arrived. sequence lists the stretches
    of consecutive numbers in the same order. Each stretch has "position", the arrival of its
    first frame, "offset", the byte at which that frame starts, and "first_seq" and "last_seq",
    its first and last number. Every frame has FRAME_SIZE bytes.

    Leftover bytes can lie between two frames of a stretch. errors lists them. Each entry has
    "size" in bytes, and "after", the number of frames that arrived before it.
    """
    for part in sequence:
        start = part["position"]
        steps = arrival - start
        if 0 <= steps <= part["last_seq"] - part["first_seq"]:
            extra = sum(error["size"] for error in errors
                        if start <= error["after"] < arrival)
            return part["offset"] + steps * FRAME_SIZE + extra
    return None


def holds_only_frames(run):
    """Tell whether the raw file holds nothing but these frames and leftover bytes.

    Later captures also carry replies, reports and frames from outside the measured time. The
    evidence does not say where those lie, and each of them moves the frames after it back.
    """
    counts = visible_counts(run)
    size, frames = counts["raw_bytes"]["value"], counts["frames"]["value"]
    leftover = sum(part["size"] for part in run["errors"])
    return None not in (size, frames) and size == FRAME_SIZE * frames + leftover


def span(first, size):
    return f"byte {first}" if size == 1 else f"bytes {first} to {first + size - 1}"


def skipped_by(number, sequence):
    """Return the stretches whose first frame jumped over a number."""
    highest, found = {}, []
    for part in sequence:
        boot = part["boot_id"]
        if highest.get(boot, number) < number < part["first_seq"]:
            found.append(part)
        highest[boot] = max(part["last_seq"], highest.get(boot, part["last_seq"]))
    return found


def locate(place, run):
    """Say where the sources of a run show a place, or that they do not show it at all."""
    kind, _, value = place.partition(" ")
    if kind == "count":
        count = visible_counts(run).get(value)
        return count["place"] if count else "no source has it"
    wanted = int(value)
    if kind == "byte":
        sizes = [part["size"] for part in run["errors"] if part["offset"] == wanted]
        return f"raw: {span(wanted, sizes[0])}" if sizes else "no leftover bytes start there"
    if kind == "number":
        jumps = [f"arrival {part['position']}, raw: byte {part['offset']}"
                 for part in skipped_by(wanted, run["sequence"])]
        return f"skipped by {' and '.join(jumps)}" if jumps else "no frame skipped it"
    start = offset_of(wanted, run["sequence"], run["errors"])
    if start is None:
        return "that many frames never arrived"
    if holds_only_frames(run):
        return f"raw: {span(start, FRAME_SIZE)}"
    return f"raw: byte {start} or later, because other records can lie before it"
