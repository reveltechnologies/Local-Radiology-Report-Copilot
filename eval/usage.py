"""Show the usage counts kept by the playground (or by the editor, if it saves them too).

    python -m eval.usage                       # data/usage.json
    python -m eval.usage path/to/usage.json other/usage.json   # add up several computers

The file holds numbers only, so the output can be shared as it is.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Make src/ importable when run from a checkout without installing the package.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from core.usage import UsageCounter  # noqa: E402

DEFAULT_FILE = Path(__file__).resolve().parent.parent / "data" / "usage.json"


def combine(counters: list[UsageCounter]) -> UsageCounter:
    """Add up the counts of several computers; `since` is the earliest day."""
    total = UsageCounter.from_dict(counters[0].to_dict())
    for counter in counters[1:]:
        total.merge(counter)
    return total


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m eval.usage", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("files", nargs="*", type=Path, default=[DEFAULT_FILE], help="usage files")
    args = parser.parse_args(argv)
    counters = []
    for path in args.files:
        if not path.is_file():
            parser.exit(1, f"No usage file at {path}. Use the playground first, or give a path.\n")
        try:
            counters.append(UsageCounter.from_json(path.read_text(encoding="utf-8")))
        except ValueError as e:
            parser.exit(1, f"{path}: not a usage file ({e})\n")
    print(combine(counters).summary())


if __name__ == "__main__":
    main()
