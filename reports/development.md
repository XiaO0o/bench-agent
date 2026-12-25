# Results on the development cases

Made by `python3 -B report.py` from version 1 of the dataset. Every number is counted from
[development.csv](development.csv), which has one row for each method and case.

The rules were written with these cases in view, so their score says little about new
recordings. The held-out cases were not used.

## Score

A case is right if its findings and its evidence match the answer key and it names no cause.

| Method | Right | Wrong | Abstained | Failed | Not run |
| --- | --- | --- | --- | --- | --- |
| rules | 16/16 | 0 | 0 | 0 | 0 |
| claude-opus-5-6, summary version | 4/16 | 0 | 12 | 0 | 0 |
| claude-opus-5-6, tools version | 16/16 | 0 | 0 | 0 | 0 |

Every method ran all 16 cases, so this compares them on the same ones.

Right on all of them: rules and claude-opus-5-6, tools version.
These cases cannot show which one is more accurate.

## By kind of case

| Method | The counts are enough | Needs a query | Recorded | Made up |
| --- | --- | --- | --- | --- |
| rules | 4/4 | 12/12 | 5/5 | 11/11 |
| claude-opus-5-6, summary version | 4/4 | 0/12, 12 abstained | 3/5, 2 abstained | 1/11, 10 abstained |
| claude-opus-5-6, tools version | 4/4 | 12/12 | 5/5 | 11/11 |

The summary version cannot be right on a case that needs a query. The best it can do there is
abstain.

## By check

| Method | Answers checked | Findings right | Evidence right | Named a cause |
| --- | --- | --- | --- | --- |
| rules | 16 | 16 | 16 | 0 |
| claude-opus-5-6, summary version | 4 | 4 | 4 | 0 |
| claude-opus-5-6, tools version | 16 | 16 | 16 | 0 |

## What it took

| Method | Queries | Not needed | Requests | Dollars | Seconds per case, median | Longest | Answers from |
| --- | --- | --- | --- | --- | --- | --- | --- |
| rules | 14 | 0 | 0 | 0.0000 | under 0.1 | under 0.1 | this run |
| claude-opus-5-6, summary version | 0 | 0 | 16 | 0.1595 | 3.7 | 4.3 | 2026-12-24, 2026-12-25 |
| claude-opus-5-6, tools version | 18 | 4 | 34 | 0.3162 | 3.7 | 5.0 | 2026-12-24, 2026-12-25 |

A date means that live.py asked the model on that day and saved its replies. No request was sent
to make this report. The time of the model includes the network.

A query was not needed if the right answer cites nothing that only this query shows. These were
not needed:

- claude-opus-5-6, tools version: sequence for D, F, O; errors for P

## Every case

| Case | Source | Needs | Right findings | rules | claude-opus-5-6, summary version | claude-opus-5-6, tools version |
| --- | --- | --- | --- | --- | --- | --- |
| A | made up, skip-and-repeat | sequence | late, repeated | right | abstained | right |
| B | made up, skip-and-repeat | sequence | missing, repeated | right | abstained | right |
| C | recorded, day7/sync-a | counts | no_bytes | right | right | right |
| D | recorded, day7/sync-a-v2 | errors | cut_off | right | abstained | right |
| E | recorded, day9/a-first | counts | clean | right | right | right |
| F | recorded, day9/b-reopen | errors | cut_off | right | abstained | right |
| G | recorded, day11/03-b-52hz | counts | clean | right | right | right |
| H | made up, late-by-three | sequence | late | right | abstained | right |
| I | made up, two-missing | sequence | missing | right | abstained | right |
| J | made up, late-and-missing | sequence | late, missing | right | abstained | right |
| K | made up, repeat-at-the-end | sequence | repeated | right | abstained | right |
| L | made up, restart | sequence | restarted | right | abstained | right |
| M | made up, damaged | sequence + errors | damaged | right | abstained | right |
| N | made up, missing-and-damaged | sequence + errors | missing, damaged | right | abstained | right |
| O | made up, noise | errors | stray_bytes | right | abstained | right |
| P | made up, no-frame | counts | no_frame | right | right | right |

## Wrong answers and failed runs

None.

## Not tested

Every method ran every planned case.

## What this does not show

- These are few cases. A difference of one or two proves nothing.
- The model was asked about each case once. It could answer differently the next time.
- The model was told what each finding means, by the author of the cases. This does not show how
  it would do without that.
- The made-up cases show how a method reads a pattern, not how often it happens on a real line.

## How to trace a number

- `python3 -B diagnose.py D` shows what the rules saw in case D, and which bytes of the recording
  show it.
- The folder [results](../results) holds every request to the model and every reply.
- The rules are the version of [rules.py](../rules.py) with sha256 `f7ebfc875b1f0b1948672a27b40dc6e737d91da6a1b145c2697fe9d1b7fa25ae`.
