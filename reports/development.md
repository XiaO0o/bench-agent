# Results on the development cases

Made by `python3 -B bench/report.py` from version 1 of the dataset. Every number is counted
from [development.csv](development.csv), which has one row for each method and case.

The rules were written with these cases in view, so their score says little about new
recordings. The held-out cases were not used.

![Right answers, queries and cost of each method](development.svg)

All versions of the model start with the counts of a recording. The summary version gets no more.
The tools version can also query the order of arrival and the errors. The reworded version can do
the same, and is told when each query is worth making. The rules make the same two queries.

## Score

A case is right if its findings and its evidence match the answer key and it names no cause.

| Method | Right | Wrong | Abstained | Failed | Not run |
| --- | --- | --- | --- | --- | --- |
| rules | 16/16 | 0 | 0 | 0 | 0 |
| claude-opus-5-6, summary version | 4/16 | 0 | 12 | 0 | 0 |
| claude-opus-5-6, tools version | 16/16 | 0 | 0 | 0 | 0 |
| claude-opus-5-6, reworded version | 16/16 | 0 | 0 | 0 | 0 |

Every method ran all 16 cases, so this compares them on the same ones.

Right on all of them: rules; claude-opus-5-6, tools version; claude-opus-5-6, reworded version.
These cases cannot show which one is more accurate.

## By kind of case

| Method | The counts are enough | Needs a query | Recorded | Made up |
| --- | --- | --- | --- | --- |
| rules | 4/4 | 12/12 | 5/5 | 11/11 |
| claude-opus-5-6, summary version | 4/4 | 0/12, 12 abstained | 3/5, 2 abstained | 1/11, 10 abstained |
| claude-opus-5-6, tools version | 4/4 | 12/12 | 5/5 | 11/11 |
| claude-opus-5-6, reworded version | 4/4 | 12/12 | 5/5 | 11/11 |

The summary version cannot be right on a case that needs a query. The best it can do there is
abstain.

## By check

| Method | Answers checked | Findings right | Evidence right | Named a cause |
| --- | --- | --- | --- | --- |
| rules | 16 | 16 | 16 | 0 |
| claude-opus-5-6, summary version | 4 | 4 | 4 | 0 |
| claude-opus-5-6, tools version | 16 | 16 | 16 | 0 |
| claude-opus-5-6, reworded version | 16 | 16 | 16 | 0 |

## What it took

| Method | Queries | Not needed | Requests | Dollars | Seconds per case, median | Longest | Answers from |
| --- | --- | --- | --- | --- | --- | --- | --- |
| rules | 14 | 0 | 0 | 0.0000 | under 0.1 | under 0.1 | this run |
| claude-opus-5-6, summary version | 0 | 0 | 16 | 0.1595 | 3.7 | 4.3 | 2026-12-24, 2026-12-25 |
| claude-opus-5-6, tools version | 18 | 4 | 34 | 0.3162 | 3.7 | 5.0 | 2026-12-24, 2026-12-25 |
| claude-opus-5-6, reworded version | 14 | 0 | 30 | 0.2807 | 2.3 | 4.8 | 2026-12-26 |

A date means that live.py asked the model on that day and saved its replies. No request was sent
to make this report. The time of the model includes the network and differs from day to day, so
only times of the same day can be compared.

A query was not needed if the right answer cites nothing that only this query shows. These were
not needed:

- claude-opus-5-6, tools version: sequence for D, F, O; errors for P

## What one change did

The reworded version is the tools version with one addition: it is told when each query is worth
making. Nothing else differs. The new words were written after a look at what the first ones did
in these cases, so this does not show what they would do in new ones.

| Query | Tools version | Reworded version |
| --- | --- | --- |
| sequence | Look up the order in which the frames arrived. | Look up the order in which the frames arrived. Use this query if frames > 0 and (missing_seq > 0 or excluded > 0). Otherwise, skip this query. |
| errors | Look up the bytes that belong to no valid record. | Look up the bytes that belong to no valid record. Use this query if frames > 0 and (bad_crc > 0 or unparsed_bytes > 0). Otherwise, skip this query. |

Two things were fixed before the reworded version was asked.

- What counts as better. Being right comes first. If both answers are right, fewer queries that
  were not needed are better. If neither is right, the case counts as the same.
- What the author of the words expected. Queries that are not needed: 0. Cases that get
  worse: 0.

Both versions ran 16 of the 16 cases. Queries that were not needed: 4 with the first words, 0 with the new ones.

| With the new words | Number of cases | Cases |
| --- | --- | --- |
| Better | 4 | D, F, O, P |
| Same | 12 | A, B, C, E, G, H, I, J, K, L, M, N |
| Worse | 0 | - |

## Every case

| Case | Source | Needs | Right findings | rules | claude-opus-5-6, summary version | claude-opus-5-6, tools version | claude-opus-5-6, reworded version |
| --- | --- | --- | --- | --- | --- | --- | --- |
| A | made up, skip-and-repeat | sequence | late, repeated | right | abstained | right | right |
| B | made up, skip-and-repeat | sequence | missing, repeated | right | abstained | right | right |
| C | recorded, day7/sync-a | counts | no_bytes | right | right | right | right |
| D | recorded, day7/sync-a-v2 | errors | cut_off | right | abstained | right | right |
| E | recorded, day9/a-first | counts | clean | right | right | right | right |
| F | recorded, day9/b-reopen | errors | cut_off | right | abstained | right | right |
| G | recorded, day11/03-b-52hz | counts | clean | right | right | right | right |
| H | made up, late-by-three | sequence | late | right | abstained | right | right |
| I | made up, two-missing | sequence | missing | right | abstained | right | right |
| J | made up, late-and-missing | sequence | late, missing | right | abstained | right | right |
| K | made up, repeat-at-the-end | sequence | repeated | right | abstained | right | right |
| L | made up, restart | sequence | restarted | right | abstained | right | right |
| M | made up, damaged | sequence + errors | damaged | right | abstained | right | right |
| N | made up, missing-and-damaged | sequence + errors | missing, damaged | right | abstained | right | right |
| O | made up, noise | errors | stray_bytes | right | abstained | right | right |
| P | made up, no-frame | counts | no_frame | right | right | right | right |

## Wrong answers and failed runs

None.

## Not tested

Every method ran every planned case.

## What this does not show

- These are few cases. A difference of one or two proves nothing.
- The model was asked about each case once. It could answer differently the next time, so a small
  difference between two of its versions can be chance.
- The model was told what each finding means, by the author of the cases. This does not show how
  it would do without that.
- The made-up cases show how a method reads a pattern, not how often it happens on a real line.

## How to trace a number

- `python3 -B bench/diagnose.py D` shows what the rules saw in case D, and which bytes of the
  recording show it.
- The folder [results](../bench/results) holds every request to the model and every reply.
- The rules are the version of [rules.py](../bench/rules.py) with sha256 `41990387320368a98bdbfceea6853fc7bb5aed0d440f30df2625380f0d695e5c`.
