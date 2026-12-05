"""Helpers shared by the linter tests."""

from __future__ import annotations

from core.types import Issue, PatientSex, ReportContext
from linter import Linter

_LINTER = Linter()


def report(bulgular: str, sonuc: str | None = None) -> str:
    text = f"BULGULAR:\n{bulgular}\n"
    if sonuc is not None:
        text += f"SONUÇ:\n{sonuc}\n"
    return text


def issues(text: str, rule_id: str | None = None, sex: PatientSex | None = None) -> list[Issue]:
    found = _LINTER.lint(text, ReportContext(patient_sex=sex))
    return [i for i in found if rule_id is None or i.rule_id == rule_id]


def flagged(text: str, rule_id: str, sex: PatientSex | None = None) -> list[str]:
    """The flagged text of each issue."""
    return [text[i.start : i.end] for i in issues(text, rule_id, sex)]
