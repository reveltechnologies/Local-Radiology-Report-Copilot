"""suggest(): ghost text for the sentence being typed.

Order: templates, then history, then (optional) a local model when both find nothing.
A suggestion is offered only when the cursor is at the end of its line (no mid-line
completion yet) and the current sentence is not finished.
"""

from __future__ import annotations

from collections.abc import Callable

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
        """Templates, then history, then the model; the model call blocks.

        Interactive callers should use `SuggestionScheduler`, which debounces the model.
        """
        query = self._query(text, cursor)
        if query is None:
            return None
        fast = self._fast(query, context)
        if fast is not None:
            return fast
        return self._model(text, cursor, query)

    def suggest_fast(
        self, text: str, cursor: int, context: ReportContext
    ) -> tuple[Suggestion | None, bool]:
        """Templates and history only (well under a millisecond).

        Returns the suggestion and whether the model may still be asked.
        """
        query = self._query(text, cursor)
        if query is None:
            return None, False
        fast = self._fast(query, context)
        wants_model = fast is None and self.model is not None and query.word_count >= self.model.min_words
        return fast, wants_model

    def suggest_model(
        self, text: str, cursor: int, should_stop: Callable[[], bool] | None = None
    ) -> Suggestion | None:
        """The model step alone. Slow: run it off the editor's main thread."""
        query = self._query(text, cursor)
        if query is None:
            return None
        return self._model(text, cursor, query, should_stop)

    def _query(self, text: str, cursor: int) -> Query | None:
        if not 0 <= cursor <= len(text):
            raise ValueError(f"cursor {cursor} out of range for length {len(text)}")
        line_end = text.find("\n", cursor)
        if text[cursor : len(text) if line_end == -1 else line_end].strip():
            return None
        return build_query(text, cursor)

    def _fast(self, query: Query, context: ReportContext) -> Suggestion | None:
        if self.templates is not None:
            completion = self.templates.complete(query, context)
            if completion:
                return Suggestion(text=completion, source="template")
        if self.history is not None:
            completion = self.history.complete(query, context)
            if completion:
                return Suggestion(text=completion, source="history")
        return None

    def _model(
        self, text: str, cursor: int, query: Query, should_stop: Callable[[], bool] | None = None
    ) -> Suggestion | None:
        if self.model is None or query.word_count < self.model.min_words:
            return None
        completion = self.model.complete(text, cursor, should_stop)
        return Suggestion(text=completion, source="model") if completion else None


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
