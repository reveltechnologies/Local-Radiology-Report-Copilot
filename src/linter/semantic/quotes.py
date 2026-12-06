"""Find a phrase quoted by the model in the report, or reject it.

A model can invent text. A flag is kept only when both of its quotes occur in the
report, in the expected part. Matching ignores Turkish case, Unicode composition,
runs of whitespace and punctuation at the edges of the quote; nothing else.
"""

from __future__ import annotations

from core.normalize import normalize
from core.types import Span

_EDGES = " \t\r\n\"'“”‘’«».,;:!?…()"
MIN_LETTERS = 3


def find_quote(text: str, start: int, end: int, quote: str) -> Span | None:
    """Span of `quote` within text[start:end] (original offsets), or None."""
    needle = " ".join(normalize(quote).text.split()).strip(_EDGES)
    if sum(ch.isalpha() for ch in needle) < MIN_LETTERS:
        return None

    norm = normalize(text)
    a, b = norm.from_original(start), norm.from_original(end)
    chars: list[str] = []
    index: list[int] = []  # normalized offset of each kept character
    for i in range(a, b):
        ch = norm.text[i]
        if ch.isspace():
            if chars and chars[-1] == " ":
                continue
            ch = " "
        chars.append(ch)
        index.append(i)
    pos = "".join(chars).find(needle)
    if pos < 0:
        return None
    first, last = index[pos], index[pos + len(needle) - 1]
    return Span(*norm.to_original(first, last + 1))
