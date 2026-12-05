"""Sentence splitter for Turkish radiology report text.

A sentence ends at `.`, `!`, `?` or `…` followed by whitespace, and at every line
break. It does not end at:
  - decimals: "2,5 cm" and "11.5 cm" (no whitespace after the separator),
  - known abbreviations: "Dr. Kaya", "yak. 3 cm",
  - ordinal numbers: "3. lomber vertebra" (a number, a dot, then a lowercase word).

List markers at the start of a line ("1.", "2)", "-", "•") are left out of the
sentence. Offsets are absolute positions in the text passed in.
"""

from __future__ import annotations

import re
import unicodedata

from core.normalize import turkish_lower
from core.types import Sentence

# General Turkish abbreviations that are followed by a dot mid-sentence. Lowercase,
# without the dot. Units such as "cm" and "mm" are deliberately absent: they often
# end a sentence ("Nodül 6 mm.").
ABBREVIATIONS: frozenset[str] = frozenset(
    {
        "dr", "prof", "doç", "uzm", "op", "yrd",  # titles
        "vb", "vs", "vd", "bkz", "örn", "krş",  # references
        "yak", "yakl", "ort", "maks", "max", "min", "no", "sn",  # quantities
    }
)

_CLOSERS = "\"')]»”’"
_TERMINATOR_RE = re.compile(r"[.!?…]+[" + re.escape(_CLOSERS) + r"]*")
# "1." / "12)" / "-" / "•" / "*" at the start of a line, followed by a space.
_MARKER_RE = re.compile(r"(?:(?P<num>\d{1,3})(?P<sep>[.)])|[-–•*])[ \t]+")


def split_sentences(text: str, start: int = 0, end: int | None = None) -> list[Sentence]:
    """Split text[start:end] into sentences with offsets into `text`."""
    if end is None:
        end = len(text)
    if not 0 <= start <= end <= len(text):
        raise ValueError(f"invalid range ({start}, {end}) for length {len(text)}")

    sentences: list[Sentence] = []
    line_start = start
    while line_start < end:
        newline = text.find("\n", line_start, end)
        line_end = end if newline == -1 else newline
        _split_line(text, line_start, line_end, sentences)
        line_start = line_end + 1
    return sentences


def _split_line(text: str, start: int, end: int, out: list[Sentence]) -> None:
    start = _skip_space(text, start, end)
    while end > start and text[end - 1].isspace():
        end -= 1
    if start == end:
        return

    marker = _MARKER_RE.match(text, start, end)
    if marker:
        after = marker.end()
        is_ordinal = marker.group("sep") == "." and after < end and text[after].islower()
        if not is_ordinal:
            start = after

    cur = start
    for m in _TERMINATOR_RE.finditer(text, start, end):
        stop = m.end()
        if stop < end and not text[stop].isspace():
            continue  # "11.5", "BT.de", "kist.Dalak"
        if stop < end and not _is_boundary(text, m.start(), m.group(), _skip_space(text, stop, end)):
            continue
        _emit(text, cur, stop, out)
        cur = _skip_space(text, stop, end)
    _emit(text, cur, end, out)


_FINAL_RE = re.compile(r"[.!?…]+[" + re.escape(_CLOSERS) + r"]*$")


def is_sentence_complete(sentence: str) -> bool:
    """True if the sentence ends with a terminator that is not an abbreviation or ordinal dot.

    "Kist izlendi." is complete; "Lezyon yak." and "3." may still continue.
    """
    sentence = sentence.rstrip()
    m = _FINAL_RE.search(sentence)
    if not m:
        return False
    if m.group().rstrip(_CLOSERS) != ".":
        return True
    word = _word_before(sentence, m.start())
    return not (_normalize_word(word) in ABBREVIATIONS or word.isdigit())


def _is_boundary(text: str, punct_start: int, match: str, next_char: int) -> bool:
    if match.rstrip(_CLOSERS) != ".":
        return True
    word = _word_before(text, punct_start)
    if _normalize_word(word) in ABBREVIATIONS:
        return False
    if word.isdigit() and text[next_char].islower():
        return False  # ordinal: "3. lomber"
    return True


def _word_before(text: str, pos: int) -> str:
    begin = pos
    while begin > 0 and (text[begin - 1].isalnum() or unicodedata.combining(text[begin - 1])):
        begin -= 1
    return text[begin:pos]


def _normalize_word(word: str) -> str:
    return turkish_lower(unicodedata.normalize("NFC", word))


def _skip_space(text: str, pos: int, end: int) -> int:
    while pos < end and text[pos].isspace():
        pos += 1
    return pos


def _emit(text: str, start: int, end: int, out: list[Sentence]) -> None:
    while end > start and text[end - 1].isspace():
        end -= 1
    if start < end:
        out.append(Sentence(start=start, end=end, text=text[start:end]))
