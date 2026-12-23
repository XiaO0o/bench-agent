"""Rules that judge one capture. They see its counts and the evidence they ask for.

They never see a name, a file, a database or the answer key.
"""

from sensorbench.decoder import FRAME_SIZE

# A clean capture has 0 in each of these.
CHECKS = {
    "missing_seq": "sequence numbers that were skipped",
    "excluded": "intervals broken by a gap, a repeat, a late frame or a restart",
    "bad_crc": "frames with a wrong checksum",
    "unparsed_bytes": "bytes outside any valid frame",
}


def judge(counts):
    """Return a verdict and the names of the counts it rests on. None means nobody counted."""
    found = []
    unknown = []
    for name in CHECKS:
        value = counts[name]
        if value is None:
            unknown.append(name)
        elif value > 0:
            found.append(name)

    if found:
        return "anomaly", found
    if counts["frames"] is None or counts["frames"] == 0:
        return "inconclusive", ["raw_bytes", "frames"]
    if unknown:
        return "inconclusive", unknown
    return "no_anomaly", ["frames", *CHECKS]


def spread(sequence):
    """Restore the single frames from the segments, in the order they arrived."""
    return [{"arrival": part["position"] + step, "boot": part["boot"],
             "number": part["first"] + step}
            for part in sequence for step in range(part["last"] - part["first"] + 1)]


def late_and_missing(frames):
    """Tell the skipped numbers that arrived late from those that never arrived.

    Each frame is a dict with "arrival", "boot" and "number". A number is skipped when the
    numbers jump over it, as 202 is in 201, 203. Return both lists, even if one is empty:
    {"late": ["arrival 5"], "missing": ["number 612", "number 614"]}
    """
    highest = {}
    pending = {}
    late = []
    for frame in frames:
        boot, number = frame["boot"], frame["number"]
        if boot not in highest:
            highest[boot] = number
        elif number > highest[boot]:
            for skipped in range(highest[boot] + 1, number):
                pending[boot, skipped] = f"number {skipped}"
            highest[boot] = number
        elif (boot, number) in pending:
            del pending[boot, number]
            late.append(f"arrival {frame['arrival']}")

    return {"late": late, "missing": list(pending.values())}


def repeated_and_restarted(frames):
    """Find the frames that had already arrived once, and the first frame after each restart.

    Each frame is a dict with "arrival", "boot" and "number". Return both lists, even if one
    is empty: {"repeated": ["arrival 8"], "restarted": ["arrival 5"]}
    """
    seen = set()
    previous_boot = None
    repeated = []
    restarted = []

    for frame in frames:
        boot = frame["boot"]
        key = (boot, frame["number"])
        if key in seen:
            repeated.append(f"arrival {frame['arrival']}")
        seen.add(key)

        if previous_boot is not None and boot != previous_boot:
            restarted.append(f"arrival {frame['arrival']}")
        previous_boot = boot

    return {"repeated": repeated, "restarted": restarted}


def leftover_bytes(errors, frame_count):
    """Find less than one frame at the start or the end, and stray bytes between two frames.

    Each part of errors is a dict with "offset", "size", "after" and "reason". "after" is the
    number of frames that arrived before these bytes, and frame_count is the number of all
    frames. Bytes with the reason "no_header" do not look like a frame. Return both lists,
    even if one is empty: {"cut_off": ["byte 0"], "stray_bytes": ["byte 240"]}
    """
    cut_off = []
    stray_bytes = []
    for error in errors:
        after = error["after"]
        place = f"byte {error['offset']}"
        if after == 0 or after == frame_count:
            if error["size"] < FRAME_SIZE:
                cut_off.append(place)
        elif 0 < after < frame_count and error["reason"] == "no_header":
            stray_bytes.append(place)

    return {"cut_off": cut_off, "stray_bytes": stray_bytes}


def damaged_frames(errors, frames, missing):
    """Find the damaged frames that lie where a number was skipped, and what is still missing.

    errors and frames are the same as above, and missing is what late_and_missing() found.
    A damaged frame has the reason "bad_header" or "bad_crc". It did arrive, so its number is
    not missing. Point to the byte where the frame starts and to the arrival that skipped its
    number. Return both lists, even if one is empty:
    {"damaged": ["byte 432", "arrival 10"], "missing": ["number 505"]}
    """
    damaged = []
    remaining = missing.copy()
    for error in errors:
        if error["reason"] not in ("bad_header", "bad_crc"):
            continue
        after = error["after"]
        if not 0 < after < len(frames):
            continue

        before, following = frames[after - 1], frames[after]
        if before["boot"] != following["boot"] or following["number"] != before["number"] + 2:
            continue

        skipped = f"number {before['number'] + 1}"
        if skipped in remaining:
            damaged.extend([f"byte {error['offset']}", f"arrival {following['arrival']}"])
            remaining.remove(skipped)

    return {"damaged": damaged, "missing": remaining}


def combine(observations):
    """Put the findings of the four rules together. Evidence nobody asked for counts as empty."""
    frames = spread(observations.get("sequence", []))
    errors = observations.get("errors", [])
    found = (late_and_missing(frames) | repeated_and_restarted(frames)
             | leftover_bytes(errors, observations["summary"]["frames"]))
    found |= damaged_frames(errors, frames, found["missing"])
    return {finding: places for finding, places in found.items() if places}


def decide(question, observations):
    """Choose the next step. Ask only for what is needed, and answer once that is enough.

    observations["summary"] holds the counts. "sequence" and "errors" are in observations once
    they were looked up. Return "sequence" or "errors" to look it up, each of them at most
    once. Return {"answer": findings} to answer. Without any finding, this says that the
    evidence is not enough.
    """
    counts = observations["summary"]
    if counts["raw_bytes"] == 0:
        return {"answer": {"no_bytes": ["count raw_bytes"]}}
    if counts["frames"] == 0 and counts["raw_bytes"] is not None:
        return {"answer": {"no_frame": ["count raw_bytes", "count frames"]}}

    verdict, evidence = judge(counts)
    if verdict == "no_anomaly":
        return {"answer": {"clean": [f"count {name}" for name in evidence]}}

    if (counts["missing_seq"] or counts["excluded"]) and "sequence" not in observations:
        return "sequence"
    if (counts["bad_crc"] or counts["unparsed_bytes"]) and "errors" not in observations:
        return "errors"
    return {"answer": combine(observations)}
