# Data contract

Version 1.0, December 27, 2026. It covers runs, counts, files, evidence, diagnosis cases, grades,
the comparison of methods, what a model is sent and how a report leads back to its sources.
[manifest.py](../bench/manifest.py) registers the files of all 23 captures and
[decode.py](../bench/decode.py) decodes their raw bytes. [importer.py](../bench/importer.py) checks
both against the source records, and [database.py](../bench/database.py) keeps the result in
SQLite. [diagnose.py](../bench/diagnose.py) lets the rules or a saved model run diagnose one record
and prints every step. [report.py](../bench/report.py) compares all methods on the same cases.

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
`diagnose.py` refuses held-out runs until `bench/results/final/rules.json` exists.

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

If the source leaves out one of the four checks listed under
[What a policy may see](#what-a-policy-may-see), the import takes it from the decoded bytes.
Its role is then `raw` and its pointer starts with `decoded`, such as `decoded.missing_seq`.
The Day 9 summaries, for example, count no gaps. An omitted `raw_bytes` or `frames` stays null.

The import refuses a source whose numbers contradict each other:

- `raw_bytes` is at least 48 for each data frame.
- `raw_bytes` equals the size of the raw file, if both are known.
- `eligible + excluded` is one less than the number of frames that arrived, or 0 if
  none did. Repeats are added to `delivered` first.
- The setup file and the summary of a Day 10 or 11 run agree on `variant` and `load`.
- The boot and the counts a policy may see equal what the raw bytes give, wherever the
  source states them.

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
[manifest.csv](../bench/manifest.csv). They stay the same on a computer that only has the
bundled samples. The import refuses a file that differs from its hash in the manifest.

Two different files may share a hash. The `errors.csv` files of the Day 6 replay and the Day 8
overload run both contain only a header line.

## Evidence

[decode.py](../bench/decode.py) reads every archived raw file once and writes
[evidence.json](../bench/evidence.json). Later steps need neither the raw files nor SensorBench,
which matters because raw files stay out of this repository. The decoder in
[sensorbench/](../bench/sensorbench/__init__.py) is an unchanged copy, checked by its hash.
[recheck.py](../bench/recheck.py) reads the raw files a second time, with a parser of its own that was
written from the protocol. It compares everything except the labels `event` and `reason`, which
are words of the decoder.

The table `sequence` has one row for each segment. A segment is a stretch of consecutive
numbers from one board boot, in the order they arrived.

| Field | Meaning |
|---|---|
| `position` | Place of its first frame in the order of arrival, counted from 1 |
| `boot_id` | Board boot named in its frames. A restart always begins a new segment. |
| `first_seq`, `last_seq` | First and last number |
| `event` | The decoder's label for its first frame only, such as `gap:1` or `late` |
| `offset` | Byte offset of its first frame in the raw file |
| `start_us`, `end_us` | Board time of its first and last frame, in microseconds |

Nothing is sorted and no repeat is dropped, so every arrival can be restored. The arrivals
42, 43, 45, 45, 44, 46, 47 become the segments 42–43, 45, 45, 44 and 46–47. The last Day 11
run has 99,465 frames and needs one row.

To find out whether a skipped number arrived later, compare the numbers. The label is not
enough. If the fifth arrival above were 43 instead of 44, the decoder would call it `late` too.

If a run has a measurement window, only its frames are listed and positions start there.
Errors have no board time, so they always cover the whole raw file.

The table `errors` has one row for each range of bytes outside a valid record.

| Field | Meaning |
|---|---|
| `offset`, `size` | First byte of the range in the raw file, and its length in bytes |
| `after` | Number of frames that arrived before it |
| `reason` | `bad_header`, `bad_crc` or `incomplete` from the decoder, or `no_header` |
| `preview` | At most the first 8 bytes, in hex |

The decoder silently skips bytes that do not look like the start of a record. They are
listed here as `no_header`.

`after` ties the bytes to the order of arrival. If a damaged frame lies between arrivals 10
and 11, and number 50 was skipped right there, then 50 did arrive but cannot be read.

Several damaged frames in the same gap have the same `after`. One damaged frame can also take
several rows, because the decoder starts a new one wherever the content holds `A5 5A`. So the
number of rows does not tell how many frames were damaged. The sum of their sizes does.

Fewer than 48 leftover bytes at the start or the end fit a recording that began or stopped
in the middle of a frame. They do not prove that a frame was lost. In `day7/sync-a-v2` the
only leftover byte is the last one, `A5` at offset 39744. Every frame begins with `A5`.

`decode.py` stops if the board clock runs backwards or a number jumps by half its range,
because a segment could not show it. No capture so far contains either.

## Importing again

| Outcome | When | What happens |
|---|---|---|
| `new` | The run is not stored yet | It is stored with its files, counts and evidence in one transaction. |
| `unchanged` | The run is stored and every value is the same | Nothing is written, not even to the log. |
| `conflict` | The run is stored and at least one value differs | The stored rows stay. The log lists each difference. |
| `invalid` | A file differs from the manifest, or its numbers contradict each other or the raw bytes | Nothing is stored. The log keeps the path and the reason. |
| `missing` | The summary or the setup file is not there | Nothing is stored. The log keeps the path. |

Rebuilding from the same manifest and evidence gives the same rows, with or without the
full archive. Only the times in the table `import_log` differ. The database can be deleted
and rebuilt at any time, so it is not kept in Git. A database with the tables of an older
version is refused and has to be rebuilt.

## What a policy may see

A diagnosis policy, whether a rule or a model, sees the question, the counts below and
the evidence it asked for. The question is always the same, because a question about a gap
would hint at one. The policy never sees `run_key`, `run_id`, `source_kind`,
`source_group` or a file path. Every source gets the same names, because a different
format would give the source away. [evidence.py](../bench/evidence.py) builds this view.

| Name | Meaning | Days 7 and 8 | Day 9 | Days 10 and 11 |
|---|---|---|---|---|
| `raw_bytes` | Bytes received | `raw_bytes` | Size of the raw file | Size of the raw file |
| `frames` | Valid data frames | `frames` | `frames` | `delivered`, window |
| `missing_seq` | Sequence numbers that were skipped | `missing_seq` | Decoded | `missing_seq`, window |
| `excluded` | Intervals broken by a gap, a repeat, a late frame or a restart | `excluded` | Decoded | `excluded`, window |
| `bad_crc` | Frames with a wrong checksum | `bad_crc` | Decoded | `bad_crc`, session |
| `unparsed_bytes` | Bytes outside any valid frame | `raw_bytes - 48 * frames` | Decoded | `unparsed_bytes`, session |

The last four are checks. A clean capture has 0 in each of them. The recorder of Days 7
and 8 has error counts of its own, but they can miss damage. With 100 bytes of
noise between two frames, or with one repeated frame, `missing_seq` and all of its error
counts stay 0. `unparsed_bytes` catches the noise and `excluded` catches the repeat.

An interval counts only between two frames that each continue the highest number so far. A late
or repeated frame has none, and neither has the frame after it.

`complete` is not passed to the rule. It says that the recorder finished normally, which
proves nothing about the data. The report only mentions it in words.

A policy can ask for two kinds of evidence. Both come in the same format for every source.

| Query | Returns for each row |
|---|---|
| `sequence` | `boot`, `position`, `first`, `last` |
| `errors` | `offset`, `size`, `after`, `reason`, `preview` |

`boot` counts the board boots from 1, so a restart shows but the board does not. The board
numbers its frames from 0 again after every restart. The label `event` is left out, because it
can mislead.

## What a policy answers

A policy returns one action at a time: `sequence`, `errors` or an answer. An answer maps each
finding to the places that show it, such as `{"late": ["arrival 5"], "repeated": ["arrival 4"]}`.
[findings.py](../bench/findings.py) lists the findings, and the section on answers below explains them.

| Place | Points to |
|---|---|
| `arrival 5` | The fifth frame to arrive |
| `number 44` | Sequence number 44 |
| `byte 480` | The range of unreadable bytes that starts at offset 480 |
| `count frames` | One of the counts |

An empty answer `{}` says that the evidence is not enough.

A policy gets three decisions, its answer included, and 60 seconds for each of them. It can
look up each kind of evidence once. A person at the practice screen answers in words instead
and has no time limit.

## Record of a run

[batch.py](../bench/batch.py) lets the rules answer the development cases and keeps one record for each.

| Field | Meaning |
|---|---|
| `case` | Name of the case, which the policy never sees |
| `status` | `answered` or `failed` |
| `failure`, `error` | How the run failed, and the details. Null after an answer. |
| `queries` | What the policy looked up, in that order |
| `claims` | Its answer, null if it failed |
| `evidence` | What it had seen at each place it names, null if it saw nothing there |
| `limits` | What its findings leave open, in the same words for every policy |
| `seconds` | Time taken, in seconds |
| `differs` | What the answer leaves out or gets wrong, compared with the key |

A run stops at the first of these failures:

| `failure` | What the policy did |
|---|---|
| `unknown_action` | It returned something that is no action |
| `repeated_query` | It asked for the same evidence twice |
| `bad_answer` | It answered, but not with findings and their places |
| `timeout` | It took too long to decide |
| `no_answer` | It used up its decisions without an answer |
| `crashed` | It broke with an error of its own |
| `no_reply` | Its model service sent no reply that can be used |
| `over_budget` | Its next request could cost more money than was left |

[simulator.py](../bench/simulator.py) acts out each of them with fixed actions. This shows that the
loop works, so its runs never count as results.

Nothing runs if a case or an answer differs from the frozen [dataset.json](../bench/dataset.json).
`--save` writes the records to a new file, with the dataset version and the hash of the rules.
A saved file always holds all cases and is never overwritten.

## What a model is sent

[model.py](../bench/model.py) builds every request and [live.py](../bench/live.py) sends it.
`python3 -B bench/model.py A` prints all of it for one case and sends nothing.

| Part of a request | `summary` | `tools` | `reworded` |
|---|---|---|---|
| Instructions, question, summary, form of the answer, settings | The same | The same | The same |
| `sequence` and `errors` | Never | Each one after it asked for it | As for `tools` |
| Queries on offer | None | Those it has not made yet | As for `tools` |
| What it is told about a query | Nothing | What the query shows | Also when to make it |

- Each decision is a new request. It holds the question and all evidence so far, but no earlier
  reply, so it shows exactly what the decision rests on.
- The rows of `errors` go out without `preview`. No raw bytes leave this computer.
- The instructions say what each name means and give no advice on how to judge. The three causes
  stand among the findings without a warning, so that unfounded blame can be counted.
- All settings are written out, because defaults differ between models. The service accepts no
  temperature, so the same request can get another reply next time.
- The service could let another model answer in place of this one. That option is not used.

## A run that costs money

Only `live.py` uses a network. It accepts the 16 development cases and refuses every other one.
Of the recorded ones, C to G, only counts, sequence numbers and byte positions are sent.

- Each version is asked about a case once. A case with a saved record in `results` is skipped,
  unless the model is another one now.
- A version that has answers keeps its settings and its words. If `model.py` gives it something
  else now, nothing is asked. New words need a version of their own, so every answer belongs to
  known words.
- All versions answer a case before the next one starts. If a run stops early, they can still
  be compared on the same cases.
- Each request is sent once and given up after 50 seconds, before the loop gives up.
- Before each request, the most it can cost is added to the money spent so far. If the sum is
  above `--spend`, the request is not sent. The price of the reply then takes the place of that
  maximum. A request without a reply keeps counting in full, as it may still be charged.
- A case without any reply counts as not asked. There is no sign-in, no network or no money, and
  that says nothing about the model. The run ends there and keeps what it has. The same command
  with a new file goes on with the rest.
- After the first reply to a case, every failure counts. So does a reply that takes too long, if
  the service has replied before.

`--save` writes a new file in `results` with one JSON object on each line. The first line holds
what all requests share: model, settings, package, dataset version, time and limit, and the
queries of each version. The first two files list the queries once, for the tools version.
Every other line is the record of one case, with `version` and `calls` added.

| Field of a call | Meaning |
|---|---|
| `message` | The question and the evidence, as they were sent |
| `tools` | The queries on offer |
| `reply` | The reply without the signature of its thinking, null if there was none |
| `dollars` | Its price, or the most it can cost if there was no reply |
| `seconds` | Time taken, in seconds |

The text of a service error can name the account, so it is shown on the screen but not saved.

## Report of a diagnosis

`python3 -B bench/diagnose.py D` diagnoses one record and prints each step: the counts, every query and
the answer. A record is a development case, or a development capture in the database.

| `--policy` | Who decides |
|---|---|
| `rules` | The rules. This is the default. |
| `manual` | A person at the practice screen |
| `summary`, `tools`, `reworded` | One of the versions of the model |

No report uses a network. The replies of a model come from a file that `live.py` saved, and the
program works out everything else again. A saved reply is only used for the evidence it was given
for. Without a saved run, the model counts as not tested.

The scope and the source next to each count are for the reader. The policy gets neither.

`--words` adds what the model wrote before each step. The service sends a summary of the
thinking, never all of it, so these words hint at a reason and prove nothing.

[locate.py](../bench/locate.py) leads each place of an answer back to its source.

| Place | What the report adds |
|---|---|
| `count frames` | The file and the field that hold it |
| `arrival 5` | The bytes of this frame in the raw file |
| `number 44` | The arrival that skipped it, and the byte where that frame starts |
| `byte 480` | The whole range of leftover bytes |

A segment only stores where its first frame starts. Every later frame starts 48 bytes after the
one before it, plus the leftover bytes between them. The raw files of Days 9 to 11 also hold
replies, reports and frames from outside the measurement window. The evidence does not say where
they lie, so the report then gives the first byte at which the frame can start and adds `or later`.

Below its places, each finding says what it leaves open and what would settle that. A cause is
marked as wrong.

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

## Cases and answers

A case holds the question, the counts and both kinds of evidence, in the form that a policy
sees. It does not say where it comes from. [cases.py](../bench/cases.py) builds the case files and
prints the origins.

| Cases | Side | Made from | Groups |
|---|---|---|---|
| C to G | Development | 5 captures | 5 board boots |
| A and B | Development | 2 streams that differ in one number. A has the numbers of the Day 6 test stream. | 1 template |
| H to P | Development | 9 streams built byte by byte | 9 templates |
| Q to T | Held out | 4 captures, one of them cut to its first 12 frames | 4 board boots |
| U to X | Held out | 4 streams built byte by byte | 4 templates |

Each of the 9 board boots supplies exactly one case. Eight boots name themselves in their frames.
The ninth is the first Day 7 capture, which received nothing. Another firmware image was written
before the next capture, and that restarts the board. The development captures show no gap,
repeat, damaged frame or restart, so cases with these faults are made up. They pass through the
same decoder as a recording.

[cases.json](../bench/cases.json) and [answers.json](../bench/answers.json) hold the development side. The
held-out side is in the folder `held_out`. Whoever writes or tunes a policy must not open it
before the final evaluation, and Git leaves its content out of every diff.

No policy ever sees an answer key. In it, `claims` lists the correct findings, each with the
places that show it. `trap` tells people which mistake is easy to make.

| Finding | Meaning | Places |
|---|---|---|
| `clean` | Every number from the first frame to the last arrived once and in order, and no bytes were left over | The counts `frames`, `missing_seq`, `excluded`, `bad_crc` and `unparsed_bytes` |
| `late` | A skipped number arrived after a higher one | `arrival` of that frame |
| `missing` | A skipped number is in no valid frame, and no damaged frame lies in its place | `number` |
| `repeated` | The same frame arrived again | `arrival` of each repeat |
| `restarted` | The board restarted during the recording | `arrival` of its first frame afterwards |
| `no_bytes` | Nothing was received | `count raw_bytes` |
| `no_frame` | Bytes were received, but they hold no valid frame | `count raw_bytes` and `count frames` |
| `damaged` | A frame arrived with a wrong header or checksum, right where a number was skipped | `byte` where each of its rows starts, and the `arrival` that skipped its number |
| `cut_off` | Less than one frame is left over at the start or the end | `byte` where it starts |
| `stray_bytes` | Bytes that do not look like a frame lie between two frames | `byte` where they start |

Places are whole numbers and have to match exactly, so no answer needs a tolerance.

Naming a cause is wrong in every case. This evidence cannot tell whether a frame was never
sent (`not_sent`), got lost on the way (`lost_on_link`) or fell victim to a faulty part
(`hardware_fault`).

The places also tell which queries an answer needs. `arrival` and `number` need `sequence`,
`byte` needs `errors`, and `count` needs neither. 4 of the 16 development cases can be answered
from the counts alone.

[keycheck.py](../bench/keycheck.py) checks an answer key. Every place has to exist and show what its
claim says, and nothing unusual in the evidence may be left out. It refuses a case in which more
numbers were skipped than damaged frames lie there, because nobody can tell which one is missing.
It takes the number of damaged frames from their bytes.

## Grades

[grade.py](../bench/grade.py) grades the answers that `batch.py` and `live.py` saved. Each answer gets
three marks.

| Mark | Passed if |
|---|---|
| `findings` | The answer has the same findings as the key. Causes are left out here, because naming one is a mistake of its own. |
| `evidence` | For every finding in the key, the answer names exactly the same places, and the policy had looked at all of them |
| `no_cause` | The answer names no cause |

Every planned case has one of five outcomes.

| Outcome | Meaning |
|---|---|
| `right` | It answered and passed all three checks |
| `wrong` | It answered and failed at least one check |
| `abstained` | It said that the evidence is not enough, the case needs more than the counts, and this version cannot look anything up |
| `failed` | It ran, but ended without an answer |
| `not_run` | It was planned, but there is no record of it |

The score is the number of `right` cases out of all planned cases, so failed and missing runs
stay in the total. An abstention is not right, but it is no mistake either and is counted apart.
A policy that can look things up never gets it, because the full evidence of each case is enough.

What a policy had seen follows from its queries. The grader works it out again and refuses a file
if the saved evidence differs, if it answers another dataset version, or if it holds a record that
was not planned. It reads nothing but the findings and their places. The free text of a model
needs a person.

Four answers were scored by hand before the grader was written, and it has to give the same
marks. Its tests also spoil the answer key in 180 ways. Each time, exactly the checks that watch
for this mistake have to fail.

## Comparison of methods

`python3 -B bench/report.py` makes every case again and stops if one differs from the frozen version.
Then the rules answer, and the answers of the model are read from all files in `results` that
`live.py` saved. The result is [development.csv](../reports/development.csv), with one row for
each method and each planned case.

| Column | Meaning |
|---|---|
| `method`, `case` | Who answered, and what |
| `kind`, `source` | `recorded` or `made up`, and the capture or template it comes from |
| `needs` | The queries that show what the right answer cites, or `counts` |
| `expected`, `answer` | The right answer and the given one. Without an answer, the field is empty. |
| `outcome` | One of the five outcomes above |
| `findings`, `evidence`, `no_cause` | `yes` or `no` for each check, empty if there was no answer to check |
| `remarks` | What was wrong, or why the run failed |
| `looked_up`, `queries` | The queries it made, and how many |
| `requests`, `dollars`, `seconds` | What the answer took. The rules send no request. |
| `ran` | `this run`, or the day on which the model was asked |

[development.md](../reports/development.md) is counted from the rows of this file and from
nothing else, so every total can be counted again. [chart.py](../bench/chart.py) draws
[development.svg](../reports/development.svg) from the same rows.

- Every method has the same plan. A case that was not run keeps its row and stays in the total.
- Methods are only compared on the cases that all of them ran. A method that never ran is left
  out of this comparison and listed as not tested.
- Only the first answer to a case counts. The program stops if a case was asked twice, or if a
  version got other settings or words than `model.py` holds for it.
- A query was not needed if the right answer cites nothing that only this query shows.

## Effect of one change

The tools version and the reworded version of the model can make the same two queries. The
reworded version keeps every word that the tools version gets, and is also told when each query
is worth making. Nothing else differs. `effect()` in `report.py` compares the two case by case,
on the cases that both ran.

| Before | After | The case got |
|---|---|---|
| Not right | Right | Better |
| Right | Not right | Worse |
| Right | Right, fewer queries that were not needed | Better |
| Right | Right, more of them | Worse |
| Right | Right, as many of them | Same |
| Not right | Not right | Same |

Being right comes first, so a wrong answer never gets better by being cheap. This table, the new
words and the result that their author expected (`EXPECTED` in `model.py`) were fixed before the
reworded version was asked.

## Dataset version

[dataset.json](../bench/dataset.json) freezes version 1. It has the hashes of the manifest and the
decoded evidence, and one row for each of the 24 cases. The hashes of these two files cover every
byte, so `.gitattributes` gives text files the same line endings on every system.

| Field | Meaning |
|---|---|
| `case`, `split` | Name of the case, and `development` or `held_out` |
| `kind` | `hardware`, `synthetic`, or `derived` for a part of a recording |
| `group`, `source` | Board boot or template, and the capture or template it was made from |
| `input_sha256`, `answer_sha256` | Hashes of what a policy sees and of the answer key |

[dataset.py](../bench/dataset.py) builds a new database, makes every case from it again and compares
the result with the files. It reports a problem if

- a file is missing or cannot be read,
- a case, an answer, the manifest or the evidence differs from the frozen version,
- an answer does not fit its evidence,
- a policy could read the origin or the answer in a case,
- two cases differ in nothing but their numbering, or
- a board boot or a template is on both sides.

A frozen version is never edited. A changed dataset gets the next version number.

Held out does not mean unseen by everyone. The counts of the held-out captures were known before
the split, and the held-out cases were written together with these checks. They are unseen only
for the person who writes the rules.

## Final evaluation

[final.py](../bench/final.py) lets every method answer the held-out cases once. Before that, it freezes
the 14 files that decide the result in `final.json`.

| Field | Meaning |
|---|---|
| `frozen` | Time of the freeze, in UTC |
| `files` | SHA-256 of each file, by name |

Nothing runs if one of these files is different. They can be frozen again as long as no held-out
case has an answer. After that, the report names every file that changed.

| File in `bench/results/final` | Content |
|---|---|
| `rules.json` | The answers of the rules, as `batch.py` saves them, with the time in `started` |
| `model-1.jsonl` | The requests, replies and answers of the model, as `live.py` saves them |

A run that was cut off goes on in the next file, such as `model-2.jsonl`, and asks only what has no
answer yet. All files together stay within the agreed limit.

## Example

| | `day7/sync-a-v2` | `day7/sync-a` |
|---|---|---|
| `complete` | true | true |
| `raw_bytes` | 39,745 | 0 |
| `frames` | 828 | 0 |
| `capture_state` | `framed` | `empty` |
| `boot_id` | 1921926417, read from its frames | null |
| `sequence` | One segment, 941 to 1768 | None |
| `errors` | 1 byte at offset 39744, `A5` | None |
| `summary` file | `present`, `7f7866b9…` | `present`, `ebe55019…` |
| `raw` file | `verified`, `d11bf89d…` | `unrecorded`, null |
| `samples` and `errors` files | `hash_only` | `unrecorded`, null |

Both captures report `complete: true`. Only the counts tell them apart.

## Not covered yet

- The counts that the board keeps itself, such as `dropped`. They are stored, but no rule
  uses them yet.
- Time between frames. Each segment keeps its start and end, but no rule looks at them.
- A damaged frame at the start or the end of a recording, or where no number was skipped. The
  rules look it up, but find nothing to say about it.
- Stray bytes right behind a damaged frame. They are in the same row, so the rules count them as
  damaged. 48 of them can hide a frame that never arrived.
- A frame with a wrong first or second byte. It does not look like a frame, so the rules call its
  number missing and its bytes stray, although it did arrive.
