"""Find words that are almost, but not exactly, a known term: probable typos.

Words are compared as ASCII-folded keys, so a word typed without Turkish letters
(`bobrek`) is not a typo. A word counts as correct when it starts with a term or a
common word, with a term's softened stem (kalınlık -> kalınlığı), or with the verb stem
of a term ending in -ma/-me (kalınlaşma -> kalınlaşmış); its ending is not checked. Otherwise it is a typo of a term when its start is within a small edit
distance of that term and the rest is a Turkish suffix:
  - terms of 5-7 letters: only two swapped neighbouring letters (a changed letter too
    often makes another real word: batın / bakın, mesane / mesafe);
  - 8-9 letters: one changed, missing, extra or swapped letter;
  - 10 letters or more: two such mistakes.
Terms shorter than 5 letters are never used, and the first letter must match. Common
words are never suggested as corrections.

A word that is the start of a known word is skipped: it may still be being typed.
"""

from __future__ import annotations

import re
from bisect import bisect_left
from collections.abc import Iterable

from core.lexicon import word_key
from core.terms import softened
from linter.analysis import _SUFFIX_RE

MIN_LENGTH = 5
MEDIUM = 8  # from this length, any one mistake; below it, only two swapped letters
LONG = 10  # from this length, two mistakes
_REST_RE = re.compile(f"(?:{_SUFFIX_RE.pattern})(?:[dt][iu]r)?")


class Speller:
    def __init__(self, terms: Iterable[str], known: Iterable[str] = ()):
        """terms: suggested as corrections. known: only accepted as correct."""
        self._display: dict[str, str] = {}
        for term in terms:
            self._display.setdefault(word_key(term), term)
        targets = sorted(k for k in self._display if len(k) >= MIN_LENGTH)
        self._known_keys = set(self._display)
        for word in [*self._display.values(), *known]:
            self._known_keys.add(word_key(word))
            stem = softened(word)
            if stem:
                self._known_keys.add(word_key(stem))
            if len(word) >= 7 and word.endswith(("ma", "me")):
                # A verbal noun: its verb stem is known too (kalınlaşma -> kalınlaşmış).
                self._known_keys.add(word_key(word[:-2]))
        self._sorted = sorted(self._known_keys)
        self._by_letter: dict[str, list[str]] = {}
        for key in targets:
            self._by_letter.setdefault(key[0], []).append(key)
        self._cache: dict[str, tuple[str, int] | None] = {}

    def correction(self, word: str) -> str | None:
        """The word spelled as the nearest term (with the word's own ending), or None."""
        key = word_key(word)
        if len(key) < MIN_LENGTH or not key.isalpha():
            return None
        if key not in self._cache:
            if len(self._cache) > 20_000:
                self._cache.clear()
            self._cache[key] = self._find(key)
        found = self._cache[key]
        if found is None:
            return None
        term, cut = found
        ending = word[cut:] if len(word) == len(key) else ""
        return term + ending

    def _find(self, key: str) -> tuple[str, int] | None:
        if self._known(key) or self._being_typed(key):
            return None
        best: tuple[int, int, str, int] | None = None  # distance, -length, term, cut
        for term in self._by_letter.get(key[0], ()):
            if len(term) < MEDIUM:
                # Short terms: only two swapped letters. One changed, missing or extra
                # letter too often makes another real word (batın / bakın, bursa / burada).
                cut = len(term)
                if _swapped(key[:cut], term) and _REST_RE.fullmatch(key[cut:]):
                    candidate = (1, -len(term), term, cut)
                    if best is None or candidate < best:
                        best = candidate
                continue
            limit = 1 if len(term) < LONG else 2
            for cut in range(max(1, len(term) - limit), min(len(key), len(term) + limit) + 1):
                if not _REST_RE.fullmatch(key[cut:]):
                    continue
                distance = _distance(key[:cut], term, limit)
                if distance is not None and 0 < distance:
                    candidate = (distance, -len(term), term, cut)
                    if best is None or candidate < best:
                        best = candidate
        if best is None:
            return None
        return self._display[best[2]], best[3]

    def _known(self, key: str) -> bool:
        return any(key[:cut] in self._known_keys for cut in range(len(key), 2, -1))

    def _being_typed(self, key: str) -> bool:
        i = bisect_left(self._sorted, key)
        return i < len(self._sorted) and self._sorted[i].startswith(key)


def _swapped(a: str, b: str) -> bool:
    """True if `a` is `b` with two neighbouring letters swapped."""
    if len(a) != len(b):
        return False
    diff = [i for i in range(len(a)) if a[i] != b[i]]
    return len(diff) == 2 and diff[1] == diff[0] + 1 and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]]


def _distance(a: str, b: str, limit: int) -> int | None:
    """Edit distance with swaps of neighbouring letters, or None if above `limit`."""
    if abs(len(a) - len(b)) > limit:
        return None
    before: list[int] | None = None
    previous = list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        current = [i] + [0] * len(b)
        for j in range(1, len(b) + 1):
            cost = a[i - 1] != b[j - 1]
            value = min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost)
            if before is not None and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                value = min(value, before[j - 2] + 1)
            current[j] = value
        if min(current) > limit:
            return None
        before, previous = previous, current
    return previous[-1] if previous[-1] <= limit else None
