"""Word completion: the rest of the word being typed, or the next word, never a sentence.

Typists write what the radiologist dictated. A one-word suggestion is easy to check
against what they heard; a whole sentence is not.
"""

import pytest

from autocomplete import Autocompleter, HistoryIndex, load_templates
from autocomplete.words import WordIndex, polarity_settled
from core.types import ReportContext

US_ABDOMEN = ReportContext(modality="US", body_part="abdomen")
NONE = ReportContext()
TEMPLATES = load_templates()


def ghost(text: str, context: ReportContext = US_ABDOMEN, **kwargs) -> str | None:
    engine = Autocompleter(templates=TEMPLATES, **kwargs)
    suggestion = engine.suggest(text, len(text), context)
    return None if suggestion is None else suggestion.text


# --- one word at a time ---------------------------------------------------------------

def test_word_mode_is_the_default() -> None:
    assert Autocompleter().mode == "word"
    with pytest.raises(ValueError, match="mode"):
        Autocompleter(mode="paragraph")


def test_the_rest_of_the_word_being_typed() -> None:
    assert ghost("Bulgular:\nSafra kes") == "esi"


def test_the_next_word_after_a_space() -> None:
    assert ghost("Bulgular:\nSafra kesesi ") == "normal"
    # The same place in sentence mode gives the whole sentence.
    assert ghost("Bulgular:\nSafra kesesi ", mode="sentence") == "normal boyutta olup duvar kalınlığı normaldir."


def test_a_suggestion_is_never_more_than_one_word() -> None:
    for text in ("Bulgular:\nKaraciğer ", "Bulgular:\nKaraciğer boyutu ve ", "Bulgular:\nPankreas "):
        suggestion = ghost(text)
        assert suggestion is None or len(suggestion.split()) == 1, text


def test_next_topic_after_a_finished_sentence_is_one_word() -> None:
    text = "Bulgular:\nKaraciğer boyutu ve konturları normal olup parankim ekosu homojendir.\n"
    assert ghost(text) == "Karaciğer"


def test_medical_terms_complete_without_context() -> None:
    assert ghost("Bulgular:\nkolelit", NONE) == "iazis"
    assert ghost("Sonuç:\nHepatosplen", NONE) is None  # not a known word
    assert ghost("Sonuç:\nsplenomeg", NONE) == "ali"


def test_typed_without_turkish_letters() -> None:
    assert ghost("Bulgular:\nkaracig", NONE) == "er"


def test_at_least_three_letters() -> None:
    assert ghost("Bulgular:\nko", NONE) is None


# --- safety: sides, numbers, units, negations ------------------------------------------

@pytest.mark.parametrize("typed", ["sa", "sağ", "so", "sol", "sold", "bilat", "12", "3,"])
def test_never_a_side_or_a_number(typed: str) -> None:
    suggestion = ghost("Bulgular:\n" + typed, NONE)
    assert suggestion is None or not any(w in (typed + suggestion).lower() for w in ("sağ", "sol", "bilateral"))


def test_never_a_blank_or_a_unit() -> None:
    ct = ReportContext(modality="BT", body_part="abdomen")  # "Dalak boyutu ___ cm olarak ölçüldü."
    assert ghost("Bulgular:\nDalak ", ct) == "boyutu"
    assert ghost("Bulgular:\nDalak boyutu ", ct) is None  # the next word is a number
    assert ghost("Bulgular:\nDalak boyutu 11 ", ct) is None  # never "cm" or "mm"


def test_never_a_negation_or_a_verb_whose_polarity_is_open() -> None:
    # "izlen" can still become izlendi (seen) or izlenmedi (not seen).
    assert ghost("Bulgular:\nSafra kesesinde taş izlen", NONE) is None
    assert ghost("Bulgular:\nKaraciğer parankiminde fokal lezyon ") is None
    assert ghost("Bulgular:\nSafra kesesinde taş yo", NONE) is None


def test_polarity_settled() -> None:
    assert not polarity_settled("izlen", "izlendi")  # izlen|medi is still possible
    assert polarity_settled("izlend", "izlendi")
    assert not polarity_settled("izlenm", "izlenmektedir")  # izlenm|emektedir
    assert polarity_settled("izlenmek", "izlenmektedir")
    assert not polarity_settled("saptanm", "saptanmistir")  # saptanm|adi
    assert polarity_settled("saptanmi", "saptanmistir")
    assert not polarity_settled("izlenmed", "izlenmedi")  # a negation itself
    assert polarity_settled("kolelit", "kolelitiazis")  # not a verb
    assert not polarity_settled("", "izlendi")  # never suggested as the next word


# --- the word list -------------------------------------------------------------------

def test_a_clear_favourite_wins_otherwise_only_the_shared_start() -> None:
    words = WordIndex()
    words.add("hepatosteatoz", 5)
    words.add("hepatomegali", 1)
    assert words.complete("hepat") == ("osteatoz", "template")
    words.add("hepatomegali", 4)
    assert words.complete("hepat") is None  # 5 to 5: only "o" is shared, too little
    words.add("hepatik", 1)
    words.add("hepatikojejunostomi", 1)
    assert words.complete("hepatosteat") == ("oz", "template")


def test_history_words_need_two_sightings_and_are_marked_as_history() -> None:
    history = HistoryIndex()
    history.add_sentence("Hidrosalpenks ile uyumlu görünüm.", NONE)
    text = "Bulgular:\nhidrosal"
    assert ghost(text, NONE, history=history) is None
    history.add_sentence("Sağ hidrosalpenks ile uyumlu.", NONE)
    engine = Autocompleter(templates=TEMPLATES, history=history)
    suggestion = engine.suggest(text, len(text), NONE)
    assert suggestion is not None and suggestion.text == "penks" and suggestion.source == "history"


def test_word_suggestions_are_fast() -> None:
    import time

    engine = Autocompleter(templates=TEMPLATES)
    text = "Bulgular:\nKaraciğer boyutu normal olup parankim ekosu homojendir.\nSafra kesesi lümeninde kole"
    engine.suggest(text, len(text), US_ABDOMEN)
    started = time.perf_counter()
    for _ in range(50):
        engine.suggest(text, len(text), US_ABDOMEN)
    assert (time.perf_counter() - started) / 50 < 0.02
