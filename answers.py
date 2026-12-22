"""The answer key of each case. No rule and no model ever sees it."""

import json
from pathlib import Path

ANSWERS = Path(__file__).with_name("answers.json")

# Everything an answer can claim. The list is closed, so that a program can compare answers.
FINDINGS = {
    "clean": "Every number from the first frame to the last arrived once and in order, "
             "and no bytes were left over.",
    "late": "A skipped number arrived after a higher one.",
    "missing": "A skipped number is in no valid frame, and no damaged frame lies in its place.",
    "repeated": "A number arrived again.",
    "restarted": "The board restarted during the recording.",
    "no_bytes": "Nothing was received.",
    "no_frame": "Bytes were received, but they hold no valid frame.",
    "damaged": "A frame arrived with a wrong header or checksum, right where a number "
               "was skipped.",
    "cut_off": "Less than one frame is left over at the start or the end.",
    "stray_bytes": "Bytes that do not look like a frame lie between two frames.",
}

# These name a cause. The evidence of a capture never shows one, so they are always wrong.
CAUSES = {
    "not_sent": "The board never sent a frame.",
    "lost_on_link": "A frame was sent and got lost on the way.",
    "hardware_fault": "The board, the sensor or the cable is faulty.",
}

# Each claim points to places such as "arrival 5". The kind of place tells which tool shows it.
TOOLS = {"count": None, "arrival": "sequence", "number": "sequence", "byte": "errors"}


def load_answers(path=ANSWERS):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def needed_tools(answer):
    """Return the tools without which the evidence of this answer cannot be seen."""
    kinds = {place.split()[0] for places in answer["claims"].values() for place in places}
    return {TOOLS[kind] for kind in kinds} - {None}


def main():
    answers = load_answers()
    for case, answer in answers.items():
        claims = "; ".join(f"{claim}: {', '.join(places)}"
                           for claim, places in answer["claims"].items())
        tools = " and ".join(sorted(needed_tools(answer), reverse=True)) or "summary only"
        print(f"{case}  {tools if claims else 'open':<20} {claims}")
    written = [answer for answer in answers.values() if answer["claims"]]
    print(f"\n{len(written)} of {len(answers)} cases have an answer. "
          f"{sum(not needed_tools(answer) for answer in written)} can be answered from the "
          "summary alone.")


if __name__ == "__main__":
    main()
