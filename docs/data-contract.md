# Data contract

Draft, December 21, 2026. It covers runs, counts and files. So far
[manifest.py](../manifest.py) registers the files of all 23 captures, and
[importer.py](../importer.py) reads the Day 7 and Day 8 summaries. Storing the rows
comes next.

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
| `parent_run_key` | text or null | The run that a replay or derived snapshot was made from |
| `source_group` | text | Shared by runs from one board boot or one synthetic template |
| `split` | text | `development` or `held_out`, fixed when the run is registered |
| `complete` | boolean or null | Whether the recorder finished normally. It says nothing about the data. |
| `boot_id` | integer or null | Read from a decoded frame or a board reply |
| `window_start_us`, `window_end_us` | integer or null | Measurement window in board time. The start is included, the end is not. |
| `variant`, `load`, `image_sha256` | text or null | Firmware and test condition, as stated by the source |
| `nominal_hz` | integer or null | Configured sample rate |

The recorder writes `serial`, `synthetic replay` or `file replay` as the source
kind. These become `hardware`, `synthetic` and `replay`.

Runs in one source group stay on the same side of the development and held-out
split. A replay or derived snapshot takes the group of its parent. A run with an
unknown boot gets a group of its own. Do not group by `boot_id` alone, because SQL
`GROUP BY` puts every null in one group and Python treats `None == None` as true.

The split goes by whole experiment days. Days 8 and 10 are held out, and Days 7, 9
and 11 are for development. No board boot spans two days, so none ends up on both
sides. Day 8 has the only real gap and Day 10 has healthy recordings, so a method
that always reports a fault cannot score well. The counts of these days were known
before the split. Held out therefore means unused for tuning, not unseen.

The import works out `capture_state` from the counts and never accepts it as input.

| `capture_state` | First rule that applies |
|---|---|
| `unknown` | `raw_bytes` or `frames` is null |
| `empty` | `raw_bytes` is 0 |
| `no_frames` | `frames` is 0 |
| `framed` | `frames` is above 0 |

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

Recordings from Days 6 to 8 contain only data frames of 48 bytes. For these the
import checks that `eligible + excluded` equals `max(frames - 1, 0)` and that
`raw_bytes` is at least `48 * frames`. It rejects a summary that fails.

## File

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

The import rejects a file that differs from its recorded hash. Two different
files may share a hash. The `errors.csv` files of the Day 6 replay and the Day 8
overload run both contain only a header line.

## Importing again

- The same run with the same content changes nothing.
- The same run with different content is reported as a conflict. The stored rows stay.
- Rebuilding from the same files gives the same rows. Import times go to a separate log.

## What a policy may see

A diagnosis policy sees the question, the summary counts and the evidence it asked
for. It never sees `run_key`, `run_id`, `source_kind`, `source_group` or a file path.

## Example

| | `day7/sync-a-v2` | `day7/sync-a` |
|---|---|---|
| `complete` | true | true |
| `raw_bytes` | 39,745 | 0 |
| `frames` | 828 | 0 |
| `capture_state` | `framed` | `empty` |
| `boot_id` | 1921926417, decoded from `raw.bin` | null |
| `summary` file | `present`, `7f7866b9…` | `present`, `ebe55019…` |
| `raw` file | `verified`, `d11bf89d…` | `unrecorded`, null |
| `samples` and `errors` files | `hash_only` | `unrecorded`, null |

Both captures report `complete: true`. Only the counts tell them apart.

## Not covered yet

- Evidence for single frames. It will keep arrival order, repeated frames, byte
  offsets, and both `seq` and `event`.
- Questions, answer keys and the split of synthetic cases.
