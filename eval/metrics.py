"""Scoring: precision and recall per rule, and false flags per clean report.

- A flag is a true positive when its rule group matches the injected error and its
  span overlaps an expected span; any other flag is a false positive.
- Errors of the "semantic" group (reworded contradictions) have no rule of their own:
  a flag of any rule that overlaps them counts.
- `any_rule=True` lets any flag count for any error. It scores a single checker, such
  as Layer 2, on every error type.
- Recall counts expected spans that at least one accepted flag overlaps.
- Every flag on a clean report is a false flag.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Iterable, Protocol

from core.types import Issue, ReportContext
from eval.generate import SyntheticReport
from eval.inject import KINDS, apply_injection

RULES = ("laterality", "negation", "measurement", "sex_anatomy", "spelling", "semantic")


class _Linter(Protocol):
    def lint(self, report: str, context: ReportContext) -> list[Issue]: ...


def rule_group(rule_id: str) -> str:
    for group in ("measurement", "semantic"):
        if rule_id.startswith(group + "_"):
            return group
    return rule_id


def _overlaps(issue: Issue, span: tuple[int, int]) -> bool:
    return issue.start < span[1] and span[0] < issue.end


@dataclass
class Results:
    expected: Counter[str] = field(default_factory=Counter)  # per rule
    found: Counter[str] = field(default_factory=Counter)
    expected_by_kind: Counter[str] = field(default_factory=Counter)
    found_by_kind: Counter[str] = field(default_factory=Counter)
    true_flags: Counter[str] = field(default_factory=Counter)
    false_flags: Counter[str] = field(default_factory=Counter)
    clean_flags: Counter[str] = field(default_factory=Counter)
    clean_reports: int = 0
    any_rule: bool = False

    def _accepts(self, issue: Issue, rule: str) -> bool:
        return self.any_rule or rule == "semantic" or rule_group(issue.rule_id) == rule

    def add_case(self, kind: str, rule: str, expected: Iterable[tuple[int, int]], issues: list[Issue]) -> None:
        spans = list(expected)
        for span in spans:
            hit = any(self._accepts(i, rule) and _overlaps(i, span) for i in issues)
            self.expected[rule] += 1
            self.expected_by_kind[kind] += 1
            self.found[rule] += hit
            self.found_by_kind[kind] += hit
        for issue in issues:
            group = rule_group(issue.rule_id)
            if self._accepts(issue, rule) and any(_overlaps(issue, s) for s in spans):
                self.true_flags[group] += 1
            else:
                self.false_flags[group] += 1

    def add_clean(self, issues: list[Issue]) -> None:
        self.clean_reports += 1
        for issue in issues:
            group = rule_group(issue.rule_id)
            self.clean_flags[group] += 1
            self.false_flags[group] += 1

    def recall(self, rule: str) -> float | None:
        return self.found[rule] / self.expected[rule] if self.expected[rule] else None

    def recall_by_kind(self, kind: str) -> float | None:
        n = self.expected_by_kind[kind]
        return self.found_by_kind[kind] / n if n else None

    def precision(self, rule: str) -> float | None:
        flags = self.true_flags[rule] + self.false_flags[rule]
        return self.true_flags[rule] / flags if flags else None

    def false_flags_per_clean_report(self, rule: str | None = None) -> float:
        if not self.clean_reports:
            return 0.0
        flags = sum(self.clean_flags.values()) if rule is None else self.clean_flags[rule]
        return flags / self.clean_reports

    def format_table(self) -> str:
        lines = [
            f"{'Rule':<14}{'Errors':>8}{'Found':>8}{'Recall':>8}{'Flags':>8}{'Precision':>11}{'False/clean':>13}",
        ]
        for rule in RULES:
            flags = self.true_flags[rule] + self.false_flags[rule]
            lines.append(
                f"{rule:<14}{self.expected[rule]:>8}{self.found[rule]:>8}{_pct(self.recall(rule)):>8}"
                f"{flags:>8}{_pct(self.precision(rule)):>11}{self.false_flags_per_clean_report(rule):>13.2f}"
            )
        lines += ["", f"{'Error type':<24}{'Errors':>8}{'Found':>8}{'Recall':>8}"]
        for kind in (k for k in KINDS if self.expected_by_kind[k]):
            lines.append(
                f"{kind:<24}{self.expected_by_kind[kind]:>8}{self.found_by_kind[kind]:>8}"
                f"{_pct(self.recall_by_kind(kind)):>8}"
            )
        lines += [
            "",
            f"Clean reports: {self.clean_reports}, "
            f"false flags per clean report: {self.false_flags_per_clean_report():.2f}",
        ]
        return "\n".join(lines)


def _pct(value: float | None) -> str:
    return "-" if value is None else f"{value:.0%}"


def evaluate(
    reports: list[SyntheticReport],
    linter: _Linter,
    *,
    kinds: Iterable[str] | None = None,
    any_rule: bool = False,
) -> Results:
    """Lint every clean report and every injected copy. `kinds` limits the error types."""
    wanted = set(KINDS if kinds is None else kinds)
    results = Results(any_rule=any_rule)
    for report in reports:
        results.add_clean(linter.lint(report.text, report.context))
        for injection in report.injections:
            if injection.kind not in wanted:
                continue
            text, context = apply_injection(report, injection)
            results.add_case(injection.kind, injection.rule, injection.expected, linter.lint(text, context))
    return results
