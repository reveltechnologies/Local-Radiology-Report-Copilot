"""Report templates: fixed sentences with `___` blanks, kept in a TOML file.

    [[template]]
    text = "Dalak boyutu ___ cm olarak ölçüldü."   # required
    modality = "BT"                              # optional
    body_part = "abdomen"                        # optional
    section = "bulgular"                         # optional: klinik_bilgi, teknik, bulgular, sonuc

Templates are written by the team, not copied from past reports, so they may contain
negations ("... izlenmedi."). They trigger after two typed words.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

from autocomplete.phrases import PhraseIndex
from core.types import ReportContext, SectionKind

DEFAULT_TEMPLATES = Path(__file__).with_name("templates.toml")
TEMPLATE_MIN_WORDS = 2
_KEYS = {"text", "modality", "body_part", "section"}


def load_templates(path: Path = DEFAULT_TEMPLATES) -> PhraseIndex:
    with open(path, "rb") as f:
        data = tomllib.load(f)  # TOMLDecodeError is a ValueError
    items = data.get("template", [])
    if not isinstance(items, list):
        raise ValueError(f"{path.name}: 'template' must be an array of tables")

    index = PhraseIndex(min_count=1, min_words=TEMPLATE_MIN_WORDS, stop_at_negation=False)
    for number, item in enumerate(items, start=1):
        where = f"{path.name}: template {number}"
        if not isinstance(item, dict):
            raise ValueError(f"{where}: must be a table")
        unknown = set(item) - _KEYS
        if unknown:
            raise ValueError(f"{where}: unknown keys {sorted(unknown)}")
        for key in _KEYS:
            if key in item and not isinstance(item[key], str):
                raise ValueError(f"{where}: '{key}' must be a string")
        text = item.get("text", "")
        if not text.strip():
            raise ValueError(f"{where}: 'text' is required")
        section = None
        if "section" in item:
            try:
                section = SectionKind(item["section"])
            except ValueError:
                choices = ", ".join(k.value for k in SectionKind)
                raise ValueError(f"{where}: 'section' must be one of {choices}") from None
        context = ReportContext(modality=item.get("modality"), body_part=item.get("body_part"))
        index.add(text, context, section)
    return index
