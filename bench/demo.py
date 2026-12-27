"""Rebuild everything with one command: database, answers, scores, reports and pictures.

It needs no board, no network and no key. What the model once said is read from saved runs. So
are the first answers of the rules to the cases of the final evaluation.
"""

import io
from contextlib import redirect_stdout
from functools import partial
from pathlib import Path

import batch
import database
import dataset
import diagnose
import final
import grade
import report

OUT = Path(__file__).parents[1] / "out"
REPORT_FILES = ("development.csv", "development.md", "development.svg",
                "final.csv", "final.md", "final.svg")
MADE = ("bench.db", "rules.json", *REPORT_FILES, "log.txt")


def run_steps(steps):
    """Run the steps in order, and stop at the first one that fails.

    steps    a list of (name, run). run() returns 0 if the step worked. If it returns anything
             else, or raises an exception, SystemExit included, the step failed.
    returns  a list of (name, result) for every step: "ok", "failed" or "not run"
    """
    results = []
    failed = False
    for name, run in steps:
        if failed:
            results.append((name, "not run"))
            continue
        try:
            failed = run() != 0
        except (Exception, SystemExit):
            failed = True
        results.append((name, "failed" if failed else "ok"))
    return results


def compare_with_stored():
    """Check that the new tables, reports and pictures are the same as the stored ones."""
    changed = [name for name in REPORT_FILES if (OUT / name).read_text(encoding="utf-8")
               != (report.REPORTS / name).read_text(encoding="utf-8")]
    print(f"Not the same as in {report.REPORTS.name}: {', '.join(changed)}" if changed
          else f"All {len(REPORT_FILES)} files are the same as in {report.REPORTS.name}.")
    return 1 if changed else 0


def plan():
    """List the steps: a name, the program, and words from the line that sums up its result."""
    db, answers = str(OUT / "bench.db"), str(OUT / "rules.json")
    return [("database", partial(database.main, ["--db", db, "import"]), "rows:"),
            ("cases", partial(dataset.main, []), "The files are"),
            ("record D", partial(diagnose.main, ["D", "--db", db]), "Place"),
            ("rules", partial(batch.main, ["--save", answers]), "agree with the key"),
            ("scores", partial(grade.main, [answers]), "cases are right"),
            ("report", partial(report.main, ["--folder", str(OUT)]), "Written in"),
            ("final", partial(final.main, ["report", "--folder", str(OUT)]), "Written in"),
            ("compare", compare_with_stored, "the same")]


def listen(run, heard):
    """Run a program, and keep what it prints instead of showing it."""
    output = io.StringIO()
    try:
        with redirect_stdout(output):
            return run()
    except (Exception, SystemExit) as error:
        print(f"{type(error).__name__}: {error}", file=output)
        raise
    finally:
        heard.append(output.getvalue())


def sum_up(output, sign):
    """Return the first line that has the sign: the one that says what the step achieved."""
    lines = [" ".join(line.split()) for line in output.splitlines()]
    return next((line for line in lines if sign in line), "")


def main():
    try:
        OUT.mkdir(exist_ok=True)
        for name in MADE:  # Nothing of an earlier run may be left over.
            (OUT / name).unlink(missing_ok=True)
    except OSError as error:
        print(f"Nothing was run: {error}")
        return 1
    steps, heard = plan(), {name: [] for name, _, _ in plan()}
    results = run_steps([(name, partial(listen, run, heard[name])) for name, run, _ in steps])
    log, reasons = [], []
    for (name, result), (_, _, sign) in zip(results, steps):
        output = "".join(heard[name])
        print(f"{result:<8} {name:<9} {sum_up(output, sign) if result == 'ok' else ''}".rstrip())
        log.append(f"===== {name}: {result} =====\n{output}")
        if result == "failed":
            reasons.append(f"\nWhat {name} printed before it failed:\n{output or 'nothing'}")
    (OUT / "log.txt").write_text("\n".join(log), encoding="utf-8", newline="\n")
    if [result for _, result in results] != ["ok"] * len(steps):
        print(*reasons, f"Not everything worked. The log is {OUT.name}/log.txt", sep="\n")
        return 1
    scores = [line for line in "".join(heard.get("final", [])).splitlines() if " right " in line]
    if scores:
        print("\nThe final evaluation on new cases, from the answers that were saved then:",
              *scores, sep="\n  ")
    print(f"\nEverything is in {OUT.name}, and all that the steps printed is in {OUT.name}/log.txt"
          f"\nTo see what an answer rests on: "
          f"python3 -B bench/diagnose.py D --db {OUT.name}/bench.db")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
