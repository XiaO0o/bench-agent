# The final evaluation, checked by hand

The author of the rules opened the 8 held-out cases for the first time after every method had
answered them, and then checked each one against its evidence, which `python3 -B bench/diagnose.py CASE`
shows. The answers were on the screen by then, so this is a check and not a second blind answer. The
scores are in [the report](../reports/final.md).

| Case | What the evidence shows | Answer key | Rules |
|---|---|---|---|
| Q | 39755 bytes hold 828 frames of 48 bytes. The other 11 bytes are 10 at the start and 1 at the end | holds | right |
| R | The numbers jump from 1035 to 1040 and from 1043 to 1048. The 8 numbers between them never arrive | holds | right |
| S, T | `missing_seq`, `excluded`, `bad_crc` and `unparsed_bytes` are all 0 | holds | right |
| U | 904 to 906 are skipped, but arrive for the first time after 907 and 908, so they are late | holds | right |
| V | The numbers fall from 36 to 0 because the board restarted. After the restart, 3 and 4 never arrive | holds | right |
| W | Between 66 and 69 lie two pieces of 48 bytes, one with a wrong header and one with a wrong checksum. So 67 and 68 very likely arrived, but damaged | holds | wrong |
| X | 23 to 25 had arrived as arrivals 4 to 6, so arrivals 7 to 9 are repeats and not late | holds | right |

None of the 32 answers names a cause. This evidence could not show one.

For the recorded cases Q, R, S and T, the assistant also read these numbers from the original files
of the sensor project, without the code of this project. All of them are the same.

## Why the rules got W wrong

The frozen version of `damaged_frames()` only accepted a damaged frame if exactly one number was
skipped at that place. The number after the gap had to be the number before it plus 2.

| Case | Numbers around the gap | Damaged frames in it | Recognized |
|---|---|---|---|
| M, development | 49 to 51 | 1 | yes |
| N, development | 509 to 511 | 1 | yes |
| W, held out | 66 to 69 | 2 | no |

So the rules reported 67 and 68 as missing. No development case has two damaged frames in a row, so
a score of 16 out of 16 there did not show this. Both versions of the model that can look things up
got W right.

## The fix, and why the score stays

The score stays 7 of 8. `git show dcb80ed:rules.py` prints the frozen rules that earned it.

After the first answers were in Git, the rule was changed. It now adds up the bytes of the damaged
frames in a gap. If they make at least one frame of 48 bytes for each number that is missing there,
all these frames did arrive. If they make less, all the numbers stay missing, because nobody can
tell which one arrived. Counting the rows instead would be wrong: the decoder can split one damaged
frame into two rows.

The fixed rules get all 8 cases right, and [test_rules.py](../tests/test_rules.py) checks this. But these
cases are no longer new to them. They can only show that something got worse. How well the fixed
rules do on new recordings is not known.

## One mistake in the report

The first version of the report counted case R as made up. R is a part of the recording
`day8/stress-b`. The report knew only whole recordings and made-up cases, and no development case is
such a part, so no test noticed. This was corrected after the run, and a test now checks it. No
answer and no score changed.
