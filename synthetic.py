"""Build serial streams byte by byte, for cases and tests that no recording can supply."""

from binascii import crc_hqx
from struct import pack

STEP = 19_231  # Microseconds between two frames at 52 Hz.


def record(kind, content):
    """Wrap 40 bytes of content into one valid 48-byte record. Kind 1 is a data frame."""
    body = pack("<BBH", 1, kind, 40) + content
    return b"\xA5\x5A" + body + pack("<H", crc_hqx(body, 0xFFFF))


def frame(seq, boot=7, at=None):
    """Build one data frame. Its board time follows from its number unless it is given."""
    return record(1, pack("<IIQ6i", boot, seq, STEP * seq if at is None else at, *range(6)))


def damaged(seq, byte=30, at=None):
    """Build a data frame with one flipped bit. Bytes 2 to 5 belong to the header."""
    data = bytearray(frame(seq, at=at))
    data[byte] ^= 1
    return bytes(data)


def stream(numbers):
    return b"".join(frame(number) for number in numbers)
