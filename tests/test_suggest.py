"""Tests for the suggest() contract function: cursor handling and speed."""

import itertools
import time

import pytest

import autocomplete
from autocomplete.history import HistoryIndex
from autocomplete.suggest import Autocompleter
from core.types import ReportContext, Suggestion

CTX = ReportContext(modality="BT", body_part="abdomen")


@pytest.fixture
def engine() -> Autocompleter:
    index = HistoryIndex(min_count=1)
    index.add_sentence("Batın içi serbest sıvı izlenmedi.", CTX)
    index.add_sentence("Safra kesesi doğal görünümdedir.", CTX)
    return Autocompleter(mode="sentence", history=index)


def test_contract_function_uses_the_configured_engine(engine: Autocompleter) -> None:
    previous = autocomplete.configure(engine)
    try:
        s = autocomplete.suggest("Safra kesesi doğal ", 19, CTX)
        assert s == Suggestion(text="görünümdedir.", source="history")
    finally:
        autocomplete.configure(previous)


def test_cursor_after_heading_on_same_line(engine: Autocompleter) -> None:
    typed = "BULGULAR: Safra kesesi doğal "
    assert engine.suggest(typed, len(typed), CTX).text == "görünümdedir."


def test_cursor_after_list_marker(engine: Autocompleter) -> None:
    typed = "Bulgular:\n1. Safra kesesi doğal "
    assert engine.suggest(typed, len(typed), CTX).text == "görünümdedir."


def test_only_the_current_sentence_is_used(engine: Autocompleter) -> None:
    typed = "Karaciğer normaldir. Safra kesesi doğal "
    assert engine.suggest(typed, len(typed), CTX).text == "görünümdedir."


def test_cursor_in_the_middle_of_the_report(engine: Autocompleter) -> None:
    text = "Bulgular:\nSafra kesesi doğal \nSonuç: Normal."
    cursor = text.index("\nSonuç")
    assert engine.suggest(text, cursor, CTX).text == "görünümdedir."


def test_no_suggestion_when_text_follows_on_the_line(engine: Autocompleter) -> None:
    text = "Safra kesesi doğal  ve normal."
    assert engine.suggest(text, 19, CTX) is None


def test_empty_text(engine: Autocompleter) -> None:
    assert engine.suggest("", 0, CTX) is None


def test_cursor_out_of_range(engine: Autocompleter) -> None:
    with pytest.raises(ValueError):
        engine.suggest("abc", 4, CTX)


def test_suggest_is_fast_on_10000_sentences() -> None:
    """Phase 2 target: under 20 ms per call with 10,000 indexed sentences."""
    organs = ["Karaciğer", "Dalak", "Pankreas", "Safra kesesi", "Böbrek", "Üreter",
              "Mesane", "Aort", "Adrenal bez", "Mide"]
    findings = ["boyutu", "konturu", "dansitesi", "parankimi", "duvarı", "lümeni", "çevresi",
                "yağlı dokusu", "vasküler yapıları", "komşuluğu"]
    states = ["normaldir.", "doğaldır.", "homojendir.", "düzgündür.", "simetriktir.",
              "korunmuştur.", "olağandır.", "izlendi.", "belirgindir.", "yerindedir."]
    extras = ["", "ve", "olup", "ayrıca", "genel olarak", "kontrastlı serilerde",
              "kontrastsız serilerde", "geç fazda", "erken fazda", "portal fazda"]
    index = HistoryIndex(min_count=1)
    for organ, finding, state, extra in itertools.product(organs, findings, states, extras):
        index.add_sentence(" ".join(w for w in (organ, finding, extra, state) if w), CTX)
    assert len(index) == 10_000

    report = (
        "KLİNİK BİLGİ: Karın ağrısı.\nTEKNİK: Kontrastlı abdomen BT.\nBULGULAR:\n"
        + "Karaciğer boyutu normaldir. Dalak boyutu 11,2 cm olarak ölçüldü.\n" * 20
    )
    pairs = list(itertools.product(organs, findings))
    prefixes = [f"{o} {f} ve " for o, f in pairs]  # narrow match
    prefixes += [f"{o} {f} kon" for o, f in pairs]  # partial word
    prefixes += [f"Safra kesesi {f} " for f in findings]  # 100 candidates each
    engine = Autocompleter(mode="sentence", history=index)
    engine.suggest(report + prefixes[0], len(report + prefixes[0]), CTX)  # build lookup tables

    timings = []
    for prefix in prefixes:
        text = report + prefix
        start = time.perf_counter()
        engine.suggest(text, len(text), CTX)
        timings.append(time.perf_counter() - start)
    timings.sort()
    p95 = timings[int(len(timings) * 0.95)]
    assert p95 < 0.020, f"p95 {p95 * 1000:.1f} ms"
