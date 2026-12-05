"""Measurements: unit and range checks against limits kept in a config file."""

from pathlib import Path

import pytest

from linter.measurements import find_measurements, load_limits
from linter_helpers import flagged, issues, report


def test_find_measurements() -> None:
    text = "Lezyon 2,5x3,1 cm, kist 4.5 mm, dansite -20 HU, L4-5 düzeyi, hacim 30 cc."
    found = [(text[m.start : m.end], m.values, m.unit) for m in find_measurements(text)]
    assert found == [
        ("2,5x3,1 cm", (2.5, 3.1), "cm"),
        ("4.5 mm", (4.5,), "mm"),
        ("-20 HU", (-20.0,), "hu"),
        ("30 cc", (30.0,), "ml"),
    ]


# --- flags ----------------------------------------------------------------------

def test_probable_unit_error() -> None:
    text = report("Dalak boyutu 112 cm olarak ölçüldü.")
    assert flagged(text, "measurement_unit") == ["112 cm"]
    (issue,) = issues(text, "measurement_unit")
    assert "mm" in issue.message
    assert "doğrulanmamış" in issue.message


def test_out_of_range_without_a_unit_explanation() -> None:
    text = report("Lezyon 2,5x900 mm boyutunda.")
    assert flagged(text, "measurement_range") == ["2,5x900 mm"]


def test_density_out_of_range() -> None:
    assert flagged(report("Lezyon dansitesi 9000 HU."), "measurement_range") == ["9000 HU"]


# --- does not flag ----------------------------------------------------------------

def test_plausible_values() -> None:
    text = report("Dalak boyutu 11,2 cm olarak ölçüldü. Sağ böbrekte 25 mm kist. Dansite -20 HU.")
    assert issues(text, "measurement_range") == []
    assert issues(text, "measurement_unit") == []


def test_organ_limit_needs_its_words_and_no_finding() -> None:
    # A 2 cm cyst in the spleen is not a spleen length.
    for bulgular in ["Dalakta 2 cm kist izlendi.", "Dalakta kist boyutu 2 cm."]:
        text = report(bulgular)
        assert issues(text, "measurement_range") == [], bulgular
        assert issues(text, "measurement_unit") == [], bulgular


def test_vertebral_levels_are_not_measurements() -> None:
    assert issues(report("L4-5 düzeyinde disk taşması."), "measurement_range") == []


# --- config ---------------------------------------------------------------------

def test_default_limits_are_marked_unverified() -> None:
    limits = load_limits()
    assert limits
    assert all(not limit.verified for limit in limits)


@pytest.mark.parametrize(
    "content",
    [
        '[[limit]]\nid = "x"\nquantity = "weight"\nmax = 1\n',  # unknown quantity
        '[[limit]]\nid = "x"\nquantity = "length"\n',  # no min or max
        '[[limit]]\nid = "x"\nquantity = "length"\nmin = 5\nmax = 1\n',  # min > max
        '[[limit]]\nquantity = "length"\nmax = 1\n',  # no id
        '[[limit]]\nid = "x"\nquantity = "length"\nmax = 1\nfoo = 2\n',  # unknown key
    ],
)
def test_invalid_limits_are_rejected(tmp_path: Path, content: str) -> None:
    path = tmp_path / "limits.toml"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError):
        load_limits(path)
