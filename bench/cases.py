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


def part_of(run, first, last):
    """Return the arrivals first to last of a run, as if nothing else had been recorded.

    The frames are rebuilt from their numbers. A policy sees numbers and places but no sensor
    values, so this shows it the same as the original bytes would.
    """
    if any(first - 1 <= part["after"] <= last for part in run["errors"]):
        raise ValueError(f"{run['run_key']} has leftover bytes there, which cannot be rebuilt")
    arrivals = [(part["boot_id"], number) for part in run["sequence"]
                for number in range(part["first_seq"], part["last_seq"] + 1)]
    return as_run(b"".join(frame(seq, boot) for boot, seq in arrivals[first - 1:last]))


def visible(run):
    """Return the question, the counts and the evidence of one run, without its origin."""
    return {"question": QUESTION,
            "summary": {name: entry["value"] for name, entry in visible_counts(run).items()},
            "sequence": sequence(run), "errors": errors(run)}


def build_cases(recorded=None, made_up=None, split="development", results=None):
    """Return what a policy may see of each case, and separately where each case comes from.

    A recorded case names a run, or a run with its first and last arrival to keep.
    """
    recorded = RECORDED if recorded is None else recorded
    made_up = MADE_UP if made_up is None else made_up
    results = {result["run_key"]: result for result in results or import_all()}
    seen, origins = {}, {}
    for case, source in recorded.items():
        run_key, *part = [source] if isinstance(source, str) else source
        result = results.get(run_key, {"outcome": "not registered",
                                       "reason": "manifest.csv does not list it"})
        if result["outcome"] != "imported":
            raise ValueError(f"case {case} needs {run_key}, which is {result['outcome']}: "
                             f"{result['reason']}")
        run = result["record"]
        if run["split"] != split:
            raise ValueError(f"case {case} is for {split}, but {run_key} is {run['split']}")
        seen[case] = visible(part_of(run, *part) if part else run)
        origins[case] = {
            "kind": "derived" if part else run["source_kind"], "group": run["source_group"],
            "source": f"{run_key}, arrivals {part[0]} to {part[1]}" if part else run_key}
    for case, (template, raw) in made_up.items():
        seen[case] = visible(as_run(raw))
        origins[case] = {"kind": "synthetic", "group": f"synthetic/{template}", "source": template}
    return dict(sorted(seen.items())), dict(sorted(origins.items()))


def count_sources(origins):
    """Count cases and independent sources separately. Several cases may share one source."""
    made_up = [origin["group"] for origin in origins if origin["kind"] == "synthetic"]
    recorded = [origin["group"] for origin in origins if origin["kind"] != "synthetic"]
    return (f"{len(recorded)} recorded in {len(set(recorded))} board boots, "
            f"{len(made_up)} made up from {len(set(made_up))} templates")


def to_json(seen):
    """Give each field its own line, so that a person can check what a policy sees."""
    return "{\n" + ",\n".join(
        f"{json.dumps(case)}: {{\n" + ",\n".join(
            f"  {json.dumps(name)}: {json.dumps(value)}" for name, value in fields.items()) + "\n}"
        for case, fields in seen.items()) + "\n}\n"


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--held-out", action="store_true", help="build the final evaluation cases")
    cli.add_argument("--output", type=Path, help="file to write")
    args = cli.parse_args(argv)
    if args.held_out:
        import held_out  # Only on request, so that nothing else depends on that folder.
        sources, default = (held_out.RECORDED, held_out.MADE_UP, "held_out"), held_out.CASES
    else:
        sources, default = (), CASES
    output = args.output or default
    try:
        seen, origins = build_cases(*sources)
    except ValueError as error:
        print(f"No file was written: {error}")
        return 1
    for case, origin in origins.items():
        print(f"{case}  {origin['kind']:<10} {origin['group']:<30} {origin['source']}")
    print(f"\n{len(seen)} cases: {count_sources(origins.values())}")
    text = to_json(seen)
    if output.exists() and output.read_text(encoding="utf-8") != text:
        print(f"Conflict: {output.name} holds different cases. It was left unchanged.")
        return 1
    output.write_text(text, encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
