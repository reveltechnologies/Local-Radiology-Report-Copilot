"""Tests for converting between Python code-point offsets and JavaScript UTF-16 offsets."""

import pytest

from core.offsets import codepoint_to_utf16, utf16_to_codepoint


def test_turkish_text_has_identical_offsets() -> None:
    text = "Sağ böbrekte kist. İzlenim: ŞÜPHELİ"
    for i in range(len(text) + 1):
        assert codepoint_to_utf16(text, i) == i
        assert utf16_to_codepoint(text, i) == i


def test_astral_characters_take_two_utf16_units() -> None:
    text = "a😀b"  # U+1F600 is outside the BMP
    assert codepoint_to_utf16(text, 0) == 0
    assert codepoint_to_utf16(text, 1) == 1
    assert codepoint_to_utf16(text, 2) == 3
    assert codepoint_to_utf16(text, 3) == 4
    assert utf16_to_codepoint(text, 3) == 2
    assert utf16_to_codepoint(text, 4) == 3


def test_offset_inside_surrogate_pair_raises() -> None:
    with pytest.raises(ValueError):
        utf16_to_codepoint("a😀b", 2)


def test_out_of_range_raises() -> None:
    with pytest.raises(ValueError):
        codepoint_to_utf16("abc", 4)
    with pytest.raises(ValueError):
        utf16_to_codepoint("abc", -1)
