"""Error injection into correct synthetic reports.

Each `Injection` describes one error: the span of the clean text to replace, the
replacement, the rule expected to catch it, and the spans that rule should flag in
the changed text. The generator creates the injections while it writes the report,
so every expected span is exact.

Kinds:
  swap_side              Sonuç side word swapped (sağ <-> sol)          -> laterality
  drop_negation          Sonuç "X izlenmedi" becomes "X izlendi" while
                         Bulgular still negates X                       -> negation
  change_unit            mm <-> cm on a measurement                     -> measurement
  contradict_conclusion  Sonuç asserts a finding that Bulgular negates  -> negation
  swap_sex               patient sex flipped in a report that names
                         sex-specific organs                            -> sex_anatomy
  reworded_contradiction Sonuç asserts, in other words, a finding that
                         Bulgular negates ("Kolelitiazis mevcuttur."
                         vs "Safra kesesinde taş saptanmadı.")          -> semantic (any rule)
  misspell               two neighbouring letters of a known term in
                         Bulgular swapped ("Karaciğer" -> "Karaicğer")  -> spelling
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.types import ReportContext
    from eval.generate import SyntheticReport

KINDS = (
    "swap_side",
    "drop_negation",
    "change_unit",
    "contradict_conclusion",
    "swap_sex",
    "reworded_contradiction",
    "misspell",
)


@dataclass(frozen=True, slots=True)
class Injection:
    kind: str
    rule: str  # rule group expected to flag it
    start: int  # span of the clean text to replace (start == end inserts)
    end: int
    replacement: str
    expected: tuple[tuple[int, int], ...]  # spans to flag, in the changed text
    flip_sex: bool = False


def apply_injection(report: SyntheticReport, injection: Injection) -> tuple[str, ReportContext]:
    text = report.text[: injection.start] + injection.replacement + report.text[injection.end :]
    context = report.context
    if injection.flip_sex:
        context = replace(context, patient_sex="M" if context.patient_sex == "F" else "F")
    return text, context
