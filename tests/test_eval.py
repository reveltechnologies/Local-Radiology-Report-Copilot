"""Tests for phase 4: synthetic reports, error injection and scoring."""

from collections import Counter

import pytest

from core.lexicon import is_negation_word
from core.sections import parse_report
from core.types import Issue, SectionKind
from eval.generate import generate_reports
from eval.inject import KINDS, apply_injection
from eval.metrics import Results, evaluate, rule_group
from linter import Linter

REPORTS = generate_reports(60, seed=7)
SIDES = {"Sağ", "Sol", "sağ", "sol"}


def all_cases():
    for report in REPORTS:
        for injection in report.injections:
            yield report, injection


# --- generator ------------------------------------------------------------------

def test_generation_is_deterministic() -> None:
    again = generate_reports(60, seed=7)
    assert [r.text for r in again] == [r.text for r in REPORTS]
    assert [r.text for r in generate_reports(60, seed=8)] != [r.text for r in REPORTS]


def test_reports_have_bulgular_and_sonuc() -> None:
    for report in REPORTS:
        parsed = parse_report(report.text)
        assert parsed.section(SectionKind.BULGULAR) is not None
        assert parsed.section(SectionKind.SONUC) is not None
        assert report.context.patient_sex in ("F", "M")


def test_every_error_kind_is_generated() -> None:
    kinds = Counter(i.kind for _, i in all_cases())
    assert set(kinds) == set(KINDS)


# --- injection ------------------------------------------------------------------

def test_injections_change_what_they_say() -> None:
    for report, inj in all_cases():
        text, context = apply_injection(report, inj)
        old = report.text[inj.start : inj.end]
        assert inj.expected, inj
        for start, end in inj.expected:
            assert 0 <= start < end <= len(text)

        if inj.kind == "swap_side":
            assert old in SIDES and inj.replacement in SIDES and old.lower() != inj.replacement.lower()
            assert [text[s:e] for s, e in inj.expected] == [inj.replacement]
        elif inj.kind == "drop_negation":
            assert is_negation_word(old)
            assert not is_negation_word(inj.replacement)
        elif inj.kind == "change_unit":
            assert {old, inj.replacement} == {"mm", "cm"}
            (span,) = inj.expected
            assert text[slice(*span)].endswith(inj.replacement)
        elif inj.kind == "contradict_conclusion":
            sonuc = parse_report(text).section(SectionKind.SONUC)
            for start, end in inj.expected:
                assert sonuc.body.start <= start < end <= sonuc.body.end
        elif inj.kind == "swap_sex":
            assert text == report.text
            assert context.patient_sex != report.context.patient_sex
        else:
            pytest.fail(f"unknown kind {inj.kind}")


def test_clean_report_is_unchanged_by_generation_of_injections() -> None:
    for report, inj in all_cases():
        assert report.text[: min(inj.start, len(report.text))] == apply_injection(report, inj)[0][: inj.start]


# --- scoring --------------------------------------------------------------------

def test_rule_group() -> None:
    assert rule_group("measurement_unit") == rule_group("measurement_range") == "measurement"
    assert rule_group("laterality") == "laterality"


def test_scoring_counts() -> None:
    results = Results()
    hit = Issue(10, 13, "m", "warning", "laterality")
    miss_elsewhere = Issue(40, 45, "m", "warning", "laterality")
    other_rule = Issue(10, 13, "m", "warning", "negation")
    results.add_case("swap_side", "laterality", [(10, 13)], [hit, miss_elsewhere, other_rule])
    results.add_case("swap_side", "laterality", [(5, 8)], [])
    results.add_clean([Issue(0, 2, "m", "warning", "negation")])
    results.add_clean([])

    assert results.recall("laterality") == 0.5
    assert results.precision("laterality") == 0.5  # 1 true, 1 false
    assert results.precision("negation") == 0.0  # flags that hit nothing injected
    assert results.recall_by_kind("swap_side") == 0.5
    assert results.false_flags_per_clean_report() == 0.5
    assert results.false_flags_per_clean_report("laterality") == 0.0
    assert results.precision("sex_anatomy") is None  # never flagged


def test_table_mentions_every_rule() -> None:
    table = evaluate(REPORTS[:10], Linter()).format_table()
    for name in ("laterality", "negation", "measurement", "sex_anatomy", "swap_side"):
        assert name in table


# --- end to end -----------------------------------------------------------------

def test_current_linter_on_synthetic_data() -> None:
    """Regression guard: these numbers describe the linter today on synthetic data."""
    results = evaluate(REPORTS, Linter())
    assert results.false_flags_per_clean_report() == 0
    assert results.recall("laterality") == 1.0
    assert results.recall("negation") == 1.0
    assert results.recall("sex_anatomy") == 1.0
    assert results.precision("laterality") == 1.0
    assert results.precision("negation") == 1.0
    # The wide placeholder limits only catch unit slips that leave the range.
    assert 0 < results.recall("measurement") < 1.0
