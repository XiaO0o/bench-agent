# Samples

Byte-for-byte copies from [stm32-sensorbench](https://github.com/XiaO0o/stm32-sensorbench)
at revision `93958ff`, under the same relative paths. They let the importer and
its tests run without that repository. Raw serial bytes are not included. The
`SHA256SUMS` files name the raw and CSV files that were left out.

| Summary | Capture | Use |
|---|---|---|
| `results/day7/first-attempt.json` | `sync-a`, 0 bytes | Development |
| `results/day7/summary.json` | `sync-a-v2`, 828 frames | Development |
| `results/day8/normal/summary.json` | `normal-b`, 828 frames | Held out |
| `results/day8/stress/summary.json` | `stress-b`, 416 frames and 412 missing numbers | Held out |

[manifest.csv](../manifest.csv) lists their sizes and hashes. A test checks the
summaries here against it.
