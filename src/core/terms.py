"""Word lists shared by the spelling rule and word completion.

- `terms.txt`: medical terms. The spelling rule suggests them as corrections.
- `common_words.txt`: everyday report words. Known, but never suggested as corrections.

Words are returned in NFC and Turkish lowercase, in file order, without duplicates.
"""

from __future__ import annotations

import unicodedata
from pathlib import Path

from core.normalize import turkish_lower

DEFAULT_TERMS = Path(__file__).with_name("terms.txt")
DEFAULT_COMMON_WORDS = Path(__file__).with_name("common_words.txt")

# Final consonant softening before a vowel: kalınlık -> kalınlığı, kitap -> kitabı.
_SOFTENED = {"p": "b", "ç": "c", "t": "d", "k": "ğ"}


def load_common_words(path: Path = DEFAULT_COMMON_WORDS) -> tuple[str, ...]:
    return load_terms(path)


def softened(word: str) -> str | None:
    """The stem a word takes before a vowel suffix if its last consonant softens, else None."""
    if len(word) < 3 or word[-1] not in _SOFTENED:
        return None
    last = "g" if word[-1] == "k" and word[-2] == "n" else _SOFTENED[word[-1]]
    return word[:-1] + last


def load_terms(path: Path = DEFAULT_TERMS) -> tuple[str, ...]:
    terms: dict[str, None] = {}
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        word = line.split("#", 1)[0].strip()
        if not word:
            continue
        if not word.isalpha():
            raise ValueError(f"{path.name}: line {number}: one word of letters only")
        terms[turkish_lower(unicodedata.normalize("NFC", word))] = None
    return tuple(terms)
