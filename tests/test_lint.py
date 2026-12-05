"""Tests for the lint() contract function and the vocabulary config."""

from pathlib import Path

import pytest

import linter
from core.types import Issue, ReportContext
from linter.vocabulary import load_vocabulary

FIXTURES = Path(__file__).parent / "fixtures"


def test_contract_function() -> None:
    text = "BULGULAR:\nSağ böbrekte kist izlendi.\nSONUÇ:\nSol böbrekte kist.\n"
    found = linter.lint(text, ReportContext(patient_sex="M"))
    assert all(isinstance(i, Issue) for i in found)
    assert [i.rule_id for i in found] == ["laterality"]


def test_issues_are_sorted_and_inside_the_report() -> None:
    text = (
        "BULGULAR:\nUterus normal. Sağ böbrekte kist izlendi. Taş izlenmedi. Dalak boyutu 112 cm.\n"
        "SONUÇ:\nSol böbrekte kist. Taş.\n"
    )
    found = linter.lint(text, ReportContext(patient_sex="M"))
    assert {i.rule_id for i in found} == {"sex_anatomy", "laterality", "negation", "measurement_unit"}
    assert found == sorted(found, key=lambda i: (i.start, i.end, i.rule_id))
    for issue in found:
        assert 0 <= issue.start < issue.end <= len(text)


def test_lint_does_not_change_the_report() -> None:
    text = "BULGULAR:\nSağ böbrekte kist izlendi.\nSONUÇ:\nSol böbrekte kist.\n"
    copy = str(text)
    linter.lint(text, ReportContext())
    assert text == copy


@pytest.mark.parametrize(
    ("name", "sex"),
    [
        ("bt_abdomen_full.txt", "F"),
        ("bt_abdomen_full.txt", "M"),
        ("mr_lomber_no_headings.txt", None),
        ("bt_kranial_missing_sonuc.txt", "F"),
        ("bt_toraks_ascii_izlenim.txt", "M"),
    ],
)
def test_clean_fixtures_have_no_issues(name: str, sex: str | None) -> None:
    text = (FIXTURES / name).read_text(encoding="utf-8")
    assert linter.lint(text, ReportContext(patient_sex=sex)) == []


def test_empty_report() -> None:
    assert linter.lint("", ReportContext()) == []


def test_default_vocabulary_loads() -> None:
    vocab = load_vocabulary()
    assert "bobrek" in vocab.organs and "kist" in vocab.findings
    assert set(vocab.female_only) == {"uterus", "over", "endometrium"}
    assert set(vocab.male_only) == {"prostat", "seminal_vezikul"}


@pytest.mark.parametrize(
    "content",
    [
        '[organs.a]\nname = "a"\n',  # no forms
        '[organs.a]\nname = "a"\nforms = []\n',  # empty forms
        '[organs.a]\nname = "a"\nforms = ["a"]\n[sex_specific]\nmale_only = ["zzz"]\n',  # unknown id
        '[organs.a]\nname = "a"\nforms = ["a"]\ncolour = "red"\n',  # unknown key
    ],
)
def test_invalid_vocabulary_is_rejected(tmp_path: Path, content: str) -> None:
    path = tmp_path / "vocabulary.toml"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError):
        load_vocabulary(path)
