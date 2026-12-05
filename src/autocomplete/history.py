"""Sentence-frequency index built from past (anonymized) reports.

Suggestions from history never fill in measurements, sides or negations: numbers
and sides are masked as `___`, and a suggestion stops before a negation word.

The index lives in memory. Build it only from anonymized reports kept in the
gitignored `data/` folder; never save it inside the repository.
"""

from __future__ import annotations

from autocomplete.phrases import PhraseIndex
from core.sections import parse_report
from core.types import ReportContext, SectionKind


class HistoryIndex(PhraseIndex):
    """min_count defaults to 2 so that one-off sentences, which are the most likely to
    carry something specific to one patient, are never suggested."""

    def __init__(self, *, min_count: int = 2, min_words: int = 3):
        super().__init__(min_count=min_count, min_words=min_words, stop_at_negation=True)

    def add_sentence(
        self, sentence: str, context: ReportContext, section: SectionKind | None = None
    ) -> None:
        self.add(sentence, context, section)

    def add_report(self, text: str, context: ReportContext) -> None:
        for section in parse_report(text).sections:
            for sentence in section.sentences:
                self.add(sentence.text, context, section.kind)
