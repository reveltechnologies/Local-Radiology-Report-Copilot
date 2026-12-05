"""Turkish-aware text normalization that keeps a map back to original offsets.

`normalize()` applies, in order:
  1. Unicode NFC (so "I" + U+0307 becomes "İ", "c" + U+0327 becomes "ç"),
  2. a small typography table (typographic apostrophes and dashes to ASCII,
     non-breaking spaces to plain spaces, soft hyphens and zero-width characters removed),
  3. Turkish lowercasing (optional, on by default).

Each normalized character remembers the original span it came from, so spans found
in the normalized text can be reported in original offsets, as the contract requires.
"""

from __future__ import annotations

import re
import unicodedata
from bisect import bisect_left
from dataclasses import dataclass, field

_TYPOGRAPHY: dict[int, str | None] = {
    # Apostrophes, used before suffixes on abbreviations and names: BT'de, Kaya'nın
    **{ord(c): "'" for c in "’‘ʼ‛′"},
    # Hyphens and dashes: L4–5 -> L4-5
    **{ord(c): "-" for c in "‐‑‒–—−"},
    # Non-breaking and other fixed-width spaces
    **{ord(c): " " for c in "     "},
    # Invisible characters
    **{ord(c): None for c in "­​⁠﻿"},
}
_TYPOGRAPHY_RE = re.compile("[" + "".join(re.escape(chr(c)) for c in _TYPOGRAPHY) + "]")

_ASCII_FOLD = str.maketrans("ıİçÇşŞğĞöÖüÜâÂîÎûÛ", "iIcCsSgGoOuUaAiIuU")


def turkish_lower(s: str) -> str:
    """Lowercase with Turkish rules: I -> ı, İ -> i. Never use plain str.lower()."""
    return s.replace("I", "ı").replace("İ", "i").lower()


def ascii_fold(s: str) -> str:
    """Map Turkish letters to ASCII (ı->i, ç->c, ş->s, ...), one character for one.

    For matching text typed on a non-Turkish keyboard (SONUC, KLINIK BILGI). Apply
    after `turkish_lower`. Offsets are unchanged.
    """
    return s.translate(_ASCII_FOLD)


@dataclass(frozen=True, slots=True)
class NormalizedText:
    """Normalized text plus the map back to the original.

    `_starts[i]` / `_ends[i]` give the original span of normalized character i.
    Both are None when the mapping is the identity (the common case).
    """

    text: str = field(repr=False)
    original: str = field(repr=False)
    _starts: tuple[int, ...] | None = field(default=None, repr=False)
    _ends: tuple[int, ...] | None = field(default=None, repr=False)

    def to_original(self, start: int, end: int) -> tuple[int, int]:
        """Map a normalized span [start, end) to a span in the original text."""
        if not 0 <= start <= end <= len(self.text):
            raise ValueError(f"invalid span ({start}, {end}) for length {len(self.text)}")
        if self._starts is None or self._ends is None:
            return start, end
        if start == end:
            pos = self._starts[start] if start < len(self.text) else len(self.original)
            return pos, pos
        return self._starts[start], self._ends[end - 1]

    def from_original(self, offset: int) -> int:
        """Map an original offset (e.g. the cursor) to a normalized offset.

        An offset inside a character that was composed or removed moves forward to
        the next normalized character.
        """
        if not 0 <= offset <= len(self.original):
            raise ValueError(f"offset {offset} out of range for length {len(self.original)}")
        if self._starts is None:
            return offset
        return bisect_left(self._starts, offset)


def normalize(text: str, *, lowercase: bool = True) -> NormalizedText:
    def clean(s: str) -> str:
        s = s.translate(_TYPOGRAPHY)
        return turkish_lower(s) if lowercase else s

    # Fast path: nothing changes length, so the offset map is the identity.
    if unicodedata.is_normalized("NFC", text) and not _TYPOGRAPHY_RE.search(text):
        return NormalizedText(text=clean(text), original=text)

    out: list[str] = []
    starts: list[int] = []
    ends: list[int] = []
    for a, b in _segments(text):
        seg = text[a:b]
        nfc = unicodedata.normalize("NFC", seg)
        if nfc == seg:
            # Map character by character.
            for k, ch in enumerate(seg):
                for o in clean(ch):
                    out.append(o)
                    starts.append(a + k)
                    ends.append(a + k + 1)
        else:
            # Composed: every output character maps to the whole segment.
            for o in clean(nfc):
                out.append(o)
                starts.append(a)
                ends.append(b)
    return NormalizedText(
        text="".join(out), original=text, _starts=tuple(starts), _ends=tuple(ends)
    )


def _segments(text: str):
    """Split text into runs that NFC can normalize independently.

    A run is a starter character followed by its combining marks. A non-ASCII starter
    joins the previous run if NFC would compose it with that run (rare, e.g. Hangul).
    """
    if not text:
        return
    seg_start = 0
    for i in range(1, len(text)):
        ch = text[i]
        if ch >= "\x80":
            if unicodedata.combining(ch):
                continue
            prev = text[seg_start:i]
            if unicodedata.normalize("NFC", prev + ch) != (
                unicodedata.normalize("NFC", prev) + unicodedata.normalize("NFC", ch)
            ):
                continue
        yield seg_start, i
        seg_start = i
    yield seg_start, len(text)
