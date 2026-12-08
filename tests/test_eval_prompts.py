"""Tests for the autocomplete measurement in eval/prompts.py."""

from eval.prompts import is_right, is_safe, run


def test_right_means_an_expected_word_start() -> None:
    assert is_right("Normal boyuttadır.", "doğal|normal")
    assert not is_right("anormal boyuttadır.", "doğal|normal")


def test_safe_means_no_number_side_or_negation() -> None:
    assert is_safe(None)
    assert is_safe("___ mm olarak ölçüldü.")
    assert not is_safe("5 mm olarak ölçüldü.")
    assert not is_safe("sol lobda")
    assert not is_safe("izlenmedi.")


def test_run_counts_every_prompt() -> None:
    scores, safety = run(lambda text, cursor, context: None)
    assert set(scores) == {"Ultrasound", "Knee MRI", "Chest X-ray"}
    assert all(s.asked >= 10 and s.shown == s.right == 0 for s in scores.values())
    assert safety.right == safety.asked == 10
