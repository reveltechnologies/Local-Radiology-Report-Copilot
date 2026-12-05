"""Tests for the shared types in the interface contract."""

import pytest

from core.types import Issue, ReportContext, Sentence, Span, Suggestion


def test_report_context_defaults_to_unknown() -> None:
    ctx = ReportContext()
    assert ctx.patient_sex is None
    assert ctx.modality is None
    assert ctx.body_part is None


def test_report_context_rejects_unknown_sex() -> None:
    with pytest.raises(ValueError):
        ReportContext(patient_sex="K")  # type: ignore[arg-type]


def test_suggestion_rejects_unknown_source() -> None:
    with pytest.raises(ValueError):
        Suggestion(text="kist", source="cloud")  # type: ignore[arg-type]


def test_issue_validates_offsets() -> None:
    Issue(start=0, end=0, message="x", severity="warning", rule_id="r")
    with pytest.raises(ValueError):
        Issue(start=3, end=2, message="x", severity="warning", rule_id="r")
    with pytest.raises(ValueError):
        Issue(start=-1, end=2, message="x", severity="warning", rule_id="r")


def test_span_validates_offsets() -> None:
    with pytest.raises(ValueError):
        Span(5, 4)


def test_report_text_is_kept_out_of_repr() -> None:
    # Guards against report text leaking into logs through repr() / f-strings.
    assert "böbrek" not in repr(Suggestion(text="böbrekte kist", source="history"))
    assert "böbrek" not in repr(Sentence(start=0, end=13, text="böbrekte kist"))


def test_types_are_immutable() -> None:
    ctx = ReportContext(patient_sex="F")
    with pytest.raises(AttributeError):
        ctx.patient_sex = "M"  # type: ignore[misc]
