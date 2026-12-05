"""Shared types for the interface contract with the editor.

    suggest(text: str, cursor: int, context: ReportContext) -> Suggestion | None
    lint(report: str, context: ReportContext) -> list[Issue]

All offsets are character (code point) positions in the original, un-normalized
report text. See `core.offsets` for conversion to JavaScript UTF-16 offsets.

Fields that hold report text are excluded from `repr()` so that report text cannot
leak into logs through an accidental `print(obj)` or `log.debug("%r", obj)`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Literal, get_args

PatientSex = Literal["F", "M"]
SuggestionSource = Literal["template", "history", "model"]
# Not fixed by the contract yet: agree on the levels with the editor side.
Severity = Literal["error", "warning", "info"]


def _check_choice(name: str, value: object, choices: tuple[object, ...]) -> None:
    if value not in choices:
        raise ValueError(f"{name} must be one of {choices}, got {value!r}")


def _check_span(start: int, end: int) -> None:
    if not 0 <= start <= end:
        raise ValueError(f"invalid span: start={start}, end={end}")


@dataclass(frozen=True, slots=True)
class ReportContext:
    """What the editor knows about the report besides its text."""

    patient_sex: PatientSex | None = None
    modality: str | None = None
    body_part: str | None = None

    def __post_init__(self) -> None:
        _check_choice("patient_sex", self.patient_sex, (*get_args(PatientSex), None))


@dataclass(frozen=True, slots=True)
class Suggestion:
    """Ghost text to show after the cursor."""

    text: str = field(repr=False)
    source: SuggestionSource

    def __post_init__(self) -> None:
        _check_choice("source", self.source, get_args(SuggestionSource))


@dataclass(frozen=True, slots=True)
class Issue:
    """A problem the linter flags. The linter never edits the report."""

    start: int
    end: int
    message: str  # Turkish, shown to the user
    severity: Severity
    rule_id: str

    def __post_init__(self) -> None:
        _check_span(self.start, self.end)
        _check_choice("severity", self.severity, get_args(Severity))


@dataclass(frozen=True, slots=True)
class Span:
    """Half-open range [start, end) in the original text."""

    start: int
    end: int

    def __post_init__(self) -> None:
        _check_span(self.start, self.end)


class SectionKind(StrEnum):
    KLINIK_BILGI = "klinik_bilgi"
    TEKNIK = "teknik"
    BULGULAR = "bulgular"
    SONUC = "sonuc"  # "Sonuç" and "İzlenim" are the same section


@dataclass(frozen=True, slots=True)
class Sentence:
    start: int
    end: int
    text: str = field(repr=False)

    def __post_init__(self) -> None:
        _check_span(self.start, self.end)


@dataclass(frozen=True, slots=True)
class Section:
    """One report section.

    `kind` is None for text that has no recognised heading: a title line before the
    first heading, or the whole report when it has no headings at all.
    `heading` covers the heading word(s) and the colon, if any. `body` is trimmed of
    surrounding whitespace; an empty body is a zero-length span.
    """

    kind: SectionKind | None
    heading: Span | None
    body: Span
    sentences: tuple[Sentence, ...]

    @property
    def start(self) -> int:
        return self.heading.start if self.heading is not None else self.body.start

    @property
    def end(self) -> int:
        return self.body.end


@dataclass(frozen=True, slots=True)
class ParsedReport:
    text: str = field(repr=False)
    sections: tuple[Section, ...]

    def section(self, kind: SectionKind) -> Section | None:
        """The first section of this kind, or None if the report lacks it."""
        return next((s for s in self.sections if s.kind is kind), None)

    def sections_of(self, kind: SectionKind | None) -> list[Section]:
        return [s for s in self.sections if s.kind is kind]

    @property
    def sentences(self) -> tuple[Sentence, ...]:
        return tuple(sentence for s in self.sections for sentence in s.sentences)
