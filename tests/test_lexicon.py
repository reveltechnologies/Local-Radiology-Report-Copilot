"""Tests for the shared word lists: sides, negations, measurements."""

import pytest

from core.lexicon import has_digit, is_negation_word, is_side_word


@pytest.mark.parametrize(
    "word",
    ["sağ", "Sol", "SAĞ", "sağda", "Solda", "sağdaki", "soldan", "sağ,", "sol.", "sag", "bilateral"],
)
def test_side_words(word: str) -> None:
    assert is_side_word(word)


@pytest.mark.parametrize("word", ["solid", "solunum", "sağlam", "solukluk", "soliter", "sağlıklı", ""])
def test_not_side_words(word: str) -> None:
    assert not is_side_word(word)


@pytest.mark.parametrize(
    "word",
    [
        "izlenmedi",
        "izlenmedi.",
        "saptanmadı",
        "SAPTANMADI",
        "yoktur",
        "yok",
        "değildir",
        "değil",
        "izlenmemiştir",
        "saptanmamıştır",
        "görülmemektedir",
        "izlenmeyen",
        "rastlanmadı",
    ],
)
def test_negation_words(word: str) -> None:
    assert is_negation_word(word)


@pytest.mark.parametrize(
    "word",
    ["izlendi", "saptandı", "normaldir", "mevcuttur", "simetriktir", "homojendir", "ölçüldü", "yerindedir"],
)
def test_not_negation_words(word: str) -> None:
    assert not is_negation_word(word)


@pytest.mark.parametrize(("word", "expected"), [("2,5", True), ("L4-5", True), ("11.2.", True), ("cm", False)])
def test_has_digit(word: str, expected: bool) -> None:
    assert has_digit(word) is expected
