"""Model fallback: ask a local model when templates and history have nothing.

The model's output passes the same safety rules as history suggestions:
  - numbers and sides become `___`;
  - the suggestion stops before a negation;
  - a number, side or negation inside the word being typed is never completed;
  - it stops at the end of the sentence or line.

The call is synchronous. `autocomplete.scheduler` adds the 250 ms debounce and
cancels stale requests.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from autocomplete.phrases import BLANK, display_token, is_masked
from autocomplete.model import CompletionModel
from core.lexicon import is_negation_word

MAX_TOKENS = 15
_SENTENCE_END_RE = re.compile(r"[.!?…]+(?=\s|$)")
_WORD_RE = re.compile(r"\S+")


class ModelCompleter:
    def __init__(
        self,
        model: CompletionModel,
        *,
        max_tokens: int = MAX_TOKENS,
        context_chars: int = 1500,
        min_words: int = 2,
    ):
        self.model = model
        self.max_tokens = max_tokens
        self.context_chars = context_chars
        self.min_words = min_words

    def complete(
        self, text: str, cursor: int, should_stop: Callable[[], bool] | None = None
    ) -> str | None:
        before = text[max(0, cursor - self.context_chars) : cursor]
        after_space = bool(before) and before[-1].isspace()
        prompt = before.rstrip()
        if not prompt:
            return None
        try:
            output = self.model.complete(
                prompt, max_tokens=self.max_tokens, stop=("\n",), should_stop=should_stop
            )
        except Exception:  # a model failure must never break typing; nothing is logged
            return None
        partial = "" if after_space else _WORD_RE.search(prompt[::-1]).group()[::-1]
        return make_safe(output, partial=partial, after_space=after_space)


def make_safe(output: str, *, partial: str, after_space: bool) -> str | None:
    """Apply the safety rules to raw model output. `partial` is the word being typed."""
    output = output.split("\n", 1)[0]
    if after_space:
        if not output[:1].isspace():
            return None  # the model continued the previous word
        output = output.lstrip()
    end = _SENTENCE_END_RE.search(output)
    if end:
        output = output[: end.end()]

    combined = partial + output
    pieces: list[str] = []
    last = 0
    for i, m in enumerate(_WORD_RE.finditer(combined)):
        word = m.group()
        holds_typed_text = i == 0 and bool(partial)
        if is_negation_word(word):
            if holds_typed_text:
                return None
            break
        if is_masked(word):
            if holds_typed_text:
                return None
            word = display_token(word)
        pieces.append(combined[last : m.start()] + word)
        last = m.end()

    result = "".join(pieces)[len(partial) :].rstrip()
    if not any(ch.isalpha() for ch in result.replace(BLANK, "")):
        return None
    return result
