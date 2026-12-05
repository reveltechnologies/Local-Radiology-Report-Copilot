"""suggest(): ghost text for the sentence being typed.

Order: templates, then history, then (optional) a local model when both find nothing.
A suggestion is offered only when the cursor is at the end of its line (no mid-line
completion yet) and the current sentence is not finished.
"""

from __future__ import annotations

from autocomplete.history import HistoryIndex
from autocomplete.model_fallback import ModelCompleter
from autocomplete.phrases import PhraseIndex, Query, is_masked, plain_key, token_key, tokenize
from core.sections import find_headings
from core.sentences import is_sentence_complete, split_sentences
from core.types import ReportContext, Suggestion


class Autocompleter:
    def __init__(
        self,
        templates: PhraseIndex | None = None,
        history: HistoryIndex | None = None,
        model: ModelCompleter | None = None,
    ):
        self.templates = templates
        self.history = history
        self.model = model

    def suggest(self, text: str, cursor: int, context: ReportContext) -> Suggestion | None:
        if not 0 <= cursor <= len(text):
            raise ValueError(f"cursor {cursor} out of range for length {len(text)}")
        line_end = text.find("\n", cursor)
        if text[cursor : len(text) if line_end == -1 else line_end].strip():
            return None
        query = build_query(text, cursor)
        if query is None:
            return None
        if self.templates is not None:
            completion = self.templates.complete(query, context)
            if completion:
                return Suggestion(text=completion, source="template")
        if self.history is not None:
            completion = self.history.complete(query, context)
            if completion:
                return Suggestion(text=completion, source="history")
        if self.model is not None and query.word_count >= self.model.min_words:
            completion = self.model.complete(text, cursor)
            if completion:
                return Suggestion(text=completion, source="model")
        return None


def build_query(text: str, cursor: int) -> Query | None:
    """Describe the unfinished sentence that ends at the cursor, or None."""
    line_start = text.rfind("\n", 0, cursor) + 1
    headings = find_headings(text[:cursor])
    section = headings[-1][0] if headings else None
    start = line_start
    if headings:
        start = max(start, headings[-1][1].end)

    sentences = split_sentences(text, start, cursor)
    if not sentences or is_sentence_complete(sentences[-1].text):
        return None
    tokens = tokenize(text[sentences[-1].start : cursor])
    if not tokens:
        return None
    if text[cursor - 1].isspace():
        partial = ""
    else:
        partial = tokens.pop()
        if is_masked(partial):
            return None  # never complete a number or a side that is being typed
    return Query(
        complete=tuple(token_key(t) for t in tokens),
        partial=plain_key(partial),
        section=section,
    )
