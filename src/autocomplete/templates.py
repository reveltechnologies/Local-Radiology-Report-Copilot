"""The sentence list: fixed sentences, optionally with `___` blanks, kept in a TOML file.

    [[template]]
    modality = "US"            # optional, like body_part, section and sex
    body_part = "abdomen"
    section = "bulgular"       # klinik_bilgi, teknik, bulgular, sonuc
    sex = "F"                  # F or M, for sex-specific organs
    texts = [                  # in report order; or text = "..." for one sentence
      "Safra kesesi | normal boyutta olup duvar kalınlığı normaldir.",
    ]

`|` ends the topic, the part that names what the sentence is about. After a finished
sentence only the next topic is suggested, never a finding, so that nobody can write a
normal report by pressing Tab without reading.

Templates are written by the team, not copied from past reports, so they may contain
negations ("... izlenmedi."). Three limits apply: a negation needs two typed words; it is
never added on its own after a finding the user typed; and it is not offered when the user
described the same thing in their own words.

A suggestion needs two typed words. One is enough if a single sentence fits, if the word
is a whole topic, or if the sentence comes next in the list.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from autocomplete.phrases import (
    Query,
    compatible,
    context_value,
    display_token,
    ghost_text,
    is_masked,
    token_key,
    tokenize,
)
from core.lexicon import is_negation_word
from core.types import ReportContext, SectionKind

DEFAULT_TEMPLATES = Path(__file__).with_name("templates.toml")
MIN_LETTERS = 3  # typed before the first word is completed
_KEYS = {"text", "texts", "modality", "body_part", "section", "sex"}


@dataclass(frozen=True, slots=True)
class _Template:
    group: int  # the [[template]] table it comes from
    tokens: tuple[str, ...]  # as shown
    keys: tuple[str, ...]  # as matched
    key: str
    topic: str  # as shown, "" without a `|`
    topic_key: str
    negations: tuple[int, ...]
    has_blank: bool
    modality: str | None
    body_part: str | None
    section: SectionKind | None
    sex: str | None

    def fits(self, query: Query, context: ReportContext) -> bool:
        return (
            compatible(self.modality, context_value(context.modality))
            and compatible(self.body_part, context_value(context.body_part))
            and compatible(self.sex, context.patient_sex)
            and compatible(self.section, query.section)
        )

    @property
    def detail(self) -> int:
        """How specific the template is; the most specific ones that fit are used."""
        return sum(v is not None for v in (self.modality, self.body_part, self.sex))


class TemplateIndex:
    def __init__(self, templates: list[_Template]):
        self._templates = templates
        self._known = {t.key for t in templates}

    def __len__(self) -> int:
        return len(self._templates)

    def words(self) -> list[str]:
        """Every word of every sentence, as shown (blanks included)."""
        return [token for t in self._templates for token in t.tokens]

    def complete(self, query: Query, context: ReportContext) -> str | None:
        """The ghost text for this query, or None."""
        written = query.earlier + query.later
        own = [s for s in written if s not in self._known]  # the user's own words
        fitting = [
            t
            for t in self._templates
            if t.fits(query, context)
            and (t.has_blank or t.key not in written)
            and not (t.negations and _mentions(own, t))
        ]
        following = self._following(query, context, written, own)
        if not query.word_count:
            return following.topic if following else None

        typed = len(query.complete)
        end = len(query.rest)
        one_word = query.word_count == 1
        found = [
            t
            for t in fitting
            if t.key.startswith(query.key)
            and (not end or (len(t.keys) - end > typed and t.keys[-end:] == query.rest))
            # One word, or a gap, never brings a negation; and it is never added on its own.
            and typed not in t.negations
            and not ((one_word or end) and any(typed <= i < len(t.keys) - end for i in t.negations))
        ]
        if not found or (one_word and not typed and len(query.partial) < MIN_LETTERS):
            return None
        detail = max(t.detail for t in found)
        found = [t for t in found if t.detail == detail]
        whole_topic = [t for t in found if t.topic_key == query.key.strip()]
        if following in found:
            best = following
        elif whole_topic:
            best = whole_topic[0]
        elif one_word and len(found) > 1:
            return None
        else:
            best = found[0]
        return ghost_text(best.tokens[typed : len(best.keys) - end], query.partial)

    def _following(
        self, query: Query, context: ReportContext, written: tuple[str, ...], own: list[str]
    ) -> _Template | None:
        """The template whose topic comes next in the list, if the scan type is known."""
        if context.modality is None or context.body_part is None or query.section is None:
            return None
        topics = [
            t
            for t in self._templates
            if t.topic
            and t.fits(query, context)
            and t.modality
            and t.body_part
            and t.sex in (None, context.patient_sex)
        ]
        if len({t.group for t in topics}) != 1:
            return None
        for sentence in reversed(query.earlier):
            places = [i for i, t in enumerate(topics) if sentence.startswith(t.topic_key)]
            if places:
                place = max(places, key=lambda i: len(topics[i].topic_key))
                break
        else:
            return None
        for t in topics[place + 1 :]:
            if not _mentions(own, t) and not any(s.startswith(t.topic_key) for s in written):
                return t
        return None


def _mentions(sentences: list[str], template: _Template) -> bool:
    """True if one of these sentences starts with the template's first word (in any case form)."""
    return any(s.startswith(template.keys[0]) for s in sentences)


def load_templates(path: Path = DEFAULT_TEMPLATES) -> TemplateIndex:
    with open(path, "rb") as f:
        data = tomllib.load(f)  # TOMLDecodeError is a ValueError
    items = data.get("template", [])
    if not isinstance(items, list):
        raise ValueError(f"{path.name}: 'template' must be an array of tables")
    templates: list[_Template] = []
    for number, item in enumerate(items, start=1):
        try:
            templates += _read(number, item)
        except ValueError as error:
            raise ValueError(f"{path.name}: template {number}: {error}") from None
    return TemplateIndex(templates)


def _read(group: int, item: Any) -> list[_Template]:
    if not isinstance(item, dict):
        raise ValueError("must be a table")
    unknown = set(item) - _KEYS
    if unknown:
        raise ValueError(f"unknown keys {sorted(unknown)}")
    for key in _KEYS - {"texts"}:
        if key in item and not isinstance(item[key], str):
            raise ValueError(f"'{key}' must be a string")
    if ("text" in item) == ("texts" in item):
        raise ValueError("either 'text' or 'texts' is required")
    texts = item["texts"] if "texts" in item else [item["text"]]
    if not isinstance(texts, list) or not texts or not all(isinstance(t, str) and t.strip() for t in texts):
        raise ValueError("needs at least one sentence, and no empty ones")
    section = None
    if "section" in item:
        try:
            section = SectionKind(item["section"])
        except ValueError:
            raise ValueError(f"'section' must be one of {', '.join(k.value for k in SectionKind)}") from None
    sex = item.get("sex")
    if sex not in (None, "F", "M"):
        raise ValueError("'sex' must be F or M")

    templates = []
    for text in texts:
        topic, bar, rest = text.partition("|")
        topic_tokens = tokenize(topic) if bar else []
        if bar and (not topic_tokens or not rest.strip() or "|" in rest):
            raise ValueError("'|' must stand once, between the topic and the rest")
        if any(is_masked(t) or is_negation_word(t) for t in topic_tokens):
            raise ValueError("a topic cannot hold a number, a side, a blank or a negation")
        tokens = tokenize(text.replace("|", " "))
        keys = tuple(token_key(t) for t in tokens)
        templates.append(
            _Template(
                group=group,
                tokens=tuple(display_token(t) for t in tokens),
                keys=keys,
                key=" ".join(keys),
                topic=" ".join(topic_tokens),
                topic_key=" ".join(keys[: len(topic_tokens)]),
                negations=tuple(i for i, t in enumerate(tokens) if is_negation_word(t)),
                has_blank=any(is_masked(t) for t in tokens),
                modality=context_value(item.get("modality")),
                body_part=context_value(item.get("body_part")),
                section=section,
                sex=sex,
            )
        )
    return templates
