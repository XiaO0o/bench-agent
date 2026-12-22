"""Import the Day 7 and Day 8 capture summaries. The source folder is only read."""

import argparse
import json
from pathlib import Path

from manifest import list_captures, read_checksums, register_file

SAMPLES = Path(__file__).with_name("samples")
FRAME_SIZE = 48
COUNTS = ("raw_bytes", "frames", "bad_header", "bad_crc", "incomplete",
          "eligible", "excluded", "missing_seq")
KINDS = {"serial": "hardware", "synthetic replay": "synthetic", "file replay": "replay"}
DAYS = ("day7/", "day8/")  # Later days use other summary formats.


def capture_state(raw_bytes, frames):
    """Classify one capture. A count that the summary left out arrives as None."""
    if raw_bytes is None or frames is None:
        return "unknown"
    if raw_bytes == 0:
        return "empty"
    if frames == 0:
        return "no_frames"
    return "framed"


def check_counts(counts):
    """Reject a summary whose own numbers contradict each other."""
    raw_bytes, frames = counts["raw_bytes"], counts["frames"]
    eligible, excluded = counts["eligible"], counts["excluded"]
    if None not in (raw_bytes, frames) and raw_bytes < FRAME_SIZE * frames:
        raise ValueError(f"{frames} frames do not fit in {raw_bytes} bytes")
    if None not in (frames, eligible, excluded) and eligible + excluded != max(frames - 1, 0):
        raise ValueError(f"{eligible} eligible and {excluded} excluded intervals "
                         f"do not match {frames} frames")


def parse_summary(data):
    """Return what the summary states. Raise ValueError if it cannot be used."""
    if not (isinstance(data, dict) and data.get("protocol") == "UART v1"
            and isinstance(data.get("source"), dict) and isinstance(data.get("counts"), dict)):
        raise ValueError("not a UART v1 capture summary")
    kind = data["source"].get("kind")
    if str(kind) not in KINDS:
        raise ValueError(f"unknown source kind {kind!r}")
    for name, expected in (("run_id", str), ("complete", bool)):
        if data.get(name) is not None and type(data[name]) is not expected:
            raise ValueError(f"{name} is {data[name]!r}, expected {expected.__name__}")

    # A count the summary left out stays None. Only the summary itself can say 0.
    counts = {name: data["counts"].get(name) for name in COUNTS}
    for name, value in counts.items():
        if value is not None and (type(value) is not int or value < 0):
            raise ValueError(f"{name} is {value!r}, expected a count")
    check_counts(counts)
    return {"run_id": data.get("run_id"), "source_kind": KINDS[kind],
            "complete": data.get("complete"), "counts": counts}


def read_summary(root, path):
    try:
        return parse_summary(json.loads((Path(root) / path).read_text(encoding="utf-8")))
    except ValueError as error:
        raise ValueError(f"{path}: {error}") from None


def import_run(root, run, recorded):
    """Import one run. A missing summary or a damaged file is reported, never guessed around."""
    result = {name: run[name] for name in ("run_key", "source_group", "split")}
    summary = run["files"]["summary"]
    try:
        files = {role: register_file(root, path, recorded.get(path))
                 for role, path in run["files"].items()}
        stated = read_summary(root, summary)
    except FileNotFoundError:
        return result | {"outcome": "missing", "reason": f"{summary} does not exist"}
    except ValueError as error:
        return result | {"outcome": "invalid", "reason": str(error)}

    counts = stated["counts"]
    return result | stated | {
        "outcome": "imported",
        "capture_state": capture_state(counts["raw_bytes"], counts["frames"]),
        "boot_id": None,  # Carried by the frames, which this step does not read.
        "files": files,
    }


def import_all(root):
    recorded = read_checksums(root)
    return [import_run(root, run, recorded) for run in list_captures(root)
            if run["run_key"].startswith(DAYS)]


def report(run):
    rows = [("outcome", run["outcome"]), ("split", run["split"])]
    if run["outcome"] == "imported":
        rows += [("state", run["capture_state"]), ("complete", run["complete"]),
                 *run["counts"].items(), ("boot_id", run["boot_id"])]
        rows += [(role, f"{file['state']:<11} {file['path'] or ''}".rstrip())
                 for role, file in run["files"].items()]
    else:
        rows.append(("reason", run["reason"]))
    lines = (f"  {name:<12} {'unknown' if value is None else value}" for name, value in rows)
    return "\n".join([run["run_key"], *lines])


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path, default=SAMPLES,
                     help="SensorBench checkout to read instead of the bundled samples")
    root = cli.parse_args(argv).root
    runs = import_all(root)
    print("\n\n".join(report(run) for run in runs))
    return 0 if all(run["outcome"] == "imported" for run in runs) else 1


if __name__ == "__main__":
    raise SystemExit(main())
