"""suggest(): ghost text at the cursor.

Two modes:
- "word" (default): one word at most, the rest of the word being typed or the next
  word. Made for typists who write what the radiologist dictated: one word is easy to
  check against what they heard. See `autocomplete/words.py` for the safety rules.
- "sentence": the rest of the sentence.

Order: templates, then history, then (word mode) the word list, then (optional) a local
model when all find nothing. At the end of a line, the unfinished sentence is
completed; after a finished sentence, templates may name the next topic. In the middle
of a sentence, only templates answer: they fill a gap when the words on both sides fit
a known sentence.
"""

from __future__ import annotations

from collections.abc import Callable

from autocomplete.history import HistoryIndex
from autocomplete.model_fallback import ModelCompleter
from autocomplete.phrases import Query, is_masked, plain_key, sentence_key, token_key, tokenize
from autocomplete.templates import TemplateIndex
from autocomplete.words import WordIndex, is_suggestible, polarity_settled
from core.sections import find_headings
from core.sentences import is_sentence_complete, split_sentences
from core.terms import load_common_words, load_terms
from core.types import ReportContext, Suggestion

MODES = ("word", "sentence")


class Autocompleter:
    def __init__(
        self,
        templates: TemplateIndex | None = None,
        history: HistoryIndex | None = None,
        model: ModelCompleter | None = None,
        *,
        mode: str = "word",
    ):
        if mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}")
        self.templates = templates
        self.history = history
        self.model = model
        self.mode = mode
        self._words: WordIndex | None = None
        self._words_built_for: tuple[int, int | None] | None = None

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
        return fast, fast is None and self._asks_model(query)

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
        return build_query(text, cursor)

    def _fast(self, query: Query, context: ReportContext) -> Suggestion | None:
        found = self._sentence(query, context)
        if self.mode == "sentence":
            return found
        word = self._one_word(found, query) if found is not None else None
        if word is None and query.partial:
            completed = self._word_index().complete(query.partial)
            if completed is not None:
                word = Suggestion(text=completed[0], source=completed[1])
        return word

    def _sentence(self, query: Query, context: ReportContext) -> Suggestion | None:
        if self.templates is not None:
            completion = self.templates.complete(query, context)
            if completion:
                if query.rest and not query.space_follows:
                    completion += " "
                return Suggestion(text=completion, source="template")
        if self.history is not None and not query.rest:
            completion = self.history.complete(query, context)
            if completion:
                return Suggestion(text=completion, source="history")
        return None

    def _one_word(self, suggestion: Suggestion, query: Query) -> Suggestion | None:
        """The suggestion cut to one word, or None if that word is not safe to offer."""
        text = suggestion.text
        if query.partial and not text[:1].isspace():
            piece = text.split()[0] if text.strip() else ""
            typed, word = query.partial, query.partial + piece
        else:
            if not text.strip():
                return None
            piece = text.split()[0]
            typed, word = "", piece
            if query.partial:
                piece = " " + piece  # the typed word is finished; this is the next one
        if not piece.strip() or not is_suggestible(word):
            return None
        if not polarity_settled(typed, plain_key(word.strip(".,;:!?…"))):
            return None
        if typed and self._word_index().has_negation(typed):
            return None
        if query.rest and not query.space_follows:
            piece += " "
        return Suggestion(text=piece, source=suggestion.source)

    def _word_index(self) -> WordIndex:
        """Words of the term lists, the templates and (seen twice) the history."""
        built_for = (id(self.templates), self.history.version if self.history is not None else None)
        if self._words is None or self._words_built_for != built_for:
            words = WordIndex()
            words.add_all(load_terms())
            words.add_all(load_common_words())
            if self.templates is not None:
                words.add_all(self.templates.words())
            if self.history is not None:
                seen = WordIndex()
                for word, count in self.history.word_counts().items():
                    seen.add(word, count)
                for word, count in seen.counts():
                    if count >= self.history.min_count:  # like sentences: seen at least twice
                        words.add(word, count, "history")
            self._words, self._words_built_for = words, built_for
        return self._words

    def _asks_model(self, query: Query) -> bool:
        return self.model is not None and not query.rest and query.word_count >= self.model.min_words

    def _model(
        self, text: str, cursor: int, query: Query, should_stop: Callable[[], bool] | None = None
    ) -> Suggestion | None:
        if not self._asks_model(query):
            return None
        completion = self.model.complete(text, cursor, should_stop)
        if not completion:
            return None
        suggestion = Suggestion(text=completion, source="model")
        return suggestion if self.mode == "sentence" else self._one_word(suggestion, query)


def build_query(text: str, cursor: int) -> Query | None:
    """Describe the sentence at the cursor, or None if nothing can be suggested there.

    After a finished sentence and a space the query has no words: a new sentence starts.
    """
    line_start = text.rfind("\n", 0, cursor) + 1
    line_end = text.find("\n", cursor)
    line_end = len(text) if line_end == -1 else line_end
    headings = find_headings(text[:cursor])
    section = headings[-1][0] if headings else None
    section_start = headings[-1][1].end if headings else 0
    section_end = next((h.start for _, h in find_headings(text) if h.start >= cursor), len(text))

    after_space = cursor == line_start or text[cursor - 1].isspace()
    sentences = split_sentences(text, max(line_start, section_start), cursor)
    current = sentences[-1] if sentences else None
    if current is not None and is_sentence_complete(current.text):
        if not after_space:
            return None
        current = None

    rest: tuple[str, ...] = ()
    later_start = cursor
    following = split_sentences(text, cursor, line_end)
    space_follows = cursor < len(text) and text[cursor].isspace()
    if following:
        if current is None or not (after_space or space_follows):
            return None  # between two sentences, or inside a word
        rest = tuple(token_key(t) for t in tokenize(following[0].text))
        later_start = following[0].end

    tokens = tokenize(text[current.start : cursor]) if current else []
    partial = ""
    if tokens and not after_space:
        partial = tokens.pop()
        if is_masked(partial):
            return None  # never complete a number or a side that is being typed
    before = split_sentences(text, section_start, current.start if current else cursor)
    after = split_sentences(text, later_start, max(later_start, section_end))
    return Query(
        complete=tuple(token_key(t) for t in tokens),
        partial=plain_key(partial),
        section=section,
        earlier=tuple(sentence_key(s.text) for s in before),
        later=tuple(sentence_key(s.text) for s in after),
        rest=rest,
        space_follows=space_follows,
    )
