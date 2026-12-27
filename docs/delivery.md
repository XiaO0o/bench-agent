# Version 1.0

Finished on 2026-12-27, as the commit with the tag `v1.0`. From now on only faults that stop the demo
get fixed.

## What it contains

| Part | Where |
| --- | --- |
| A demo that rebuilds everything with one command | [demo.py](../bench/demo.py) |
| The diagnosis of one recording, with its evidence and its limits | [diagnose.py](../bench/diagnose.py) |
| The counts of 23 recordings, and what was decoded from their bytes | [samples](../bench/samples/README.md), [manifest.csv](../bench/manifest.csv), [evidence.json](../bench/evidence.json) |
| 24 cases with their key, 16 to develop with and 8 held out | [cases.json](../bench/cases.json), [answers.json](../bench/answers.json), [held_out](../bench/held_out/cases.json), sealed in [dataset.json](../bench/dataset.json) |
| Every answer of every method, one row for each case | [development.csv](../reports/development.csv), [final.csv](../reports/final.csv) |
| The reports, which only count these rows | [development.md](../reports/development.md), [final.md](../reports/final.md) |
| The first answers to the held-out cases | [rules.json](../bench/results/final/rules.json), [model-1.jsonl](../bench/results/final/model-1.jsonl) |
| The review of these answers by hand | [final-review.md](final-review.md) |

## How it was checked

On 2026-12-27, on one Mac:

| Check | Result |
| --- | --- |
| Every command of the README, typed in a fresh copy without a network | All 8 work, one of them with a copy of `stm32-sensorbench` beside it. The demo makes the same 6 report files as in `reports` |
| All tests in 4 fresh copies: a folder with a Chinese name, Windows line endings, Python 3.12.16, and an export without Git | 489 tests in each, none failed. One of them is skipped, because it is about the time before the final evaluation |
| All 22 raw files read again by [recheck.py](../bench/recheck.py), a second parser that was written from the protocol and shares no code with the first | The same 224,265 frames, 412 skipped numbers and 77 leftover bytes |

After each push to GitHub, [a workflow](../.github/workflows/tests.yml) repeats the demo and the tests on
Linux with Python 3.10 to 3.14, and on Windows and macOS with 3.10 and 3.14. The page
[Actions](https://github.com/XiaO0o/bench-agent/actions) shows the results.

The first push showed a fault that no Mac could show. On Windows the demo was right, but 3 tests failed,
because files that were written again had other line endings than the stored ones. The programs now say how
a line ends. Only `batch.py`, `dataset.py` and `live.py` still leave it to the system, because they have not
changed since the final evaluation was frozen.

## From a score to a byte

The final report counts case R as right for the rules. This is the way back to the board.

1. The row of the rules and R in [final.csv](../reports/final.csv) has the answer: the numbers 1036 to 1039
   and 1044 to 1047 are missing.
2. After the demo, `python3 -B bench/diagnose.py R --db out/bench.db` shows what this rests on. Number 1036 is
   `in no valid frame (skipped by arrival 5, raw: byte 192)`.
3. R is the start of the recording `day8/stress-b`. [manifest.csv](../bench/manifest.csv) names its raw file,
   `results/day8/stress/raw.bin`, and the hash of it.
4. In that file, the fourth frame starts at byte 144 and the fifth at byte 192. A frame has 48 bytes, so
   nothing lies between them. Bytes 10 to 13 of a frame hold its number, the lowest byte first:

```text
byte 144   A5 5A 01 01 28 00 87 F6 9F 86 0B 04 00 00   number 1035
byte 192   A5 5A 01 01 28 00 87 F6 9F 86 10 04 00 00   number 1040
```

So the numbers 1036 to 1039 are skipped here, and no later frame has them. The bytes do not show whether the
board sent them, or where they were lost. That takes the board's own count of the frames it sent and
dropped.

## Still open

- Nobody else has followed the README yet.
- The fixed rules have no score on new cases. That takes recordings that nobody has looked at, above all
  some with late, repeated or damaged frames.
- The other limits are in the [README](../README.md#known-limits).
