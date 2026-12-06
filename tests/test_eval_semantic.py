"""Tests for the Layer 2 evaluation (python -m eval.semantic), with fake models."""

from eval.generate import generate_reports
from eval.semantic import LAYER2_KINDS, evaluate_layer2, summary
from linter.semantic import SemanticChecker

REPORTS = generate_reports(3, seed=11)


class Never:
    def complete_constrained(self, prompt, **kwargs):
        return '{"contradiction": false}'


class Inventor:
    """Always claims a contradiction, quoting text that is not in any report."""

    def complete_constrained(self, prompt, **kwargs):
        return '{"contradiction": true, "findings_quote": "uydurma bir cümle", "conclusion_quote": "başka bir cümle"}'


def test_layer2_kinds_are_the_bulgular_sonuc_errors() -> None:
    assert set(LAYER2_KINDS) == {"swap_side", "drop_negation", "contradict_conclusion", "reworded_contradiction"}


def test_a_silent_model_finds_nothing_and_flags_nothing() -> None:
    checker = SemanticChecker(Never())
    results = evaluate_layer2(checker, REPORTS)
    assert results.clean_reports == 3
    assert sum(results.found_by_kind.values()) == 0
    assert results.false_flags_per_clean_report() == 0
    assert set(+results.expected_by_kind) <= set(LAYER2_KINDS)
    assert checker.stats.calls > 0 and checker.stats.cache_hits > 0  # variants share sentences


def test_invented_quotes_never_become_flags() -> None:
    checker = SemanticChecker(Inventor())
    results = evaluate_layer2(checker, REPORTS)
    assert results.false_flags_per_clean_report() == 0
    assert checker.stats.flagged == 0 and checker.stats.discarded > 0


def test_summary_has_numbers_but_no_report_text() -> None:
    checker = SemanticChecker(Never())
    text = summary(evaluate_layer2(checker, REPORTS), checker.stats)
    assert "Model calls" in text and "reworded_contradiction" in text
    for word in ("böbrek", "izlendi", "Sonuç:"):
        assert word not in text
