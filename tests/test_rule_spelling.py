"""Spelling: a word that is almost a known medical term is flagged as a possible typo."""

import time
from pathlib import Path

import pytest

from autocomplete.templates import DEFAULT_TEMPLATES
from core.terms import load_terms
from eval.generate import generate_reports
from linter.spelling import Speller
from linter_helpers import flagged, issues, report

RULE = "spelling"
FIXTURES = Path(__file__).parent / "fixtures"


# --- the term list ----------------------------------------------------------------------

def test_terms_are_single_lowercase_words_without_duplicates() -> None:
    terms = load_terms()
    assert len(terms) > 300
    assert len(set(terms)) == len(terms)
    for term in terms:
        assert term.isalpha() and term == term.lower(), term


def test_invalid_term_files_are_rejected(tmp_path: Path) -> None:
    path = tmp_path / "terms.txt"
    path.write_text("böbrek\nsafra kesesi\n", encoding="utf-8")
    with pytest.raises(ValueError, match="line 2"):
        load_terms(path)


# --- flags --------------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("bulgular", "typo"),
    [
        ("Safra kesesinde kolelitiyazis izlendi.", "kolelitiyazis"),  # extra letter
        ("Hepatostetoz ile uyumlu görünüm.", "Hepatostetoz"),  # missing letter
        ("Splenomgeali mevcuttur.", "Splenomgeali"),  # two letters swapped
        ("Sağ akciğerde konsoldiasyonu izlendi.", "konsoldiasyonu"),  # with a suffix
        ("Pnömotroaks izlenmedi.", "Pnömotroaks"),
    ],
)
def test_typos_of_known_terms_are_flagged(bulgular: str, typo: str) -> None:
    assert flagged(report(bulgular), RULE) == [typo]


def test_message_is_turkish_and_names_the_correct_spelling() -> None:
    (issue,) = issues(report("Sağ akciğerde konsoldiasyonu izlendi."), RULE)
    assert "Yazım hatası olabilir" in issue.message
    assert "konsolidasyonu" in issue.message
    assert issue.severity == "info"


def test_capitalized_typo_gets_a_capitalized_suggestion() -> None:
    (issue,) = issues(report("Hepatostetoz ile uyumlu görünüm."), RULE)
    assert "Hepatosteatoz" in issue.message


def test_the_linter_does_not_change_the_report() -> None:
    text = report("Splenomgeali mevcuttur.")
    before = text
    issues(text, RULE)
    assert text == before


# --- does not flag ------------------------------------------------------------------------

@pytest.mark.parametrize(
    "bulgular",
    [
        "Böbreklerinde taş izlenmedi. Sol böbreğinde kist izlendi.",  # suffixes, stem change
        "Nodülü ve lezyonları izlendi. Kalsifikasyonlar mevcuttur.",
        "Kitle hipoekoik, komşu lezyon hiperekoiktir. Hipodens ve hiperdens alanlar.",  # opposites
        "Karaciger parankimi homojendir, bobrekte kist yoktur.",  # typed without Turkish letters
        "Kist, taş ve over normaldir.",  # short words
        "L4-L5 seviyesinde T2A sekansta 12 mm lezyon.",  # digits
        "Dalak boyutu 11 cm olarak ölçüldü ve görünümü doğaldır.",  # ordinary words
        "Hasta kontrol amaçlı başvurdu.",
        # Real words one letter away from a short term (mesane, medial, bursa, batın).
        "Lezyonun mesafesi median hatta ölçüldü, burada bakın.",
        # Verb forms of -ma/-me terms (kalınlaşma, kontrastlanma, bombeleşme).
        "Duvarı kalınlaşmış, lezyon kontrastlanmıştır, disk bombeleşmiştir.",
    ],
)
def test_correct_text_is_not_flagged(bulgular: str) -> None:
    assert issues(report(bulgular), RULE) == []


def test_a_word_still_being_typed_is_not_flagged() -> None:
    # The start of a known term may be the word the cursor is in.
    assert issues(report("Safra kesesinde kolelit"), RULE) == []
    assert issues(report("Hepatosteato"), RULE) == []


def test_bundled_templates_have_no_spelling_flags() -> None:
    text = DEFAULT_TEMPLATES.read_text(encoding="utf-8")
    sentences = [line.split('"')[1].replace("|", "") for line in text.splitlines() if line.strip().startswith('"')]
    sentences += [line.split('"')[1] for line in text.splitlines() if line.startswith("text = ")]
    assert len(sentences) > 50
    for sentence in sentences:
        assert issues(report(sentence), RULE) == [], sentence


def test_fixtures_and_generated_reports_have_no_spelling_flags() -> None:
    texts = [p.read_text(encoding="utf-8") for p in sorted(FIXTURES.glob("*.txt"))]
    texts += [r.text for r in generate_reports(200, seed=3)]
    for text in texts:
        assert issues(text, RULE) == []


# --- the speller on its own ------------------------------------------------------------

def test_speller_returns_the_corrected_word_or_none() -> None:
    speller = Speller(["kolelitiazis", "hidronefroz"])
    assert speller.correction("kolelitiyazis") == "kolelitiazis"
    assert speller.correction("hidronefrozu") is None  # correct, with a suffix
    assert speller.correction("hidronefrzu") == "hidronefrozu"
    assert speller.correction("ölçüldü") is None  # far from every term


def test_short_terms_allow_only_a_swap_long_terms_more() -> None:
    speller = Speller(["efüzyon", "hematom", "kalsifik", "kolelitiazis"])
    assert speller.correction("efüzyno") == "efüzyon"  # swap
    assert speller.correction("efzüyno") is None  # two swaps
    assert speller.correction("hemaotm") == "hematom"
    assert speller.correction("hemaom") is None  # missing letter in a 7-letter term
    assert speller.correction("kalsfik") == "kalsifik"  # missing letter, 8 letters
    assert speller.correction("kolelityazs") == "kolelitiazis"  # two mistakes, 12 letters


def test_common_words_are_known_but_never_suggested() -> None:
    speller = Speller(["hidronefroz"], known=["değildir"])
    assert speller.correction("değildir") is None
    assert speller.correction("doğaldır") is None
    assert Speller(["kalınlık"]).correction("kalınlığı") is None  # k -> ğ before a vowel


def test_spelling_is_fast_enough_for_every_keystroke() -> None:
    text = report(" ".join(["Sağ böbrekte konsoldiasyonu ve hipoekoik nodül izlendi."] * 40))
    started = time.perf_counter()
    issues(text, RULE)
    first = time.perf_counter() - started
    started = time.perf_counter()
    issues(text + " Ek", RULE)
    again = time.perf_counter() - started
    assert first < 0.5 and again < 0.05
