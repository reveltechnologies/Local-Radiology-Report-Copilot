"""Tests for the laptop benchmark: it runs, prints numbers only, and survives missing models."""

from __future__ import annotations

from autocomplete.model import ModelUnavailable
from core.normalize import turkish_lower
from eval import benchmark
from eval.generate import generate_reports
from eval.resources import total_ram_mb
from linter.semantic import SemanticChecker


class FakeCompletion:
    def __init__(self):
        self.calls = 0

    def complete(self, prompt, *, max_tokens, stop, should_stop=None, **kwargs) -> str:
        self.calls += 1
        return " doğal"


class FakeConstrained:
    def complete_constrained(self, prompt, *, grammar, max_tokens, should_stop=None, prefixes=()) -> str:
        return '{"contradiction": false}'


def _unavailable():
    raise ModelUnavailable("model file not found: x.gguf")


def _report_words() -> set[str]:
    """Distinctive words of the synthetic reports the benchmark types."""
    words = set()
    for seed in (0, 1000, 2000, 3000):
        for report in generate_reports(5, seed=seed):
            words |= {turkish_lower(w.strip(".,:;")) for w in report.text.split() if len(w) >= 7}
    return words


def _leaked(lines: list[str]) -> list[str]:
    printed = turkish_lower("\n".join(lines))
    return sorted(w for w in _report_words() if w in printed)


def test_percentile() -> None:
    assert benchmark.percentile([], 0.95) == 0.0
    assert benchmark.percentile([3, 1, 2], 0.5) == 2
    assert benchmark.percentile(list(range(100)), 0.95) == 95


def test_total_ram_is_known_here() -> None:
    ram = total_ram_mb()
    assert ram is None or ram > 256


def test_typing_positions_are_after_a_space_or_inside_a_word() -> None:
    text = "Karaciğer boyutu normaldir ve kontur düzgündür."
    for position in benchmark._typing_positions(text):
        assert text[position - 1] == " " or text[position - 3] == " "


def test_rules_and_autocomplete_section() -> None:
    lines = benchmark.rules_and_autocomplete(history_reports=5, filler=200, test_reports=2)
    text = "\n".join(lines)
    assert "word mode" in text and "sentence mode" in text
    assert "target p95 < 20 ms" in text
    assert "Layer 1 check of a whole report" in text
    assert _leaked(lines) == []


def test_completion_model_section() -> None:
    fake = FakeCompletion()
    lines = benchmark.completion_model(lambda: fake, "fake", calls=5)
    assert fake.calls >= 5  # warm-up plus the timed calls
    assert any("Suggestion (5 model calls)" in line for line in lines)
    assert _leaked(lines) == []


def test_semantic_section() -> None:
    lines = benchmark.semantic_model(lambda: SemanticChecker(FakeConstrained()), "fake", reports=2)
    assert any("per conclusion sentence" in line for line in lines)
    assert any("Warm-up" in line for line in lines)
    assert any("First report after the warm-up" in line for line in lines)
    cold = benchmark.semantic_model(lambda: SemanticChecker(FakeConstrained()), "fake", reports=1, warm_up=False)
    assert not any("Warm-up" in line for line in cold)
    assert any("First report without a warm-up" in line for line in cold)
    assert any("whole report" in line and "(2 reports)" in line for line in lines)
    assert _leaked(lines) == []


def test_missing_models_are_reported_not_raised() -> None:
    assert "Not available" in benchmark.completion_model(_unavailable, "x", calls=3)[-1]
    assert "Not available" in benchmark.semantic_model(_unavailable, "x", reports=1)[-1]


def test_command_line_without_models(capsys) -> None:
    benchmark.main(["--history-reports", "3", "--filler", "100", "--test-reports", "1"])
    out = capsys.readouterr().out
    assert out.startswith("Computer\n")
    assert "Rules and autocomplete (no model)" in out
    assert "Autocomplete model" not in out
    assert out.rstrip().endswith("no report text.")
