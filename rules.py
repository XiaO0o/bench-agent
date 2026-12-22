"""Rules that judge one capture from its counts. They see no name, file or database."""

# A clean capture has 0 in each of these.
CHECKS = {
    "missing_seq": "sequence numbers that were skipped",
    "excluded": "intervals broken by a gap, a repeat, a late frame or a restart",
    "bad_crc": "frames with a wrong checksum",
    "unparsed_bytes": "bytes outside any valid frame",
}


def judge(counts):
    """Return a verdict and the names of the counts it rests on. None means nobody counted."""
    found = []
    unknown = []
    for name in CHECKS:
        value = counts[name]
        if value is None:
            unknown.append(name)
        elif value > 0:
            found.append(name)

    if found:
        return "anomaly", found
    if counts["frames"] is None or counts["frames"] == 0:
        return "inconclusive", ["raw_bytes", "frames"]
    if unknown:
        return "inconclusive", unknown
    return "no_anomaly", ["frames", *CHECKS]
