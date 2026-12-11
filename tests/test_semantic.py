"""Tests for the Layer 2 semantic check, with a fake model instead of real weights."""

import json

import pytest

import linter
from core.types import Issue, ReportContext
from linter.semantic import (
    GRAMMAR,
    RULE_ID,
    Answer,
    SemanticChecker,
    build_prompt,
    find_quote,
    parse_answer,
    prompt_prefixes,
)

CTX = ReportContext(patient_sex="F")

REPORT = (
    "Klinik bilgi: Kontrol.\n"
    "Bulgular:\n"
    "Sağ böbrekte 12 mm basit kist izlendi. Batın içi serbest sıvı izlenmedi.\n"
    "Sonuç:\n"
    "Sağ böbrekte basit kist.\n"
    "Batında asit ile uyumlu görünüm.\n"
)


def yes(findings: str, conclusion: str) -> str:
    return json.dumps(
        {"contradiction": True, "findings_quote": findings, "conclusion_quote": conclusion},
        ensure_ascii=False,
    )


NO = '{"contradiction": false}'


class FakeModel:
    """Answers by looking up the Sonuç sentence that ends the prompt."""

    def __init__(self, answers: dict[str, str] | None = None, default: str = NO):
        self.answers = answers or {}
        self.default = default
        self.prompts: list[str] = []
        self.kwargs: list[dict] = []

    def complete_constrained(self, prompt, *, grammar, max_tokens, should_stop=None, prefixes=()):
        self.prompts.append(prompt)
        self.kwargs.append({"grammar": grammar, "max_tokens": max_tokens, "prefixes": prefixes})
        for sentence, answer in self.answers.items():
            if sentence in prompt.rsplit("Sonuç cümlesi:", 1)[-1]:
                return answer
        return self.default


ASIT = "Batında asit ile uyumlu görünüm."


def checker(model: FakeModel) -> SemanticChecker:
    return SemanticChecker(model)


# --- quotes ---------------------------------------------------------------------

def test_quote_found_ignoring_case_spaces_and_end_punctuation() -> None:
    text = "Bulgular: SAĞ böbrekte  12 mm kist İZLENDİ."
    span = find_quote(text, 0, len(text), "sağ böbrekte 12 mm kist izlendi.")
    assert span is not None
    assert text[span.start : span.end] == "SAĞ böbrekte  12 mm kist İZLENDİ"


def test_quote_must_be_inside_the_given_range() -> None:
    start = REPORT.index("Sonuç:")
    assert find_quote(REPORT, start, len(REPORT), "serbest sıvı izlenmedi") is None
    assert find_quote(REPORT, 0, start, "serbest sıvı izlenmedi") is not None


@pytest.mark.parametrize("quote", ["", "  ", "...", "ab", "batında sıvı yoktur", "Batinda asit"])
def test_invented_or_empty_quotes_are_rejected(quote: str) -> None:
    assert find_quote(REPORT, 0, len(REPORT), quote) is None


def test_quote_with_decomposed_characters_maps_to_original_offsets() -> None:
    text = "Sonuç: Safra kesesinde taş izlendi."  # ş written as s + combining cedilla
    span = find_quote(text, 0, len(text), "kesesinde taş")
    assert span is not None
    assert text[span.start : span.end] == "kesesinde taş"


# --- answers --------------------------------------------------------------------

def test_parse_answers() -> None:
    assert parse_answer(NO) == Answer(False, "", "")
    assert parse_answer(yes("a b c", "d e f")) == Answer(True, "a b c", "d e f")


@pytest.mark.parametrize(
    "text",
    [
        "",
        "evet",
        "{",
        '{"contradiction": "yes"}',
        '{"contradiction": true}',  # no quotes
        '{"contradiction": true, "findings_quote": 1, "conclusion_quote": "x"}',
        "[]",
    ],
)
def test_malformed_answers_are_ignored(text: str) -> None:
    assert parse_answer(text) is None


def test_grammar_allows_only_the_two_answer_shapes() -> None:
    assert GRAMMAR.startswith("root ::=")
    assert '\\"contradiction\\": false' in GRAMMAR
    assert '\\"findings_quote\\"' in GRAMMAR and '\\"conclusion_quote\\"' in GRAMMAR


def test_prompt_examples_are_valid_answers() -> None:
    from linter.semantic.prompt import EXAMPLES

    labels = [parse_answer(answer) for _, _, answer in EXAMPLES]
    assert None not in labels
    assert {a.contradiction for a in labels} == {True, False}


def test_prompt_has_the_findings_then_the_sentence() -> None:
    prompt = build_prompt("Sağ böbrekte kist izlendi.", "Sol böbrekte kist.")
    assert prompt.index("Sağ böbrekte kist izlendi.") < prompt.index("Sol böbrekte kist.")
    assert prompt.rstrip().endswith("</think>")  # answer directly, without a reasoning block
    # Same instructions every time, so llama.cpp can reuse the evaluated prefix.
    other = build_prompt("Karaciğer doğal.", "Dalak doğal.")
    assert prompt[:200] == other[:200]


def test_prompt_prefixes_lead_the_prompt() -> None:
    fixed, with_findings = prompt_prefixes("Sağ böbrekte kist izlendi.")
    prompt = build_prompt("Sağ böbrekte kist izlendi.", "Sol böbrekte kist.")
    assert prompt.startswith(with_findings) and with_findings.startswith(fixed)
    assert "Sağ böbrekte kist izlendi." not in fixed
    assert fixed == prompt_prefixes("Karaciğer doğal.")[0]  # shared by every report


def test_checker_passes_the_prefixes_to_the_model() -> None:
    model = FakeModel()
    checker(model).check(REPORT, CTX)
    for prompt, kwargs in zip(model.prompts, model.kwargs):
        assert len(kwargs["prefixes"]) == 2
        assert all(prompt.startswith(p) for p in kwargs["prefixes"])


# --- warm-up ----------------------------------------------------------------------

def test_warm_up_reads_only_the_shared_instructions() -> None:
    model = FakeModel()
    c = checker(model)
    c.warm_up()
    (prompt,), (kwargs,) = model.prompts, model.kwargs
    instructions = prompt_prefixes("x")[0]
    assert kwargs["prefixes"] == (instructions,)  # no snapshot spent on the dummy findings
    assert prompt.startswith(instructions)
    assert kwargs["grammar"] == GRAMMAR and kwargs["max_tokens"] == 1
    assert c.stats.calls == 0 and c.stats.warm_up_seconds is not None
    c.check(REPORT, CTX)  # nothing from the warm-up is cached as an answer
    assert c.stats.calls == 2 and c.stats.cache_hits == 0


def test_warm_up_never_raises_and_can_be_stopped() -> None:
    class Broken(FakeModel):
        def complete_constrained(self, prompt, **kwargs):
            raise RuntimeError(prompt)

    checker(Broken()).warm_up()  # no exception

    seen = {}

    class Recording(FakeModel):
        def complete_constrained(self, prompt, *, should_stop=None, **kwargs):
            seen["should_stop"] = should_stop
            return NO

    def stop() -> bool:
        return False

    checker(Recording()).warm_up(should_stop=stop)
    assert seen["should_stop"] is stop  # the model polls it while reading


# --- checker --------------------------------------------------------------------

def test_flags_a_contradicting_sonuc_sentence() -> None:
    model = FakeModel({ASIT: yes("Batın içi serbest sıvı izlenmedi", "Batında asit")})
    (issue,) = checker(model).check(REPORT, CTX)
    assert REPORT[issue.start : issue.end] == "Batında asit"
    assert issue.rule_id == RULE_ID == "semantic_contradiction"
    assert issue.severity == "warning"
    assert "Bulgular" in issue.message
    assert len(model.prompts) == 2  # one call per Sonuç sentence
    assert all(k["grammar"] == GRAMMAR for k in model.kwargs)


def test_consistent_report_is_not_flagged() -> None:
    assert checker(FakeModel()).check(REPORT, CTX) == []


@pytest.mark.parametrize(
    "answer",
    [
        yes("Batın içi serbest sıvı saptanmadı", "Batında asit"),  # not in Bulgular
        yes("Batın içi serbest sıvı izlenmedi", "Batında asit mevcuttur"),  # not in the sentence
        yes("Sağ böbrekte basit kist", "Batında asit"),  # Sonuç text quoted as Bulgular
        yes("Batın içi serbest sıvı izlenmedi", "Sağ böbrekte basit kist"),  # another sentence
    ],
)
def test_flags_with_quotes_not_in_the_report_are_discarded(answer: str) -> None:
    model = FakeModel({ASIT: answer})
    c = checker(model)
    assert c.check(REPORT, CTX) == []
    assert c.stats.discarded == 1


def test_needs_bulgular_and_sonuc() -> None:
    model = FakeModel(default=yes("x y z", "x y z"))
    assert checker(model).check("Bulgular:\nKaraciğer doğal.\n", CTX) == []
    assert checker(model).check("Sonuç:\nKaraciğer doğal.\n", CTX) == []
    assert checker(model).check("Karaciğer doğal. Dalak doğal.", CTX) == []
    assert model.prompts == []


def test_unfinished_last_sentence_waits_unless_final() -> None:
    report = REPORT + "Sol böbrekte"
    model = FakeModel()
    c = checker(model)
    c.check(report, CTX)
    assert len(model.prompts) == 2  # the two finished sentences only
    c.check(report, CTX, final=True)
    assert len(model.prompts) == 3


def test_answers_are_cached_per_findings_and_sentence() -> None:
    model = FakeModel()
    c = checker(model)
    c.check(REPORT, CTX)
    c.check(REPORT, CTX)
    assert len(model.prompts) == 2
    # Editing one Sonuç sentence asks again for that sentence only.
    c.check(REPORT.replace("Sağ böbrekte basit kist.", "Sağ böbrek kisti."), CTX)
    assert len(model.prompts) == 3
    # Editing Bulgular asks again for every sentence.
    c.check(REPORT.replace("12 mm", "14 mm"), CTX)
    assert len(model.prompts) == 5
    assert c.stats.calls == 5 and c.stats.cache_hits == 3


def test_model_errors_give_no_flags_and_are_not_cached() -> None:
    class Broken(FakeModel):
        def complete_constrained(self, prompt, **kwargs):
            super().complete_constrained(prompt, **kwargs)
            raise RuntimeError("boom")

    model = Broken()
    c = checker(model)
    assert c.check(REPORT, CTX) == []
    c.check(REPORT, CTX)
    assert len(model.prompts) == 4


def test_cancelled_check_returns_nothing() -> None:
    model = FakeModel({ASIT: yes("Batın içi serbest sıvı izlenmedi", "Batında asit")})
    assert checker(model).check(REPORT, CTX, should_stop=lambda: True) == []
    assert model.prompts == []


def test_issue_repr_does_not_contain_report_text() -> None:
    model = FakeModel({ASIT: yes("Batın içi serbest sıvı izlenmedi", "Batında asit")})
    (issue,) = checker(model).check(REPORT, CTX)
    assert "asit" not in repr(issue).lower() and "sıvı" not in issue.message


# --- public entry point ---------------------------------------------------------

def test_semantic_check_is_off_by_default() -> None:
    previous = linter.configure_semantic(None)
    try:
        assert linter.semantic_check(REPORT, CTX) == []
    finally:
        linter.configure_semantic(previous)


def test_semantic_check_when_configured_and_lint_stays_layer_1() -> None:
    model = FakeModel({ASIT: yes("Batın içi serbest sıvı izlenmedi", "Batında asit")})
    previous = linter.configure_semantic(SemanticChecker(model))
    try:
        issues = linter.semantic_check(REPORT, CTX, final=True)
        assert [i.rule_id for i in issues] == [RULE_ID]
        calls = len(model.prompts)
        assert all(i.rule_id != RULE_ID for i in linter.lint(REPORT, CTX))
        assert len(model.prompts) == calls  # lint() never calls the model
    finally:
        linter.configure_semantic(previous)


def test_issue_type() -> None:
    model = FakeModel({ASIT: yes("Batın içi serbest sıvı izlenmedi", "Batında asit")})
    assert all(isinstance(i, Issue) for i in checker(model).check(REPORT, CTX))
