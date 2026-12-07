"""Local web page for trying the autocomplete and the linter by hand.

    python -m playground

A test tool, not the report editor (that is the teammate's part). It listens on
127.0.0.1 only, keeps nothing on disk and logs no report text.
"""

import sys
from pathlib import Path

# Make src/ importable when run from a checkout without installing the package.
_SRC = str(Path(__file__).resolve().parent.parent / "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)
