# Samples

Byte-for-byte copies from [stm32-sensorbench](https://github.com/XiaO0o/stm32-sensorbench)
at revision `93958ff`, under the same relative paths. They let the database be
built without that repository. Raw serial bytes are not included. What was decoded from
them is in [evidence.json](../evidence.json).

| Folder | Captures | Records | Use |
|---|---|---|---|
| `results/day7` | 2 | One summary each. The first capture received nothing. | Development |
| `results/day8` | 2 | One summary each. The overload run misses 412 numbers. | Held out |
| `results/day9` | 4 | One summary for the two connections of each firmware | Development |
| `results/day10` | 12 | `run.json` and `summary.json` for each run | Held out |
| `results/day11` | 3 | `run.json` and `summary.json` for each run | Development |

[manifest.csv](../manifest.csv) lists the size and hash of each file, and of the raw
and CSV files that were left out. A test checks the copies here against it.
