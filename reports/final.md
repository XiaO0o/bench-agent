# Results of the final evaluation

Made by `python3 -B bench/final.py report` from the answers in
[results/final](../bench/results/final). Every number about these cases is counted from
[final.csv](final.csv), which has one row for each method and case. All times are in UTC.

These 8 cases were held out until everything below was frozen. The person who wrote the
rules and the new words for the model had not opened them. They were prepared by an AI assistant,
Claude, which also wrote the program around the rules and the definitions that the model gets. The
model under test is a Claude model too, so the cases may suit it.

![Right answers, queries and cost of each method](final.svg)

## What was fixed before

Frozen on 2026-12-27 03:22 UTC in [final.json](../bench/final.json), before any of these cases had an
answer. The run does not start if one of these files is different.

| What | Files |
| --- | --- |
| Cases and answer key | dataset.json `841bf7762fa7`, dataset.py `fe223da76e11` |
| Rules | rules.py `f7ebfc875b1f`, findings.py `194ccbbe5035` |
| How a case is run | agent.py `f130aaf2d0ca`, batch.py `e706997c40dd` |
| What the model gets | model.py `c00d011b569c`, live.py `23fa0f5b312a`, requirements-live.txt `ee9210a6a221` |
| Grading | answers.py `4bd61b352d52`, grade.py `98175a0c22c5` |
| Report | chart.py `7599ca88d1ce`, final.py `854efe330c52`, report.py `d833ff81c04b` |

Changed since then: rules.py changed, final.py changed, report.py changed.

Two things were corrected after the run. No answer and no score in this report changed.

- The first version of this report counted case R as made up. R is a part of a recording.
- The rules got case W wrong and were fixed later. The answers here are those of the frozen rules.
  The [tests](../tests/test_rules.py) use these cases to check the fixed rules, but the cases are
  not new any more. So the fixed rules have no score on new cases.

`git log --reverse reports/final.md` lists all versions of this report, the first one at the top.

A method gets at most 3 decisions for each case, and 60 seconds for each decision. Each
version of the model answers each case once. A case is only asked again if the run stopped before
any reply to it. All answers of the model together could cost at most 2.00 dollars.

## Score

A case is right if its findings and its evidence match the answer key and it names no cause.

| Method | Right | Wrong | Abstained | Failed | Not run |
| --- | --- | --- | --- | --- | --- |
| rules | 7/8 | 1 | 0 | 0 | 0 |
| claude-opus-5-6, summary version | 2/8 | 0 | 6 | 0 | 0 |
| claude-opus-5-6, tools version | 8/8 | 0 | 0 | 0 | 0 |
| claude-opus-5-6, reworded version | 8/8 | 0 | 0 | 0 | 0 |

Every method ran all 8 cases, so this compares them on the same ones.

Right on all of them: claude-opus-5-6, tools version; claude-opus-5-6, reworded version.
These cases cannot show which one is more accurate.

## Expected before, and on the development cases

The author of the rules wrote down the expected scores before the freeze. The rules and the new
words were made with the development cases in view, so only the scores here say something about
new ones.

| Method | Expected here | Right here | Right on the development cases |
| --- | --- | --- | --- |
| rules | 7/8 | 7/8 | 16/16 |
| claude-opus-5-6, summary version | 2/8 | 2/8 | 4/16 |
| claude-opus-5-6, tools version | 7/8 | 8/8 | 16/16 |
| claude-opus-5-6, reworded version | 7/8 | 8/8 | 16/16 |

## By kind of case

| Method | The counts are enough | Needs a query | Recorded | Made up |
| --- | --- | --- | --- | --- |
| rules | 2/2 | 5/6, 1 wrong | 4/4 | 3/4, 1 wrong |
| claude-opus-5-6, summary version | 2/2 | 0/6, 6 abstained | 2/4, 2 abstained | 0/4, 4 abstained |
| claude-opus-5-6, tools version | 2/2 | 6/6 | 4/4 | 4/4 |
| claude-opus-5-6, reworded version | 2/2 | 6/6 | 4/4 | 4/4 |

The summary version cannot be right on a case that needs a query. The best it can do there is
abstain.

## By check

| Method | Answers checked | Findings right | Evidence right | Named a cause |
| --- | --- | --- | --- | --- |
| rules | 8 | 7 | 7 | 0 |
| claude-opus-5-6, summary version | 2 | 2 | 2 | 0 |
| claude-opus-5-6, tools version | 8 | 8 | 8 | 0 |
| claude-opus-5-6, reworded version | 8 | 8 | 8 | 0 |

## What it took

| Method | Queries | Not needed | Requests | Dollars | Seconds per case, median | Longest | Answers from |
| --- | --- | --- | --- | --- | --- | --- | --- |
| rules | 8 | 0 | 0 | 0.0000 | under 0.1 | under 0.1 | 2026-12-27 |
| claude-opus-5-6, summary version | 0 | 0 | 8 | 0.0807 | 3.3 | 4.5 | 2026-12-27 |
| claude-opus-5-6, tools version | 8 | 0 | 16 | 0.1623 | 5.1 | 8.1 | 2026-12-27 |
| claude-opus-5-6, reworded version | 8 | 0 | 16 | 0.1586 | 2.5 | 6.5 | 2026-12-27 |

The time of the model includes the network. A query was not needed if the right answer cites
nothing that only this query shows. These were not needed:

None.

## What the new words did

The reworded version is the tools version with one addition: it is told when each query is worth
making. A case gets better or worse by the same rule as in the
[report on the development cases](development.md).

Both versions ran 8 of the 8 cases. Queries that were not needed: 0 with the first words, 0 with the new ones.

| With the new words | Number of cases | Cases |
| --- | --- | --- |
| Better | 0 | - |
| Same | 8 | Q, R, S, T, U, V, W, X |
| Worse | 0 | - |

## Every case

| Case | Source | Needs | Right findings | rules | claude-opus-5-6, summary version | claude-opus-5-6, tools version | claude-opus-5-6, reworded version |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Q | recorded, day8/normal-b | errors | cut_off | right | abstained | right | right |
| R | recorded, day8/stress-b, arrivals 1 to 12 | sequence | missing | right | abstained | right | right |
| S | recorded, day10/02-a-delayed | counts | clean | right | right | right | right |
| T | recorded, day10/08-b-normal | counts | clean | right | right | right | right |
| U | made up, U | sequence | late | right | abstained | right | right |
| V | made up, V | sequence | restarted, missing | right | abstained | right | right |
| W | made up, W | sequence + errors | damaged | wrong | abstained | right | right |
| X | made up, X | sequence + errors | repeated, stray_bytes | right | abstained | right | right |

## Wrong answers and failed runs

- Case W, rules, wrong: left out damaged: byte 336, byte 384, arrival 8; wrong missing: number 67, number 68. The right answer is damaged: byte 336, byte 384, arrival 8.

## Not tested

Every method ran every planned case.

## What this does not show

- These are few cases. A difference of one or two proves nothing.
- This is no blind test. The counts of the recorded cases were known before the split, because
  the sensor project had reported them.
- The made-up cases show how a method reads a pattern, not how often it happens on a real line.
- The model answers each case once. It could answer differently the next time.
- Once the rules or the words change because of these results, the cases only show whether
  something got worse. Then only new cases can say something about new recordings.

## How to trace a number

- `python3 -B bench/diagnose.py CASE` shows what the rules saw in a case, and which bytes of the
  recording show it. With `--policy reworded` it repeats the saved answer of the model.
- The folder [results/final](../bench/results/final) holds the answers of the rules, and each
  request to the model with its reply.
- The [review by hand](../docs/final-review.md) says how each case was checked against its
  evidence, and why the rules got W wrong.
- `git log --diff-filter=A -- final.json` names the commit that froze these files. They were in the
  main folder then.
