"""Spelling: a word that is almost a known term (core/terms.txt) is a possible typo.

Severity "info": a hint for the typist, less important than a contradiction. The
message names the probable spelling; the report itself is never changed.
"""

from __future__ import annotations

from core.types import Issue
from linter.analysis import Clause
from linter.spelling import Speller

RULE_ID = "spelling"


def check(text: str, clauses: list[Clause], speller: Speller) -> list[Issue]:
    issues = []
    for clause in clauses:
        for token in clause.tokens:
            word = text[token.start : token.end]
            correction = speller.correction(word)
            if correction is None:
                continue
            if word[:1].isupper():
                correction = _upper_first(correction)
            message = f"Yazım hatası olabilir: “{word}” yerine “{correction}” mi?"
            issues.append(Issue(token.start, token.end, message, "info", RULE_ID))
    return issues


def _upper_first(word: str) -> str:
    first = {"i": "İ", "ı": "I"}.get(word[0], word[0].upper())
    return first + word[1:]
