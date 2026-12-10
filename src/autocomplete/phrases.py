"""Prefix index over whole sentences, and the word matching it shares with templates.

Sentences are stored as tokens (split on whitespace). Tokens that hold a measurement
(any digit), a side (sağ, sol, ...) or a `___` blank are masked: shown as `___` and
matched as a placeholder. So the user's "Dalak boyutu 12 cm" matches a stored
"Dalak boyutu 11,2 cm ...", and a suggestion never carries a number or side over.

Matching ignores case and Turkish letters (ASCII folding), so "dogal" matches "doğal".
Lookup is a binary search over sorted keys.
"""

from __future__ import annotations

import re
import unicodedata
from bisect import bisect_left
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field

from core.lexicon import has_digit, is_negation_word, is_side_word
from core.normalize import ascii_fold, normalize, turkish_lower
from core.types import ReportContext, SectionKind

BLANK = "___"
_PLACEHOLDER = "_"
_TOKEN_PARTS_RE = re.compile(r"^([^\w]*)(.*?)([^\w]*)$", re.DOTALL)

_ContextKey = tuple[str | None, str | None, SectionKind | None]


def is_masked(token: str) -> bool:
    """True for tokens a suggestion must never fill in: measurements, sides, blanks."""
    return has_digit(token) or is_side_word(token) or BLANK in token


def plain_key(token: str) -> str:
    return ascii_fold(turkish_lower(token))


def token_key(token: str) -> str:
    if is_masked(token):
        lead, _, trail = _TOKEN_PARTS_RE.match(token).groups()
        return lead + _PLACEHOLDER + trail
    return plain_key(token)


def display_token(token: str) -> str:
    if is_masked(token):
        lead, _, trail = _TOKEN_PARTS_RE.match(token).groups()
        return lead + BLANK + trail
    return token


def sentence_key(sentence: str) -> str:
    return " ".join(token_key(t) for t in tokenize(sentence))


def tokenize(text: str) -> list[str]:
    """Whitespace tokens of the NFC, typography-cleaned text (case kept)."""
    return normalize(text, lowercase=False).text.split()


def context_value(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    return turkish_lower(unicodedata.normalize("NFC", value.strip()))


@dataclass(frozen=True, slots=True)
class Query:
    """The sentence being typed, up to the cursor."""

    complete: tuple[str, ...]  # keys of the finished tokens
    partial: str  # key of the token being typed, "" after a space
    section: SectionKind | None
    earlier: tuple[str, ...] = ()  # keys of the section's other sentences, before the cursor
    later: tuple[str, ...] = ()  # and after it
    rest: tuple[str, ...] = ()  # keys of the sentence's tokens after the cursor (a gap)
    space_follows: bool = False

    @property
    def key(self) -> str:
        if not self.complete:
            return self.partial
        return " ".join(self.complete) + " " + self.partial

    @property
    def word_count(self) -> int:
        return len(self.complete) + (1 if self.partial else 0)


@dataclass(slots=True)
class _Entry:
    negations: tuple[int, ...]
    variants: Counter[tuple[str, ...]] = field(default_factory=Counter)
    counts: Counter[_ContextKey] = field(default_factory=Counter)


class PhraseIndex:
    """Sentences with counts per (modality, body part, section).

    min_count: a sentence must be seen this often (in the matching context) to be suggested.
    min_words: words typed in the current sentence before anything is suggested.
    A suggestion ends before a negation the user has not typed.
    """

    def __init__(self, *, min_count: int = 1, min_words: int = 3):
        if min_count < 1 or min_words < 1:
            raise ValueError("min_count and min_words must be at least 1")
        self.min_count = min_count
        self.min_words = min_words
        self._entries: dict[str, _Entry] = {}
        self._sorted: list[str] | None = None
        self._display: dict[str, tuple[str, ...]] = {}
        self.version = 0  # changes with every added sentence

    def __len__(self) -> int:
        return len(self._entries)

    def word_counts(self) -> Counter[str]:
        """How often each word was seen, in its most frequent spelling. Masked words are left out."""
        counts: Counter[str] = Counter()
        for entry in self._entries.values():
            for tokens, count in entry.variants.items():
                for token in tokens:
                    if not is_masked(token):
                        counts[token] += count
        return counts

    def add(
        self,
        sentence: str,
        context: ReportContext,
        section: SectionKind | None = None,
        count: int = 1,
    ) -> None:
        tokens = tokenize(sentence)
        if not tokens:
            return
        key = " ".join(token_key(t) for t in tokens)
        entry = self._entries.get(key)
        if entry is None:
            negations = tuple(i for i, t in enumerate(tokens) if is_negation_word(t))
            entry = self._entries[key] = _Entry(negations=negations)
            self._sorted = None
        entry.variants[tuple(display_token(t) for t in tokens)] += count
        entry.counts[(context_value(context.modality), context_value(context.body_part), section)] += count
        self._display.pop(key, None)
        self.version += 1

    def complete(self, query: Query, context: ReportContext) -> str | None:
        """The ghost text for this query, or None."""
        if query.word_count < self.min_words:
            return None
        keys = self._keys()
        prefix = query.key
        modality = context_value(context.modality)
        body_part = context_value(context.body_part)

        best_key: str | None = None
        best_rank: tuple[int, int, int] | None = None
        i = bisect_left(keys, prefix)
        while i < len(keys) and keys[i].startswith(prefix):
            key = keys[i]
            i += 1
            if _PLACEHOLDER not in key and (key in query.earlier or key in query.later):
                continue  # already in the report
            total = in_section = 0
            for (m, b, s), c in self._entries[key].counts.items():
                if compatible(m, modality) and compatible(b, body_part):
                    total += c
                    if query.section is not None and s is query.section:
                        in_section += c
            if total < self.min_count:
                continue
            rank = (in_section, total, -len(key))
            if best_rank is None or rank > best_rank:
                best_key, best_rank = key, rank
        if best_key is None:
            return None
        return self._remainder(best_key, query)

    def _remainder(self, key: str, query: Query) -> str | None:
        tokens = self._display_tokens(key)
        n = len(query.complete)
        stop = next((i for i in self._entries[key].negations if i >= n), len(tokens))
        if stop <= n:
            return None
        return ghost_text(tokens[n:stop], query.partial)

    def _keys(self) -> list[str]:
        if self._sorted is None:
            self._sorted = sorted(self._entries)
        return self._sorted

    def _display_tokens(self, key: str) -> tuple[str, ...]:
        tokens = self._display.get(key)
        if tokens is None:
            # The most frequent spelling; ties go to the first seen.
            tokens = self._display[key] = self._entries[key].variants.most_common(1)[0][0]
        return tokens


def ghost_text(tokens: Sequence[str], partial: str) -> str | None:
    """The tokens without the typed start of the first one, or None if only blanks are left."""
    text = " ".join(tokens)[len(partial) :]
    return text if any(ch.isalpha() for ch in text.replace(BLANK, "")) else None


def compatible(stored: str | None, wanted: str | None) -> bool:
    return stored is None or wanted is None or stored == wanted
