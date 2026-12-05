"""Tests for Turkish casing, NFC normalization and the offset map back to the original."""

import pytest

from core.normalize import ascii_fold, normalize, turkish_lower


# --- Turkish casing -------------------------------------------------------------

@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("İSTANBUL", "istanbul"),
        ("IŞIK", "ışık"),
        ("KLİNİK BİLGİ", "klinik bilgi"),
        ("BÖBREĞİNDE", "böbreğinde"),
        ("Iİ", "ıi"),
        ("SONUÇ", "sonuç"),
        ("abc", "abc"),
        ("", ""),
    ],
)
def test_turkish_lower(raw: str, expected: str) -> None:
    assert turkish_lower(raw) == expected


def test_turkish_lower_keeps_length() -> None:
    # Plain str.lower() turns "İ" into two code points ("i" + U+0307), which breaks offsets.
    assert len("İ".lower()) == 2
    assert len(turkish_lower("İÇİNDE")) == len("İÇİNDE")


def test_ascii_fold_is_one_to_one() -> None:
    folded = ascii_fold("ışık çağrı öğün ümit")
    assert folded == "isik cagri ogun umit"
    assert len(folded) == len("ışık çağrı öğün ümit")


# --- normalize(): NFC + casing + offset map --------------------------------------

def test_plain_text_maps_identically() -> None:
    raw = "Karaciğer normal. Dalak 11,2 cm."
    norm = normalize(raw)
    assert norm.text == turkish_lower(raw)
    for i in range(len(raw) + 1):
        for j in range(i, len(raw) + 1):
            assert norm.to_original(i, j) == (i, j)


def test_lowercase_can_be_disabled() -> None:
    assert normalize("BULGULAR", lowercase=False).text == "BULGULAR"


def test_empty_text() -> None:
    norm = normalize("")
    assert norm.text == ""
    assert norm.to_original(0, 0) == (0, 0)
    assert norm.from_original(0) == 0


def test_decomposed_dotted_capital_i_is_composed_then_lowered() -> None:
    raw = "KL" + "İ" + "N" + "İ" + "K"  # "KLİNİK" written with combining dots
    norm = normalize(raw)
    assert norm.text == "klinik"
    # The whole word maps back to the whole original span.
    assert norm.to_original(0, len(norm.text)) == (0, len(raw))
    # The composed "i" at index 2 maps back to both original code points ("I" + U+0307).
    assert norm.to_original(2, 3) == (2, 4)
    # Characters after it are shifted back correctly.
    assert raw[slice(*norm.to_original(3, 4))] == "N"


def test_decomposed_c_cedilla() -> None:
    raw = "Sonuç: kist"
    norm = normalize(raw)
    assert norm.text == "sonuç: kist"
    start, end = norm.to_original(0, 6)  # "sonuç:"
    assert raw[start:end] == "Sonuç:"
    start, end = norm.to_original(7, 11)  # "kist"
    assert raw[start:end] == "kist"


def test_typographic_apostrophe_and_spaces() -> None:
    raw = "BT’de kist"
    norm = normalize(raw)
    assert norm.text == "bt'de kist"
    assert norm.to_original(0, len(norm.text)) == (0, len(raw))


def test_soft_hyphen_is_removed_and_offsets_skip_it() -> None:
    raw = "böb­rek kist"
    norm = normalize(raw)
    assert norm.text == "böbrek kist"
    start, end = norm.to_original(0, 6)
    assert raw[start:end] == "böb­rek"
    start, end = norm.to_original(7, 11)
    assert raw[start:end] == "kist"


def test_from_original_maps_cursor_positions() -> None:
    raw = "a­b İc"
    norm = normalize(raw)
    assert norm.text == "ab ic"
    assert norm.from_original(0) == 0
    assert norm.from_original(1) == 1  # before the soft hyphen
    assert norm.from_original(2) == 1  # after the soft hyphen, before "b"
    assert norm.from_original(3) == 2
    assert norm.from_original(len(raw)) == len(norm.text)
    # A cursor between "I" and its combining dot lands after the composed character.
    assert norm.from_original(5) == 4


def test_offsets_out_of_range_raise() -> None:
    norm = normalize("abc")
    with pytest.raises(ValueError):
        norm.to_original(2, 1)
    with pytest.raises(ValueError):
        norm.to_original(0, 4)
    with pytest.raises(ValueError):
        norm.from_original(4)


def test_repr_does_not_contain_report_text() -> None:
    norm = normalize("Sağ böbrekte kist")
    assert "böbrek" not in repr(norm)
