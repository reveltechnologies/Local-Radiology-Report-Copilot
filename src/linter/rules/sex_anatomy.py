"""Sex and anatomy: organs that do not fit the patient's sex.

Every mention is flagged, negated ones included: "overler izlenmedi" in a male
patient's report usually means text was copied from another report.
"""

from __future__ import annotations

from core.types import Issue, ReportContext
from linter.analysis import Clause
from linter.vocabulary import Vocabulary

RULE_ID = "sex_anatomy"


def check(clauses: list[Clause], context: ReportContext, vocab: Vocabulary) -> list[Issue]:
    if context.patient_sex == "M":
        wrong, patient = set(vocab.female_only), "erkek"
    elif context.patient_sex == "F":
        wrong, patient = set(vocab.male_only), "kadın"
    else:
        return []
    issues = []
    for clause in clauses:
        for organ in clause.organs:
            if organ.term in wrong:
                message = (
                    f"Cinsiyet uyumsuzluğu: hasta {patient}, "
                    f"ancak raporda {vocab.organs[organ.term].name} geçiyor."
                )
                issues.append(Issue(organ.start, organ.end, message, "warning", RULE_ID))
    return issues
