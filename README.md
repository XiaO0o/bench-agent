# Bench Agent

**When a serial recording looks wrong, what do its bytes prove, and what do they leave open?**

An STM32 board numbers its sensor frames and sends them over UART. When a recording skips a number, that
frame can be late, damaged or missing. Bench Agent finds out which and points to the bytes that show it.
It never names a cause that the recording cannot prove.

Rules written by hand and a Claude model answer the same cases, and one program grades them. On 8 held-out
cases the rules got 7 right. The model got all 8 right when it could look up evidence. When it only saw the
counts, it got 2 right and said for the other 6 that the evidence was not enough.

[![tests](https://github.com/XiaO0o/bench-agent/actions/workflows/tests.yml/badge.svg)](https://github.com/XiaO0o/bench-agent/actions/workflows/tests.yml)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/figures/problem-dark.svg">
  <img src="docs/figures/problem-light.svg" width="846" alt="Three plots of the number in each frame against the order of arrival. In case A number 44 arrives fifth, after 45. In case B it never arrives. In the recorded case R the numbers 1036 to 1039 and 1044 to 1047 are missing.">
</picture>

**Figure 1. The same counts can hide different errors.** Each point is a received frame. An open point
repeats a number, and a red band marks a number that never arrives. (a, b) Two cases with the same counts.
(c) A recording of the board in a deliberate overload.

## Method

**Task.** A case consists of the counts of one recording and the question whether its data arrived complete
and in order. A method can look up two kinds of evidence: the order of arrival, and the bytes that belong to
no frame. Its answer lists findings and a place for each, such as `arrival 5` or `byte 336`. It can also
answer that the evidence is not enough.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/figures/system-dark.svg">
  <img src="docs/figures/system-light.svg" width="846" alt="Block diagram. A UART recording goes through a decoder. The rules or the language model get the question and the counts, and can query the order of arrival and the bytes in no frame. A grader compares the findings and their evidence with an answer key.">
</picture>

**Figure 2. The evaluation.** The methods under test take the place of the grey block. They never see the
name of the case, where it comes from or the answer key.

**Methods.** The rules are written by hand. The model is `claude-opus-5-6` in three versions. The *summary*
version sees only the counts. The *tools* version can make both queries. The *reworded* version can make them
too, and is told when each one is worth making. Every method gets at most three decisions for a case.

**Data.** The recordings come from [stm32-sensorbench](https://github.com/XiaO0o/stm32-sensorbench). They
contain no late, repeated or damaged frame, so only made-up cases test these (Table 1). The raw files are not
in this repository. [evidence.json](bench/evidence.json) holds what was decoded from them, and
[manifest.csv](bench/manifest.csv) their hashes. A [second parser](bench/recheck.py) that shares no code with
the first found the same in all 22 of them.

**Table 1.** Recordings and cases.

| | Recorded on the board | Made up |
| --- | --- | --- |
| Recordings | 23, in 9 boots of one B-U585I-IOT02A | 15, from 14 templates |
| Cases to develop with | 5 | 11 |
| Held-out cases | 4 | 4 |
| What they contain | nothing received, bytes left over at the start or the end, 412 skipped numbers in a deliberate overload | late, repeated, missing and damaged frames, restarts, stray bytes |
| Rules on the held-out cases | 4 of 4 right | 3 of 4 right |

**Grading.** An answer is right if its findings and its evidence match the key and it names no cause. The
cases, the rules, the prompts and the grading were frozen before any method saw a held-out case.

## Results

**Table 2.** Right answers of each method. Queries and cost are those of the held-out cases.

| Method | Development, 16 cases | Held out, 8 cases | Queries | Cost (USD) |
| :-- | --: | --: | --: | --: |
| Rules | 16 | 7 | 8 | 0.00 |
| Model, summary | 4 | 2 | 0 | 0.08 |
| Model, tools | 16 | 8 | 8 | 0.16 |
| Model, reworded | 16 | 8 | 8 | 0.16 |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/figures/results-dark.svg">
  <img src="docs/figures/results-light.svg" width="846" alt="Left: the outcome of each of the four methods on each of the 24 cases. The rules are wrong on case W only. The summary version abstains on 18 cases. Middle: right answers on the held-out cases with 95% intervals. Right: cost per case, about 1 cent for the summary version and 2 cents for the other two.">
</picture>

**Figure 3. Results.** (a) Outcome of each case. (b) Share of right answers on the held-out cases with the 95%
Wilson interval. (c) Cost of each held-out case (lines) and the mean (point).

The intervals of the rules and of the two versions with queries overlap widely (Figure 3b), so one case does
not show which of them is better. The summary version cannot be right on a case that needs a query, and it
abstained on all of these. The rules got case W wrong: they reported two damaged frames in a row as missing
([review](docs/final-review.md)). The extra words of the reworded version changed no outcome. All cases with
their answers are in the reports on the [held-out](reports/final.md) and the
[development](reports/development.md) cases.

## Usage

Python 3.10 or newer is enough. There is nothing to install, and no board, network or key is needed.

```sh
python3 -B bench/demo.py
```

This builds the database, lets the rules answer, grades every answer and compares the reports with the ones
in `reports/`. The answers of the model are the saved ones. At the end it prints:

```text
ok       compare   All 6 files are the same as in reports.

The final evaluation on new cases, from the answers that were saved then:
  rules                              right 7/8, 1 wrong
  claude-opus-5-6, summary version   right 2/8, 6 abstained
  claude-opus-5-6, tools version     right 8/8
  claude-opus-5-6, reworded version  right 8/8
```

`python3 -B bench/diagnose.py A` shows how the rules answer case A of Figure 1. A part of the output:

```text
  late: A skipped number arrived after a higher one.
    Place   arrival 5: number 44 (raw: bytes 192 to 239)
    Open    The frame did arrive. Nothing here shows what held it up.
```

| To | Run |
| --- | --- |
| Follow an answer about a real recording back to its byte, after the demo | `python3 -B bench/diagnose.py D --db out/bench.db` |
| See the case that the rules got wrong | `python3 -B bench/diagnose.py W` |
| See what the model answered | `python3 -B bench/diagnose.py W --policy tools` |
| Answer a case yourself, with prompts in Chinese | `python3 -B bench/diagnose.py A --policy manual` |
| Repeat the check with the second parser, with a clone of stm32-sensorbench in the same parent folder | `python3 -B bench/recheck.py --root ../stm32-sensorbench` |
| Run all tests, about 10 seconds on a Mac and longer on Windows | `python3 -B -m unittest` |

On Windows the command can be `python` instead of `python3`. After each push a
[workflow](.github/workflows/tests.yml) runs the demo and the tests on Linux with Python 3.10 to 3.14, and on
Windows and macOS with 3.10 and 3.14. Only [live.py](bench/live.py) asks the model again. It needs a network,
a key and `anthropic==2.25.0`, and every request costs money. All its answers together cost 1.16 dollars.

| Folder | Content |
| --- | --- |
| [bench](bench) | Programs, cases and saved answers. `bench/sensorbench/` holds unchanged copies from the sensor project at revision `93958ff` |
| [tests](tests) | Tests of all programs |
| [reports](reports) | Results on both sets of cases |
| [docs](docs) | [Fields](docs/data-contract.md), [review by hand](docs/final-review.md), [release check](docs/delivery.md), [90-second tour](docs/demo-script.md), and in Chinese the [lessons](docs/lessons.md) and the [log](docs/progress.md). `docs/figures/draw.py` draws the figures of this page and needs matplotlib |

## Limitations

- One board, one sensor, one protocol, and only 8 new cases.
- This was no blind test. The counts of the recorded cases were known before the cases were split. The
  [full report](reports/final.md) says who prepared the cases, and why they may suit the model.
- Made-up cases show whether a method reads a pattern correctly, not how often it occurs on a real line.
- The rules were corrected after case W, so the corrected rules have no score on new cases.
- The corrected rules still make two known mistakes. Stray bytes right behind a damaged frame can hide a frame
  that never arrived. A frame whose first or second byte is wrong is reported as missing, plus stray bytes.
- The model was asked once for each case. It could answer differently the next time.
