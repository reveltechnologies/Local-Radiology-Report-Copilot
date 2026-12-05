"""Tests for the linter's text analysis: suffix matching, clauses, negation scope."""

import pytest

from core.lexicon import is_hedge_word, side_of
from linter.analysis import analyze, stem_matches
from linter.vocabulary import load_vocabulary

VOCAB = load_vocabulary()


@pytest.mark.parametrize(
    ("word", "stem"),
    [
        ("bobrek", "bobrek"),
        ("bobrekte", "bobrek"),
        ("bobreginde", "bobreg"),
        ("bobreklerinde", "bobrek"),
        ("bobregin", "bobreg"),
        ("kesesinde", "kese"),
        ("overlerde", "over"),
        ("prostatta", "prostat"),
        ("kisti", "kist"),
        ("kistler", "kist"),
        ("tasi", "tas"),
    ],
)
def test_turkish_suffixes_are_accepted(word: str, stem: str) -> None:
    assert stem_matches(word, stem)


@pytest.mark.parametrize(
    ("word", "stem"),
    [("kistik", "kist"), ("tasarim", "tas"), ("nodular", "nodul"), ("overlap", "over"), ("solid", "sol")],
)
def test_other_words_sharing_a_prefix_are_rejected(word: str, stem: str) -> None:
    assert not stem_matches(word, stem)


def test_side_of() -> None:
    assert side_of("Sağ") == {"sağ"}
    assert side_of("soldaki") == {"sol"}
    assert side_of("bilateral") == {"sağ", "sol"}
    assert side_of("solid") is None


def test_hedge_words() -> None:
    assert is_hedge_word("dışlanamaz")
    assert is_hedge_word("ekarte edilemez".split()[1])
    assert not is_hedge_word("izlenmedi")


def test_organs_findings_and_sides_per_clause() -> None:
    text = "Bulgular: Sağ böbreğinde 2 cm kist izlendi, sol böbrekte taş mevcuttur."
    clauses = analyze(text, VOCAB)
    assert len(clauses) == 2
    first, second = clauses
    assert [m.term for m in first.organs] == ["bobrek"]
    assert [m.term for m in first.findings] == ["kist"]
    assert first.sides == frozenset({"sağ"})
    assert text[first.organs[0].start : first.organs[0].end] == "böbreğinde"
    assert second.sides == frozenset({"sol"})
    assert [m.term for m in second.findings] == ["tas"]


def test_clauses_split_on_ancak_but_not_on_decimal_comma() -> None:
    clauses = analyze("Bulgular: Kist 2,5 cm izlendi ancak taş saptanmadı.", VOCAB)
    assert len(clauses) == 2
    assert not clauses[0].negated
    assert clauses[1].negated


def test_multiword_term() -> None:
    text = "Bulgular: Seminal veziküllerde kist yoktur."
    (clause,) = analyze(text, VOCAB)
    (organ,) = clause.organs
    assert organ.term == "seminal_vezikul"
    assert text[organ.start : organ.end] == "Seminal veziküllerde"
    assert clause.negated


def test_genitive_finding_is_a_modifier_not_the_negated_subject() -> None:
    (clause,) = analyze("Bulgular: Kistin içinde kalsifikasyon izlenmedi.", VOCAB)
    assert clause.negated
    assert [m.term for m in clause.negated_findings] == ["kalsifikasyon"]


def test_hedged_clause() -> None:
    (clause,) = analyze("Bulgular: Kitle dışlanamaz.", VOCAB)
    assert clause.hedged
