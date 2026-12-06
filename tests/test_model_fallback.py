"""Tests for the model fallback in suggest(): when it runs, and the safety filter on its output."""

from dataclasses import dataclass, field

import pytest

from autocomplete.history import HistoryIndex
from autocomplete.model_fallback import ModelCompleter
from autocomplete.suggest import Autocompleter
from core.types import ReportContext

CTX = ReportContext(modality="BT", body_part="abdomen")


@dataclass
class FakeModel:
    output: str
    calls: list[dict] = field(default_factory=list)

    def complete(self, prompt: str, *, max_tokens: int, stop: tuple[str, ...], should_stop=None) -> str:
        self.calls.append({"prompt": prompt, "max_tokens": max_tokens, "stop": stop})
        return self.output


def ghost(typed: str, output: str, **kwargs) -> str | None:
    engine = Autocompleter(model=ModelCompleter(FakeModel(output), **kwargs))
    s = engine.suggest(typed, len(typed), CTX)
    if s is not None:
        assert s.source == "model"
    return None if s is None else s.text


# --- when the model runs ----------------------------------------------------------

def test_model_runs_only_when_templates_and_history_find_nothing() -> None:
    history = HistoryIndex(min_count=1)
    history.add_sentence("Safra kesesi doğal görünümdedir.", CTX)
    model = FakeModel(" boyuttadır.")
    engine = Autocompleter(history=history, model=ModelCompleter(model))

    s = engine.suggest("Safra kesesi doğal ", 19, CTX)
    assert (s.source, s.text) == ("history", "görünümdedir.")
    assert model.calls == []

    s = engine.suggest("Pankreas doğal ", 15, CTX)
    assert (s.source, s.text) == ("model", "boyuttadır.")


def test_model_is_not_called_for_a_finished_sentence_or_a_number_being_typed() -> None:
    model = FakeModel(" normal.")
    engine = Autocompleter(model=ModelCompleter(model))
    assert engine.suggest("Dalak normal. ", 14, CTX) is None
    assert engine.suggest("Dalak boyutu 1", 14, CTX) is None
    assert model.calls == []


def test_min_words() -> None:
    assert ghost("Dalak ", " normaldir.") is None
    assert ghost("Dalak ", " normaldir.", min_words=1) == "normaldir."


def test_prompt_and_limits() -> None:
    model = FakeModel(" normaldir.")
    engine = Autocompleter(model=ModelCompleter(model, context_chars=20))
    text = "BULGULAR:\nKaraciğer normaldir. Dalak boyutu "
    engine.suggest(text, len(text), CTX)
    (call,) = model.calls
    # The last 20 characters, without the trailing space (it hurts tokenization).
    assert call["prompt"] == text[-20:].rstrip()
    assert call["max_tokens"] == 15
    assert "\n" in call["stop"]


# --- safety filter on model output ----------------------------------------------------

def test_stops_at_end_of_sentence() -> None:
    assert ghost("Safra kesesi doğal ", " görünümdedir. Dalak normal.") == "görünümdedir."


def test_stops_at_line_break() -> None:
    assert ghost("Safra kesesi doğal ", " görünümde\nSONUÇ:") == "görünümde"


def test_numbers_are_blanked() -> None:
    assert ghost("Sağ böbrekte basit ", " kist 12 mm boyutunda.") == "kist ___ mm boyutunda."
    assert ghost("Sağ böbrekte basit ", " kist 2,5x3 cm.") == "kist ___ cm."


def test_sides_are_blanked() -> None:
    assert ghost("Lezyon karaciğer ", " sağ lobda izlendi.") == "___ lobda izlendi."
    assert ghost("Lezyon karaciğer ", " solid görünümdedir.") == "solid görünümdedir."


def test_stops_before_a_negation() -> None:
    assert ghost("Batın içi serbest ", " sıvı izlenmedi.") == "sıvı"
    assert ghost("Batın içi serbest ", " izlenmedi.") is None


def test_continues_a_partial_word() -> None:
    assert ghost("Batın içi serb", "est sıvı") == "est sıvı"


@pytest.mark.parametrize(
    ("typed", "output"),
    [
        ("Lezyon karaciğer sa", "ğ lobda"),  # would complete the side "sağ"
        ("Batın içi serbest sıvı izlen", "medi."),  # would complete a negation
        ("Dalak boyutu yaklaşık", "12 cm"),  # glued to the word: "yaklaşık12" holds a number
    ],
)
def test_never_completes_a_side_negation_or_number_inside_the_typed_word(typed: str, output: str) -> None:
    assert ghost(typed, output) is None


def test_after_a_space_the_model_must_start_a_new_word() -> None:
    assert ghost("Safra kesesi ", "nin duvarı") is None


@pytest.mark.parametrize("output", ["", "   ", " .", " 12", " ___"])
def test_empty_or_meaningless_output(output: str) -> None:
    assert ghost("Safra kesesi doğal ", output) is None


def test_model_errors_do_not_break_suggest() -> None:
    class Broken:
        def complete(self, prompt, *, max_tokens, stop, should_stop=None):
            raise RuntimeError("model crashed")

    engine = Autocompleter(model=ModelCompleter(Broken()))
    assert engine.suggest("Safra kesesi doğal ", 19, CTX) is None
