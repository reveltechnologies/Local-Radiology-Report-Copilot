"""Labeled Bulgular/Sonuç pairs for measuring the Layer 2 semantic check.

    python -m eval.cases [--split dev|test|all] [--model qwen3.5-2b] [--threads N] [--ids]

Each case in `layer2_cases.toml` is one synthetic Bulgular section with several possible
Sonuç sentences, each labeled as a contradiction or as fine, with a kind. A report is
built for every sentence ("Bulgular:\\n...\\nSonuç:\\n<sentence>") and checked; a
sentence counts as flagged when a flag starts in Sonuç. Layer 1 runs on the same reports
for comparison.

Split: improve the prompt on "dev" only; run "test" once at the end. Only numbers and
case ids are printed, never report text.
"""

from __future__ import annotations

import argparse
import sys
import time
import tomllib
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from core.sections import parse_report  # noqa: E402
from core.types import Issue, ReportContext, SectionKind  # noqa: E402

CASES_FILE = Path(__file__).with_name("layer2_cases.toml")
SPLITS = ("dev", "test")
CONTRADICTION_KINDS = (
    "plain_negation",  # Bulgular negates it, Sonuç asserts it with the same words
    "reworded_negation",  # ... with other words (a synonym or medical term)
    "denies_finding",  # Sonuç denies what Bulgular reports
    "finding_in_normal_organ",  # Bulgular calls the organ normal, Sonuç gives it a finding
    "normal_despite_finding",  # Sonuç calls normal what Bulgular describes as abnormal
    "side",  # the other side (sağ / sol / bilateral)
    "changed_detail",  # another location, degree or kind (partial -> complete tear)
)
FINE_KINDS = (
    "summary",  # a shorter or interpreted restatement
    "medical_term",  # the medical term for what Bulgular describes
    "negative_repeat",  # repeats a negative finding, perhaps in other words
    "recommendation",  # a follow-up that fits the findings
    "hedge",  # "cannot be excluded"
    "normal",  # a normal study called normal
    "other_organ",  # the same finding where Bulgular reports it, though negated elsewhere
)
_CASE_KEYS = {"id", "split", "scan", "findings", "conclusion"}
_CONCLUSION_KEYS = {"text", "contradiction", "kind"}


@dataclass(frozen=True, slots=True)
class Conclusion:
    text: str
    contradiction: bool
    kind: str


@dataclass(frozen=True, slots=True)
class Case:
    id: str
    split: str
    scan: str
    findings: str
    conclusions: tuple[Conclusion, ...]


def load_cases(path: Path = CASES_FILE, split: str | None = None) -> list[Case]:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    cases: list[Case] = []
    seen: set[str] = set()
    for number, item in enumerate(data.get("case", []), start=1):
        where = f"{path.name}: case {number}"
        unknown = set(item) - _CASE_KEYS
        if unknown:
            raise ValueError(f"{where}: unknown keys {sorted(unknown)}")
        case_id = item.get("id")
        if not isinstance(case_id, str) or not case_id:
            raise ValueError(f"{where}: 'id' is required")
        if case_id in seen:
            raise ValueError(f"{where}: duplicate id {case_id!r}")
        seen.add(case_id)
        if item.get("split") not in SPLITS:
            raise ValueError(f"{where}: 'split' must be one of {SPLITS}")
        findings = item.get("findings")
        if not isinstance(findings, str) or not findings.strip():
            raise ValueError(f"{where}: 'findings' is required")
        conclusions = tuple(_conclusion(f"{where}, conclusion {n}", c) for n, c in enumerate(item.get("conclusion", []), 1))
        if not conclusions:
            raise ValueError(f"{where}: needs at least one conclusion")
        cases.append(Case(case_id, item["split"], str(item.get("scan", "")), findings.strip(), conclusions))
    return [c for c in cases if split is None or c.split == split]


def _conclusion(where: str, item: dict) -> Conclusion:
    unknown = set(item) - _CONCLUSION_KEYS
    if unknown:
        raise ValueError(f"{where}: unknown keys {sorted(unknown)}")
    text, label, kind = item.get("text"), item.get("contradiction"), item.get("kind")
    if not isinstance(text, str) or not text.strip() or not isinstance(label, bool):
        raise ValueError(f"{where}: needs 'text' and 'contradiction' (true or false)")
    if kind not in (CONTRADICTION_KINDS if label else FINE_KINDS):
        raise ValueError(f"{where}: kind {kind!r} does not fit contradiction = {str(label).lower()}")
    return Conclusion(text.strip(), label, kind)


def report_text(findings: str, sentence: str) -> str:
    return f"Bulgular:\n{findings}\nSonuç:\n{sentence}\n"


@dataclass
class Score:
    total: Counter[str] = field(default_factory=Counter)  # sentences per kind
    flagged: Counter[str] = field(default_factory=Counter)
    misses: list[str] = field(default_factory=list)  # ids of contradictions not flagged
    false_flags: list[str] = field(default_factory=list)  # ids of fine sentences flagged
    seconds: float = 0.0

    def _sum(self, counter: Counter[str], kinds: tuple[str, ...]) -> int:
        return sum(counter[k] for k in kinds)

    def recall(self) -> float | None:
        n = self._sum(self.total, CONTRADICTION_KINDS)
        return self._sum(self.flagged, CONTRADICTION_KINDS) / n if n else None

    def false_flag_rate(self) -> float | None:
        n = self._sum(self.total, FINE_KINDS)
        return self._sum(self.flagged, FINE_KINDS) / n if n else None

    def precision(self) -> float | None:
        right = self._sum(self.flagged, CONTRADICTION_KINDS)
        flags = right + self._sum(self.flagged, FINE_KINDS)
        return right / flags if flags else None


def score(cases: list[Case], check: Callable[[str], list[Issue]]) -> Score:
    """`check(report)` returns flags; a sentence is flagged when a flag starts in Sonuç."""
    result = Score()
    started = time.perf_counter()
    for case in cases:
        for number, conclusion in enumerate(case.conclusions, start=1):
            report = report_text(case.findings, conclusion.text)
            (sonuc,) = parse_report(report).sections_of(SectionKind.SONUC)
            hit = any(sonuc.body.start <= issue.start < sonuc.body.end for issue in check(report))
            result.total[conclusion.kind] += 1
            result.flagged[conclusion.kind] += hit
            if hit != conclusion.contradiction:
                (result.misses if conclusion.contradiction else result.false_flags).append(f"{case.id}/{number}")
    result.seconds = time.perf_counter() - started
    return result


def summary(layer2: Score, layer1: Score | None = None, *, show_ids: bool = False) -> str:
    def pct(value: float | None) -> str:
        return "-" if value is None else f"{value:.0%}"

    lines = [f"{'Kind':<26}{'Sentences':>10}{'Layer 2':>9}{'Layer 1':>9}"]
    for title, kinds in (("Contradictions (flag wanted)", CONTRADICTION_KINDS), ("Fine (no flag wanted)", FINE_KINDS)):
        lines.append(title)
        for kind in kinds:
            if layer2.total[kind]:
                l1 = f"{layer1.flagged[kind]:>9}" if layer1 else f"{'':>9}"
                lines.append(f"  {kind:<24}{layer2.total[kind]:>10}{layer2.flagged[kind]:>9}{l1}")
    lines += [
        "",
        f"Recall on contradictions:     Layer 2 {pct(layer2.recall())}"
        + (f", Layer 1 {pct(layer1.recall())}" if layer1 else ""),
        f"False flags on fine sentences: Layer 2 {pct(layer2.false_flag_rate())}"
        + (f", Layer 1 {pct(layer1.false_flag_rate())}" if layer1 else ""),
        f"Precision:                    Layer 2 {pct(layer2.precision())}"
        + (f", Layer 1 {pct(layer1.precision())}" if layer1 else ""),
    ]
    if show_ids:
        lines += ["", f"Missed: {' '.join(layer2.misses) or '-'}", f"False flags: {' '.join(layer2.false_flags) or '-'}"]
    return "\n".join(lines)


def main() -> None:
    from linter import Linter
    from linter.semantic import DEFAULT_MODEL, load_checker

    parser = argparse.ArgumentParser(prog="python -m eval.cases", description=__doc__)
    parser.add_argument("--split", choices=(*SPLITS, "all"), default="dev")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="model id from autocomplete/models.toml")
    parser.add_argument("--threads", type=int, default=None, help="CPU threads for llama.cpp")
    parser.add_argument("--ids", action="store_true", help="list the ids of missed and false flags")
    args = parser.parse_args()

    cases = load_cases(split=None if args.split == "all" else args.split)
    linter = Linter()
    layer1 = score(cases, lambda report: linter.lint(report, ReportContext()))
    checker = load_checker(args.model, n_threads=args.threads)
    layer2 = score(cases, lambda report: checker.check(report, ReportContext(), final=True))
    sentences = sum(layer2.total.values())
    print(f"Layer 2 ({args.model}) on {len(cases)} cases, {sentences} Sonuç sentences "
          f"(split {args.split}), {layer2.seconds:.0f} s\n")
    print(summary(layer2, layer1, show_ids=args.ids))
    stats = checker.stats
    print(f"\nModel calls: {stats.calls}, answers dropped for quotes not in the report: {stats.discarded}, "
          f"unusable answers: {stats.failed}")


if __name__ == "__main__":
    main()
