"""Measure speed and memory on this computer, to check whether a target laptop is enough.

    python -m eval.benchmark                          # rules and autocomplete, no model needed
    python -m eval.benchmark --model                  # plus the autocomplete model
    python -m eval.benchmark --model --semantic       # plus Layer 2 (a few minutes)
    python -m eval.benchmark --model bilge-1b-base    # another model from models.toml

Everything runs on synthetic reports. Only numbers are printed, never report text, so
the output can be copied and sent back as it is.

The only fixed target is the phase 2 one: autocomplete without the model under 20 ms
(95th percentile) with 10,000 sentences in the history. The model numbers are for
comparison: the editor waits 250 ms after the last key before it asks the model.
"""

from __future__ import annotations

import argparse
import itertools
import os
import platform
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path

# Make src/ importable when run from a checkout without installing the package.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from autocomplete.history import HistoryIndex  # noqa: E402
from autocomplete.model import CompletionModel, ModelUnavailable, load_model  # noqa: E402
from autocomplete.model_fallback import ModelCompleter  # noqa: E402
from autocomplete.suggest import MODES, Autocompleter  # noqa: E402
from autocomplete.templates import load_templates  # noqa: E402
from core.types import ReportContext  # noqa: E402
from eval.generate import generate_reports  # noqa: E402
from eval.inject import apply_injection  # noqa: E402
from eval.model_compare import cut_points  # noqa: E402
from eval.resources import current_rss_mb, peak_rss_mb, total_ram_mb  # noqa: E402
from linter import Linter  # noqa: E402
from linter.semantic import DEFAULT_MODEL as SEMANTIC_MODEL  # noqa: E402
from linter.semantic import SemanticChecker, load_checker  # noqa: E402

COMPLETION_MODEL = "qwen3.5-2b-base"
TARGET_MS = 20.0  # phase 2: suggest() without the model, 95th percentile
EXAMPLES = Path(__file__).resolve().parent / "heldout"  # synthetic example reports


def percentile(values: Sequence[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(len(ordered) * q))] if ordered else 0.0


def _ms(seconds: Sequence[float]) -> str:
    return (f"median {percentile(seconds, 0.5) * 1000:.1f} ms, "
            f"p95 {percentile(seconds, 0.95) * 1000:.1f} ms, max {max(seconds, default=0) * 1000:.1f} ms")


def _s(seconds: Sequence[float]) -> str:
    return f"median {percentile(seconds, 0.5):.1f} s, p95 {percentile(seconds, 0.95):.1f} s"


def _mb(value: float | None) -> str:
    return "unknown" if value is None else f"{value:,.0f} MB"


# --- the computer -------------------------------------------------------------------

def computer() -> list[str]:
    lines = [
        "Computer",
        f"  System: {platform.platform()}",
        f"  CPU: {platform.processor() or platform.machine()}, {os.cpu_count()} logical cores",
        f"  RAM: {_mb(total_ram_mb())}",
        f"  Python: {platform.python_version()}",
    ]
    try:
        import llama_cpp

        lines.append(f"  llama-cpp-python: {llama_cpp.__version__}")
        info = llama_cpp.llama_print_system_info()
        lines.append(f"  llama.cpp CPU features: {info.decode('utf-8', 'replace').strip()}")
    except Exception:  # not installed, or an older version without these
        lines.append("  llama-cpp-python: not installed (models cannot run)")
    return lines


# --- rules and autocomplete without the model ----------------------------------------

def _filler_sentences(n: int) -> list[str]:
    """`n` distinct plausible sentences, to bring the history to a realistic size."""
    organs = ["Karaciğer", "Dalak", "Pankreas", "Safra kesesi", "Böbrek", "Üreter",
              "Mesane", "Aort", "Adrenal bez", "Mide", "Uterus", "Prostat"]
    findings = ["boyutu", "konturu", "dansitesi", "parankimi", "duvarı", "lümeni", "çevresi",
                "yağlı dokusu", "vasküler yapıları", "komşuluğu"]
    states = ["normaldir.", "doğaldır.", "homojendir.", "düzgündür.", "simetriktir.",
              "korunmuştur.", "olağandır.", "izlendi.", "belirgindir.", "yerindedir."]
    extras = ["", "ve", "olup", "ayrıca", "genel olarak", "kontrastlı serilerde",
              "kontrastsız serilerde", "geç fazda", "erken fazda", "portal fazda"]
    combos = itertools.product(organs, findings, extras, states)
    return [" ".join(w for w in combo if w) for combo in itertools.islice(combos, n)]


def _typing_positions(text: str) -> list[int]:
    """Where a typist might pause: after a space, and two letters into the next word."""
    positions = []
    for cut in cut_points(text):
        positions.append(cut)
        if cut + 2 <= len(text) and not any(c.isspace() for c in text[cut : cut + 2]):
            positions.append(cut + 2)
    return positions


def rules_and_autocomplete(history_reports: int, filler: int, test_reports: int) -> list[str]:
    lines = ["Rules and autocomplete (no model)"]

    started = time.perf_counter()
    linter = Linter()
    lines.append(f"  Linter ready in {time.perf_counter() - started:.2f} s")

    started = time.perf_counter()
    context = ReportContext(modality="BT", body_part="abdomen")
    history = HistoryIndex(min_count=1)
    for report in generate_reports(history_reports, seed=0):
        history.add_report(report.text, report.context)
    for sentence in _filler_sentences(filler):
        history.add_sentence(sentence, context)
    templates = load_templates()
    engines = {mode: Autocompleter(templates, history, mode=mode) for mode in MODES}
    lines.append(f"  Autocomplete ready in {time.perf_counter() - started:.2f} s "
                 f"(history of {len(history):,} sentences)")

    tests = generate_reports(max(2, test_reports + 1), seed=1000)
    for mode, engine in engines.items():
        timings = []
        for report in tests:
            for position in _typing_positions(report.text):
                started = time.perf_counter()
                engine.suggest(report.text[:position], position, report.context)
                timings.append(time.perf_counter() - started)
        # Typing the first report builds lookup tables, once: time it apart from the rest.
        first = len(_typing_positions(tests[0].text))
        warm_up, rest = timings[:first], timings[first:]
        verdict = "OK" if percentile(rest, 0.95) * 1000 < TARGET_MS else "TOO SLOW"
        lines.append(f"  Suggestion, {mode} mode ({len(rest):,} calls): {_ms(rest)}"
                     f"  [{verdict}, target p95 < {TARGET_MS:.0f} ms]")
        lines.append(f"    first report typed (builds lookup tables, once): slowest call "
                     f"{max(warm_up, default=0) * 1000:.0f} ms")

    items = [(r.text, r.context) for r in tests]
    items += [apply_injection(r, injection) for r in tests for injection in r.injections]
    timings = []
    for text, report_context in items:
        started = time.perf_counter()
        linter.lint(text, report_context)
        timings.append(time.perf_counter() - started)
    lines.append(f"  Layer 1 check of a whole report ({len(timings):,} reports): {_ms(timings)}")
    lines.append(f"  Memory in use: {_mb(current_rss_mb())}")
    return lines


# --- the autocomplete model -------------------------------------------------------------

class _Timed:
    """Wraps a completion model and times each call to it."""

    def __init__(self, model: CompletionModel):
        self.model = model
        self.seconds: list[float] = []

    def complete(self, prompt: str, **kwargs) -> str:
        started = time.perf_counter()
        try:
            return self.model.complete(prompt, **kwargs)
        finally:
            self.seconds.append(time.perf_counter() - started)


def completion_model(load: Callable[[], CompletionModel], name: str, calls: int) -> list[str]:
    lines = [f"Autocomplete model ({name})"]
    before = current_rss_mb()
    started = time.perf_counter()
    try:
        model = _Timed(load())
    except (ModelUnavailable, KeyError) as e:
        return lines + [f"  Not available: {e}"]
    lines.append(f"  Loaded in {time.perf_counter() - started:.1f} s, "
                 f"memory +{current_rss_mb() - before:,.0f} MB")

    examples = [p.read_text(encoding="utf-8") for p in sorted(EXAMPLES.glob("*.txt"))[:3]]
    completer = ModelCompleter(model, examples=examples)
    started = time.perf_counter()
    completer.warm_up()
    lines.append(f"  Warm-up (reads the example reports once) in {time.perf_counter() - started:.1f} s")
    model.seconds.clear()

    engine = Autocompleter(model=completer, mode="word")  # no templates or history: the model answers
    for report in generate_reports(max(1, calls // 10), seed=2000):
        for position in _typing_positions(report.text):
            if len(model.seconds) >= calls:
                break
            engine.suggest(report.text[:position], position, report.context)
    lines.append(f"  Suggestion ({len(model.seconds)} model calls): {_ms(model.seconds)}")
    lines.append("  (for comparison: the editor waits 250 ms after the last key before asking)")
    lines.append(f"  Memory in use: {_mb(current_rss_mb())}")
    return lines


# --- Layer 2 ------------------------------------------------------------------------------

def semantic_model(
    load: Callable[[], SemanticChecker], name: str, reports: int, *, warm_up: bool = True
) -> list[str]:
    lines = [f"Layer 2 check ({name})"]
    before = current_rss_mb()
    started = time.perf_counter()
    try:
        checker = load()
    except (ModelUnavailable, KeyError) as e:
        return lines + [f"  Not available: {e}"]
    lines.append(f"  Loaded in {time.perf_counter() - started:.1f} s, "
                 f"memory +{current_rss_mb() - before:,.0f} MB")
    if warm_up:
        checker.warm_up()
        lines.append(f"  Warm-up (reads the instructions once, in the background at startup): "
                     f"{checker.stats.warm_up_seconds:.1f} s")

    per_report = []
    first_calls = 0
    for number, report in enumerate(generate_reports(reports + 1, seed=3000)):
        started = time.perf_counter()
        checker.check(report.text, report.context, final=True)
        per_report.append(time.perf_counter() - started)
        if number == 0:
            first_calls = len(checker.stats.seconds)
    first = "after the warm-up" if warm_up else "without a warm-up (reads the instructions too)"
    lines.append(f"  First report {first}: {per_report[0]:.1f} s")
    sentences = checker.stats.seconds[first_calls:]
    lines.append(f"  Then per conclusion sentence ({len(sentences)} model calls): {_s(sentences)}")
    lines.append(f"  Then whole report, checked once at the end ({len(per_report) - 1} reports): "
                 f"{_s(per_report[1:])}")
    lines.append(f"  Memory in use: {_mb(current_rss_mb())}")
    return lines


# --- command line --------------------------------------------------------------------------

def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m eval.benchmark", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", nargs="?", const=COMPLETION_MODEL, default=None,
                        help=f"also time the autocomplete model (default id: {COMPLETION_MODEL})")
    parser.add_argument("--semantic", nargs="?", const=SEMANTIC_MODEL, default=None,
                        help=f"also time the Layer 2 model (default id: {SEMANTIC_MODEL})")
    parser.add_argument("--threads", type=int, default=None, help="CPU threads for llama.cpp")
    parser.add_argument("--history-reports", type=int, default=300, help="synthetic past reports")
    parser.add_argument("--filler", type=int, default=10_000, help="extra history sentences")
    parser.add_argument("--test-reports", type=int, default=30, help="reports typed for timing, after a first one")
    parser.add_argument("--model-calls", type=int, default=30, help="autocomplete model calls")
    parser.add_argument("--semantic-reports", type=int, default=3, help="Layer 2 reports timed after the first")
    parser.add_argument("--no-warm-up", action="store_true", help="time Layer 2 without its warm-up")
    args = parser.parse_args(argv)

    started = time.perf_counter()
    steps: list[Callable[[], list[str]]] = [
        computer,
        lambda: rules_and_autocomplete(args.history_reports, args.filler, args.test_reports),
    ]
    if args.model:
        steps.append(lambda: completion_model(
            lambda: load_model(args.model, n_threads=args.threads), args.model, args.model_calls))
    if args.semantic:
        steps.append(lambda: semantic_model(
            lambda: load_checker(args.semantic, n_threads=args.threads), args.semantic, args.semantic_reports,
            warm_up=not args.no_warm_up))
    for step in steps:
        print("\n".join(step()) + "\n", flush=True)
    print(f"Peak memory of this run: {_mb(peak_rss_mb())} (all parts loaded together)")
    print(f"Done in {time.perf_counter() - started:.0f} s. Only numbers above, no report text.")


if __name__ == "__main__":
    main()
