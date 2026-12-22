"""Read the registered SensorBench captures. The source folder is only read."""

import json
from pathlib import Path

from evidence import PLACES, visible_counts
from manifest import MANIFEST, load_manifest, register_file
from sensorbench.decoder import FRAME_SIZE

SAMPLES = Path(__file__).with_name("samples")
EVIDENCE = Path(__file__).with_name("evidence.json")
KINDS = {"serial": "hardware", "synthetic replay": "synthetic", "file replay": "replay"}

# Counts keep the names their source uses.
CAPTURE_COUNTS = ("raw_bytes", "frames", "bad_header", "bad_crc", "incomplete",
                  "eligible", "excluded", "missing_seq")
WINDOW_COUNTS = ("delivered", "missing_seq", "duplicates", "eligible", "excluded", "pauses")
BOARD_COUNTS = ("reads", "sent", "dropped", "read_errors", "conversion_errors", "tx_timeouts")

# What a source may state about a run besides its counts.
FACTS = {"run_id": str, "source_kind": str, "complete": bool, "variant": str, "load": str,
         "nominal_hz": int, "image_sha256": str, "boot_id": int,
         "window_start_us": int, "window_end_us": int}


def capture_state(raw_bytes, frames):
    """Classify one capture. A count that the summary left out arrives as None."""
    if raw_bytes is None or frames is None:
        return "unknown"
    if raw_bytes == 0:
        return "empty"
    if frames == 0:
        return "no_frames"
    return "framed"


def lookup(document, pointer):
    """Follow a pointer such as snapshots.3.reads. Return None if the source has no such place."""
    for part in pointer.split("."):
        try:
            document = document[int(part) if isinstance(document, list) else part]
        except (KeyError, IndexError, TypeError, ValueError):
            return None
    return document


# Each format returns the facts it states and the place of every count,
# as {(scope, name): (role, pointer)}.

def capture_format(documents, run_key):
    """Days 7 and 8. One summary covers one capture that holds data frames only."""
    summary = documents["summary"]
    kind = lookup(summary, "source.kind")
    if lookup(summary, "protocol") != "UART v1" or str(kind) not in KINDS:
        raise ValueError("not a UART v1 capture summary with a known source")
    facts = {"source_kind": KINDS[kind], "run_id": lookup(summary, "run_id"),
             "complete": lookup(summary, "complete")}
    return facts, {("capture", name): ("summary", f"counts.{name}") for name in CAPTURE_COUNTS}


def connection_format(documents, run_key):
    """Day 9. One summary covers two connections, named first and reopen."""
    summary, part = documents["summary"], run_key.rsplit("-", 1)[1]
    last = len(lookup(summary, f"{part}.replies") or ()) - 1
    facts = {"variant": lookup(summary, "variant"),
             "boot_id": lookup(summary, f"{part}.replies.0.boot_id")}
    places = {("capture", "raw_bytes"): ("raw", "size_bytes"),
              ("capture", "frames"): ("summary", f"{part}.frames"),
              ("capture", "prefix_bytes"): ("summary", f"{part}.prefix_bytes")}
    places |= {("boot", name): ("summary", f"{part}.replies.{last}.{name}")
               for name in BOARD_COUNTS}
    return facts, places


def experiment_format(documents, run_key):
    """Days 10 and 11. A setup file and a summary cover one measurement window."""
    setup, summary = documents["metadata"], documents["summary"]
    for name in ("variant", "load"):
        if lookup(setup, name) != lookup(summary, name):
            raise ValueError(f"the setup file and the summary disagree on {name}")
    facts = {name: lookup(setup, name)
             for name in ("run_id", "complete", "variant", "load", "nominal_hz")}
    facts |= {"image_sha256": lookup(setup, "build.image_sha256"),
              "boot_id": lookup(summary, "boot_id"),
              "window_start_us": lookup(summary, "start_us"),
              "window_end_us": lookup(summary, "end_us")}
    places = {("capture", "raw_bytes"): ("raw", "size_bytes"),
              ("session", "bad_crc"): ("summary", "session_bad_crc"),
              ("session", "unparsed_bytes"): ("summary", "session_unparsed_bytes")}
    places |= {("window", name): ("summary", f"metrics.{name}") for name in WINDOW_COUNTS}
    last = len(lookup(summary, "snapshots") or ()) - 1
    for scope, part in (("window", "counters"), ("session", "session_deltas"),
                        ("boot", f"snapshots.{last}")):
        places |= {(scope, name): ("summary", f"{part}.{name}") for name in BOARD_COUNTS}
    return facts, places


FORMATS = {"day7": capture_format, "day8": capture_format, "day9": connection_format,
           "day10": experiment_format, "day11": experiment_format}


def check_counts(values):
    """Reject a source whose own numbers contradict each other. Skip what it does not state."""
    raw_bytes = values.get(("capture", "raw_bytes"))
    for scope, name in (("capture", "frames"), ("window", "delivered")):
        frames = values.get((scope, name))
        if frames is None:
            continue
        frames += values.get((scope, "duplicates")) or 0  # delivered leaves out repeats.
        if raw_bytes is not None and raw_bytes < FRAME_SIZE * frames:
            raise ValueError(f"{frames} frames do not fit in {raw_bytes} bytes")
        intervals = [values.get((scope, kind)) for kind in ("eligible", "excluded")]
        if None not in intervals and sum(intervals) != max(frames - 1, 0):
            raise ValueError(f"{intervals[0]} eligible and {intervals[1]} excluded intervals "
                             f"do not match {frames} frames")


def describe(run, documents):
    """Build the record of one run. Raise ValueError if its source cannot be used."""
    facts, places = FORMATS[run["run_key"].split("/")[0]](documents, run["run_key"])
    facts = dict.fromkeys(FACTS) | {"source_kind": "hardware"} | facts
    for name, value in facts.items():
        if value is not None and type(value) is not FACTS[name]:
            raise ValueError(f"{name} is {value!r}, expected {FACTS[name].__name__}")

    # The value always comes from the place it points to. A count that the
    # source left out stays None. Only the source itself can say 0.
    counts = {key: {"value": lookup(documents[role], pointer), "role": role, "pointer": pointer}
              for key, (role, pointer) in places.items()}
    values = {key: count["value"] for key, count in counts.items()}
    for (scope, name), value in values.items():
        if value is not None and (type(value) is not int or value < 0):
            raise ValueError(f"{scope} {name} is {value!r}, expected a count")
    check_counts(values)

    raw_bytes, size = values["capture", "raw_bytes"], run["files"]["raw"]["size_bytes"]
    if None not in (raw_bytes, size) and raw_bytes != size:
        raise ValueError(f"the summary counts {raw_bytes} bytes, but the raw file has {size}")
    frames = values.get(("capture", "frames"), values.get(("window", "delivered")))
    return {"run_key": run["run_key"], "source_group": run["source_group"], "split": run["split"],
            **facts, "capture_state": capture_state(raw_bytes, frames),
            "files": run["files"], "counts": counts}


def add_evidence(record, decoded):
    """Attach what decode.py found in the raw bytes. Refuse it if the source says otherwise."""
    if decoded is None:
        if record["capture_state"] != "empty":
            raise ValueError("evidence.json has nothing for this capture, run decode.py first")
        return record | {"sequence": [], "errors": []}
    if decoded["raw_sha256"] != record["files"]["raw"]["sha256"]:
        raise ValueError("evidence.json was decoded from a different raw file")
    if (sum(part["last_seq"] - part["first_seq"] + 1 for part in decoded["sequence"]),
            sum(part["size"] for part in decoded["errors"])) != (
            decoded["counts"]["frames"], decoded["counts"]["unparsed_bytes"]):
        raise ValueError("the parts in evidence.json do not add up to its counts")

    counts = dict(record["counts"])
    repeats = counts.get(("window", "duplicates"), {}).get("value") or 0
    for name, seen in visible_counts(record).items():
        stated, found = seen["value"], decoded["counts"].get(name)
        if name == "frames" and stated is not None:
            stated += repeats  # delivered leaves them out.
        if found is None or stated == found:
            continue
        if stated is not None:
            raise ValueError(f"the source states {stated} for {name}, but its bytes give {found}")
        if name != "frames":  # The source never made this check, but its bytes still show it.
            key = next((key for key in PLACES[name] if key in counts), ("capture", name))
            counts[key] = {"value": found, "role": "raw", "pointer": f"decoded.{name}"}

    boots = {part["boot_id"] for part in decoded["sequence"]}
    if record["boot_id"] is not None and boots - {record["boot_id"]}:
        raise ValueError("the source and its bytes name different board boots")
    if record["boot_id"] is None and len(boots) == 1:
        record = record | {"boot_id": boots.pop()}
    return record | {"counts": counts, "sequence": decoded["sequence"],
                     "errors": decoded["errors"]}


def read_object(path):
    """Return the JSON object in a file. Every problem names the file and its folder."""
    path = Path(path)
    name = f"{path.parent.name}/{path.name}"
    try:
        content = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ValueError(f"{name} does not exist") from None
    except ValueError as error:
        raise ValueError(f"{name} is not valid JSON: {error}") from None
    if not isinstance(content, dict):
        raise ValueError(f"{name} does not hold a JSON object")
    return content


def read_documents(root, run):
    """Load the JSON files of a run. Refuse any file that no longer matches the manifest."""
    documents = {"raw": run["files"]["raw"]}
    for role, file in run["files"].items():
        found = register_file(root, file["path"], file["sha256"])
        if role not in ("summary", "metadata"):
            continue
        if found["size_bytes"] is None:
            raise FileNotFoundError(file["path"])
        try:
            documents[role] = json.loads((Path(root) / file["path"]).read_text(encoding="utf-8"))
        except ValueError as error:
            raise ValueError(f"{file['path']}: {error}") from None
    return documents


def import_run(root, run, evidence=None):
    """Return the record of one run, or the reason why there is none. Never guess."""
    result = {"run_key": run["run_key"]}
    try:
        documents = read_documents(root, run)
    except FileNotFoundError as error:
        return result | {"outcome": "missing", "reason": f"{error} does not exist"}
    except ValueError as error:
        return result | {"outcome": "invalid", "reason": str(error)}
    try:
        record = describe(run, documents)
        if evidence is not None:
            record = add_evidence(record, evidence.get(run["run_key"]))
        return result | {"outcome": "imported", "record": record}
    except ValueError as error:
        path = run["files"]["summary"]["path"]
        return result | {"outcome": "invalid", "reason": f"{path}: {error}"}


def import_all(root=SAMPLES, manifest=MANIFEST, evidence=EVIDENCE):
    """Read every registered capture. Without evidence the records hold no sequence or errors."""
    decoded = None if evidence is None else read_object(evidence)
    return [import_run(root, run, decoded) for run in load_manifest(manifest)]
