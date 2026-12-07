"""Tests for the model registry and the llama.cpp backend, without real weights.

A fake `llama_cpp` module stands in for llama-cpp-python, which is not installed.
"""

import os
import sys
import types
from pathlib import Path

import pytest

from autocomplete.model import (
    DEFAULT_REGISTRY,
    LlamaCppModel,
    ModelUnavailable,
    load_model,
    load_registry,
)


class FakeLlama:
    instances: list["FakeLlama"] = []

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.calls: list[dict] = []
        FakeLlama.instances.append(self)

    def create_completion(self, prompt, **kwargs):
        self.calls.append({"prompt": prompt, **kwargs})
        return {"choices": [{"text": " görünümdedir."}]}


class FakeStoppingCriteriaList(list):
    def __call__(self, input_ids, logits):
        return any(criterion(input_ids, logits) for criterion in self)


@pytest.fixture
def fake_llama_cpp(monkeypatch):
    module = types.ModuleType("llama_cpp")
    module.Llama = FakeLlama
    module.StoppingCriteriaList = FakeStoppingCriteriaList
    monkeypatch.setitem(sys.modules, "llama_cpp", module)
    FakeLlama.instances.clear()
    return module


@pytest.fixture
def gguf(tmp_path: Path) -> Path:
    path = tmp_path / "test.gguf"
    path.write_bytes(b"GGUF")
    return path


# --- registry -------------------------------------------------------------------

def test_default_registry_lists_the_candidates() -> None:
    registry = load_registry(DEFAULT_REGISTRY)
    assert "qwen3.5-2b-base" in registry
    qwen = registry["qwen3.5-2b-base"]
    assert qwen.license == "Apache-2.0"
    assert qwen.license_checked
    assert qwen.file.endswith(".gguf")
    # Licenses not yet read must not be marked as checked.
    assert not registry["bilge-1b-base"].license_checked


@pytest.mark.parametrize(
    "content",
    [
        '[[model]]\nid = "x"\n',  # missing fields
        '[[model]]\nid = "x"\nname = "X"\nsource = "s"\nfile = "x.bin"\nlicense = "MIT"\nlicense_checked = true\n',  # not gguf
        '[[model]]\nid = "x"\nname = "X"\nsource = "s"\nfile = "../x.gguf"\nlicense = "MIT"\nlicense_checked = true\n',  # escapes folder
        '[[model]]\nid = "x"\nname = "X"\nsource = "s"\nfile = "x.gguf"\nlicense = "MIT"\nlicense_checked = "yes"\n',  # wrong type
        '[[model]]\nid = "x"\nname = "X"\nsource = "s"\nfile = "x.gguf"\nlicense = "MIT"\nlicense_checked = true\ncolour = 1\n',  # unknown key
    ],
)
def test_invalid_registry_is_rejected(tmp_path: Path, content: str) -> None:
    path = tmp_path / "models.toml"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError):
        load_registry(path)


# --- loading --------------------------------------------------------------------

def test_load_model_refuses_an_unchecked_license(tmp_path: Path) -> None:
    with pytest.raises(ModelUnavailable, match="license"):
        load_model("bilge-1b-base", models_dir=tmp_path)


def test_load_model_unknown_id(tmp_path: Path) -> None:
    with pytest.raises(KeyError):
        load_model("no-such-model", models_dir=tmp_path)


def test_load_model_missing_weights(tmp_path: Path, fake_llama_cpp) -> None:
    with pytest.raises(ModelUnavailable, match="not found"):
        load_model("qwen3.5-2b-base", models_dir=tmp_path)


def test_load_model_without_llama_cpp(monkeypatch, gguf: Path) -> None:
    monkeypatch.setitem(sys.modules, "llama_cpp", None)  # makes the import fail
    with pytest.raises(ModelUnavailable, match="llama-cpp-python"):
        LlamaCppModel(gguf)


def test_load_model_from_registry(tmp_path: Path, fake_llama_cpp) -> None:
    registry = load_registry(DEFAULT_REGISTRY)
    (tmp_path / registry["qwen3.5-2b-base"].file).write_bytes(b"GGUF")
    model = load_model("qwen3.5-2b-base", models_dir=tmp_path)
    assert isinstance(model, LlamaCppModel)


def test_llama_cpp_backend_settings(gguf: Path, fake_llama_cpp) -> None:
    model = LlamaCppModel(gguf, n_ctx=1024, n_threads=4)
    (llm,) = FakeLlama.instances
    assert llm.kwargs["model_path"] == str(gguf)
    assert llm.kwargs["n_ctx"] == 1024
    assert llm.kwargs["n_threads"] == 4
    assert llm.kwargs["verbose"] is False  # llama.cpp logging could otherwise echo text

    assert model.complete("Safra kesesi doğal", max_tokens=15, stop=("\n",)) == " görünümdedir."
    (call,) = llm.calls
    assert call["prompt"] == "Safra kesesi doğal"
    assert call["max_tokens"] == 15
    assert call["stop"] == ["\n"]
    assert call["temperature"] == 0.0  # deterministic suggestions
    assert call.get("stopping_criteria") is None


def test_registry_has_the_layer_2_model() -> None:
    qwen = load_registry(DEFAULT_REGISTRY)["qwen3.5-2b"]
    assert qwen.license == "Apache-2.0" and qwen.license_checked
    assert qwen.file != load_registry(DEFAULT_REGISTRY)["qwen3.5-2b-base"].file


def test_constrained_completion_uses_a_compiled_grammar(gguf: Path, fake_llama_cpp) -> None:
    compiled: list[str] = []

    class FakeGrammar:
        @classmethod
        def from_string(cls, grammar, verbose=True):
            assert verbose is False
            compiled.append(grammar)
            return cls()

    fake_llama_cpp.LlamaGrammar = FakeGrammar
    model = LlamaCppModel(gguf)
    for _ in range(2):
        model.complete_constrained("p", grammar='root ::= "x"', max_tokens=50)
    assert compiled == ['root ::= "x"']  # compiled once, reused
    first, second = FakeLlama.instances[0].calls
    assert isinstance(first["grammar"], FakeGrammar) and first["grammar"] is second["grammar"]
    assert first["max_tokens"] == 50 and first["temperature"] == 0.0


def test_prefix_snapshots_fall_back_to_the_whole_prompt(gguf: Path, fake_llama_cpp) -> None:
    """The fake has none of the llama-cpp-python internals that snapshots use."""

    class FakeGrammar:
        @classmethod
        def from_string(cls, grammar, verbose=True):
            return cls()

    fake_llama_cpp.LlamaGrammar = FakeGrammar
    model = LlamaCppModel(gguf)
    out = model.complete_constrained("ab", grammar="g", max_tokens=5, prefixes=("a",))
    assert out == " görünümdedir."
    (call,) = FakeLlama.instances[0].calls
    assert call["prompt"] == "ab"
    assert model._snapshots is None  # turned off after the first failure


class ScriptedLlama:
    """Stands in for llama-cpp-python: one token per character; plays a script of (text, prob)."""

    def __init__(self, script):
        self.script = script
        self.read: list[int] = []  # sizes of the pieces of prompt that were read
        self.state: list[int] = []
        self.step = 0


def scripted(gguf, monkeypatch, script) -> tuple[LlamaCppModel, ScriptedLlama]:
    model = LlamaCppModel(gguf)
    llama = ScriptedLlama(script)

    def read(tokens):
        llama.read.append(len(tokens))
        llama.state = llama.state + list(tokens)

    def best():
        piece, prob = llama.script[min(llama.step, len(llama.script) - 1)]
        llama.step += 1
        return llama.step, piece.encode(), prob

    monkeypatch.setattr(model, "_tokenize", lambda text: [ord(c) for c in text])
    monkeypatch.setattr(model, "_reset", lambda: setattr(llama, "state", []))
    monkeypatch.setattr(model, "_save", lambda: list(llama.state))
    monkeypatch.setattr(model, "_load", lambda saved: setattr(llama, "state", list(saved)))
    monkeypatch.setattr(model, "_eval", read)
    monkeypatch.setattr(model, "_accept", lambda token: None)
    monkeypatch.setattr(model, "_best_token", best)
    return model, llama


@pytest.mark.parametrize(
    ("script", "expected"),
    [
        ([(" nor", 0.9), ("mal", 0.9), (" boy", 0.9), ("utta", 0.2)], " normal"),  # unsure word is dropped whole
        ([(" nor", 0.3), ("mal", 0.9)], ""),
        ([(" normal", 0.9), (".", 0.9), (" Dalak", 0.9)], " normal."),  # stops after the sentence
        ([(" normal", 0.9), ("\n", 0.1)], " normal"),  # the end of the line is not a guess
        ([(" a", 0.9), (" b", 0.9), (" c", 0.9), (" d", 0.9), (" e", 0.9)], " a b c"),  # last word may be cut off
    ],
)
def test_only_confident_words_are_returned(gguf, fake_llama_cpp, monkeypatch, script, expected) -> None:
    model, _ = scripted(gguf, monkeypatch, script)
    assert model.complete("Dalak", max_tokens=4, stop=("\n",), min_prob=0.5) == expected


def test_only_new_words_are_read(gguf, fake_llama_cpp, monkeypatch) -> None:
    model, llama = scripted(gguf, monkeypatch, [("\n", 1.0)])

    def ask(prompt, *prefixes):
        llama.read.clear()
        model.complete(prompt, max_tokens=4, stop=("\n",), min_prob=0.5, prefixes=prefixes)
        assert "".join(map(chr, llama.state)) == prompt
        return sum(llama.read)

    assert ask("ornek dalak", "ornek", "ornek") == 11
    assert ask("ornek dalak boyutu", "ornek", "ornek dalak") == 13  # no state after "ornek dalak" yet
    assert ask("ornek dalak boyutu normal", "ornek", "ornek dalak boyutu") == 14  # from "ornek dalak"
    assert ask("ornek dalak boyutu norm", "ornek", "ornek dalak boyutu") == 5
    assert ask("ornek dalak x", "ornek", "ornek dalak") == 2  # after deleting a word


def test_reading_can_be_interrupted_and_continues_later(gguf, fake_llama_cpp, monkeypatch) -> None:
    model, llama = scripted(gguf, monkeypatch, [(" tamam", 1.0), ("\n", 1.0)])
    prompt = "a" * 300
    stop_after = lambda: len(llama.read) >= 2  # noqa: E731
    options = {"max_tokens": 4, "stop": ("\n",), "min_prob": 0.5}
    assert model.complete(prompt, should_stop=stop_after, **options) == ""
    done = sum(llama.read)
    assert 0 < done < 300
    llama.read.clear()
    assert model.complete(prompt, **options) == " tamam"
    assert sum(llama.read) == 300 - done


@pytest.mark.skipif(not os.environ.get("RUN_MODEL_TESTS"), reason="set RUN_MODEL_TESTS=1 (needs the weights)")
def test_confident_completion_matches_plain_completion_with_the_real_model() -> None:
    model = load_model("qwen3.5-2b-base")
    text = "Bulgular:\nKaraciğer boyutu normal olup parankim"
    plain = model.complete(text, max_tokens=12, stop=("\n",))
    model._llm.reset()
    for _ in range(2):  # the second time from saved state
        careful = model.complete(
            text, max_tokens=12, stop=("\n",), min_prob=1e-9, prefixes=("Bulgular:\n", "Bulgular:\nKaraciğer boyutu")
        )
        assert careful and plain.startswith(careful)


@pytest.mark.skipif(not os.environ.get("RUN_MODEL_TESTS"), reason="set RUN_MODEL_TESTS=1 (needs the weights)")
def test_prefix_snapshots_give_the_same_answer_with_the_real_model() -> None:
    from linter.semantic import GRAMMAR, build_prompt, prompt_prefixes

    findings = "Sağ böbrekte 12 mm kist izlendi. Safra kesesinde taş saptanmadı."
    model = load_model("qwen3.5-2b", n_ctx=4096)
    answers = []
    for sentence in ("Sol böbrekte kist.", "Safra kesesinde taş izlendi.", "Sağ böbrek kisti."):
        prompt = build_prompt(findings, sentence)
        fast = model.complete_constrained(prompt, grammar=GRAMMAR, max_tokens=160, prefixes=prompt_prefixes(findings))
        model._llm.reset()
        slow = model.complete_constrained(prompt, grammar=GRAMMAR, max_tokens=160)
        answers.append((fast, slow))
    assert model._snapshots  # snapshots were used, not silently turned off
    assert all(fast == slow for fast, slow in answers)


def test_llama_cpp_generation_can_be_stopped(gguf: Path, fake_llama_cpp) -> None:
    model = LlamaCppModel(gguf)
    stop_now = False
    model.complete("Safra", max_tokens=15, stop=("\n",), should_stop=lambda: stop_now)
    (call,) = FakeLlama.instances[0].calls
    criteria = call["stopping_criteria"]
    assert criteria([], []) is False
    stop_now = True
    assert criteria([], []) is True
