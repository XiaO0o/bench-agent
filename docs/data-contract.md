# Data contract

Draft, December 22, 2026. It covers runs, counts and files.
[manifest.py](../manifest.py) registers the files of all 23 captures,
[importer.py](../importer.py) reads their records and [database.py](../database.py)
keeps them in SQLite. [diagnose.py](../diagnose.py) shows the counts of one run to
[rules.py](../rules.py) and prints the verdict.

Every diagnosis must lead back to the recording it came from. This page fixes
what the data platform keeps for each recording and how it marks values that
nobody measured. The examples come from SensorBench revision `93958ff`.

## Zero, null and missing

| Stored as | Meaning | Example |
|---|---|---|
| `0` | Measured, and the result was zero | The first Day 7 capture recorded 0 bytes and 0 frames. |
| `null` | Not known | The `boot_id` of that capture. The board writes it into each frame, and no frame arrived. |
| No run | The summary file is missing or cannot be used | The import reports `missing` or `invalid`, the path and the reason. |

Never fill a null with a plausible value. The SHA-256 of an empty file is easy to
compute. Storing it for the first Day 7 capture would claim that an empty `raw.bin`
was archived. The archive holds neither that file nor a checksum for it.

## Run

One row for each recording on one connection. A reconnect starts a new run.

| Field | Type | Meaning |
|---|---|---|
| `run_key` | text | Unique name assigned by this project, such as `day7/sync-a` |
| `run_id` | text or null | Name given by the source. The Day 9 summaries have none. |
| `source_kind` | text | `hardware`, `synthetic`, `replay` or `derived` |
| `parent_run_key` | text or null | The run that a replay or derived snapshot was made from. Not stored until the first such run is added. |
| `source_group` | text | Shared by runs from one board boot or one synthetic template |
| `split` | text | `development` or `held_out`, fixed when the run is registered |
| `complete` | boolean or null | Whether the recorder finished normally. It says nothing about the data. |
| `boot_id` | integer or null | Read from a decoded frame or a board reply |
| `window_start_us`, `window_end_us` | integer or null | Measurement window in board time. The start is included, the end is not. |
| `variant`, `load`, `image_sha256` | text or null | Firmware and test condition, as stated by the source |
| `nominal_hz` | integer or null | Configured sample rate |

The recorder writes `serial`, `synthetic replay` or `file replay` as the source
kind. These become `hardware`, `synthetic` and `replay`. Days 9 to 11 state no kind.
They were all recorded from the board, so they are stored as `hardware`.

Runs in one source group stay on the same side of the development and held-out
split. A replay or derived snapshot takes the group of its parent. A run with an
unknown boot gets a group of its own. Do not group by `boot_id` alone, because SQL
`GROUP BY` puts every null in one group and Python treats `None == None` as true.

The split goes by whole experiment days. Days 8 and 10 are held out, and Days 7, 9
and 11 are for development. No board boot spans two days, so none ends up on both
sides. Day 8 has the only real gap and Day 10 has healthy recordings, so a method
that always reports a fault cannot score well. The counts of these days were known
before the split. Held out therefore means unused for tuning, not unseen.
`diagnose.py` refuses held-out runs until the final evaluation.

The import works out `capture_state` from the counts and never accepts it as input.

| `capture_state` | First rule that applies |
|---|---|
| `unknown` | `raw_bytes` or `frames` is null |
| `empty` | `raw_bytes` is 0 |
| `no_frames` | `frames` is 0 |
| `framed` | `frames` is above 0 |

Days 9 to 11 do not state `raw_bytes`, so the registered size of the raw file is used.
Days 10 and 11 state no `frames` for the whole capture, so `delivered` from the
measurement window is used.

`framed` does not mean healthy. The Day 8 overload run is `framed` and has 412
missing sequence numbers.

## Count

One row for each number, because one name can have several correct values. In the
last Day 11 run, `reads` is 99,465 in the measurement window, 99,822 for the
session and 183,744 since the board started.

| Field | Type | Meaning |
|---|---|---|
| `run_key`, `scope`, `name` | text | Unique together |
| `value` | integer or null | Null if the source omits the count |
| `role`, `pointer` | text | The file and the place in it, such as `summary` and `counts.frames` |

| `scope` | Covers |
|---|---|
| `capture` | Everything received on the connection |
| `window` | The measurement window |
| `session` | From the first to the last status reply of the run |
| `boot` | From board start to the last status reply of the run |

Counts keep the name their source uses. `frames` counts every valid data frame,
repeats included. `delivered` in Days 10 and 11 leaves repeats out. A pointer lists the
steps into the file, so `snapshots.3.reads` is `reads` in the fourth status reply.

The import refuses a source whose numbers contradict each other:

- `raw_bytes` is at least 48 for each data frame.
- `raw_bytes` equals the size of the raw file, if both are known.
- `eligible + excluded` is one less than the number of frames that arrived, or 0 if
  none did. Repeats are added to `delivered` first.
- The setup file and the summary of a Day 10 or 11 run agree on `variant` and `load`.

## File

Stored in the table `artifacts`, one row for each file of a run.

| Field | Type | Meaning |
|---|---|---|
| `run_key`, `role` | text | Unique together. The roles are listed below. |
| `path` | text or null | Relative to the configured source folder, never absolute |
| `size_bytes` | integer or null | Size of the archived file |
| `sha256` | text or null | Hash recorded by the source, or computed on import if the source has none |
| `state` | text | One of the four states below |

| `state` | File archived | Hash recorded by the source | Day 7 example |
|---|---|---|---|
| `verified` | Yes | Yes, and it matches | `raw.bin` of `sync-a-v2` |
| `present` | Yes | No | Both summary files |
| `hash_only` | No | Yes | `samples.csv` of `sync-a-v2` |
| `unrecorded` | No | No | Raw bytes of `sync-a` |

| `role` | Holds |
|---|---|
| `summary`, `metadata` | What the recorder stated about the run and its setup |
| `raw`, `commands` | Bytes received from the board and bytes sent to it |
| `samples`, `errors` | Decoded frames and rejected bytes |
| `replies` | Status replies of the board, for Day 9 |
| `memory` | Board counters read over the debug probe after a Day 7 or Day 8 capture |

The states describe the archive as it was registered in
[manifest.csv](../manifest.csv). They stay the same on a computer that only has the
bundled samples. The import refuses a file that differs from its hash in the manifest.

Two different files may share a hash. The `errors.csv` files of the Day 6 replay and the Day 8
overload run both contain only a header line.

## Importing again

| Outcome | When | What happens |
|---|---|---|
| `new` | The run is not stored yet | It is stored with its files and counts in one transaction. |
| `unchanged` | The run is stored and every value is the same | Nothing is written, not even to the log. |
| `conflict` | The run is stored and at least one value differs | The stored rows stay. The log lists each difference. |
| `invalid` | A file differs from the manifest, or its numbers contradict each other | Nothing is stored. The log keeps the path and the reason. |
| `missing` | The summary or the setup file is not there | Nothing is stored. The log keeps the path. |

Rebuilding from the same manifest gives the same rows, with or without the full
archive. Only the times in the table `import_log` differ. The database can be deleted
and rebuilt at any time, so it is not kept in Git.

## What a policy may see

A diagnosis policy, whether a rule or a model, sees the question, the counts below and
the evidence it asked for. It never sees `run_key`, `run_id`, `source_kind`,
`source_group` or a file path. Every source gets the same names, because a different
format would give the source away.

| Name | Meaning | Days 7 and 8 | Day 9 | Days 10 and 11 |
|---|---|---|---|---|
| `raw_bytes` | Bytes received | `raw_bytes` | Size of the raw file | Size of the raw file |
| `frames` | Valid data frames | `frames` | `frames` | `delivered`, window |
| `missing_seq` | Sequence numbers that were skipped | `missing_seq` | null | `missing_seq`, window |
| `excluded` | Intervals broken by a gap, a repeat, a late frame or a restart | `excluded` | null | `excluded`, window |
| `bad_crc` | Frames with a wrong checksum | `bad_crc` | null | `bad_crc`, session |
| `unparsed_bytes` | Bytes outside any valid frame | `raw_bytes - 48 * frames` | null | `unparsed_bytes`, session |

The last four are checks. A clean capture has 0 in each of them. The recorder of Days 7
and 8 has error counts of its own, but they can miss damage. With 100 bytes of
noise between two frames, or with one repeated frame, `missing_seq` and all of its error
counts stay 0. `unparsed_bytes` catches the noise and `excluded` catches the repeat.

`complete` is not passed to the rule. It says that the recorder finished normally, which
proves nothing about the data. The report only mentions it in words.

## Verdict

| Verdict | First rule that applies | Rests on |
|---|---|---|
| `anomaly` | A check is above 0 | Those checks |
| `inconclusive` | `frames` is 0 or null | `raw_bytes` and `frames` |
| `inconclusive` | A check is null | Those checks |
| `no_anomaly` | None of the above | `frames` and all four checks |

`anomaly` means that something needs an explanation. It does not name a cause.
`no_anomaly` covers what lies between the first and the last frame received. It says
nothing about timing, or about frames lost before the first or after the last one.

## Example

| | `day7/sync-a-v2` | `day7/sync-a` |
|---|---|---|
| `complete` | true | true |
| `raw_bytes` | 39,745 | 0 |
| `frames` | 828 | 0 |
| `capture_state` | `framed` | `empty` |
| `boot_id` | null until `raw.bin` is decoded, then 1921926417 | null |
| `summary` file | `present`, `7f7866b9…` | `present`, `ebe55019…` |
| `raw` file | `verified`, `d11bf89d…` | `unrecorded`, null |
| `samples` and `errors` files | `hash_only` | `unrecorded`, null |

Both captures report `complete: true`. Only the counts tell them apart.

## Not covered yet

- Evidence for single frames. It will keep arrival order, repeated frames, byte
  offsets, and both `seq` and `event`.
- The counts that the board keeps itself, such as `dropped`. They are stored, but no rule
  uses them yet.
- Questions, answer keys and the split of synthetic cases.
