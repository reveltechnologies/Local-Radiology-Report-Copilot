"""Word lists shared by autocomplete and the linter: sides, negations, measurements.

Words are compared after NFC, Turkish lowercasing and ASCII folding, with leading
and trailing punctuation removed, so "Sağ," "SAĞ" and "sag" are all the side word "sağ".
Whole words only: "sol" never matches "solid" or "solunum".

These lists are linguistic, not medical rules, but they are not exhaustive. Widen
them when real (anonymized) reports show missing forms.
"""

from __future__ import annotations

import re
import unicodedata

from core.normalize import ascii_fold, turkish_lower

# sağ / sol and their common case forms, plus "bilateral", which also states a side.
_SIDE_WORDS = frozenset(
    {
        "sag", "sagda", "sagdan", "sagdaki", "saga", "sagi", "sagin",
        "sol", "solda", "soldan", "soldaki", "sola", "solu", "solun",
        "bilateral",
    }
)

_NEGATION_WORDS = frozenset({"yok", "yoktur", "degil", "degildir", "degildi"})
# Verb negation suffix -ma/-me followed by a tense: izlenmedi, saptanmamıştır,
# görülmemektedir, izlenmeyen, dışlanamaz. Applied to ASCII-folded words.
_NEGATION_SUFFIX_RE = re.compile(
    r"\w+m[ae](?:d[iu](?:r|g\w*|k\w*)?|m[iu]s\w*|makta\w*|mekte\w*|y[ae]n\w*|z(?:d[iu]r)?)"
)
_EDGE_PUNCT_RE = re.compile(r"^[^\w]+|[^\w]+$")


def word_key(word: str) -> str:
    """The comparison form of a word: NFC, Turkish lowercase, ASCII-folded, no edge punctuation."""
    word = turkish_lower(unicodedata.normalize("NFC", word))
    return ascii_fold(_EDGE_PUNCT_RE.sub("", word))


def is_side_word(word: str) -> bool:
    return word_key(word) in _SIDE_WORDS


def is_negation_word(word: str) -> bool:
    key = word_key(word)
    return key in _NEGATION_WORDS or _NEGATION_SUFFIX_RE.fullmatch(key) is not None


def has_digit(word: str) -> bool:
    return any(ch.isdigit() for ch in word)
