"""Error linter for Turkish radiology reports. It only flags; it never edits the report.

The editor calls `lint(report, context)`: Layer 1, the fast rules, safe on every keystroke.

Layer 2, the semantic model check, is separate and off by default. After
`configure_semantic(linter.semantic.load_checker())`, call `semantic_check(report, context)`
when a sentence is finished or the report is finalized, never on every keystroke.
`semantic_check` is an addition to the interface contract: agree on it with the editor side.
"""

from __future__ import annotations

from collections.abc import Callable

from linter.analysis import analyze
from linter.measurements import Limit, load_limits
from linter.rules import laterality, measurements, negation, sex_anatomy, spelling
from linter.semantic import SemanticChecker
from linter.spelling import Speller
from linter.vocabulary import Vocabulary, load_vocabulary
from core.terms import load_common_words, load_terms
from core.types import Issue, ReportContext

__all__ = ["Linter", "configure", "configure_semantic", "lint", "semantic_check"]


class Linter:
    def __init__(
        self,
        vocabulary: Vocabulary | None = None,
        limits: tuple[Limit, ...] | None = None,
        speller: Speller | None = None,
    ):
        self.vocabulary = vocabulary if vocabulary is not None else load_vocabulary()
        self.limits = limits if limits is not None else load_limits()
        self.speller = speller if speller is not None else Speller(load_terms(), load_common_words())

    def lint(self, report: str, context: ReportContext) -> list[Issue]:
        clauses = analyze(report, self.vocabulary)
        found = [
            *laterality.check(clauses, self.vocabulary),
            *sex_anatomy.check(clauses, context, self.vocabulary),
            *measurements.check(report, clauses, self.limits),
            *negation.check(clauses, self.vocabulary),
            *spelling.check(report, clauses, self.speller),
        ]
        unique = dict.fromkeys(found)
        return sorted(unique, key=lambda i: (i.start, i.end, i.rule_id))


_linter: Linter | None = None


def configure(linter: Linter | None) -> Linter | None:
    """Set the linter used by `lint`. Returns the previous one. None restores the default."""
    global _linter
    previous, _linter = _linter, linter
    return previous


def lint(report: str, context: ReportContext) -> list[Issue]:
    global _linter
    if _linter is None:
        _linter = Linter()
    return _linter.lint(report, context)


_semantic: SemanticChecker | None = None  # Layer 2 is off until configured


def configure_semantic(checker: SemanticChecker | None) -> SemanticChecker | None:
    """Turn Layer 2 on with a checker, or off with None. Returns the previous one."""
    global _semantic
    previous, _semantic = _semantic, checker
    return previous


def semantic_check(
    report: str,
    context: ReportContext,
    *,
    final: bool = False,
    should_stop: Callable[[], bool] | None = None,
) -> list[Issue]:
    """Layer 2 flags; an empty list while Layer 2 is off. Slow: seconds per new sentence."""
    if _semantic is None:
        return []
    return _semantic.check(report, context, final=final, should_stop=should_stop)
