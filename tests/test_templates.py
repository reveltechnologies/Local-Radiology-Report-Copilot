"""Tests for template loading and template suggestions."""

from pathlib import Path

import pytest

from autocomplete.history import HistoryIndex
from autocomplete.suggest import Autocompleter
from autocomplete.templates import DEFAULT_TEMPLATES, load_templates
from core.types import ReportContext

CT_ABD = ReportContext(modality="BT", body_part="abdomen")


def write(tmp_path: Path, content: str) -> Path:
    path = tmp_path / "templates.toml"
    path.write_text(content, encoding="utf-8")
    return path


def test_default_templates_load() -> None:
    assert len(load_templates(DEFAULT_TEMPLATES)) > 0


def test_template_with_blank(tmp_path: Path) -> None:
    path = write(tmp_path, '[[template]]\ntext = "Dalak boyutu ___ cm olarak ölçüldü."\n')
    engine = Autocompleter(mode="sentence", templates=load_templates(path))
    s = engine.suggest("Dalak boyutu ", 13, CT_ABD)
    assert s is not None
    assert s.source == "template"
    assert s.text == "___ cm olarak ölçüldü."


def test_templates_trigger_after_one_word_when_one_fits(tmp_path: Path) -> None:
    path = write(tmp_path, '[[template]]\ntext = "Dalak boyutu ___ cm olarak ölçüldü."\n')
    engine = Autocompleter(mode="sentence", templates=load_templates(path))
    assert engine.suggest("Dalak ", 6, CT_ABD).text == "boyutu ___ cm olarak ölçüldü."
    assert engine.suggest("Dalak boy", 9, CT_ABD).text == "utu ___ cm olarak ölçüldü."


def test_typed_number_matches_template_blank(tmp_path: Path) -> None:
    path = write(tmp_path, '[[template]]\ntext = "Dalak boyutu ___ cm olarak ölçüldü."\n')
    engine = Autocompleter(mode="sentence", templates=load_templates(path))
    typed = "Dalak boyutu 12,5 cm "
    assert engine.suggest(typed, len(typed), CT_ABD).text == "olarak ölçüldü."


def test_template_may_contain_a_negation(tmp_path: Path) -> None:
    # Templates are written by the team, not copied from past reports.
    path = write(tmp_path, '[[template]]\ntext = "Batın içi serbest sıvı izlenmedi."\n')
    engine = Autocompleter(mode="sentence", templates=load_templates(path))
    typed = "Batın içi serbest "
    assert engine.suggest(typed, len(typed), CT_ABD).text == "sıvı izlenmedi."


def test_template_wins_over_history(tmp_path: Path) -> None:
    path = write(tmp_path, '[[template]]\ntext = "Safra kesesi doğal görünümdedir."\n')
    history = HistoryIndex(min_count=1)
    history.add_sentence("Safra kesesi doğal boyuttadır.", CT_ABD)
    engine = Autocompleter(mode="sentence", templates=load_templates(path), history=history)
    s = engine.suggest("Safra kesesi doğal ", 19, CT_ABD)
    assert (s.source, s.text) == ("template", "görünümdedir.")
    # When no template matches, history answers.
    s = engine.suggest("Safra kesesi doğal boy", 22, CT_ABD)
    assert (s.source, s.text) == ("history", "uttadır.")


def test_template_context(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        '[[template]]\ntext = "Safra kesesi doğal görünümdedir."\nmodality = "BT"\nbody_part = "abdomen"\n',
    )
    engine = Autocompleter(mode="sentence", templates=load_templates(path))
    typed = "Safra kesesi doğal "
    assert engine.suggest(typed, len(typed), CT_ABD) is not None
    assert engine.suggest(typed, len(typed), ReportContext(modality="MR")) is None


@pytest.mark.parametrize(
    "content",
    [
        '[[template]]\nmodality = "BT"\n',  # no text
        '[[template]]\ntext = "A b c."\nsection = "ekler"\n',  # unknown section
        '[[template]]\ntext = "A b c."\ncolour = "red"\n',  # unknown key
        '[[template]]\ntext = 5\n',  # wrong type
    ],
)
def test_invalid_template_files_are_rejected(tmp_path: Path, content: str) -> None:
    with pytest.raises(ValueError):
        load_templates(write(tmp_path, content))
