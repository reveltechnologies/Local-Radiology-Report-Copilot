"""Model fallback: ask a local model when templates and history have nothing.

The model's output passes the same safety rules as history suggestions:
  - numbers and sides become `___`;
  - the suggestion stops before a negation;
  - a number, side or negation inside the word being typed is never completed;
  - it stops at the end of the sentence or line.

Two things make suggestions more accurate. The prompt can start with a few past reports
(`examples`), so the model imitates their style; these must be anonymized, and the rules
above keep their numbers, sides and negations out. And the model stops before the first
word it is unsure of (`min_prob`), so it often suggests nothing rather than guess.

The model keeps what it has read (examples, earlier lines, earlier words), so each request
only reads the new words.

The call is synchronous. `autocomplete.scheduler` adds the 250 ms debounce and
cancels stale requests.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence

from autocomplete.phrases import BLANK, display_token, is_masked
from autocomplete.model import CompletionModel
from core.lexicon import is_negation_word

MAX_TOKENS = 15
MIN_PROB = 0.5
_SENTENCE_END_RE = re.compile(r"[.!?…]+(?=\s|$)")
_WORD_RE = re.compile(r"\S+")
_LAST_WORD_RE = re.compile(r"\s*\S+$")  # with the space before it


class ModelCompleter:
    def __init__(
        self,
        model: CompletionModel,
        *,
        max_tokens: int = MAX_TOKENS,
        context_chars: int = 1500,
        min_words: int = 2,
        min_prob: float = MIN_PROB,
        examples: Sequence[str] = (),
        example_chars: int = 2000,
    ):
        self.model = model
        self.max_tokens = max_tokens
        self.context_chars = context_chars
        self.min_words = min_words
        self.min_prob = min_prob
        self._lead = ""  # whole example reports, as many as fit
        for example in examples:
            lead = f"{self._lead}{example.strip()}\n\n"
            if len(lead) <= example_chars:
                self._lead = lead

    def warm_up(self) -> None:
        """Read the examples now (seconds), so the first suggestion does not wait for it."""
        if self._lead:
            self._ask("Bulgular:", max_tokens=1)

    def complete(
        self, text: str, cursor: int, should_stop: Callable[[], bool] | None = None
    ) -> str | None:
        before = text[self._start(cursor) : cursor]
        after_space = bool(before) and before[-1].isspace()
        prompt = before.rstrip()
        if not prompt:
            return None
        try:
            output = self._ask(prompt, max_tokens=self.max_tokens, should_stop=should_stop)
        except Exception:  # a model failure must never break typing; nothing is logged
            return None
        partial = "" if after_space else _WORD_RE.search(prompt[::-1]).group()[::-1]
        return make_safe(output, partial=partial, after_space=after_space)

    def _start(self, cursor: int) -> int:
        """Where the prompt starts in a long report: at most `context_chars` before the cursor.

        It moves in steps of half that size. If it moved with every letter, the model
        would have to read everything again each time.
        """
        step = max(1, self.context_chars // 2)
        return max(0, -(-(cursor - self.context_chars) // step) * step)

    def _ask(self, prompt: str, *, max_tokens: int, should_stop: Callable[[], bool] | None = None) -> str:
        line = prompt.rfind("\n") + 1
        last_word = _LAST_WORD_RE.search(prompt).start()
        shared = dict.fromkeys((self._lead, self._lead + prompt[:line], self._lead + prompt[:last_word]))
        return self.model.complete(
            self._lead + prompt,
            max_tokens=max_tokens,
            stop=("\n",),
            should_stop=should_stop,
            min_prob=self.min_prob,
            prefixes=tuple(p for p in shared if p),
        )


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
