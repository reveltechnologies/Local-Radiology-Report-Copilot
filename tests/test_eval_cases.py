"""Tests for the labeled Layer 2 cases (python -m eval.cases), with fake models."""

from pathlib import Path

import pytest

from core.lexicon import word_key
from core.sections import parse_report
from core.types import ReportContext, SectionKind
from eval.cases import (
    CONTRADICTION_KINDS,
    FINE_KINDS,
    load_cases,
    report_text,
    score,
    summary,
)
from linter import lint
from linter.semantic import SemanticChecker

CASES = load_cases()


def _flags(checker: SemanticChecker):
    return lambda report: checker.check(report, ReportContext(), final=True)


def _layer1(report: str):
    return lint(report, ReportContext())


class Oracle:
    """Answers from the labels, quoting text that is in the report."""

    def __init__(self, cases, always: bool = False):
        self.always = always
        self.labels = {(c.findings, s.text): s.contradiction for c in cases for s in c.conclusions}

    def complete_constrained(self, prompt, **kwargs):
        findings, sentence = _parts(prompt)
        if not (self.always or self.labels[(findings, sentence)]):
            return '{"contradiction": false}'
        return (
            f'{{"contradiction": true, "findings_quote": "{findings.split(".")[0]}", '
            f'"conclusion_quote": "{sentence.rstrip(".")}"}}'
        )


def _parts(prompt: str) -> tuple[str, str]:
    question = prompt.rsplit("Bulgular:\n", 1)[1]
    findings, rest = question.split("\n\nSonuç cümlesi:\n", 1)
    return findings, rest.split("<|im_end|>", 1)[0]


class Never:
    def complete_constrained(self, prompt, **kwargs):
        return '{"contradiction": false}'


# --- the bundled cases ---------------------------------------------------------------

def test_bundled_cases_cover_both_splits_labels_and_every_kind() -> None:
    for split in ("dev", "test"):
        part = load_cases(split=split)
        assert part and all(c.split == split for c in part)
        assert {s.contradiction for c in part for s in c.conclusions} == {True, False}
    used = {s.kind for c in CASES for s in c.conclusions}
    assert used == set(CONTRADICTION_KINDS) | set(FINE_KINDS)
    assert len({c.id for c in CASES}) == len(CASES)
    assert sum(len(c.conclusions) for c in CASES) >= 150


def test_each_conclusion_is_one_sonuc_sentence_after_its_bulgular() -> None:
    for case in CASES:
        for conclusion in case.conclusions:
            parsed = parse_report(report_text(case.findings, conclusion.text))
            assert parsed.section(SectionKind.BULGULAR) is not None, case.id
            (sonuc,) = parsed.sections_of(SectionKind.SONUC)
            assert len(sonuc.sentences) == 1, (case.id, conclusion.text)


def test_cases_avoid_the_organs_of_the_prompt_examples() -> None:
    # The prompt's examples use thyroid, colon, pericardium, breast, axilla, stomach,
    # oesophagus and aorta.
    organs = ("tiroid", "kolon", "perikard", "meme", "aksiller", "mide", "ozofag", "aort")
    for case in CASES:
        texts = [case.findings, *(s.text for s in case.conclusions)]
        words = {word_key(w) for t in texts for w in t.split()}
        assert not any(w.startswith(organs) for w in words), case.id


def test_cases_have_no_spelling_flags() -> None:
    for case in CASES:
        for conclusion in case.conclusions:
            flags = [i for i in _layer1(report_text(case.findings, conclusion.text)) if i.rule_id == "spelling"]
            assert flags == [], case.id


# --- loading -------------------------------------------------------------------------

GOOD = """
[[case]]
id = "a"
split = "dev"
scan = "US"
findings = "Taş izlenmedi."
[[case.conclusion]]
text = "Kolelitiazis."
contradiction = true
kind = "reworded_negation"
"""


def test_a_minimal_file_loads(tmp_path: Path) -> None:
    path = tmp_path / "cases.toml"
    path.write_text(GOOD, encoding="utf-8")
    (case,) = load_cases(path)
    assert case.id == "a" and case.conclusions[0].contradiction is True


@pytest.mark.parametrize(
    ("change", "error"),
    [
        (('kind = "reworded_negation"', 'kind = "made_up"'), "kind"),
        (("contradiction = true", "contradiction = false"), "kind"),
        (('split = "dev"', 'split = "train"'), "split"),
        (('scan = "US"', 'scan = "US"\ncolour = "red"'), "unknown keys"),
        (('findings = "Taş izlenmedi."', 'findings = ""'), "findings"),
    ],
)
def test_invalid_cases_are_rejected(tmp_path: Path, change: tuple[str, str], error: str) -> None:
    path = tmp_path / "cases.toml"
    path.write_text(GOOD.replace(*change), encoding="utf-8")
    with pytest.raises(ValueError, match=error):
        load_cases(path)


def test_duplicate_ids_and_empty_cases_are_rejected(tmp_path: Path) -> None:
    path = tmp_path / "cases.toml"
    path.write_text(GOOD + GOOD, encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate"):
        load_cases(path)
    path.write_text(GOOD.split("[[case.conclusion]]")[0], encoding="utf-8")
    with pytest.raises(ValueError, match="conclusion"):
        load_cases(path)


# --- scoring -------------------------------------------------------------------------

def test_a_perfect_model_finds_every_contradiction_and_flags_nothing_else() -> None:
    result = score(CASES, _flags(SemanticChecker(Oracle(CASES))))
    assert result.recall() == 1.0
    assert result.false_flag_rate() == 0.0
    assert result.precision() == 1.0
    assert result.misses == [] and result.false_flags == []


def test_a_silent_model_finds_nothing() -> None:
    result = score(CASES, _flags(SemanticChecker(Never())))
    assert result.recall() == 0.0 and result.false_flag_rate() == 0.0
    assert result.precision() is None
    assert len(result.misses) == sum(s.contradiction for c in CASES for s in c.conclusions)


def test_a_model_that_always_says_yes_flags_every_fine_sentence() -> None:
    result = score(CASES, _flags(SemanticChecker(Oracle(CASES, always=True))))
    assert result.recall() == 1.0 and result.false_flag_rate() == 1.0
    assert result.false_flags[0].startswith(CASES[0].id + "/")


def test_flags_in_bulgular_do_not_count() -> None:
    # Layer 1 may flag a word in Bulgular; only flags in Sonuç are answers.
    result = score(CASES, _layer1)
    assert result.flagged["side"] > 0  # the side rule catches plain side swaps
    assert result.flagged["reworded_negation"] < result.total["reworded_negation"]


def test_summary_has_numbers_but_no_report_text() -> None:
    result = score(CASES, _flags(SemanticChecker(Never())))
    text = summary(result, score(CASES, _layer1), show_ids=True)
    assert "reworded_negation" in text and "Recall" in text
    for case in CASES:
        assert case.findings not in text
        for conclusion in case.conclusions:
            assert conclusion.text not in text
