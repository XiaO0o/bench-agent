"""All tests. Run them in the main folder with: python3 -B -m unittest"""

import sys
from pathlib import Path

# The tests import the programs by name, just as the programs import each other.
sys.path.insert(0, str(Path(__file__).parents[1] / "bench"))
