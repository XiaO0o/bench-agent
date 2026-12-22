"""Cases for the final evaluation. Do not open this folder while writing or tuning a policy."""

from pathlib import Path

from synthetic import damaged, frame, stream

CASES = Path(__file__).with_name("cases.json")
ANSWERS = Path(__file__).with_name("answers.json")

# One case from each board boot that is held out. R keeps the first 12 frames of its run.
RECORDED = {"Q": "day8/normal-b", "R": ("day8/stress-b", 1, 12),
            "S": "day10/02-a-delayed", "T": "day10/08-b-normal"}

# Each stream has a template of its own. The template is named after the case, so that the
# list of cases does not tell what is wrong with it.
MADE_UP = {
    "U": ("U", stream([*range(900, 904), 907, 908, *range(904, 907), *range(909, 912)])),
    "V": ("V", stream(range(31, 37)) + b"".join(frame(seq, boot=8) for seq in (0, 1, 2, 5, 6, 7))),
    "W": ("W", stream(range(60, 67)) + damaged(67, byte=4) + damaged(68) + stream(range(69, 76))),
    "X": ("X", stream([*range(20, 26), *range(23, 26)]) + bytes(range(64, 76))
          + stream(range(26, 29))),
}
