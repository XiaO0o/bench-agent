# A 90-second tour

Six short parts with one command each, and 186 words to say. First come two made-up recordings, then a real
one, and at the end the scores and one mistake. The times are for a calm 135 words a minute, with a second
for each command.

Run `python3 -B bench/database.py import` once before, because part 3 reads its recording from this database. The
terminal has to be at least 150 characters wide. Nothing here needs a network.

## 1 · What it is · 0:00

```sh
head -8 README.md
```

The top of the [README](../README.md) is on the screen.

> This is Bench Agent. An STM32 board sends numbered sensor frames over a serial line. When a recording
> looks wrong, this tool shows what the bytes prove, and what they don't.

## 2 · Same counts, different answers · 0:14

```sh
diff -y -W 150 <(python3 -B bench/diagnose.py A) <(python3 -B bench/diagnose.py B)
```

Point at arrival 5. It is the only frame that differs.

> These two recordings are made up, with the same counts: seven frames, one skipped number. In A, number
> 44 arrives late. In B, it never arrives. So the rules check the order of arrival first.

## 3 · A real recording without errors · 0:31

```sh
python3 -B bench/diagnose.py C
```

Point at the zeros, then at "Nothing was received".

> This one is from the real board. No errors, and the recorder finished normally. But it received zero
> bytes, so the tool doesn't call it a pass.

## 4 · One command, and the scores · 0:44

```sh
python3 -B bench/demo.py
```

Point at the four scores at the end.

> One command rebuilds everything offline, with saved model replies. I froze the rules and the grading
> before the final test. On eight new cases, my rules got seven right. A Claude model got eight when it
> could look up evidence, and two when it couldn't.

## 5 · The mistake · 1:05

```sh
python3 -B bench/diagnose.py W
```

Point at the two rows of 48 bytes.

> My rules missed this one: two damaged frames in a row. I fixed the rule later, but kept the score,
> because this case isn't new any more.

## 6 · What it does not show · 1:18

```sh
grep -A 4 "^## Limitations" README.md
```

Point at the first two limits.

> Eight cases can't show which method is better, but every answer points to its evidence. The README
> lists the other limits.

## Where the numbers come from

| What is said | Where it is shown |
| --- | --- |
| Seven frames, one skipped number, 44 late or never there | `diagnose.py A` and `diagnose.py B` |
| Zero bytes, no errors, finished normally | `diagnose.py C` |
| Seven, eight and two of eight | [reports/final.md](../reports/final.md) |
| Frozen before the final test | [final.json](../bench/final.json), in Git before the first answer |
| Two damaged frames in a row, fixed later | [docs/final-review.md](final-review.md) |
