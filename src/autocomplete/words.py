"""Word completion: known words that start with what is being typed.

Typists write what the radiologist dictated and may not know the terms, so in word
mode a suggestion is one word at most. Safety comes first:

- never a side, a number, a blank or a unit (mm, cm, ml, cc);
- never a negation, and never a word whose polarity is still open: after "izlen" the
  dictated word may be "izlendi" (seen) or "izlenmedi" (not seen), so nothing is
  suggested until the typed letters decide it (see `polarity_settled`);
- among several candidates, the most frequent is suggested only when it clearly
  dominates; otherwise only the start they share, if it adds at least two letters.
"""

from __future__ import annotations

import re
import unicodedata
from bisect import bisect_left
from collections.abc import Iterable
from dataclasses import dataclass

from autocomplete.phrases import BLANK, is_masked, plain_key
from core.lexicon import is_negation_word
from core.normalize import turkish_lower

MIN_LETTERS = 3
DOMINANT = 0.6  # share of all candidate sightings the favourite needs
MIN_SHARED = 2  # letters a shared start must add
UNITS = frozenset({"mm", "cm", "ml", "cc", "hu", "mg", "kg", "mm3", "cm3"})
_EDGE_RE = re.compile(r"^[^\w]+|[^\w]+$")

# A verb form whose polarity sits between its stem and its ending: past (-di), perfect
# (-miştir), present (-iyor, -mektedir) or participle (-en). The negative inserts
# -ma/-me (izlen|me|di), or -may/-mey before a vowel (izlen|mey|en). Keys are ASCII-folded.
_TENSE_RE = re.compile(r"(\w+?)(d[iu]|m[iu]s\w*|[iu]yor\w*|m[ae]kt[ae]\w*|[ae]n)")
_NEGATIVES = ("ma", "me", "may", "mey")


def polarity_settled(typed: str, word: str) -> bool:
    """True if completing `typed` (a key) to `word` (a key) cannot flip a negation."""
    if is_negation_word(word):
        return False
    match = _TENSE_RE.fullmatch(word)
    if match is None:
        return True
    stem, ending = match.groups()
    return not any((stem + negative + ending).startswith(typed) for negative in _NEGATIVES)


def is_suggestible(word: str) -> bool:
    """False for words a suggestion must never contain, whatever was typed."""
    key = plain_key(_EDGE_RE.sub("", word))
    return bool(key) and BLANK not in word and not is_masked(word) and key not in UNITS


@dataclass(slots=True)
class _Word:
    display: str
    count: int
    source: str  # "template" or "history"


class WordIndex:
    def __init__(self) -> None:
        self._words: dict[str, _Word] = {}
        self._sorted: list[str] | None = None

    def __len__(self) -> int:
        return len(self._words)

    def add(self, word: str, count: int = 1, source: str = "template") -> None:
        display = turkish_lower(unicodedata.normalize("NFC", _EDGE_RE.sub("", word)))
        key = plain_key(display)
        if len(key) < 2 or not key.isalpha() or is_masked(display):
            return
        entry = self._words.get(key)
        if entry is None:
            self._words[key] = _Word(display, count, source)
            self._sorted = None
        else:
            entry.count += count
            if source == "history":
                entry.source = "history"

    def add_all(self, words: Iterable[str], source: str = "template") -> None:
        for word in words:
            self.add(word, 1, source)

    def counts(self) -> list[tuple[str, int]]:
        """(word, count) for every word, case and punctuation merged."""
        return [(w.display, w.count) for w in self._words.values()]

    def has_negation(self, typed: str) -> bool:
        """True if a known negation starts with `typed` (a key)."""
        return any(is_negation_word(key) for key in self._starting(typed))

    def complete(self, typed: str) -> tuple[str, str] | None:
        """(ghost text, source) for the word being typed, or None."""
        key = plain_key(typed)
        if len(key) < MIN_LETTERS:
            return None
        found = [k for k in self._starting(key) if k != key]
        if not found or any(not polarity_settled(key, k) for k in found):
            return None
        found = [k for k in found if is_suggestible(self._words[k].display)]
        if not found:
            return None
        best = max(found, key=lambda k: (self._words[k].count, -len(k)))
        total = sum(self._words[k].count for k in found)
        word = self._words[best]
        if word.count / total >= DOMINANT:
            return word.display[len(key) :], word.source
        shared = _shared_start(found)
        if len(shared) - len(key) < MIN_SHARED:
            return None
        return word.display[len(key) : len(shared)], word.source

    def _starting(self, key: str) -> list[str]:
        if self._sorted is None:
            self._sorted = sorted(self._words)
        keys = self._sorted
        found = []
        i = bisect_left(keys, key)
        while i < len(keys) and keys[i].startswith(key):
            found.append(keys[i])
            i += 1
        return found


def _shared_start(keys: list[str]) -> str:
    first, last = min(keys), max(keys)
    n = 0
    while n < min(len(first), len(last)) and first[n] == last[n]:
        n += 1
    return first[:n]
