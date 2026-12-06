"""Tests for the model comparison harness (acceptance, latency, memory)."""

from eval.model_compare import accepted_words, compare, cut_points
from eval.resources import current_rss_mb


class OracleModel:
    """Knows the held-out text and always continues it correctly."""

    def __init__(self, texts: list[str]):
        self.texts = texts

    def complete(self, prompt, *, max_tokens, stop, should_stop=None):
        for text in self.texts:
            i = text.find(prompt)
            if i != -1:
                rest = text[i + len(prompt) :]
                return rest.split("\n", 1)[0][:60]
        return ""


class JunkModel:
    def complete(self, prompt, *, max_tokens, stop, should_stop=None):
        return " lorem ipsum dolor."


TEXTS = [
    "BULGULAR:\nKaraciğer boyutu normal olup parankim dansitesi homojendir. "
    "Sağ böbrekte 25 mm basit kist izlendi.\nBatın içi serbest sıvı izlenmedi.\n"
    "SONUÇ:\nSağ böbrekte basit kist.\n",
]


def test_cut_points_are_after_a_space_with_three_words_before() -> None:
    cuts = cut_points(TEXTS[0])
    assert cuts
    for cut in cuts:
        assert TEXTS[0][cut - 1] == " "
        line_start = TEXTS[0].rfind("\n", 0, cut) + 1
        assert len(TEXTS[0][line_start:cut].split()) >= 3


def test_accepted_words() -> None:
    actual = "kist 25 mm boyutunda izlendi."
    assert accepted_words("kist ___ mm", actual) == 3
    assert accepted_words("kist ___ mm boyutunda izlendi.", actual) == 5
    assert accepted_words("kitle ___ mm", actual) == 0
    assert accepted_words("kist ___ cm", actual) == 2


def test_oracle_model_is_fully_accepted() -> None:
    result = compare(OracleModel(TEXTS), TEXTS)
    assert result.cuts > 0
    assert result.suggestions > 0
    assert result.acceptance == 1.0
    assert result.latency_ms(0.95) >= 0


def test_junk_model_is_never_accepted() -> None:
    result = compare(JunkModel(), TEXTS)
    assert result.suggestions > 0
    assert result.acceptance == 0.0


def test_summary_has_no_report_text() -> None:
    summary = compare(OracleModel(TEXTS), TEXTS).summary()
    assert "böbrek" not in summary
    assert "Acceptance" in summary


def test_memory_is_measured() -> None:
    assert current_rss_mb() > 0
