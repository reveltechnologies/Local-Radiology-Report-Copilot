"""Command line: python -m eval [--reports N] [--seed S]"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Make src/ importable when run from a checkout without installing the package.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from eval.generate import generate_reports  # noqa: E402
from eval.metrics import evaluate  # noqa: E402
from linter import Linter  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m eval", description=__doc__)
    parser.add_argument("--reports", type=int, default=200, help="number of clean synthetic reports")
    parser.add_argument("--seed", type=int, default=0, help="random seed")
    args = parser.parse_args()

    reports = generate_reports(args.reports, args.seed)
    results = evaluate(reports, Linter())
    print(f"Layer 1 linter on {args.reports} synthetic reports (seed {args.seed})\n")
    print(results.format_table())


if __name__ == "__main__":
    main()
