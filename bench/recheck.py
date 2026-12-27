"""Read the raw serial files a second time and compare the result with evidence.json.

Every answer about a real recording rests on the decoder. This parser was written from the
protocol of the sensor project alone and shares no code with the decoder, so a mistake would
have to be made twice to stay hidden. The raw files are not in this repository. That is why
it needs --root, a checkout of SensorBench.
"""

import argparse
import csv
import hashlib
import json
from pathlib import Path
from struct import unpack_from

HERE = Path(__file__).parent
SIZE = 48  # Every record that the board sends has this many bytes.
DATA = 1
KINDS = (DATA, 3, 4, 5, 6)  # The others are replies and the reports of a measurement.


def crc_table():
    """List the checksum of each byte value. The protocol uses the polynomial 0x1021."""
    table = []
    for byte in range(256):
        value = byte << 8
        for _ in range(8):
            value = value << 1 ^ (0x1021 if value & 0x8000 else 0)
        table.append(value & 0xFFFF)
    return table


TABLE = crc_table()


def crc16(data):
    """Return the checksum of the protocol, CRC-16/IBM-3740."""
    value = 0xFFFF
    for byte in data:
        value = value << 8 & 0xFFFF ^ TABLE[value >> 8 ^ byte]
    return value


def read(raw):
    """Go through the bytes one by one and jump over each valid record.

    Return the data frames, each as (offset, boot, number, board time), the offsets of all bytes
    outside a valid record, and the number of data frames with a wrong checksum.
    """
    frames, loose, bad_crc, at = [], [], 0, 0
    while at < len(raw):
        kind = raw[at + 3] if at + SIZE <= len(raw) else None
        if (kind in KINDS and raw[at:at + 3] == b"\xA5\x5A\x01"
                and raw[at + 4:at + 6] == b"\x28\x00"):
            if crc16(raw[at + 2:at + 46]) == unpack_from("<H", raw, at + 46)[0]:
                if kind == DATA:
                    frames.append((at, *unpack_from("<IIQ", raw, at + 6)))
                at += SIZE
                continue
            bad_crc += kind == DATA
        loose.append(at)
        at += 1
    return frames, loose, bad_crc


def differences(raw, found, window=None):
    """Name everything in which one entry of evidence.json differs from what the bytes say.

    The labels "event" and "reason" are not compared, because they are words of the decoder. A
    window keeps the frames whose board time is at or after its start and before its end.
    """
    frames, loose, bad_crc = read(raw)
    if window:
        frames = [frame for frame in frames if window[0] <= frame[3] < window[1]]

    parts, skipped, eligible, highest, went_ahead = [], 0, 0, None, False
    for position, (offset, boot, number, time) in enumerate(frames, start=1):
        last = parts[-1] if parts else {"boot_id": None}
        if boot != last["boot_id"]:
            went_ahead, highest = True, number
        elif number > highest:
            # An interval counts only between two frames that each continue the highest number.
            eligible += went_ahead and number == highest + 1
            skipped += number - highest - 1
            went_ahead, highest = True, number
        else:
            went_ahead = False
        if boot == last["boot_id"] and number == last["last_seq"] + 1:
            last.update(last_seq=number, end_us=time)
        else:
            parts.append({"position": position, "boot_id": boot, "first_seq": number,
                          "last_seq": number, "offset": offset, "start_us": time, "end_us": time})

    errors = found["errors"]
    ranges = [range(error["offset"], error["offset"] + error["size"]) for error in errors]
    same = {
        "order of arrival": parts == [{name: value for name, value in part.items()
                                       if name != "event"} for part in found["sequence"]],
        "leftover bytes": loose == [at for places in ranges for at in places],
        "frames before them": [error["after"] for error in errors] == [
            sum(frame[0] < error["offset"] for frame in frames) for error in errors]}
    counts = {"frames": len(frames), "missing_seq": skipped,
              "excluded": max(len(frames) - 1, 0) - eligible,
              "bad_crc": bad_crc, "unparsed_bytes": len(loose)}
    same |= {name: found["counts"][name] == value for name, value in counts.items()}
    return [name for name, agrees in same.items() if not agrees]


def check_file(root, row, found):
    """Return what is wrong with one raw file, given its row in the manifest and its evidence."""
    if row is None or found is None:
        return ["it is not in both the manifest and the evidence"]
    file = root / row["path"]
    if not file.is_file():
        return [f"{row['path']} does not exist"]
    raw = file.read_bytes()
    if {hashlib.sha256(raw).hexdigest()} != {row["sha256"], found["raw_sha256"]}:
        return ["the file is not the one that was decoded"]
    summary = json.loads((file.parent / "summary.json").read_text(encoding="utf-8"))
    window = (summary["start_us"], summary["end_us"]) if "start_us" in summary else None
    return differences(raw, found, window)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path, required=True, help="SensorBench checkout to read")
    cli.add_argument("--manifest", type=Path, default=HERE / "manifest.csv",
                     help="list of the raw files")
    cli.add_argument("--evidence", type=Path, default=HERE / "evidence.json",
                     help="what the decoder found in them")
    args = cli.parse_args(argv)
    if not args.root.is_dir():
        cli.error(f"there is no folder {args.root}, and it should be a copy of stm32-sensorbench")
    evidence = json.loads(args.evidence.read_text(encoding="utf-8"))
    with args.manifest.open(encoding="utf-8", newline="") as file:
        rows = {row["run_key"]: row for row in csv.DictReader(file)
                if row["role"] == "raw" and row["path"]}

    names, wrong = list(dict.fromkeys([*rows, *evidence])), 0
    for name in names:
        problems = check_file(args.root, rows.get(name), evidence.get(name))
        wrong += bool(problems)
        print(f"{name:20}{'DIFFERENT: ' + ', '.join(problems) if problems else 'the same'}")
    if wrong or not names:
        print(f"\n{wrong} of {len(names)} raw files differ from {args.evidence.name}.")
        return 1
    frames, skipped, loose = (sum(found["counts"][name] for found in evidence.values())
                              for name in ("frames", "missing_seq", "unparsed_bytes"))
    print(f"\nAll {len(names)} raw files say the same as {args.evidence.name}: {frames:,} frames, "
          f"{skipped:,} skipped numbers, {loose:,} leftover bytes.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
