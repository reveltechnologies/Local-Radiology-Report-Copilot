"""Turn a report into clauses with organs, findings, sides and negation marked.

A clause is a sentence, or a part of one split at "," ";" ":" or before "ancak",
"fakat", "ama". Rules compare clauses between sections. When the analysis is unsure
it leaves information out, so that rules stay quiet rather than raise false flags.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from core.lexicon import is_hedge_word, is_negation_word, side_of, word_key
from core.sections import parse_report
from core.types import SectionKind
from linter.vocabulary import Term, Vocabulary

# Common Turkish noun suffixes, on ASCII-folded text: plural, possessive, buffer n,
# then case (locative, ablative, dative, accusative, genitive), relative -ki, -le.
_SUFFIX_RE = re.compile(
    r"(?:l[ae]r)?(?:[iu]|s[iu])?n?(?:[dt][ae](?:n|ki)?|n?[iu]n|y?[ae]|y?[iu]|ki|l[ae])?"
)
# Genitive or locative/ablative: the word modifies another ("kistin içinde", "kistte").
_MODIFIER_RE = re.compile(r".*(?:[iu]n|[dt][ae]|[dt][ae]n|[dt][ae]ki)")
_CLAUSE_STARTERS = frozenset({"ancak", "fakat", "ama"})
_CLAUSE_BREAKS = ",;:"
_TOKEN_RE = re.compile(r"\S+")
_LEAD_RE = re.compile(r"^[^\w]+")
_TRAIL_RE = re.compile(r"[^\w]+$")


def stem_matches(key: str, stem: str) -> bool:
    """True if the word key is the stem plus common Turkish suffixes."""
    return key.startswith(stem) and _SUFFIX_RE.fullmatch(key[len(stem) :]) is not None


@dataclass(frozen=True, slots=True)
class Token:
    start: int  # span without surrounding punctuation
    end: int
    key: str
    breaks_after: bool  # followed by , ; or :


@dataclass(frozen=True, slots=True)
class TermMatch:
    term: str
    start: int
    end: int
    suffix: str  # suffix of the last word, ASCII-folded

    @property
    def is_modifier(self) -> bool:
        return _MODIFIER_RE.fullmatch(self.suffix) is not None


@dataclass(frozen=True, slots=True)
class SideMention:
    sides: frozenset[str]
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class Clause:
    section: SectionKind | None
    start: int
    end: int
    tokens: tuple[Token, ...]
    organs: tuple[TermMatch, ...]
    findings: tuple[TermMatch, ...]
    side_mentions: tuple[SideMention, ...]
    negated: bool
    hedged: bool

    @property
    def sides(self) -> frozenset[str]:
        return frozenset().union(*(m.sides for m in self.side_mentions))

    @property
    def negated_findings(self) -> tuple[TermMatch, ...]:
        """Findings a negation applies to: not those that only modify another word."""
        if not self.negated:
            return ()
        return tuple(f for f in self.findings if not f.is_modifier)

    def pairs(self, findings: tuple[TermMatch, ...] | None = None) -> set[tuple[str | None, str]]:
        """(organ, finding) pairs; organ is None when the clause names no organ."""
        organs = [o.term for o in self.organs] or [None]
        chosen = self.findings if findings is None else findings
        return {(o, f.term) for o in organs for f in chosen}


def analyze(text: str, vocabulary: Vocabulary) -> list[Clause]:
    clauses: list[Clause] = []
    for section in parse_report(text).sections:
        for sentence in section.sentences:
            tokens = _tokenize(text, sentence.start, sentence.end)
            for group in _split_clauses(tokens):
                clauses.append(_clause(section.kind, group, vocabulary))
    return clauses


def _tokenize(text: str, start: int, end: int) -> list[Token]:
    tokens = []
    for m in _TOKEN_RE.finditer(text, start, end):
        raw = m.group()
        lead = _LEAD_RE.search(raw)
        trail = _TRAIL_RE.search(raw)
        a = m.start() + (lead.end() if lead else 0)
        b = m.end() - (len(trail.group()) if trail else 0)
        if a >= b:  # punctuation only
            a, b = m.start(), m.end()
        trailing = trail.group() if trail else ""
        tokens.append(Token(a, b, word_key(raw), any(c in _CLAUSE_BREAKS for c in trailing)))
    return tokens


def _split_clauses(tokens: list[Token]) -> list[list[Token]]:
    groups: list[list[Token]] = [[]]
    for token in tokens:
        if token.key in _CLAUSE_STARTERS and groups[-1]:
            groups.append([])
        groups[-1].append(token)
        if token.breaks_after:
            groups.append([])
    return [g for g in groups if g]


def _clause(section: SectionKind | None, tokens: list[Token], vocab: Vocabulary) -> Clause:
    hedged = any(is_hedge_word(t.key) for t in tokens if t.key)
    negated = not hedged and any(is_negation_word(t.key) for t in tokens if t.key)
    sides = []
    for t in tokens:
        s = side_of(t.key) if t.key else None
        if s:
            sides.append(SideMention(s, t.start, t.end))
    return Clause(
        section=section,
        start=tokens[0].start,
        end=tokens[-1].end,
        tokens=tuple(tokens),
        organs=_match_terms(tokens, vocab.organs),
        findings=_match_terms(tokens, vocab.findings),
        side_mentions=tuple(sides),
        negated=negated,
        hedged=hedged,
    )


def _match_terms(tokens: list[Token], terms: dict[str, Term]) -> tuple[TermMatch, ...]:
    matches: list[TermMatch] = []
    i = 0
    while i < len(tokens):
        best: tuple[int, TermMatch] | None = None
        for term in terms.values():
            for form in term.forms:
                k = len(form)
                if i + k > len(tokens) or (best and k <= best[0]):
                    continue
                if all(stem_matches(tokens[i + j].key, form[j]) for j in range(k)):
                    last = tokens[i + k - 1]
                    suffix = last.key[len(form[-1]) :]
                    best = (k, TermMatch(term.id, tokens[i].start, last.end, suffix))
                    break  # forms are ordered longest first
        if best:
            matches.append(best[1])
            i += best[0]
        else:
            i += 1
    return tuple(matches)
