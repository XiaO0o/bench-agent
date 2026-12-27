"""Unchanged copies of host/decoder.py and host/timing.py from stm32-sensorbench 93958ff.

They need nothing but the standard library. A test checks that they stay as they are.
"""

import sys

if sys.version_info < (3, 10):  # The decoder cannot be loaded before that.
    raise SystemExit("This needs Python 3.10 or newer. This is Python {}.{}.{}, in {}".format(
        *sys.version_info[:3], sys.executable))
