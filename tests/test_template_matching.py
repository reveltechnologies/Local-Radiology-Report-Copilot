"""Tests for how the sentence list is matched: one word, next topic, no repeats, gaps."""

from pathlib import Path

import pytest

from autocomplete.history import HistoryIndex
from autocomplete.suggest import Autocompleter
from autocomplete.templates import load_templates
from core.lexicon import has_digit, is_negation_word, is_side_word
from core.types import ReportContext

US = ReportContext(modality="US", body_part="abdomen")
LIST = """
[[template]]
modality = "US"
body_part = "abdomen"
section = "bulgular"
texts = [
  "Karaciğer | boyutu normaldir.",
  "Karaciğer parankiminde | fokal lezyon izlenmedi.",
  "Safra kesesi | normal boyuttadır.",
  "Dalak | boyutu normal olup parankim ekosu homojendir.",
  "Her iki böbrek | normal boyuttadır.",
  "Her iki üreter | normal genişliktedir.",
  "Batın içinde | serbest sıvı izlenmedi.",
]

[[template]]
modality = "US"
body_part = "pelvis"
section = "bulgular"
sex = "F"
texts = ["Mesane | duvarı düzgündür.", "Uterus | normal boyuttadır."]

[[template]]
text = "Dalak boyutu ___ cm olarak ölçüldü."
section = "bulgular"
"""
LIVER = "Karaciğer boyutu normaldir."


@pytest.fixture
def engine(tmp_path: Path) -> Autocompleter:
    path = tmp_path / "templates.toml"
    path.write_text(LIST, encoding="utf-8")
    return Autocompleter(mode="sentence", templates=load_templates(path))


def ghost(engine: Autocompleter, text: str, context: ReportContext = US) -> str | None:
    """`|` marks the cursor; without it the cursor is at the end."""
    before, _, after = ("Bulgular:\n" + text).partition("|")
    s = engine.suggest(before + after, len(before), context)
    return None if s is None else s.text


# --- after one word ---


def test_one_word_is_enough_when_one_sentence_fits(engine: Autocompleter) -> None:
    assert ghost(engine, "Safra ") == "kesesi normal boyuttadır."
    assert ghost(engine, "Dal") == "ak boyutu normal olup parankim ekosu homojendir."


def test_one_word_is_not_enough_when_several_fit_or_it_is_short(engine: Autocompleter) -> None:
    assert ghost(engine, "Her ") is None
    assert ghost(engine, "Da") is None


def test_one_word_is_enough_when_it_is_a_whole_topic(engine: Autocompleter) -> None:
    for typed in ("Karaciğer", "Karaciğer "):  # also starts "Karaciğer parankiminde ..."
        assert ghost(engine, typed).strip() == "boyutu normaldir."


def test_one_word_takes_the_sentence_that_comes_next(engine: Autocompleter) -> None:
    assert ghost(engine, "Her iki böbrek normal boyuttadır.\nHer ") == "iki üreter normal genişliktedir."


def test_one_word_never_brings_a_negation(engine: Autocompleter) -> None:
    assert ghost(engine, "Batın ") is None
    assert ghost(engine, "Batın içinde ") == "serbest sıvı izlenmedi."


# --- the next topic ---


@pytest.mark.parametrize("gap", ["\n", " ", "\n\n"])
def test_after_a_sentence_only_the_next_topic_is_named(engine: Autocompleter, gap: str) -> None:
    text = f"{LIVER}\nKaraciğer parankiminde fokal lezyon izlenmedi.{gap}"
    assert ghost(engine, text) == "Safra kesesi"
    assert ghost(engine, text + "Safra kesesi") == " normal boyuttadır."


def test_next_topic_needs_a_space_after_the_sentence(engine: Autocompleter) -> None:
    assert ghost(engine, LIVER) is None


def test_next_topic_skips_what_the_report_already_describes(engine: Autocompleter) -> None:
    text = "Safra kesesinde 5 mm taş izlendi.\n|\nDalak boyutu 14 cm olarak ölçüldü."
    assert ghost(engine, text) == "Her iki böbrek"


def test_next_topic_follows_the_last_known_sentence(engine: Autocompleter) -> None:
    assert ghost(engine, "Dalak normaldir.\nBarsaklar gazlıdır.\n") == "Her iki böbrek"


def test_no_next_topic_without_a_known_place_in_the_list(engine: Autocompleter) -> None:
    assert ghost(engine, "") is None
    assert ghost(engine, "Barsaklar gazlıdır.\n") is None
    assert ghost(engine, "Batın içinde serbest sıvı izlenmedi.\n") is None  # end of the list
    assert ghost(engine, f"{LIVER}\n", ReportContext()) is None  # scan type unknown
    assert ghost(engine, f"{LIVER}\nSonuç:\n") is None


def test_next_topic_respects_the_patient_sex(engine: Autocompleter) -> None:
    def pelvis(sex):
        return ReportContext(patient_sex=sex, modality="US", body_part="pelvis")

    assert ghost(engine, "Mesane duvarı düzgündür.\n", pelvis("F")) == "Uterus"
    assert ghost(engine, "Mesane duvarı düzgündür.\n", pelvis("M")) is None
    assert ghost(engine, "Mesane duvarı düzgündür.\n", pelvis(None)) is None
    assert ghost(engine, "Uterus normal ", pelvis("M")) is None
    assert ghost(engine, "Uterus normal ", pelvis(None)) == "boyuttadır."


# --- no repeats ---


def test_a_sentence_already_in_the_section_is_not_suggested(engine: Autocompleter) -> None:
    assert ghost(engine, "Safra kesesi normal boyuttadır.\nSafra kesesi ") is None
    assert ghost(engine, "Safra kesesi |\nSafra kesesi normal boyuttadır.") is None


def test_a_sentence_with_a_blank_may_repeat(engine: Autocompleter) -> None:
    assert ghost(engine, "Dalak boyutu 12 cm olarak ölçüldü.\nDalak boyutu 11 cm ") == "olarak ölçüldü."


def test_history_does_not_repeat_either() -> None:
    history = HistoryIndex(min_count=1)
    history.add_sentence("Safra kesesi doğal görünümdedir.", US)
    engine = Autocompleter(mode="sentence", history=history)
    assert ghost(engine, "Safra kesesi doğal ") == "görünümdedir."
    assert ghost(engine, "Safra kesesi doğal görünümdedir.\nSafra kesesi doğal ") is None


# --- negations ---


@pytest.mark.parametrize("typed", ["serbest sıvı ", "serbest sıvı izlen", "serbest sıvı i"])
def test_the_negation_alone_is_never_added(engine: Autocompleter, typed: str) -> None:
    # The user has named the finding: seen or not seen is theirs to write.
    assert ghost(engine, "Batın içinde " + typed) is None


def test_no_negation_about_something_the_user_described(engine: Autocompleter) -> None:
    mass = "Karaciğerde 35 mm kitle izlendi."
    assert ghost(engine, f"{LIVER}\nKaraciğer parankiminde ") == "fokal lezyon izlenmedi."
    assert ghost(engine, f"{mass}\nKaraciğer parankiminde ") is None
    assert ghost(engine, f"Karaciğer parankiminde |\n{mass}") is None
    assert ghost(engine, f"{mass}\n") == "Safra kesesi"


# --- gaps ---


def test_a_gap_in_a_known_sentence_is_filled(engine: Autocompleter) -> None:
    assert ghost(engine, "Dalak boyutu | parankim ekosu homojendir.") == "normal olup"
    assert ghost(engine, "Dalak boyutu |parankim ekosu homojendir.") == "normal olup "
    assert ghost(engine, "Dalak boyutu nor| parankim ekosu homojendir.") == "mal olup"


def test_other_text_after_the_cursor_gives_nothing(engine: Autocompleter) -> None:
    assert ghost(engine, "Dalak boyutu | artmıştır.") is None
    assert ghost(engine, "Dalak boyutu |normal olup parankim ekosu homojendir.") is None  # nothing missing
    assert ghost(engine, "Dalak boyutu no|rmal olup parankim ekosu homojendir.") is None
    assert ghost(engine, f"{LIVER} | Dalak normaldir.") is None
    assert ghost(engine, "Batın içinde serbest | kitle.") is None


def test_a_gap_is_never_filled_with_a_negation(tmp_path: Path) -> None:
    path = tmp_path / "t.toml"
    path.write_text('[[template]]\ntext = "Batın içinde sıvı izlenmedi ve yapılar normaldir."\n', encoding="utf-8")
    engine = Autocompleter(mode="sentence", templates=load_templates(path))
    assert ghost(engine, "Batın içinde | ve yapılar normaldir.") is None


# --- the list file ---


@pytest.mark.parametrize(
    "line",
    [
        'texts = []',
        'texts = ["Dalak normaldir.", 5]',
        'text = "Dalak normaldir."\ntexts = ["Dalak normaldir."]',
        'text = "| Dalak normaldir."',
        'text = "Dalak normaldir. |"',
        'text = "Dalak | boyutu | normaldir."',
        'text = "Sağ böbrek | normaldir."',  # a topic never names a side, a number or a negation
        'text = "Kist izlenmedi | ve normaldir."',
        'text = "Dalak normaldir."\nsex = "K"',
    ],
)
def test_invalid_lists_are_rejected(tmp_path: Path, line: str) -> None:
    path = tmp_path / "t.toml"
    path.write_text(f"[[template]]\n{line}\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_templates(path)


def test_bundled_list_works_for_each_scan_type() -> None:
    engine = Autocompleter(mode="sentence", templates=load_templates())
    for modality, body_part, sex, first in [
        ("US", "abdomen", None, "Karaciğer"),
        ("US", "pelvis", "F", "Mesane"),
        ("US", "pelvis", "M", "Mesane"),
        ("MR", "diz", None, "Medial menisküs"),
        ("Röntgen", "toraks", None, "Trakea"),
    ]:
        context = ReportContext(sex, modality, body_part)
        text, steps = first, 0
        # Accept everything: topic, rest, next topic, ... until the list ends.
        while (more := ghost(engine, text, context)) is not None:
            assert not any(has_digit(w) or is_side_word(w) for w in more.split())
            if text.endswith("\n"):
                assert not any(is_negation_word(w) for w in more.split())
            text += more
            if text.endswith("."):
                text, steps = text + "\n", steps + 1
            assert steps < 40
        assert text.endswith("\n"), text.rsplit("\n", 1)[-1]  # every topic leads to a full sentence
        assert steps >= 5
