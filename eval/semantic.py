"""Evaluate the Layer 2 semantic check on synthetic reports with injected errors.

    python -m eval.semantic --model qwen3.5-2b --reports 20

Layer 2 sees only Bulgular and Sonuç, so it is scored on the error types that set them
against each other: swap_side, drop_negation, contradict_conclusion and
reworded_contradiction (which the Layer 1 rules miss by design). Any Layer 2 flag that
overlaps the injected error counts as found. Every clean report is also checked, for
false flags.

Slow: the model reads each new Bulgular once and then each new Sonuç sentence, taking
seconds per question on a CPU. Only aggregate numbers are printed, never report text.
"""

from __future__ import annotations

import argparse
import statistics
import sys
import time
from pathlib import Path

# Make src/ importable when run from a checkout without installing the package.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from core.types import Issue, ReportContext  # noqa: E402
from eval.generate import SyntheticReport, generate_reports  # noqa: E402
from eval.metrics import Results, evaluate  # noqa: E402
from linter.semantic import DEFAULT_MODEL, SemanticChecker, Stats, load_checker  # noqa: E402

LAYER2_KINDS = ("swap_side", "drop_negation", "contradict_conclusion", "reworded_contradiction")


class _Layer2:
    def __init__(self, checker: SemanticChecker):
        self.checker = checker

    def lint(self, report: str, context: ReportContext) -> list[Issue]:
        return self.checker.check(report, context, final=True)


def evaluate_layer2(
    checker: SemanticChecker, reports: list[SyntheticReport], kinds: tuple[str, ...] = LAYER2_KINDS
) -> Results:
    return evaluate(reports, _Layer2(checker), kinds=kinds, any_rule=True)


def summary(results: Results, stats: Stats) -> str:
    lines = [f"{'Error type':<24}{'Errors':>8}{'Found':>8}{'Recall':>8}"]
    for kind in LAYER2_KINDS:
        n = results.expected_by_kind[kind]
        if n:
            lines.append(f"{kind:<24}{n:>8}{results.found_by_kind[kind]:>8}{results.found_by_kind[kind] / n:>8.0%}")
    flags = results.true_flags["semantic"] + results.false_flags["semantic"]
    precision = results.precision("semantic")
    seconds = sorted(stats.seconds)
    lines += [
        "",
        f"Flags: {flags}, precision {'-' if precision is None else f'{precision:.0%}'}",
        f"Clean reports: {results.clean_reports}, "
        f"false flags per clean report: {results.false_flags_per_clean_report():.2f}",
        f"Model calls: {stats.calls} (cache hits {stats.cache_hits}), "
        f"contradictions dropped for quotes not in the report: {stats.discarded}",
    ]
    if seconds:
        p95 = seconds[min(len(seconds) - 1, int(len(seconds) * 0.95))]
        lines.append(f"Seconds per model call: median {statistics.median(seconds):.1f}, p95 {p95:.1f}")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m eval.semantic", description=__doc__)
    parser.add_argument("--model", default=DEFAULT_MODEL, help="model id from autocomplete/models.toml")
    parser.add_argument("--reports", type=int, default=20, help="number of clean synthetic reports")
    parser.add_argument("--seed", type=int, default=0, help="random seed")
    parser.add_argument("--threads", type=int, default=None, help="CPU threads for llama.cpp")
    args = parser.parse_args()

    checker = load_checker(args.model, n_threads=args.threads)
    started = time.perf_counter()
    results = evaluate_layer2(checker, generate_reports(args.reports, args.seed))
    print(f"Layer 2 ({args.model}) on {args.reports} synthetic reports (seed {args.seed}), "
          f"{time.perf_counter() - started:.0f} s\n")
    print(summary(results, checker.stats))


if __name__ == "__main__":
    main()
