"""Tests for the pilot usage counter: numbers only, and what happens to each warning."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from core.types import Issue
from core.usage import OTHER, RULES, UsageCounter

TEXT = "Bulgular:\nSağ böbrekte kist izlendi.\nSonuç:\nSol böbrekte kist.\n"


def issue(text: str, word: str, rule: str = "laterality") -> Issue:
    start = text.index(word)
    return Issue(start, start + len(word), "mesaj", "warning", rule)


def counts(counter: UsageCounter, rule: str) -> dict[str, int]:
    return counter.to_dict()["issues"][rule]


# --- suggestions ------------------------------------------------------------------

def test_suggestions_shown_and_accepted_by_mode_and_source() -> None:
    counter = UsageCounter()
    counter.suggestion_shown("history", "word")
    counter.suggestion_shown("history", "word")
    counter.suggestion_accepted("history", "word")
    counter.suggestion_shown("model", "sentence")
    data = counter.to_dict()["suggestions"]
    assert data["word"]["history"] == {"shown": 2, "accepted": 1}
    assert data["sentence"]["model"] == {"shown": 1, "accepted": 0}
    assert data["word"]["template"] == {"shown": 0, "accepted": 0}


@pytest.mark.parametrize("source, mode", [("past", "word"), ("history", "line"), ("Sağ böbrek", "word")])
def test_unknown_source_or_mode_is_refused(source: str, mode: str) -> None:
    with pytest.raises(ValueError):
        UsageCounter().suggestion_shown(source, mode)


# --- warnings -------------------------------------------------------------------------

def test_a_warning_fixed_by_the_user() -> None:
    counter = UsageCounter()
    session = counter.start_report()
    session.update(TEXT, [issue(TEXT, "Sol")])
    session.update(TEXT + " ", [issue(TEXT, "Sol")])  # still there after another check
    fixed = TEXT.replace("Sol", "Sağ")
    session.finish(fixed, [])
    assert counts(counter, "laterality") == {"shown": 1, "fixed": 1, "dismissed": 0, "left": 0}
    assert counter.reports == 1


def test_a_warning_left_as_it_was() -> None:
    counter = UsageCounter()
    session = counter.start_report()
    session.update(TEXT, [issue(TEXT, "Sol")])
    session.finish(TEXT, [issue(TEXT, "Sol")])
    assert counts(counter, "laterality") == {"shown": 1, "fixed": 0, "dismissed": 0, "left": 1}


def test_a_dismissed_warning_stays_dismissed() -> None:
    counter = UsageCounter()
    session = counter.start_report()
    session.update(TEXT, [issue(TEXT, "Sol")])
    session.dismiss(TEXT, issue(TEXT, "Sol"))
    session.finish(TEXT, [issue(TEXT, "Sol")])
    assert counts(counter, "laterality") == {"shown": 1, "fixed": 0, "dismissed": 1, "left": 0}


def test_a_flag_on_a_half_typed_word_is_not_counted() -> None:
    """Seen in one check only, and gone in the next: the user was still typing."""
    counter = UsageCounter()
    session = counter.start_report()
    half = "Bulgular:\nkaraci"
    session.update(half, [issue(half, "karaci", "spelling")])
    whole = "Bulgular:\nkaraciğer normal."
    session.update(whole, [])
    session.finish(whole, [])
    assert counts(counter, "spelling")["shown"] == 0


def test_a_warning_moved_by_edits_elsewhere_is_the_same_warning() -> None:
    counter = UsageCounter()
    session = counter.start_report()
    session.update(TEXT, [issue(TEXT, "Sol")])
    longer = "Klinik bilgi: Kontrol.\n" + TEXT
    session.update(longer, [issue(longer, "Sol")])
    session.finish(longer, [issue(longer, "Sol")])
    assert counts(counter, "laterality") == {"shown": 1, "fixed": 0, "dismissed": 0, "left": 1}


def test_ai_warnings_count_at_once_and_are_judged_by_their_text() -> None:
    counter = UsageCounter()
    for final, outcome in [(TEXT, "left"), (TEXT.replace("Sol böbrekte kist", "Normal"), "fixed")]:
        session = counter.start_report()
        session.update(TEXT, [issue(TEXT, "Sol böbrekte kist", "semantic_contradiction")], layer="ai")
        session.finish(final, [])
        assert counts(counter, "semantic_contradiction")[outcome] == 1
    assert counts(counter, "semantic_contradiction")["shown"] == 2


def test_rule_layer_results_do_not_clear_ai_warnings() -> None:
    counter = UsageCounter()
    session = counter.start_report()
    ai = issue(TEXT, "Sol böbrekte kist", "semantic_contradiction")
    session.update(TEXT, [ai], layer="ai")
    session.update(TEXT, [])
    session.update(TEXT, [])
    session.finish(TEXT, [])
    assert counts(counter, "semantic_contradiction")["left"] == 1


def test_unknown_rules_are_counted_as_other() -> None:
    counter = UsageCounter()
    session = counter.start_report()
    session.update(TEXT, [issue(TEXT, "Sol", "brand_new_rule")])
    session.finish(TEXT, [issue(TEXT, "Sol", "brand_new_rule")])
    assert counts(counter, OTHER)["left"] == 1


def test_a_session_ends_once() -> None:
    session = UsageCounter().start_report()
    session.finish(TEXT, [])
    with pytest.raises(RuntimeError):
        session.update(TEXT, [])
    with pytest.raises(ValueError):
        UsageCounter().start_report().update(TEXT, [], layer="other")


def test_every_linter_rule_is_known() -> None:
    src = Path(__file__).resolve().parent.parent / "src" / "linter"
    ids = set()
    for path in src.rglob("*.py"):
        ids |= set(re.findall(r'^(?:RULE_ID|\w+_ID) = "(\w+)"', path.read_text(encoding="utf-8"), re.M))
    assert ids and ids <= set(RULES)


# --- saving and privacy ----------------------------------------------------------------

def _used_counter() -> UsageCounter:
    counter = UsageCounter()
    counter.suggestion_shown("template", "word")
    counter.suggestion_accepted("template", "word")
    session = counter.start_report()
    session.update(TEXT, [issue(TEXT, "Sol"), issue(TEXT, "kist", "spelling")])
    session.dismiss(TEXT, issue(TEXT, "kist", "spelling"))
    session.finish(TEXT, [issue(TEXT, "Sol")])
    return counter


def test_round_trip() -> None:
    counter = _used_counter()
    again = UsageCounter.from_json(counter.to_json())
    assert again.to_dict() == counter.to_dict()
    assert again.since == counter.since is not None


def test_saved_data_holds_numbers_under_fixed_names_only() -> None:
    saved = _used_counter().to_json()
    for word in re.findall(r"\w+", TEXT):
        if len(word) >= 3:
            assert word not in saved
    data = json.loads(saved)
    assert set(data) == {"version", "since", "reports", "suggestions", "issues"}
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", data["since"])

    def numbers(value) -> list:
        if isinstance(value, dict):
            return [n for v in value.values() for n in numbers(v)]
        return [value]

    assert all(type(n) is int for n in numbers(data["suggestions"]) + numbers(data["issues"]))


@pytest.mark.parametrize(
    "change",
    [
        lambda d: d.update(version=2),
        lambda d: d.update(note="Sağ böbrekte kist"),
        lambda d: d["issues"].update({"Sağ böbrek": {"shown": 1}}),
        lambda d: d["issues"]["laterality"].update(shown=-1),
        lambda d: d["issues"]["laterality"].update(shown="1"),
        lambda d: d["suggestions"]["word"].update(other={"shown": 1, "accepted": 0}),
        lambda d: d.update(since="11 Aralık"),
    ],
)
def test_loading_refuses_anything_else(change) -> None:
    data = _used_counter().to_dict()
    change(data)
    with pytest.raises(ValueError):
        UsageCounter.from_dict(data)


def test_merge_adds_up_and_keeps_the_earliest_day() -> None:
    first, second = _used_counter(), _used_counter()
    first.since, second.since = "2026-12-12", "2026-12-11"
    first.merge(second)
    data = first.to_dict()
    assert data["reports"] == 2 and data["since"] == "2026-12-11"
    assert data["suggestions"]["word"]["template"] == {"shown": 2, "accepted": 2}
    assert data["issues"]["laterality"]["left"] == 2


def test_command_line(tmp_path, capsys) -> None:
    from eval.usage import main

    paths = []
    for name in ("a.json", "b.json"):
        path = tmp_path / name
        path.write_text(_used_counter().to_json(), encoding="utf-8")
        paths.append(str(path))
    main(paths)
    assert "2 reports finished" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        main([str(tmp_path / "missing.json")])


def test_summary() -> None:
    text = _used_counter().summary()
    assert "1 report" in text
    assert "word" in text and "template" in text and "100%" in text
    assert "laterality" in text and "spelling" in text
    assert UsageCounter().summary().startswith("No usage recorded yet")
