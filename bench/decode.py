"""Decode the archived serial bytes into evidence.json, so that later steps can do without them."""

import argparse
import json
from bisect import bisect_left
from itertools import groupby
from pathlib import Path

from importer import EVIDENCE, import_all
from manifest import MANIFEST
from sensorbench.decoder import FRAME_SIZE, Decoder, Frame, Rejection
from sensorbench.timing import Timeline

# Days 7 and 8 sent data frames only. The later streams also carry replies and reports.
STREAMS = {"day7": {}, "day8": {}, "day9": {"replies": True},
           "day10": {"benchmark": True}, "day11": {"benchmark": True}}
PREVIEW = 8  # Bytes shown from the start of each range that could not be read.


def to_segments(numbers):
    """Fold sequence numbers into segments of consecutive numbers, in the order they arrived.

    Each segment is [position of its first arrival, first number, last number]. Positions start
    at 1, so [42, 43, 45, 46] becomes [[1, 42, 43], [3, 45, 46]].
    """
    segments = []
    for position, number in enumerate(numbers, start=1):
        if segments and number == segments[-1][2] + 1:
            segments[-1][2] = number
        else:
            segments.append([position, number, number])
    return segments


def list_sequence(frames, events):
    """Describe each segment, with its place in the bytes and in board time.

    The event is the decoder's label for the first frame of the segment and for no other.
    """
    rows, before = [], 0
    for boot_id, group in groupby(frames, key=lambda frame: frame.boot_id):
        group = list(group)
        for position, first, last in to_segments([frame.seq for frame in group]):
            start, end = group[position - 1], group[position - 1 + last - first]
            rows.append({"position": before + position, "boot_id": boot_id,
                         "first_seq": first, "last_seq": last,
                         "event": events[before + position - 1], "offset": start.offset,
                         "start_us": start.t_us, "end_us": end.t_us})
        before += len(group)
    return rows


def list_errors(raw, items, frames):
    """List every range of bytes outside a valid record.

    Each byte that the decoder rejected as the start of a frame begins a new range. Bytes that
    do not look like a start are skipped by the decoder without a word. Here they are no_header.
    The number of frames that arrived before a range ties it to the order of arrival.
    """
    offsets = [frame.offset for frame in frames]
    rows, start, reason = [], 0, "no_header"
    for item in [*items, None]:
        end = len(raw) if item is None else item.offset
        if end > start:
            rows.append({"offset": start, "size": end - start,
                         "after": bisect_left(offsets, start), "reason": reason,
                         "preview": raw[start:min(end, start + PREVIEW)].hex(" ").upper()})
        if isinstance(item, Rejection):
            start, reason = item.offset, item.reason
        elif item is not None:
            start, reason = item.offset + FRAME_SIZE, "no_header"
    return rows


def decode(raw, window=None, **stream):
    """Turn the bytes of one connection into counts, the order of arrival and the errors.

    A window keeps the frames whose board time is at or after its start and before its end.
    """
    decoder, timeline = Decoder(**stream), Timeline()
    items = decoder.feed(raw) + decoder.finish()
    frames = [item for item in items if isinstance(item, Frame)
              and (window is None or window[0] <= item.t_us < window[1])]
    observed = [timeline.observe(frame) for frame in frames]
    for frame, (event, _) in zip(frames, observed):
        if event in ("clock_discontinuity", "ambiguous"):  # Neither would show in a segment.
            raise ValueError(f"{event} at byte {frame.offset}")
    errors = list_errors(raw, items, frames)
    return {"counts": {"frames": len(frames), "missing_seq": timeline.missing_seq,
                       "excluded": sum(interval is None for _, interval in observed[1:]),
                       "bad_crc": sum(row["reason"] == "bad_crc" for row in errors),
                       "unparsed_bytes": sum(row["size"] for row in errors)},
            "sequence": list_sequence(frames, [event for event, _ in observed]),
            "errors": errors}


def decode_all(root, manifest=MANIFEST):
    """Decode every registered raw file that is unchanged. Raise ValueError at the first problem."""
    evidence = {}
    for result in import_all(root, manifest, evidence=None):
        if result["outcome"] != "imported":
            raise ValueError(f"{result['run_key']}: {result['reason']}")
        run = result["record"]
        raw, window = run["files"]["raw"], (run["window_start_us"], run["window_end_us"])
        if raw["path"] is None:
            continue
        file = Path(root) / raw["path"]
        if not file.is_file():
            raise ValueError(f"{raw['path']} does not exist. --root needs the full archive.")
        evidence[run["run_key"]] = {"raw_sha256": raw["sha256"]} | decode(
            file.read_bytes(), None if None in window else window,
            **STREAMS[run["run_key"].split("/")[0]])
    return evidence


def to_json(evidence):
    """Put each capture on its own line, so that a changed one is easy to spot."""
    return "{\n" + ",\n".join(f"{json.dumps(run_key)}: {json.dumps(found)}"
                              for run_key, found in evidence.items()) + "\n}\n"


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path, required=True, help="SensorBench checkout to read")
    cli.add_argument("--manifest", type=Path, default=MANIFEST, help="captures to decode")
    cli.add_argument("--output", type=Path, default=EVIDENCE, help="file to write")
    args = cli.parse_args(argv)
    try:
        evidence = decode_all(args.root, args.manifest)
    except ValueError as error:
        print(f"Nothing written. {error}")
        return 1
    segments, ranges = (sum(len(found[name]) for found in evidence.values())
                        for name in ("sequence", "errors"))
    print(f"{len(evidence)} captures decoded: {segments} segments of consecutive numbers, "
          f"{ranges} ranges of bytes outside a valid record")
    text = to_json(evidence)
    if args.output.exists() and args.output.read_text(encoding="utf-8") != text:
        print(f"Conflict: {args.output.name} holds different evidence. It was left unchanged.")
        return 1
    args.output.write_text(text, encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
