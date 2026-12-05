"""Sex and anatomy: F with prostat or seminal vezikül; M with uterus, over or endometrium."""

from linter_helpers import flagged, issues, report

RULE = "sex_anatomy"


# --- flags ----------------------------------------------------------------------

def test_male_with_uterus() -> None:
    assert flagged(report("Uterus normal boyuttadır."), RULE, sex="M") == ["Uterus"]


def test_male_with_suffixed_over() -> None:
    assert flagged(report("Sağ overde kist izlendi."), RULE, sex="M") == ["overde"]


def test_male_with_endometrium() -> None:
    assert flagged(report("Endometrium kalınlığı normaldir."), RULE, sex="M") == ["Endometrium"]


def test_female_with_prostat() -> None:
    assert flagged(report("Prostat boyutu normaldir."), RULE, sex="F") == ["Prostat"]


def test_female_with_multiword_seminal_vezikul() -> None:
    text = report("Seminal veziküller doğaldır.")
    assert flagged(text, RULE, sex="F") == ["Seminal veziküller"]


def test_negated_mention_is_still_flagged() -> None:
    # "Overler izlenmedi" in a male report points at a copied template.
    assert flagged(report("Overler izlenmedi."), RULE, sex="M") == ["Overler"]


def test_every_occurrence_is_flagged_anywhere_in_the_report() -> None:
    text = "KLİNİK BİLGİ: Uterus kontrolü.\n" + report("Uterus normal.", "Uterus normal.")
    assert len(issues(text, RULE, sex="M")) == 3


def test_message_is_turkish() -> None:
    (issue,) = issues(report("Prostat normaldir."), RULE, sex="F")
    assert "kadın" in issue.message


# --- does not flag ----------------------------------------------------------------

def test_matching_sex() -> None:
    assert issues(report("Prostat boyutu normaldir."), RULE, sex="M") == []
    assert issues(report("Uterus ve overler normaldir."), RULE, sex="F") == []


def test_unknown_sex() -> None:
    assert issues(report("Prostat ve uterus normaldir."), RULE, sex=None) == []


def test_lookalike_words() -> None:
    assert issues(report("Prostatik üretra normal."), RULE, sex="F") == []
    assert issues(report("Overlap artefaktı izlendi."), RULE, sex="M") == []
