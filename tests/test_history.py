"""Tests for the sentence-history index behind history suggestions."""

from pathlib import Path

import pytest

from autocomplete.history import HistoryIndex
from autocomplete.suggest import Autocompleter
from core.lexicon import has_digit, is_negation_word, is_side_word
from core.sections import parse_report
from core.types import ReportContext, SectionKind

FIXTURES = Path(__file__).parent / "fixtures"
CT_ABD = ReportContext(modality="BT", body_part="abdomen")
MR_LOMBER = ReportContext(modality="MR", body_part="lomber")


def history(*sentences: str, times: int = 2, context: ReportContext = CT_ABD) -> Autocompleter:
    index = HistoryIndex()
    for sentence in sentences:
        for _ in range(times):
            index.add_sentence(sentence, context)
    return Autocompleter(mode="sentence", history=index)


def ghost(engine: Autocompleter, typed: str, context: ReportContext = CT_ABD) -> str | None:
    s = engine.suggest(typed, len(typed), context)
    if s is not None:
        assert s.source == "history"
    return None if s is None else s.text


def test_completes_after_three_words() -> None:
    engine = history("Safra kesesi doğal görünümdedir.")
    assert ghost(engine, "Safra kesesi doğal ") == "görünümdedir."


def test_needs_three_words() -> None:
    engine = history("Safra kesesi doğal görünümdedir.")
    assert ghost(engine, "Safra kesesi ") is None


def test_completes_a_partial_word() -> None:
    engine = history("Safra kesesi doğal görünümdedir.")
    assert ghost(engine, "Safra kesesi doğal görü") == "nümdedir."


def test_matching_ignores_case_and_turkish_letters() -> None:
    engine = history("Safra kesesi doğal görünümdedir.")
    assert ghost(engine, "SAFRA KESESİ DOĞAL ") == "görünümdedir."
    assert ghost(engine, "safra kesesi dogal gorunum") == "dedir."


def test_measurements_are_blanked() -> None:
    engine = history("Safra kesesi duvar kalınlığı 3 mm olarak ölçüldü.")
    assert ghost(engine, "Safra kesesi duvar ") == "kalınlığı ___ mm olarak ölçüldü."


def test_typed_numbers_match_other_numbers() -> None:
    engine = history("Dalak boyutu 11,2 cm olarak ölçüldü.")
    assert ghost(engine, "Dalak boyutu 12 cm ") == "olarak ölçüldü."


def test_never_completes_a_number_being_typed() -> None:
    engine = history("Dalak boyutu 11,2 cm olarak ölçüldü.")
    assert ghost(engine, "Dalak boyutu 1") is None


def test_sides_are_blanked() -> None:
    engine = history("Karaciğerde hipodens lezyon sağ lobda izlendi.")
    assert ghost(engine, "Karaciğerde hipodens lezyon ") == "___ lobda izlendi."


def test_side_lookalikes_are_not_blanked() -> None:
    engine = history("Karaciğerde hipodens lezyon solid görünümdedir.")
    assert ghost(engine, "Karaciğerde hipodens lezyon ") == "solid görünümdedir."


def test_never_completes_a_side_being_typed() -> None:
    engine = history("Karaciğerde hipodens lezyon sağ lobda izlendi.")
    assert ghost(engine, "Karaciğerde hipodens lezyon s") is None


def test_typed_side_matches_either_side() -> None:
    engine = history("Lezyon karaciğer sağ lobunda izlendi.")
    assert ghost(engine, "Lezyon karaciğer sağ ") == "lobunda izlendi."
    assert ghost(engine, "Lezyon karaciğer sol ") == "lobunda izlendi."


def test_stops_before_a_negation() -> None:
    engine = history("Batın içi serbest sıvı izlenmedi.")
    assert ghost(engine, "Batın içi serbest ") == "sıvı"
    assert ghost(engine, "Batın içi serbest sıvı ") is None
    assert ghost(engine, "Batın içi serbest sıvı izlen") is None


def test_a_negation_typed_by_the_user_is_kept_but_the_next_is_not_filled() -> None:
    engine = history("Kist izlenmedi ve kitle saptanmadı.")
    assert ghost(engine, "Kist izlenmedi ve ") == "kitle"


def test_no_suggestion_after_a_finished_sentence() -> None:
    engine = history("Safra kesesi doğal görünümdedir.", "Batın içi serbest sıvı izlenmedi.")
    assert ghost(engine, "Safra kesesi doğal görünümdedir.") is None
    assert ghost(engine, "Safra kesesi doğal görünümdedir. ") is None


def test_most_frequent_sentence_wins() -> None:
    index = HistoryIndex()
    for _ in range(2):
        index.add_sentence("Safra kesesi doğal görünümdedir.", CT_ABD)
    for _ in range(5):
        index.add_sentence("Safra kesesi doğal boyutta ve duvar kalınlığı normaldir.", CT_ABD)
    engine = Autocompleter(mode="sentence", history=index)
    assert ghost(engine, "Safra kesesi doğal ") == "boyutta ve duvar kalınlığı normaldir."


def test_sentences_seen_once_are_not_suggested_by_default() -> None:
    engine = history("Safra kesesi doğal görünümdedir.", times=1)
    assert ghost(engine, "Safra kesesi doğal ") is None
    index = HistoryIndex(min_count=1)
    index.add_sentence("Safra kesesi doğal görünümdedir.", CT_ABD)
    assert ghost(Autocompleter(mode="sentence", history=index), "Safra kesesi doğal ") == "görünümdedir."


def test_context_must_match() -> None:
    engine = history("Safra kesesi doğal görünümdedir.", context=CT_ABD)
    assert ghost(engine, "Safra kesesi doğal ", MR_LOMBER) is None
    assert ghost(engine, "Safra kesesi doğal ", ReportContext(modality="bt", body_part="ABDOMEN")) is not None
    # Unknown context matches everything.
    assert ghost(engine, "Safra kesesi doğal ", ReportContext()) == "görünümdedir."


def test_same_section_is_preferred() -> None:
    index = HistoryIndex()
    for _ in range(5):
        index.add_sentence("Sağ böbrekte basit kist izlendi.", CT_ABD, SectionKind.BULGULAR)
    for _ in range(2):
        index.add_sentence("Sağ böbrekte basit kist ile uyumlu görünüm.", CT_ABD, SectionKind.SONUC)
    engine = Autocompleter(mode="sentence", history=index)
    assert ghost(engine, "Bulgular:\nSağ böbrekte basit ") == "kist izlendi."
    assert ghost(engine, "Bulgular: X.\nSonuç: Sağ böbrekte basit ") == "kist ile uyumlu görünüm."


def test_add_report_indexes_every_section() -> None:
    index = HistoryIndex(min_count=1)
    index.add_report((FIXTURES / "bt_abdomen_full.txt").read_text(encoding="utf-8"), CT_ABD)
    engine = Autocompleter(mode="sentence", history=index)
    assert ghost(engine, "Bulgular:\nKaraciğer boyutu normal ") == "olup parankim dansitesi homojendir."
    assert len(index) > 0


def test_suggestions_never_contain_measurements_sides_or_negations() -> None:
    index = HistoryIndex(min_count=1)
    reports = [p.read_text(encoding="utf-8") for p in sorted(FIXTURES.glob("*.txt"))]
    for text in reports:
        index.add_report(text, ReportContext())
    engine = Autocompleter(mode="sentence", history=index)
    checked = 0
    for text in reports:
        for sentence in parse_report(text).sentences:
            # Every prefix of every sentence, at every character.
            for cut in range(sentence.start + 1, sentence.end):
                typed = text[sentence.start : cut]
                s = engine.suggest(typed, len(typed), ReportContext())
                if s is None:
                    continue
                checked += 1
                for word in s.text.split():
                    assert not has_digit(word), (typed, s)
                    assert not is_side_word(word), (typed, s)
                    assert not is_negation_word(word), (typed, s)
    assert checked > 50


def test_len_counts_distinct_masked_sentences() -> None:
    index = HistoryIndex()
    index.add_sentence("Sağ böbrekte 2 cm kist.", CT_ABD)
    index.add_sentence("Sol böbrekte 3 cm kist.", CT_ABD)
    assert len(index) == 1


@pytest.mark.parametrize("bad", ["", "   "])
def test_empty_sentences_are_ignored(bad: str) -> None:
    index = HistoryIndex()
    index.add_sentence(bad, CT_ABD)
    assert len(index) == 0
