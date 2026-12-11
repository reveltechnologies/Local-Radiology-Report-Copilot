"""Usage counts for a pilot: how often suggestions are taken, and what happens to warnings.

Only numbers are kept, under fixed names: never report text, words, positions or times.
The host (the editor, or the playground) reports what happened and saves `to_json()`
where it keeps its settings. This module writes nothing itself.

Suggestions: call `suggestion_shown(source, mode)` when ghost text appears and
`suggestion_accepted(source, mode)` when the user takes it (Tab).

Warnings: open one `ReportSession` per report with `start_report()`. Then call:
- `update(text, issues)` with each new Layer 1 result,
- `update(text, issues, layer="ai")` with each Layer 2 result,
- `dismiss(text, issue)` when the user chooses to ignore a warning,
- `finish(text, issues)` with the final text and its Layer 1 result.

Each warning shown is then counted once, as one of:
- fixed: no longer flagged at the end, because the text it pointed at was changed;
- dismissed: the user ignored it;
- left: still flagged at the end, untouched.
A Layer 1 warning counts as shown only if a second check still flags it. That way a flag
on a half-typed word, gone with the next letter, is not counted. Layer 2 warnings come
from a check the user asked for and count at once. At the end, a Layer 2 warning counts
as left if the text it pointed at is still in the report.

Within a session, warnings are told apart by a hash of their rule and flagged text. The
hash is held in memory only and never saved.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from datetime import date
from typing import Any, get_args

from core.types import Issue, SuggestionSource

VERSION = 1
MODES = ("word", "sentence")
SOURCES: tuple[str, ...] = get_args(SuggestionSource)
RULES = (
    "laterality",
    "negation",
    "sex_anatomy",
    "measurement_unit",
    "measurement_range",
    "spelling",
    "semantic_contradiction",
)
OTHER = "other"  # a rule this version does not know yet
OUTCOMES = ("shown", "fixed", "dismissed", "left")
LAYERS = ("rules", "ai")
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


class UsageCounter:
    def __init__(self) -> None:
        self.since: str | None = None  # the day of the first count, YYYY-MM-DD
        self.reports = 0
        self._suggestions = {m: {s: {"shown": 0, "accepted": 0} for s in SOURCES} for m in MODES}
        self._issues = {r: dict.fromkeys(OUTCOMES, 0) for r in (*RULES, OTHER)}

    # --- events -------------------------------------------------------------------------

    def suggestion_shown(self, source: str, mode: str) -> None:
        self._suggestion(source, mode)["shown"] += 1

    def suggestion_accepted(self, source: str, mode: str) -> None:
        self._suggestion(source, mode)["accepted"] += 1

    def start_report(self) -> ReportSession:
        return ReportSession(self)

    def merge(self, other: UsageCounter) -> None:
        """Add another counter's counts to this one, such as those of another computer."""
        for mode, by_source in other._suggestions.items():
            for source, counts in by_source.items():
                for name, value in counts.items():
                    self._suggestions[mode][source][name] += value
        for rule, counts in other._issues.items():
            for name, value in counts.items():
                self._issues[rule][name] += value
        self.reports += other.reports
        self.since = min((d for d in (self.since, other.since) if d), default=None)

    def _suggestion(self, source: str, mode: str) -> dict[str, int]:
        if mode not in MODES or source not in SOURCES:
            raise ValueError(f"mode must be one of {MODES} and source one of {SOURCES}")
        self._started()
        return self._suggestions[mode][source]

    def _count_issue(self, rule_id: str, outcome: str) -> None:
        self._started()
        counts = self._issues[rule_id if rule_id in RULES else OTHER]
        counts["shown"] += 1
        counts[outcome] += 1

    def _started(self) -> None:
        if self.since is None:
            self.since = date.today().isoformat()

    # --- saving -------------------------------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": VERSION,
            "since": self.since,
            "reports": self.reports,
            "suggestions": {m: {s: dict(c) for s, c in by.items()} for m, by in self._suggestions.items()},
            "issues": {r: dict(c) for r, c in self._issues.items()},
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=1)

    @classmethod
    def from_dict(cls, data: Any) -> UsageCounter:
        """Load saved counts. Anything but known names with whole numbers is refused."""
        _require(isinstance(data, dict) and set(data) == {"version", "since", "reports", "suggestions", "issues"},
                 "unexpected fields")
        _require(data["version"] == VERSION, "unknown version")
        since = data["since"]
        _require(since is None or (isinstance(since, str) and _DATE_RE.fullmatch(since)), "bad date")
        counter = cls()
        counter.since = since
        counter.reports = _count(data["reports"])
        suggestions = data["suggestions"]
        _require(isinstance(suggestions, dict) and set(suggestions) <= set(MODES), "unknown mode")
        for mode, by_source in suggestions.items():
            _require(isinstance(by_source, dict) and set(by_source) <= set(SOURCES), "unknown source")
            for source, counts in by_source.items():
                counter._suggestions[mode][source] = _counts(counts, ("shown", "accepted"))
        issues = data["issues"]
        _require(isinstance(issues, dict) and set(issues) <= {*RULES, OTHER}, "unknown rule")
        for rule, counts in issues.items():
            counter._issues[rule] = _counts(counts, OUTCOMES)
        return counter

    @classmethod
    def from_json(cls, text: str) -> UsageCounter:
        return cls.from_dict(json.loads(text))

    # --- reading ------------------------------------------------------------------------

    def summary(self) -> str:
        suggestion_rows = [
            (f"{mode} / {source}", c["shown"], c["accepted"])
            for mode, by in self._suggestions.items() for source, c in by.items() if c["shown"]
        ]
        issue_rows = [(rule, c) for rule, c in self._issues.items() if c["shown"]]
        if not (self.reports or suggestion_rows or issue_rows):
            return "No usage recorded yet."
        lines = [f"Usage since {self.since}: {self.reports} report{'s' * (self.reports != 1)} finished", ""]
        if suggestion_rows:
            lines.append(f"{'Suggestions (mode / source)':<30}{'Shown':>8}{'Taken':>8}{'Rate':>7}")
            for name, shown, accepted in suggestion_rows:
                lines.append(f"{name:<30}{shown:>8}{accepted:>8}{accepted / shown:>7.0%}")
            lines.append("")
        if issue_rows:
            lines.append(f"{'Warnings (rule)':<24}{'Shown':>7}{'Fixed':>7}{'Ignored':>9}{'Left':>6}{'Per report':>12}")
            for rule, c in issue_rows:
                per_report = f"{c['shown'] / self.reports:.2f}" if self.reports else "-"
                lines.append(f"{rule:<24}{c['shown']:>7}{c['fixed']:>7}{c['dismissed']:>9}{c['left']:>6}"
                             f"{per_report:>12}")
            lines += ["", "Fixed: the flagged text was changed. Ignored: dismissed by the user.",
                      "Left: still there when the report was finished: a false warning, or one",
                      "the user disagreed with. Many left or ignored warnings mean a rule needs work."]
        return "\n".join(lines).rstrip()


class ReportSession:
    """What happens to the warnings of one report. See the module docstring."""

    def __init__(self, counter: UsageCounter):
        self._counter = counter
        self._last_rules: set[int] = set()  # Layer 1 warnings of the previous check
        self._shown: dict[int, tuple[str, str]] = {}  # key -> (layer, rule_id)
        self._ai_lengths: dict[int, int] = {}  # Layer 2 key -> length of the flagged text
        self._dismissed: set[int] = set()
        self._done = False

    def update(self, text: str, issues: Iterable[Issue], *, layer: str = "rules") -> None:
        self._check_open()
        if layer not in LAYERS:
            raise ValueError(f"layer must be one of {LAYERS}")
        keys = {_key(text, issue): issue for issue in issues}
        if layer == "ai":
            for key, issue in keys.items():
                self._shown.setdefault(key, ("ai", issue.rule_id))
                self._ai_lengths[key] = issue.end - issue.start
            return
        for key in keys.keys() & self._last_rules:
            self._shown.setdefault(key, ("rules", keys[key].rule_id))
        self._last_rules = set(keys)

    def dismiss(self, text: str, issue: Issue, *, layer: str = "rules") -> None:
        self._check_open()
        key = _key(text, issue)
        self._shown.setdefault(key, (layer, issue.rule_id))
        if layer == "ai":
            self._ai_lengths[key] = issue.end - issue.start
        self._dismissed.add(key)

    def finish(self, text: str, issues: Iterable[Issue]) -> None:
        """Count every warning shown in this report. `issues`: Layer 1 on the final text."""
        issues = list(issues)
        self.update(text, issues)
        final = {_key(text, issue) for issue in issues}
        for key, (layer, rule_id) in self._shown.items():
            if key in self._dismissed:
                outcome = "dismissed"
            elif layer == "rules":
                outcome = "left" if key in final else "fixed"
            else:
                outcome = "left" if self._still_in(text, key, rule_id) else "fixed"
            self._counter._count_issue(rule_id, outcome)
        self._counter.reports += 1
        self._done = True

    def _still_in(self, text: str, key: int, rule_id: str) -> bool:
        length = self._ai_lengths[key]
        return any(hash((rule_id, text[i : i + length])) == key for i in range(len(text) - length + 1))

    def _check_open(self) -> None:
        if self._done:
            raise RuntimeError("this report is finished; start a new one")


def _key(text: str, issue: Issue) -> int:
    return hash((issue.rule_id, text[issue.start : issue.end]))


def _require(condition: object, message: str) -> None:
    if not condition:
        raise ValueError(f"usage data: {message}")


def _count(value: Any) -> int:
    _require(type(value) is int and value >= 0, "counts must be whole numbers")
    return value


def _counts(data: Any, names: tuple[str, ...]) -> dict[str, int]:
    _require(isinstance(data, dict) and set(data) == set(names), "unexpected count names")
    return {name: _count(data[name]) for name in names}
