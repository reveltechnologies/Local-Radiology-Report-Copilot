"""Laterality: the same organ AND finding must have the same side in Bulgular and Sonuç.

Bulgular may name both sides ("sağ ve sol", "bilateral"); then either side in Sonuç is
fine. A Sonuç clause with two sides and several organ/finding pairs is skipped, because
it cannot be told which side goes with which pair. Negated and hedged clauses are ignored.
"""

from __future__ import annotations

from core.types import Issue, SectionKind
from linter.analysis import Clause
from linter.vocabulary import Vocabulary

RULE_ID = "laterality"


def check(clauses: list[Clause], vocab: Vocabulary) -> list[Issue]:
    stated: dict[tuple[str | None, str], set[str]] = {}
    for clause in _usable(clauses, SectionKind.BULGULAR):
        for pair in _organ_pairs(clause):
            stated.setdefault(pair, set()).update(clause.sides)

    issues: dict[tuple[int, int], Issue] = {}
    for clause in _usable(clauses, SectionKind.SONUC):
        pairs = _organ_pairs(clause)
        if len(clause.sides) > 1 and len(pairs) > 1:
            continue
        for organ, finding in sorted(pairs, key=str):
            known = stated.get((organ, finding))
            if not known:
                continue
            for mention in clause.side_mentions:
                if mention.sides <= known or (mention.start, mention.end) in issues:
                    continue
                message = (
                    f"Taraf uyumsuzluğu: {vocab.organs[organ].name} ({vocab.findings[finding].name}) "
                    f"Bulgular bölümünde {_sides(known)} tarafta, "
                    f"Sonuç bölümünde {_sides(mention.sides)} tarafta belirtilmiş."
                )
                issues[(mention.start, mention.end)] = Issue(
                    mention.start, mention.end, message, "warning", RULE_ID
                )
    return list(issues.values())


def _usable(clauses: list[Clause], section: SectionKind) -> list[Clause]:
    return [
        c for c in clauses
        if c.section is section and c.sides and not c.negated and not c.hedged
    ]


def _organ_pairs(clause: Clause) -> set[tuple[str | None, str]]:
    return {pair for pair in clause.pairs() if pair[0] is not None}


def _sides(sides: set[str] | frozenset[str]) -> str:
    return " ve ".join(sorted(sides))
