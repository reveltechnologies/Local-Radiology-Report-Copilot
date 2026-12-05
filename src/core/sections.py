"""Split a report into sections (Klinik Bilgi, Teknik, Bulgular, Sonuç / İzlenim).

A heading is recognised at the start of a line, after optional indentation, when it
is followed by a colon ("Bulgular: ...") or stands alone on its line ("BULGULAR").
"Bulgular arasında ..." is a sentence, not a heading. Matching ignores case (Turkish
rules) and Turkish letters typed as ASCII ("SONUC", "KLINIK BILGI").
"""

from __future__ import annotations

import re

from core.normalize import ascii_fold, normalize
from core.sentences import split_sentences
from core.types import ParsedReport, Section, SectionKind, Span

# Patterns match ASCII-folded, Turkish-lowercased text. Longer alternatives first.
_HEADINGS: list[tuple[str, SectionKind]] = [
    (r"klinik[ \t]+bilgi", SectionKind.KLINIK_BILGI),
    (r"teknik", SectionKind.TEKNIK),
    (r"bulgular", SectionKind.BULGULAR),
    (r"sonuc[ \t]*/[ \t]*izlenim", SectionKind.SONUC),
    (r"sonuc", SectionKind.SONUC),
    (r"izlenim", SectionKind.SONUC),
]
_HEADING_RE = re.compile(
    r"^[ \t]*(?P<heading>(?:"
    + "|".join(f"(?P<h{i}>{pattern})" for i, (pattern, _) in enumerate(_HEADINGS))
    + r")(?:[ \t]*:|(?=[ \t]*\r?$)))",
    re.MULTILINE,
)


def find_headings(text: str) -> list[tuple[SectionKind, Span]]:
    """All section headings in document order, with spans in original offsets."""
    norm = normalize(text)
    folded = ascii_fold(norm.text)
    headings: list[tuple[SectionKind, Span]] = []
    for m in _HEADING_RE.finditer(folded):
        index = next(i for i in range(len(_HEADINGS)) if m.group(f"h{i}") is not None)
        start, end = norm.to_original(m.start("heading"), m.end("heading"))
        headings.append((_HEADINGS[index][1], Span(start, end)))
    return headings


def parse_report(text: str) -> ParsedReport:
    headings = find_headings(text)
    sections: list[Section] = []
    first_heading = headings[0][1].start if headings else len(text)
    preamble = _trim(text, 0, first_heading)
    if preamble.start < preamble.end:
        sections.append(_section(text, None, None, preamble))

    for i, (kind, heading) in enumerate(headings):
        next_start = headings[i + 1][1].start if i + 1 < len(headings) else len(text)
        sections.append(_section(text, kind, heading, _trim(text, heading.end, next_start)))

    return ParsedReport(text=text, sections=tuple(sections))


def _section(text: str, kind: SectionKind | None, heading: Span | None, body: Span) -> Section:
    sentences = tuple(split_sentences(text, body.start, body.end))
    return Section(kind=kind, heading=heading, body=body, sentences=sentences)


def _trim(text: str, start: int, end: int) -> Span:
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return Span(start, end)
