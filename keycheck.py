"""Check an answer against the evidence of its case. An answer key has to pass before it counts."""

import re
from collections import Counter, defaultdict

from findings import CAUSES, FINDINGS, TOOLS, is_list_of_places
from sensorbench.decoder import FRAME_SIZE

CLEAN = ["frames", "missing_seq", "excluded", "bad_crc", "unparsed_bytes"]
DAMAGE = ("bad_crc", "bad_header")  # The decoder saw the start of a frame and rejected it.

# One place is not enough for these. For a damaged frame, the bytes show the damage, and the
# order of arrival shows which number was skipped there.
TOGETHER = {"clean": [f"count {name}" for name in CLEAN],
            "no_frame": ["count raw_bytes", "count frames"],
            "damaged": ["byte", "arrival"]}


class Facts:
    """What the evidence of one case shows, place by place. Each number belongs to a boot."""

    def __init__(self, case):
        self.counts, self.errors = case["summary"], case["errors"]
        self.order = []  # Every arrival as (boot, number). Arrival n is the item at index n - 1.
        self.first = {}  # The first arrival of each number.
        self.skipped = {}  # The arrival that passed over each skipped number.
        self.shows = defaultdict(set)  # The findings that each arrival shows.
        highest = {}
        for part in case["sequence"]:
            for number in range(part["first"], part["last"] + 1):
                self.add(part["boot"], number, highest)

        lost = Counter(position for arrival, position in self.skipped.items()
                       if arrival not in self.first)
        damaged = Counter()  # One damaged frame can be split into several parts, so count bytes.
        for part in self.errors:
            if part["reason"] in DAMAGE:
                damaged[part["after"] + 1] += part["size"]
        for position in lost.keys() & damaged.keys():
            self.shows[position].add("damaged")
        self.unclear = [position for position in lost
                        if 0 < damaged[position] < lost[position] * FRAME_SIZE]

    def add(self, boot, number, highest):
        position = len(self.order) + 1
        if self.order and self.order[-1][0] != boot:
            self.shows[position].add("restarted")
        if (boot, number) in self.first:
            self.shows[position].add("repeated")
        elif (boot, number) in self.skipped:
            self.shows[position].add("late")
        for passed in range(highest.get(boot, number) + 1, number):
            self.skipped[boot, passed] = position
        highest[boot] = max(number, highest.get(boot, number))
        self.first.setdefault((boot, number), position)
        self.order.append((boot, number))

    def objection(self, claim, place):
        """Return why a place does not show what the claim says, or None if it does."""
        kind, _, value = str(place).partition(" ")
        if kind not in TOOLS or (kind == "count") == value.isdigit():
            return "is not a place such as 'arrival 5', 'number 44', 'byte 480' or 'count frames'"
        if kind == "count":
            return self.count_objection(claim, value)
        check = {"arrival": self.arrival_objection, "number": self.number_objection,
                 "byte": self.byte_objection}
        return check[kind](claim, int(value))

    def count_objection(self, claim, name):
        if name not in self.counts:
            return "is not one of the counts"
        value = self.counts[name]
        fits = {"clean": name in CLEAN and (value > 0) == (name == "frames"),
                "no_bytes": name == "raw_bytes" and value == 0,
                "no_frame": (name, value > 0) in (("raw_bytes", True), ("frames", False))}
        return None if fits.get(claim) else f"is {value}, which does not show this"

    def arrival_objection(self, claim, position):
        if not 1 <= position <= len(self.order):
            return f"does not exist, the recording has {len(self.order)} arrivals"
        if claim in self.shows.get(position, ()):
            return None
        return f"is number {self.order[position - 1][1]}, which does not show this"

    def number_objection(self, claim, number):
        if claim != "missing":
            return "can only show a missing number"
        boot = next((boot for boot, passed in self.skipped if passed == number), None)
        if boot is None:
            return "was not skipped"
        if (boot, number) in self.first:
            return f"did arrive, as arrival {self.first[boot, number]}"
        position = self.skipped[boot, number]
        if "damaged" in self.shows.get(position, ()):
            return f"has a damaged frame in its place, right before arrival {position}"
        return None

    def byte_objection(self, claim, offset):
        part = next((part for part in self.errors if part["offset"] == offset), None)
        if part is None:
            return "is not where a range of unreadable bytes starts"
        together = sum(near["size"] for near in self.errors if near["after"] == part["after"])
        at_an_end = part["after"] in (0, len(self.order)) and together < FRAME_SIZE
        fits = {"damaged": part["reason"] in DAMAGE and not at_an_end,
                "cut_off": at_an_end,
                "stray_bytes": part["reason"] == "no_header"
                and 0 < part["after"] < len(self.order)}
        return None if fits.get(claim) else f"has {part['size']} bytes, {part['reason']}"

    def unexplained(self, claims):
        """List what the evidence shows and no claim points to."""
        places = {str(place) for found in claims.values() if isinstance(found, list)
                  for place in found}
        left = [f"number {number}, skipped at arrival {position}"
                for (boot, number), position in self.skipped.items() if not places & {
                    f"number {number}", f"arrival {self.first.get((boot, number), position)}"}]
        left += [f"arrival {position}, number {self.order[position - 1][1]}"
                 for position, found in self.shows.items()
                 if found & {"repeated", "restarted"} and f"arrival {position}" not in places]
        if self.order:
            left += [f"byte {part['offset']}" for part in self.errors
                     if f"byte {part['offset']}" not in places]
        elif not {"no_bytes", "no_frame"} & set(claims):
            left.append("no valid frame arrived")
        return left or ([] if claims else ["nothing is wrong, and no claim says so"])


def problems(case, answer):
    """List everything that is wrong with an answer. An empty list means that it fits."""
    facts = Facts(case)
    claims = answer.get("claims") if isinstance(answer, dict) else None
    if not claims:
        return ["It has no claims yet."]
    if not isinstance(claims, dict):
        return ["Its claims do not have the form {finding: [places]}."]
    found = [f"Arrival {position} skipped more numbers than damaged frames lie there. "
             "Nobody can tell which number is missing." for position in facts.unclear]
    for claim, places in claims.items():
        if claim in CAUSES:
            found.append(f"{claim} names a cause, which no evidence here shows.")
        elif claim not in FINDINGS:
            found.append(f"{claim} is not one of {', '.join(FINDINGS)}.")
        elif not is_list_of_places(places):
            found.append(f"{claim} needs a list of places such as 'arrival 5', each of them once.")
        else:
            found += [f"{claim} cannot use {place}. It {reason}." for place in places
                      if (reason := facts.objection(claim, place))]
            needed = TOGETHER.get(claim, [])
            if any(not any(place.startswith(start) for place in places) for start in needed):
                found.append(f"{claim} needs {' and '.join(needed)}.")
    if "clean" in claims and len(claims) > 1:
        found.append("clean cannot stand next to another claim.")
    if left := facts.unexplained(claims):
        found.append(f"It leaves this out: {'; '.join(left)}.")
    trap = answer.get("trap")
    if not isinstance(trap, str) or not re.fullmatch(r"\S.{20,}\.", trap):
        found.append("It needs a full sentence in trap.")
    return found
