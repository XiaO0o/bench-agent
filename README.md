# Bench Agent

**When a serial recording looks wrong, what do its bytes prove, and what do they leave open?**

An STM32 board numbers its sensor frames and sends them over UART. When a recording skips a number,
that frame can be late, damaged or missing. Bench Agent finds out which, points to the evidence, and
never names a cause that the recording cannot prove. Rules written by hand and a Claude model answer
the same cases, and the same program grades them.

[![tests](https://github.com/XiaO0o/bench-agent/actions/workflows/tests.yml/badge.svg)](https://github.com/XiaO0o/bench-agent/actions/workflows/tests.yml)

![Right answers, queries and cost of each method on 8 held-out cases](reports/final.svg)

On 8 cases that were held out until everything was frozen, the rules got 7 right. The model got all 8
when it could look up evidence. When it only saw the counts, it got 2 right and said for the other 6
that the evidence was not enough. A difference of one case does not show which method is better. The
[full report](reports/final.md) lists every answer.

## Run it

You need Python 3.10 or newer. There is nothing to install, and no board, network or key is needed.
Run this in the folder of this file. On Windows the command can be `python` instead of `python3`.

```sh
python3 -B bench/demo.py
```

It builds the database, lets the rules answer, grades every answer, writes both reports to `out/` and
compares them with the ones in `reports/`. This takes about a second. It prints one line for each of its
8 steps, and then the scores of the final evaluation:

```text
ok       compare   All 6 files are the same as in reports.

The final evaluation on new cases, from the answers that were saved then:
  rules                              right 7/8, 1 wrong
  claude-opus-5-6, summary version   right 2/8, 6 abstained
  claude-opus-5-6, tools version     right 8/8
  claude-opus-5-6, reworded version  right 8/8
```

The model is not asked again. The demo reads the replies that were saved in December 2026.

## An example

Cases A and B are made up. Their counts are the same: 7 frames, 1 skipped number.

```text
Arrival    1   2   3   4   5   6   7
Case A    42  43  45  45  44  46  47
Case B    42  43  45  45  43  46  47
```

In A, number 44 arrives late. In B, it never arrives. The counts cannot tell this apart, so the rules
look up the order of arrival before they answer. `python3 -B bench/diagnose.py A` shows each step. This
is a part of its answer:

```text
  late: A skipped number arrived after a higher one.
    Place   arrival 5: number 44 (raw: bytes 192 to 239)
    Open    The frame did arrive. Nothing here shows what held it up.
```

## What comes from the real board

The recordings come from my earlier project, [stm32-sensorbench](https://github.com/XiaO0o/stm32-sensorbench).

| | Recorded on the board | Made up |
| --- | --- | --- |
| Recordings | 23, in 9 boots of one B-U585I-IOT02A | 15, from 14 templates |
| Cases to develop with | 5 | 11 |
| Held-out cases | 4 | 4 |
| What they contain | nothing received, bytes left over at the start or the end, 412 skipped numbers in a deliberate overload | late, repeated, missing and damaged frames, restarts, stray bytes |
| Rules on the held-out cases | 4 of 4 right | 3 of 4 right |

The real recordings contain no late, repeated or damaged frame, so only made-up cases test these. Made-up
cases show whether a method reads a pattern correctly, not how often it happens on a real line. The raw
serial files are not in this repository. [evidence.json](bench/evidence.json) holds what was decoded
from them, and [manifest.csv](bench/manifest.csv) their hashes. A second parser that shares no code with
the first, [recheck.py](bench/recheck.py), found the same in all 22 of them. To repeat that, clone
[stm32-sensorbench](https://github.com/XiaO0o/stm32-sensorbench) into the same parent folder and run
`python3 -B bench/recheck.py --root ../stm32-sensorbench`.

## How it works

![Recordings are decoded, checked and turned into cases. The rules or a model investigate each case, and the answer is graded against a hidden key](docs/architecture.svg)

A rule or a model sees the question, the counts and what it has looked up. It never sees the name of the
case, where it comes from or the key.

## Known limits

- One board, one sensor, one protocol, and only 8 new cases.
- This was no blind test. The counts of the recorded cases were known before the cases were split. The
  [full report](reports/final.md) says who prepared the cases, and why they may suit the model.
- The rules got case W wrong, which has two damaged frames in a row. They were fixed later, so the fixed
  rules have no score on new cases. The [review by hand](docs/final-review.md) explains the mistake.
- The fixed rules still make two known mistakes. Stray bytes right behind a damaged frame can hide a frame
  that never arrived. A frame whose first or second byte is wrong is reported as missing, plus stray bytes.
- The model was asked once for each case. It could answer differently the next time.

## Versions

- Checked by hand with Python 3.12.16 and 3.14.5 on macOS. After each push to GitHub,
  [a workflow](.github/workflows/tests.yml) runs the demo and the tests on Linux with Python 3.10 to 3.14,
  and on Windows and macOS with 3.10 and 3.14.
- Only the standard library. [live.py](bench/live.py) alone uses a network and needs `anthropic==2.25.0`. No
  command on this page starts it, because every request costs money.
- The model is `claude-opus-5-6`. All its answers together cost 1.16 dollars.
- `bench/sensorbench/` holds unchanged copies from the sensor project at revision `93958ff`.

## What is where

| Folder | What is in it |
| --- | --- |
| [bench](bench) | All programs, the cases and the saved answers |
| [tests](tests) | The tests of all programs |
| [reports](reports) | The results, with a chart for each report |
| [docs](docs) | What each field means, the review by hand and the log |

## Look further

| To | Run or read |
| --- | --- |
| Run all tests, about 10 seconds on a Mac and longer on Windows | `python3 -B -m unittest` |
| Follow an answer about a real recording back to its byte, after the demo | `python3 -B bench/diagnose.py D --db out/bench.db` |
| See the case that the rules got wrong | `python3 -B bench/diagnose.py W` |
| See what the model answered | `python3 -B bench/diagnose.py W --policy tools` |
| Decide yourself, with prompts in Chinese | `python3 -B bench/diagnose.py A --policy manual` |
| Compare the methods on the 16 development cases | [reports/development.md](reports/development.md) |
| Look up what a field means | [docs/data-contract.md](docs/data-contract.md) |
| See what version 1.0 contains and how it was checked | [docs/delivery.md](docs/delivery.md) |
| Show the project in 90 seconds | [docs/demo-script.md](docs/demo-script.md) |
| Follow the project day by day, in Chinese | [docs/lessons.md](docs/lessons.md), [docs/progress.md](docs/progress.md) |
