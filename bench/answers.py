"""The answer key of each case. No rule and no model ever sees it."""

import json
from pathlib import Path

from findings import TOOLS

ANSWERS = Path(__file__).with_name("answers.json")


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
