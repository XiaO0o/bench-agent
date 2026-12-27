# Bench Agent

Finds out what went wrong in a serial recording, and shows the bytes that prove it.

An STM32 board numbers its sensor frames and sends them over UART. When a recording skips a number, that
frame can be late, damaged or missing. Bench Agent tells which of these it is, points to the place in the
recording, and says what the recording cannot show.

[![tests](https://github.com/XiaO0o/bench-agent/actions/workflows/tests.yml/badge.svg)](https://github.com/XiaO0o/bench-agent/actions/workflows/tests.yml)
[![Python 3.10 or newer](https://img.shields.io/badge/python-3.10%2B-4a6785)](#quick-start)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/figures/problem-dark.svg">
    <img src="docs/figures/problem-light.svg" width="846" alt="Three plots of the number in each frame against the order of arrival. In case A number 44 arrives fifth, after 45. In case B it never arrives. In the recorded case R the numbers 1036 to 1039 and 1044 to 1047 are missing.">
  </picture>
  <br>
  <em>A and B have the same counts, but in A the skipped frame is only late. R is a recording of an overloaded board.</em>
</p>

[Quick start](#quick-start) | [Example](#example) | [How it works](#how-it-works) | [Results](#results) |
[More commands](#more-commands) | [Limitations](#limitations)

## Features

- Tells late, repeated, missing and damaged frames, restarts and stray bytes apart.
- Points to the evidence of every finding, down to the byte in the recording.
- Never guesses a cause. It says what stays open and what you would need to settle it.
- Can answer with rules written by hand or with a Claude model that looks up the evidence itself.
- Grades both on the same 24 cases, so you can compare them.
- Runs offline with plain Python. The answers of the model are saved in the repository.

## Quick start

You need Python 3.10 or newer, and nothing else.

```sh
git clone https://github.com/XiaO0o/bench-agent.git
cd bench-agent
python3 -B bench/demo.py
```

The demo builds a database, lets the rules answer every case, grades all answers and compares the reports
with the ones in `reports/`. It ends with:

```text
ok       compare   All 6 files are the same as in reports.

The final evaluation on new cases, from the answers that were saved then:
  rules                              right 7/8, 1 wrong
  claude-opus-5-6, summary version   right 2/8, 6 abstained
  claude-opus-5-6, tools version     right 8/8
  claude-opus-5-6, reworded version  right 8/8
```

On Windows the command can be `python` instead of `python3`.

## Example

Ask what happened in case A of the picture above:

```sh
python3 -B bench/diagnose.py A
```

It prints the counts, the evidence that was looked up, and the findings:

```text
  late: A skipped number arrived after a higher one.
    Place   arrival 5: number 44 (raw: bytes 192 to 239)
    Open    The frame did arrive. Nothing here shows what held it up.
    Needed  The time at which each frame left the board, next to the time at which it
            arrived.
  repeated: The same frame arrived again.
    Place   arrival 4: number 45 (raw: bytes 144 to 191)
    Open    Nothing here shows whether the board sent it twice.
    Needed  The board's own count of the frames it sent.
```

## How it works

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/figures/system-dark.svg">
    <img src="docs/figures/system-light.svg" width="846" alt="Block diagram. A UART recording goes through a decoder. The rules or the language model get the question and the counts, and can query the order of arrival and the bytes in no frame. A grader compares the findings and their evidence with an answer key.">
  </picture>
</p>

1. The decoder splits a recording into frames and errors and counts them.
2. The rules or the model get the counts and one question: did the data arrive complete and in order?
3. They can look up two things: the order of arrival, and the bytes that belong to no frame.
4. They answer with findings and a place for each, such as `arrival 5` or `byte 336`. They can also say that
   the evidence is not enough.
5. The grader compares the findings and their evidence with a key. An answer that names a cause is wrong.

The model is `claude-opus-5-6` in three versions. *Summary* sees only the counts. *Tools* can look things up.
*Reworded* can too, and is told when each lookup is worth making.

## Results

There are 16 cases to develop with and 8 that were held out. The rules, the prompts and the grading were
frozen before any method saw a held-out case.

| Method | Development, 16 cases | Held out, 8 cases | Queries | Cost (USD) |
| :-- | --: | --: | --: | --: |
| Rules | 16 | 7 | 8 | 0.00 |
| Model, summary | 4 | 2 | 0 | 0.08 |
| Model, tools | 16 | 8 | 8 | 0.16 |
| Model, reworded | 16 | 8 | 8 | 0.16 |

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/figures/results-dark.svg">
    <img src="docs/figures/results-light.svg" width="846" alt="Left: the outcome of each of the four methods on each of the 24 cases. The rules are wrong on case W only. The summary version abstains on 18 cases. Middle: right answers on the held-out cases with 95% intervals. Right: cost per case, about 1 cent for the summary version and 2 cents for the other two.">
  </picture>
  <br>
  <em>Every answer of every method, the share of right answers with its 95% interval, and the cost of each case.</em>
</p>

- With the counts alone, the model did not guess. For 18 of the 24 cases it said that the evidence is not
  enough.
- The rules got one case wrong. They reported two damaged frames in a row as missing
  ([review](docs/final-review.md)).
- One case is not enough to say that the model is better than the rules. The intervals overlap widely.

All cases and answers are in the reports on the [held-out](reports/final.md) and the
[development](reports/development.md) cases.

<details>
<summary>Where the cases come from</summary>

The recordings are from [stm32-sensorbench](https://github.com/XiaO0o/stm32-sensorbench). They contain no
late, repeated or damaged frame, so only made-up cases test these.

| | Recorded on the board | Made up |
| --- | --- | --- |
| Recordings | 23, in 9 boots of one B-U585I-IOT02A | 15, from 14 templates |
| Cases to develop with | 5 | 11 |
| Held-out cases | 4 | 4 |
| What they contain | nothing received, bytes left over at the start or the end, 412 skipped numbers in a deliberate overload | late, repeated, missing and damaged frames, restarts, stray bytes |
| Rules on the held-out cases | 4 of 4 right | 3 of 4 right |

The raw files are not in this repository. [evidence.json](bench/evidence.json) holds what was decoded from
them, and [manifest.csv](bench/manifest.csv) their hashes. A [second parser](bench/recheck.py) that shares no
code with the first found the same in all 22 of them.

</details>

## More commands

```sh
# A real recording, traced back to its bytes. Run the demo first.
python3 -B bench/diagnose.py D --db out/bench.db

# The case that the rules got wrong, and what the model answered
python3 -B bench/diagnose.py W
python3 -B bench/diagnose.py W --policy tools

# Answer a case yourself, with prompts in Chinese
python3 -B bench/diagnose.py A --policy manual

# Check the recordings with a second parser, with a clone of stm32-sensorbench next to this one
python3 -B bench/recheck.py --root ../stm32-sensorbench

# Run all tests, about 10 seconds on a Mac and longer on Windows
python3 -B -m unittest
```

After each push a [workflow](.github/workflows/tests.yml) runs the demo and the tests on Linux with Python
3.10 to 3.14, and on Windows and macOS with 3.10 and 3.14.

Only [live.py](bench/live.py) asks the model again. It needs a network, a key and `anthropic==2.25.0`, and
every request costs money. All its answers together cost 1.16 dollars.

## Project structure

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
