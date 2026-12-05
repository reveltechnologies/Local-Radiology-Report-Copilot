"""Measurements: values outside the plausibility limits in limits.toml.

If the value would fit after swapping mm and cm, the issue is reported as a probable
unit error (`measurement_unit`); otherwise as out of range (`measurement_range`).
"""

from __future__ import annotations

from core.types import Issue
from linter.analysis import Clause, stem_matches
from linter.measurements import QUANTITIES, Limit, Measurement, find_measurements

RANGE_ID = "measurement_range"
UNIT_ID = "measurement_unit"
_SWAP = {"mm": "cm", "cm": "mm"}


def check(text: str, clauses: list[Clause], limits: tuple[Limit, ...]) -> list[Issue]:
    issues = []
    for clause in clauses:
        for m in find_measurements(text, clause.start, clause.end):
            limit = _limit_for(m, clause, limits)
            if limit is None:
                continue
            issue = _check_one(text, m, limit)
            if issue is not None:
                issues.append(issue)
    return issues


def _limit_for(m: Measurement, clause: Clause, limits: tuple[Limit, ...]) -> Limit | None:
    keys = [t.key for t in clause.tokens]
    for limit in limits:
        if limit.quantity != m.quantity or not limit.requires or clause.findings:
            continue
        if all(any(stem_matches(k, s) for k in keys for s in alt) for alt in limit.requires):
            return limit
    return next((lim for lim in limits if lim.quantity == m.quantity and not lim.requires), None)


def _check_one(text: str, m: Measurement, limit: Limit) -> Issue | None:
    base, factors = QUANTITIES[limit.quantity]
    if all(limit.allows(v * factors[m.unit]) for v in m.values):
        return None
    note = "" if limit.verified else "; sınır doğrulanmamış"
    expected = f"{limit.name} için beklenen {_range(limit, base)}{note}"
    other = _SWAP.get(m.unit)
    if other and all(limit.allows(v * factors[other]) for v in m.values):
        message = (
            f"Birim hatası olabilir: {text[m.start : m.end]} yerine {other} mi? ({expected})"
        )
        return Issue(m.start, m.end, message, "warning", UNIT_ID)
    message = f"Ölçüm beklenen aralığın dışında ({expected})."
    return Issue(m.start, m.end, message, "warning", RANGE_ID)


def _range(limit: Limit, base: str) -> str:
    if limit.min is not None and limit.max is not None:
        return f"{_num(limit.min)}–{_num(limit.max)} {base}"
    if limit.max is not None:
        return f"en fazla {_num(limit.max)} {base}"
    return f"en az {_num(limit.min)} {base}"


def _num(value: float | None) -> str:
    assert value is not None
    return str(int(value)) if value == int(value) else str(value).replace(".", ",")
