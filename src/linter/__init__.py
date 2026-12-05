"""Error linter for Turkish radiology reports. It only flags; it never edits the report.

The editor calls `lint(report, context)`. Layer 1 (rules) runs here; Layer 2 (the
semantic model check) is phase 6.
"""

from __future__ import annotations

from linter.analysis import analyze
from linter.measurements import Limit, load_limits
from linter.rules import laterality, measurements, negation, sex_anatomy
from linter.vocabulary import Vocabulary, load_vocabulary
from core.types import Issue, ReportContext

__all__ = ["Linter", "configure", "lint"]


class Linter:
    def __init__(self, vocabulary: Vocabulary | None = None, limits: tuple[Limit, ...] | None = None):
        self.vocabulary = vocabulary if vocabulary is not None else load_vocabulary()
        self.limits = limits if limits is not None else load_limits()

    def lint(self, report: str, context: ReportContext) -> list[Issue]:
        clauses = analyze(report, self.vocabulary)
        found = [
            *laterality.check(clauses, self.vocabulary),
            *sex_anatomy.check(clauses, context, self.vocabulary),
            *measurements.check(report, clauses, self.limits),
            *negation.check(clauses, self.vocabulary),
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
