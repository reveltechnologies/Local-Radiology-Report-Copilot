"""Negation: a finding negated in Bulgular (izlenmedi, saptanmadı, yoktur) but asserted in Sonuç.

Compared by (organ, finding). A negation without an organ ("Hidronefroz yoktur.")
covers every organ. If Bulgular also asserts the finding somewhere, nothing is flagged.
Hedges ("dışlanamaz") are neither negations nor assertions.
"""

from __future__ import annotations

from core.types import Issue, SectionKind
from linter.analysis import Clause
from linter.vocabulary import Vocabulary

RULE_ID = "negation"

Pair = tuple[str | None, str]


def check(clauses: list[Clause], vocab: Vocabulary) -> list[Issue]:
    negated: set[Pair] = set()
    asserted: set[Pair] = set()
    for c in clauses:
        if c.section is not SectionKind.BULGULAR or c.hedged:
            continue
        if c.negated:
            negated |= c.pairs(c.negated_findings)
        else:
            asserted |= c.pairs()

    issues = []
    for c in clauses:
        if c.section is not SectionKind.SONUC or c.negated or c.hedged:
            continue
        organs = [o.term for o in c.organs] or [None]
        for finding in c.findings:
            for organ in organs:
                if _supported(organ, finding.term, asserted):
                    continue
                if _contradicted(organ, finding.term, negated):
                    message = (
                        f"Olumsuzluk çelişkisi: {vocab.findings[finding.term].name} Bulgular "
                        "bölümünde izlenmedi olarak belirtilmiş, Sonuç bölümünde mevcut olarak geçiyor."
                    )
                    issues.append(Issue(finding.start, finding.end, message, "warning", RULE_ID))
                    break
    return issues


def _supported(organ: str | None, finding: str, asserted: set[Pair]) -> bool:
    return any(f == finding and (o == organ or o is None or organ is None) for o, f in asserted)


def _contradicted(organ: str | None, finding: str, negated: set[Pair]) -> bool:
    if (organ, finding) in negated or (None, finding) in negated:
        return True
    return organ is None and any(f == finding for _, f in negated)
