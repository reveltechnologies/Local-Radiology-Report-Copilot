"""Organ and finding vocabulary for the linter, loaded from a TOML file."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

from core.lexicon import word_key

DEFAULT_VOCABULARY = Path(__file__).with_name("vocabulary.toml")
_TERM_KEYS = {"name", "forms"}
_TOP_KEYS = {"organs", "findings", "sex_specific"}
_SEX_KEYS = {"female_only", "male_only"}


@dataclass(frozen=True, slots=True)
class Term:
    id: str
    name: str  # Turkish display name for messages
    forms: tuple[tuple[str, ...], ...]  # word stems as comparison keys, longest form first


@dataclass(frozen=True, slots=True)
class Vocabulary:
    organs: dict[str, Term]
    findings: dict[str, Term]
    female_only: tuple[str, ...]
    male_only: tuple[str, ...]


def load_vocabulary(path: Path = DEFAULT_VOCABULARY) -> Vocabulary:
    with open(path, "rb") as f:
        data = tomllib.load(f)
    _check_keys(path.name, data, _TOP_KEYS)
    organs = _terms(path.name, "organs", data.get("organs", {}))
    findings = _terms(path.name, "findings", data.get("findings", {}))
    sex = data.get("sex_specific", {})
    _check_keys(f"{path.name}: [sex_specific]", sex, _SEX_KEYS)
    female_only = _ids(path.name, sex.get("female_only", []), organs)
    male_only = _ids(path.name, sex.get("male_only", []), organs)
    return Vocabulary(organs, findings, female_only, male_only)


def _terms(file: str, group: str, table: object) -> dict[str, Term]:
    if not isinstance(table, dict):
        raise ValueError(f"{file}: [{group}] must be a table")
    terms: dict[str, Term] = {}
    for term_id, entry in table.items():
        where = f"{file}: [{group}.{term_id}]"
        if not isinstance(entry, dict):
            raise ValueError(f"{where} must be a table")
        _check_keys(where, entry, _TERM_KEYS)
        name, forms = entry.get("name"), entry.get("forms")
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"{where}: 'name' is required")
        if not isinstance(forms, list) or not forms or not all(
            isinstance(f, str) and f.strip() for f in forms
        ):
            raise ValueError(f"{where}: 'forms' must be a non-empty list of strings")
        keyed = {tuple(word_key(w) for w in form.split()) for form in forms}
        ordered = tuple(sorted(keyed, key=lambda f: (-len(f), -sum(map(len, f)), f)))
        terms[term_id] = Term(term_id, name, ordered)
    return terms


def _ids(file: str, ids: object, organs: dict[str, Term]) -> tuple[str, ...]:
    if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
        raise ValueError(f"{file}: [sex_specific] lists must be lists of organ ids")
    unknown = [i for i in ids if i not in organs]
    if unknown:
        raise ValueError(f"{file}: [sex_specific] names unknown organs {unknown}")
    return tuple(ids)


def _check_keys(where: str, table: dict, allowed: set[str]) -> None:
    unknown = set(table) - allowed
    if unknown:
        raise ValueError(f"{where}: unknown keys {sorted(unknown)}")
