"""Compare autocomplete models on held-out text: acceptance, latency and memory.

    python -m eval.model_compare --model qwen3.5-2b-base --synthetic 50
    python -m eval.model_compare --model qwen3.5-2b-base --texts eval/heldout --examples 3
    python -m eval.model_compare --model qwen3.5-2b-base --texts data/heldout --examples 3

The harness walks through each held-out report, stops after every space that has at
least three words before it on the line, and asks for a model suggestion using only the
text before that point. It goes through the full pipeline, so the safety filter applies.

`--examples N` gives the first N reports to the model as past reports and tests on the
rest. Templates and history are not used, so this measures the model alone.

- Coverage: share of stops where the model suggested something.
- Acceptance: share of suggestions that match the real continuation word for word
  (`___` matches the number or side it stands for).
- Matched words: words per suggestion that match before the first mismatch.
- Latency: time per suggestion call; memory: process RSS before and after loading.

Only aggregate numbers are printed. Report text is never printed or logged. Real
held-out reports must be anonymized and stay in the gitignored data/ folder.
"""

from __future__ import annotations

import argparse
import statistics
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

# Make src/ importable when run from a checkout without installing the package.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from autocomplete.model import CompletionModel, load_model  # noqa: E402
from autocomplete.model_fallback import MIN_PROB, ModelCompleter  # noqa: E402
from autocomplete.phrases import display_token  # noqa: E402
from autocomplete.suggest import Autocompleter  # noqa: E402
from core.types import ReportContext  # noqa: E402
from eval.generate import generate_reports  # noqa: E402
from eval.resources import current_rss_mb  # noqa: E402


def cut_points(text: str, min_words: int = 3) -> list[int]:
    """Positions right after a space with at least `min_words` words before it on the line."""
    cuts = []
    for i in range(1, len(text)):
        if text[i - 1] != " " or text[i].isspace():
            continue
        line_start = text.rfind("\n", 0, i) + 1
        if len(text[line_start:i].split()) >= min_words:
            cuts.append(i)
    return cuts


def accepted_words(suggestion: str, actual: str) -> int:
    """Leading suggestion words that match the real continuation (numbers and sides masked)."""
    expected = [display_token(w) for w in actual.split()]
    matched = 0
    for got, want in zip(suggestion.split(), expected):
        if got != want:
            break
        matched += 1
    return matched


@dataclass
class CompareResult:
    cuts: int = 0
    suggestions: int = 0
    accepted: int = 0
    matched_words: list[int] = field(default_factory=list)
    latencies: list[float] = field(default_factory=list)
    rss_before_mb: float | None = None
    rss_after_mb: float | None = None

    @property
    def coverage(self) -> float:
        return self.suggestions / self.cuts if self.cuts else 0.0

    @property
    def acceptance(self) -> float:
        return self.accepted / self.suggestions if self.suggestions else 0.0

    def latency_ms(self, quantile: float) -> float:
        if not self.latencies:
            return 0.0
        ordered = sorted(self.latencies)
        return ordered[min(len(ordered) - 1, int(len(ordered) * quantile))] * 1000

    def summary(self) -> str:
        mean_words = statistics.fmean(self.matched_words) if self.matched_words else 0.0
        lines = [
            f"Stops: {self.cuts}",
            f"Coverage: {self.coverage:.0%} ({self.suggestions} suggestions)",
            f"Acceptance: {self.acceptance:.0%} ({self.accepted} fully correct)",
            f"Matched words per suggestion: {mean_words:.2f}",
            f"Latency: p50 {self.latency_ms(0.5):.0f} ms, p95 {self.latency_ms(0.95):.0f} ms",
        ]
        if self.rss_before_mb is not None and self.rss_after_mb is not None:
            lines.append(
                f"Memory: {self.rss_before_mb:.0f} MB before loading, {self.rss_after_mb:.0f} MB after"
            )
        return "\n".join(lines)


def compare(
    model: CompletionModel,
    texts: list[str],
    *,
    context: ReportContext | None = None,
    max_cuts: int | None = None,
    context_chars: int = 1500,
    min_prob: float = MIN_PROB,
    examples: Sequence[str] = (),
) -> CompareResult:
    completer = ModelCompleter(model, context_chars=context_chars, min_prob=min_prob, examples=examples)
    completer.warm_up()
    engine = Autocompleter(mode="sentence", model=completer)
    context = context or ReportContext()
    result = CompareResult()
    for text in texts:
        for cut in cut_points(text):
            if max_cuts is not None and result.cuts >= max_cuts:
                return result
            result.cuts += 1
            start = time.perf_counter()
            suggestion = engine.suggest(text[:cut], cut, context)
            result.latencies.append(time.perf_counter() - start)
            if suggestion is None:
                continue
            line_end = text.find("\n", cut)
            actual = text[cut : len(text) if line_end == -1 else line_end]
            matched = accepted_words(suggestion.text, actual)
            result.suggestions += 1
            result.matched_words.append(matched)
            result.accepted += matched == len(suggestion.text.split())
    return result


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m eval.model_compare", description=__doc__)
    parser.add_argument("--model", required=True, help="model id from autocomplete/models.toml")
    parser.add_argument("--texts", type=Path, help="folder of anonymized .txt reports (in data/)")
    parser.add_argument("--synthetic", type=int, default=0, help="number of synthetic reports")
    parser.add_argument("--seed", type=int, default=1000, help="seed for synthetic reports")
    parser.add_argument("--max-cuts", type=int, default=300, help="stop after this many stops")
    parser.add_argument("--context-chars", type=int, default=1500, help="report characters in the prompt")
    parser.add_argument("--examples", type=int, default=0, help="use the first N reports as past reports")
    parser.add_argument("--min-prob", type=float, default=MIN_PROB, help="stop before words less sure than this")
    parser.add_argument("--threads", type=int, default=None, help="CPU threads for llama.cpp")
    args = parser.parse_args()

    texts: list[str] = []
    if args.texts:
        texts += [p.read_text(encoding="utf-8") for p in sorted(args.texts.glob("*.txt"))]
    if args.synthetic:
        texts += [r.text for r in generate_reports(args.synthetic, args.seed)]
    examples, texts = texts[: args.examples], texts[args.examples :]
    if not texts:
        parser.error("give --texts and/or --synthetic, with more reports than --examples")

    before = current_rss_mb()
    model = load_model(args.model, n_threads=args.threads)
    after = current_rss_mb()
    result = compare(model, texts, max_cuts=args.max_cuts, context_chars=args.context_chars,
                     min_prob=args.min_prob, examples=examples)
    result.rss_before_mb, result.rss_after_mb = before, after
    print(
        f"Model {args.model} on {len(texts)} held-out reports "
        f"(context {args.context_chars} chars, threads {args.threads or 'default'}, "
        f"{len(examples)} example reports, min prob {args.min_prob})\n"
    )
    print(result.summary())


if __name__ == "__main__":
    main()
