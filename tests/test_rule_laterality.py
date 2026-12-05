"""Laterality: the same organ and finding must have the same side in Bulgular and Sonuç."""

from linter_helpers import flagged, issues, report

RULE = "laterality"


# --- flags ----------------------------------------------------------------------

def test_side_swapped_in_sonuc() -> None:
    text = report("Sağ böbrekte 2,5 cm basit kist izlendi.", "Sol böbrekte basit kist.")
    assert flagged(text, RULE) == ["Sol"]


def test_suffixed_organ_and_finding() -> None:
    text = report("Sol overde 3 cm kist izlendi.", "Sağ over kisti.")
    assert flagged(text, RULE) == ["Sağ"]


def test_bilateral_in_sonuc_when_bulgular_has_one_side() -> None:
    text = report("Sağ böbrekte kist izlendi.", "Bilateral böbrek kistleri.")
    assert flagged(text, RULE) == ["Bilateral"]


def test_message_is_turkish_and_names_the_sides() -> None:
    (issue,) = issues(report("Sağ böbrekte kist izlendi.", "Sol böbrekte kist."), RULE)
    assert "Bulgular" in issue.message and "sağ" in issue.message
    assert issue.severity == "warning"


# --- does not flag ----------------------------------------------------------------

def test_same_side() -> None:
    assert issues(report("Sağ böbrekte kist izlendi.", "Sağ böbrekte basit kist."), RULE) == []


def test_both_sides_in_bulgular() -> None:
    assert issues(report("Sağ ve sol böbrekte kist izlendi.", "Sol böbrekte kist."), RULE) == []
    assert issues(report("Bilateral böbreklerde kist izlendi.", "Sağ böbrekte kist."), RULE) == []


def test_different_finding() -> None:
    text = report("Sağ böbrekte kist izlendi. Sol böbrekte taş izlendi.", "Sol böbrekte taş.")
    assert issues(text, RULE) == []


def test_different_organ() -> None:
    assert issues(report("Sağ böbrekte kist izlendi.", "Sol overde kist."), RULE) == []


def test_no_side_in_bulgular() -> None:
    assert issues(report("Böbrekte kist izlendi.", "Sol böbrekte kist."), RULE) == []


def test_side_lookalike_words() -> None:
    text = report("Sağ böbrekte solid kitle izlendi.", "Sağ böbrekte solid kitle.")
    assert issues(text, RULE) == []


def test_negated_mention_in_bulgular_is_ignored() -> None:
    text = report("Sağ böbrekte kist izlendi. Sol böbrekte kist izlenmedi.", "Sağ böbrek kisti.")
    assert issues(text, RULE) == []


def test_ambiguous_sonuc_clause_is_skipped() -> None:
    # Two sides and two findings in one clause: cannot tell which side goes with which.
    text = report(
        "Sağ böbrekte kist izlendi. Sol böbrekte taş izlendi.",
        "Sol böbrekte kist ve sağ böbrekte taş.",
    )
    assert issues(text, RULE) == []


def test_missing_sonuc_or_headings() -> None:
    assert issues(report("Sağ böbrekte kist izlendi."), RULE) == []
    assert issues("Sağ böbrekte kist izlendi. Sol böbrekte kist.", RULE) == []
