"""Core text handling shared by autocomplete and the linter."""

from core.normalize import NormalizedText, ascii_fold, normalize, turkish_lower
from core.offsets import codepoint_to_utf16, utf16_to_codepoint
from core.sections import parse_report
from core.sentences import split_sentences
from core.types import (
    Issue,
    ParsedReport,
    ReportContext,
    Section,
    SectionKind,
    Sentence,
    Span,
    Suggestion,
)

__all__ = [
    "Issue",
    "NormalizedText",
    "ParsedReport",
    "ReportContext",
    "Section",
    "SectionKind",
    "Sentence",
    "Span",
    "Suggestion",
    "ascii_fold",
    "codepoint_to_utf16",
    "normalize",
    "parse_report",
    "split_sentences",
    "turkish_lower",
    "utf16_to_codepoint",
]
