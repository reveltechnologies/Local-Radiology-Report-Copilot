"""Negation: a finding negated in Bulgular but asserted in Sonuç."""

from linter_helpers import flagged, issues, report

RULE = "negation"


# --- flags ----------------------------------------------------------------------

def test_izlenmedi_then_asserted() -> None:
    text = report("Batın içi serbest sıvı izlenmedi.", "Batında serbest sıvı mevcuttur.")
    assert flagged(text, RULE) == ["serbest sıvı"]


def test_saptanmadi_with_organ() -> None:
    text = report("Plevral efüzyon saptanmadı.", "Sağ plevral efüzyon.")
    assert flagged(text, RULE) == ["efüzyon"]


def test_yoktur_without_organ_covers_every_organ() -> None:
    text = report("Hidronefroz yoktur.", "Sol böbrekte hidronefroz.")
    assert flagged(text, RULE) == ["hidronefroz"]


def test_second_clause_negation() -> None:
    text = report("Kist izlendi, taş saptanmadı.", "Taş.")
    assert flagged(text, RULE) == ["Taş"]


def test_message_is_turkish() -> None:
    (issue,) = issues(report("Taş izlenmedi.", "Taş."), RULE)
    assert "Bulgular" in issue.message and "Sonuç" in issue.message


# --- does not flag ----------------------------------------------------------------

def test_negated_in_both() -> None:
    assert issues(report("Serbest sıvı izlenmedi.", "Serbest sıvı izlenmedi."), RULE) == []


def test_also_asserted_in_bulgular() -> None:
    text = report("Sağ böbrekte taş izlendi. Sol böbrekte taş izlenmedi.", "Sağ böbrekte taş.")
    assert issues(text, RULE) == []


def test_different_finding() -> None:
    assert issues(report("Taş izlenmedi.", "Basit kist."), RULE) == []


def test_different_organ() -> None:
    text = report("Sağ böbrekte kist izlendi. Overde kist izlenmedi.", "Sağ böbrekte kist.")
    assert issues(text, RULE) == []


def test_genitive_modifier_is_not_negated() -> None:
    text = report("Sağ böbrekte kist izlendi. Kistin içinde kalsifikasyon izlenmedi.", "Basit kist.")
    assert issues(text, RULE) == []


def test_hedge_is_not_a_negation() -> None:
    assert issues(report("Kitle dışlanamaz.", "Kitle."), RULE) == []


def test_missing_sonuc() -> None:
    assert issues(report("Taş izlenmedi."), RULE) == []
