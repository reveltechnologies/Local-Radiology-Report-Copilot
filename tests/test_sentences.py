"""Tests for the sentence splitter: decimals, abbreviations, ordinals, list markers."""

from core.sentences import split_sentences


def texts(text: str) -> list[str]:
    return [s.text for s in split_sentences(text)]


def test_basic_split() -> None:
    assert texts("Karaciğer normaldir. Dalak normaldir.") == [
        "Karaciğer normaldir.",
        "Dalak normaldir.",
    ]


def test_decimal_comma_does_not_split() -> None:
    assert texts("Sağ böbrekte 2,5 cm kist izlendi. Sol böbrek normaldir.") == [
        "Sağ böbrekte 2,5 cm kist izlendi.",
        "Sol böbrek normaldir.",
    ]


def test_decimal_point_does_not_split() -> None:
    assert texts("Dalak 11.5 cm ölçüldü. Karaciğer normal.") == [
        "Dalak 11.5 cm ölçüldü.",
        "Karaciğer normal.",
    ]


def test_unit_at_sentence_end_splits() -> None:
    assert texts("Nodül 6 mm. Plevral efüzyon yoktur.") == [
        "Nodül 6 mm.",
        "Plevral efüzyon yoktur.",
    ]


def test_abbreviations_do_not_split() -> None:
    assert texts("İnceleme Dr. Kaya'nın talebiyle yapıldı. Lezyon yak. 3 cm.") == [
        "İnceleme Dr. Kaya'nın talebiyle yapıldı.",
        "Lezyon yak. 3 cm.",
    ]


def test_abbreviations_are_matched_with_turkish_casing() -> None:
    assert texts("Kalsifik odaklar (ÖRN. sol lobda) izlendi. Doç. Dr. Ak onayladı.") == [
        "Kalsifik odaklar (ÖRN. sol lobda) izlendi.",
        "Doç. Dr. Ak onayladı.",
    ]


def test_ordinal_number_before_lowercase_word_does_not_split() -> None:
    assert texts("3. lomber vertebrada hemanjiyom izlendi. 4. ventrikül normal.") == [
        "3. lomber vertebrada hemanjiyom izlendi.",
        "4. ventrikül normal.",
    ]


def test_number_before_capitalised_word_splits() -> None:
    assert texts("Nodül sayısı 3. Karaciğer normaldir.") == [
        "Nodül sayısı 3.",
        "Karaciğer normaldir.",
    ]


def test_newline_is_a_boundary_even_without_punctuation() -> None:
    assert texts("Karaciğer normal\nDalak normal") == ["Karaciğer normal", "Dalak normal"]


def test_crlf_is_not_included_in_sentences() -> None:
    assert texts("Karaciğer normal.\r\nDalak normal.\r\n") == ["Karaciğer normal.", "Dalak normal."]


def test_list_markers_are_excluded() -> None:
    text = "1. Karaciğerde kist.\n2) Dalak normal.\n- Safra kesesi normal.\n• Pankreas normal."
    assert texts(text) == [
        "Karaciğerde kist.",
        "Dalak normal.",
        "Safra kesesi normal.",
        "Pankreas normal.",
    ]


def test_closing_bracket_stays_with_sentence() -> None:
    assert texts("Kist izlendi (seri 3, kesit 12.) Dalak normal.") == [
        "Kist izlendi (seri 3, kesit 12.)",
        "Dalak normal.",
    ]


def test_question_exclamation_and_ellipsis() -> None:
    assert texts("Kist? Takip önerilir... Acil!") == ["Kist?", "Takip önerilir...", "Acil!"]


def test_offsets_slice_the_original_text() -> None:
    text = "  Sağ böbrekte kist.   Sol böbrek normal.  "
    for s in split_sentences(text):
        assert text[s.start : s.end] == s.text


def test_range_arguments_give_absolute_offsets() -> None:
    text = "BULGULAR: Kist izlendi. Dalak normal.\nSONUÇ: Kist."
    start = text.index("Kist")
    end = text.index("\nSONUÇ")
    sentences = split_sentences(text, start, end)
    assert [s.text for s in sentences] == ["Kist izlendi.", "Dalak normal."]
    assert sentences[0].start == start
    for s in sentences:
        assert text[s.start : s.end] == s.text


def test_empty_and_whitespace_only() -> None:
    assert split_sentences("") == []
    assert split_sentences(" \n\t\r\n ") == []
