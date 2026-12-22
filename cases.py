"""Build the diagnosis cases. cases.json holds what a rule or a model may see, and nothing else."""

import argparse
import json
from pathlib import Path

from decode import decode
from evidence import QUESTION, errors, sequence, visible_counts
from importer import import_all
from synthetic import damaged, frame, stream

CASES = Path(__file__).with_name("cases.json")

# Captures from the board. Each one comes from a different board boot.
RECORDED = {"C": "day7/sync-a", "D": "day7/sync-a-v2", "E": "day9/a-first",
            "F": "day9/b-reopen", "G": "day11/03-b-52hz"}

# Streams made up here, because no development capture shows these faults. Each has the name
# of its template. A has the same numbers as the Day 6 test stream of SensorBench. B is A with
# one number changed.
MADE_UP = {
    "A": ("skip-and-repeat", stream([42, 43, 45, 45, 44, 46, 47])),
    "B": ("skip-and-repeat", stream([42, 43, 45, 45, 43, 46, 47])),
    "H": ("late-by-three", stream([200, 201, 203, 204, 205, 202, 206])),
    "I": ("two-missing", stream([*range(300, 305), *range(307, 312)])),
    "J": ("late-and-missing", stream([610, 611, 615, 616, 613, 617, 618])),
    "K": ("repeat-at-the-end", stream([*range(10, 17), 16])),
    "L": ("restart", stream(range(118, 122)) + b"".join(frame(seq, boot=8) for seq in range(4))),
    "M": ("damaged", stream(range(40, 50)) + damaged(50) + stream(range(51, 60))),
    "N": ("missing-and-damaged", stream([*range(500, 505), *range(506, 510)]) + damaged(510)
          + stream(range(511, 515))),
    "O": ("noise", stream(range(800, 805)) + bytes(range(16, 36)) + stream(range(805, 812))),
    "P": ("no-frame", bytes((37 * place + 11) % 256 for place in range(480))),
}


def as_run(raw):
    """Decode a made-up stream into the form of a stored run."""
    found = decode(raw)
    return found | {"counts": {
        ("capture", name): {"value": value, "role": "raw", "pointer": f"decoded.{name}"}
        for name, value in ({"raw_bytes": len(raw)} | found["counts"]).items()}}


def visible(run):
    """Return the question, the counts and the evidence of one run, without its origin."""
    return {"question": QUESTION,
            "summary": {name: entry["value"] for name, entry in visible_counts(run).items()},
            "sequence": sequence(run), "errors": errors(run)}


def build_cases():
    """Return what a policy may see of each case, and separately where each case comes from."""
    results = {result["run_key"]: result for result in import_all()}
    seen, origins = {}, {}
    for case, run_key in RECORDED.items():
        result = results[run_key]
        if result["outcome"] != "imported":
            raise ValueError(f"case {case} needs {run_key}, which is {result['outcome']}: "
                             f"{result['reason']}")
        run = result["record"]
        if run["split"] != "development":
            raise ValueError(f"case {case} uses {run_key}, which is held out")
        seen[case] = visible(run)
        origins[case] = {"kind": run["source_kind"], "group": run["source_group"],
                         "source": run_key}
    for case, (template, raw) in MADE_UP.items():
        seen[case] = visible(as_run(raw))
        origins[case] = {"kind": "synthetic", "group": f"synthetic/{template}", "source": template}
    return dict(sorted(seen.items())), dict(sorted(origins.items()))


def to_json(seen):
    """Give each field its own line, so that a person can check what a policy sees."""
    return "{\n" + ",\n".join(
        f"{json.dumps(case)}: {{\n" + ",\n".join(
            f"  {json.dumps(name)}: {json.dumps(value)}" for name, value in fields.items()) + "\n}"
        for case, fields in seen.items()) + "\n}\n"


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--output", type=Path, default=CASES, help="file to write")
    args = cli.parse_args(argv)
    try:
        seen, origins = build_cases()
    except ValueError as error:
        print(f"No file was written: {error}")
        return 1
    for case, origin in origins.items():
        print(f"{case}  {origin['kind']:<10} {origin['group']:<30} {origin['source']}")
    groups = {kind: [origin["group"] for origin in origins.values()
                     if (origin["kind"] == "hardware") == (kind == "recorded")]
              for kind in ("recorded", "made up")}
    print(f"\n{len(seen)} cases: {len(groups['recorded'])} recorded in "
          f"{len(set(groups['recorded']))} board boots, {len(groups['made up'])} made up from "
          f"{len(set(groups['made up']))} templates")
    text = to_json(seen)
    if args.output.exists() and args.output.read_text(encoding="utf-8") != text:
        print(f"Conflict: {args.output.name} holds different cases. It was left unchanged.")
        return 1
    args.output.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
