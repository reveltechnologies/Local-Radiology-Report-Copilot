"""Conversion between Python code-point offsets and JavaScript UTF-16 offsets.

Python strings index by code point; JavaScript strings index by UTF-16 code unit.
They differ only for characters outside the Basic Multilingual Plane (emoji and the
like), which take two UTF-16 units. All Turkish letters are in the BMP.
"""


def _units(ch: str) -> int:
    return 2 if ord(ch) > 0xFFFF else 1


def codepoint_to_utf16(text: str, offset: int) -> int:
    if not 0 <= offset <= len(text):
        raise ValueError(f"offset {offset} out of range for length {len(text)}")
    return offset + sum(1 for ch in text[:offset] if ord(ch) > 0xFFFF)


def utf16_to_codepoint(text: str, offset: int) -> int:
    if offset < 0:
        raise ValueError(f"offset {offset} is negative")
    units = 0
    for index, ch in enumerate(text):
        if units == offset:
            return index
        units += _units(ch)
        if units > offset:
            raise ValueError(f"UTF-16 offset {offset} falls inside a surrogate pair")
    if units == offset:
        return len(text)
    raise ValueError(f"UTF-16 offset {offset} out of range (text has {units} units)")
