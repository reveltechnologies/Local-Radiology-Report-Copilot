"""Local language models for the autocomplete fallback and the Layer 2 semantic check.

- `CompletionModel`: the interface the fallback needs (plain text continuation).
- `LlamaCppModel`: runs a 4-bit GGUF model with llama-cpp-python, on the CPU, offline.
  `complete_constrained` adds a GBNF grammar, for the Layer 2 JSON answers.
  llama-cpp-python is optional and imported only when a model is loaded.
- `models.toml`: the candidate models, with their license status.

Everything runs locally. Weights are loaded from a file path only; nothing is
downloaded at runtime. llama.cpp logging is turned off so that it cannot echo report text.
"""

from __future__ import annotations

import tomllib
from collections import OrderedDict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

DEFAULT_REGISTRY = Path(__file__).with_name("models.toml")
DEFAULT_MODELS_DIR = Path(__file__).resolve().parents[2] / "models"  # gitignored
_KEYS = {"id", "name", "source", "file", "license", "license_checked", "notes"}
_REQUIRED = _KEYS - {"notes"}


class _Stopped(Exception):
    """should_stop() returned True while the prompt was being read."""


class ModelUnavailable(RuntimeError):
    """The model cannot be used: missing package, missing weights or unchecked license."""


class CompletionModel(Protocol):
    def complete(
        self,
        prompt: str,
        *,
        max_tokens: int,
        stop: tuple[str, ...],
        should_stop: Callable[[], bool] | None = None,
        min_prob: float = 0.0,
        prefixes: Sequence[str] = (),
    ) -> str:
        """Continue `prompt`; return only the new text.

        `should_stop` is polled during generation; when it returns True the model stops
        early (the result is then discarded by the caller).
        `min_prob`: stop before the first word the model is less sure of than this.
        `prefixes`: leading parts of `prompt` that later prompts share (a speed hint).
        """
        ...


@dataclass(frozen=True, slots=True)
class ModelSpec:
    id: str
    name: str
    source: str
    file: str
    license: str
    license_checked: bool
    notes: str = ""


def load_registry(path: Path = DEFAULT_REGISTRY) -> dict[str, ModelSpec]:
    with open(path, "rb") as f:
        data = tomllib.load(f)
    items = data.get("model", [])
    if not isinstance(items, list):
        raise ValueError(f"{path.name}: 'model' must be an array of tables")
    registry: dict[str, ModelSpec] = {}
    for number, item in enumerate(items, start=1):
        where = f"{path.name}: model {number}"
        if not isinstance(item, dict):
            raise ValueError(f"{where}: must be a table")
        unknown = set(item) - _KEYS
        missing = _REQUIRED - set(item)
        if unknown or missing:
            raise ValueError(f"{where}: unknown keys {sorted(unknown)}, missing keys {sorted(missing)}")
        for key in _KEYS - {"license_checked"}:
            if key in item and not isinstance(item[key], str):
                raise ValueError(f"{where}: '{key}' must be a string")
        if not isinstance(item["license_checked"], bool):
            raise ValueError(f"{where}: 'license_checked' must be true or false")
        file = item["file"]
        if Path(file).name != file or not file.endswith(".gguf"):
            raise ValueError(f"{where}: 'file' must be a .gguf file name without folders")
        if item["id"] in registry:
            raise ValueError(f"{where}: duplicate id {item['id']!r}")
        registry[item["id"]] = ModelSpec(**item)
    return registry


def load_model(
    model_id: str,
    *,
    models_dir: Path = DEFAULT_MODELS_DIR,
    registry: Path = DEFAULT_REGISTRY,
    n_ctx: int = 2048,
    n_threads: int | None = None,
) -> LlamaCppModel:
    """Load a model listed in the registry. Raises KeyError for an unknown id."""
    spec = load_registry(registry)[model_id]
    if not spec.license_checked:
        raise ModelUnavailable(
            f"{spec.name}: license not checked yet ({spec.license}). "
            "Read it and set license_checked = true in models.toml."
        )
    return LlamaCppModel(models_dir / spec.file, n_ctx=n_ctx, n_threads=n_threads)


class LlamaCppModel:
    """A GGUF model run by llama-cpp-python. Greedy decoding, so suggestions are repeatable."""

    MAX_SNAPSHOTS = 8  # prompt prefix states kept in memory, about 30 MB each
    READ_CHUNK = 64  # tokens read between checks of should_stop (about half a second)

    def __init__(self, path: Path, *, n_ctx: int = 2048, n_threads: int | None = None, seed: int = 0):
        try:
            from llama_cpp import Llama, StoppingCriteriaList
        except ImportError as e:
            raise ModelUnavailable(
                "llama-cpp-python is not installed (pip install llama-cpp-python)."
            ) from e
        if not path.is_file():
            raise ModelUnavailable(f"model file not found: {path.name} (expected in {path.parent})")
        self._stopping = StoppingCriteriaList
        self._grammars: dict[str, object] = {}
        self._snapshots: OrderedDict[tuple[int, ...], _Snapshot] | None = OrderedDict()
        self._llm = Llama(
            model_path=str(path), n_ctx=n_ctx, n_threads=n_threads, seed=seed, verbose=False
        )

    def complete(
        self,
        prompt: str,
        *,
        max_tokens: int,
        stop: tuple[str, ...],
        should_stop: Callable[[], bool] | None = None,
        min_prob: float = 0.0,
        prefixes: Sequence[str] = (),
    ) -> str:
        """Plain continuation, or with `min_prob` / `prefixes` the careful, faster one.

        The careful one relies on llama-cpp-python internals (tested with 0.3.38) and
        raises if they changed, rather than showing guesses the model is unsure of.
        """
        if min_prob > 0 or prefixes:
            return self._complete_confident(prompt, max_tokens, stop, should_stop, min_prob, prefixes)
        result = self._llm.create_completion(
            prompt,
            max_tokens=max_tokens,
            stop=list(stop),
            temperature=0.0,
            echo=False,
            stopping_criteria=self._criteria(should_stop),
        )
        return result["choices"][0]["text"]

    def complete_constrained(
        self,
        prompt: str,
        *,
        grammar: str,
        max_tokens: int,
        should_stop: Callable[[], bool] | None = None,
        prefixes: Sequence[str] = (),
    ) -> str:
        """Continue `prompt` with text that matches the GBNF `grammar` (used by Layer 2).

        `prefixes` are leading parts of `prompt` that later prompts will share. The model
        state after each one is kept, so the next prompt with the same prefix only reads
        the rest. This matters for hybrid models such as Qwen3.5, where llama.cpp cannot
        reuse part of a previous prompt by itself and would read the whole prompt again.
        """
        compiled = self._grammars.get(grammar)
        if compiled is None:
            from llama_cpp import LlamaGrammar

            compiled = self._grammars[grammar] = LlamaGrammar.from_string(grammar, verbose=False)
        tokens: str | list[int] = prompt
        if prefixes and self._snapshots is not None:
            try:
                tokens = self._tokenize(prompt)
                self._read(tokens, prefixes, should_stop, to_end=False)
            except _Stopped:
                return ""
            except Exception:
                # Relies on llama-cpp-python internals (tested with 0.3.38). If they
                # changed, turn snapshots off and read the whole prompt instead.
                self._snapshots = None
                getattr(self._llm, "reset", lambda: None)()
                tokens = prompt
        result = self._llm.create_completion(
            tokens,
            max_tokens=max_tokens,
            temperature=0.0,
            echo=False,
            grammar=compiled,
            stopping_criteria=self._criteria(should_stop),
        )
        return result["choices"][0]["text"]

    def _criteria(self, should_stop: Callable[[], bool] | None):
        if should_stop is None:
            return None
        return self._stopping([lambda input_ids, logits: should_stop()])

    # --- prompt prefix snapshots ------------------------------------------------------

    def _tokenize(self, text: str) -> list[int]:
        return self._llm.tokenize(text.encode("utf-8"), special=True)

    def _read(
        self,
        tokens: list[int],
        prefixes: Sequence[str],
        should_stop: Callable[[], bool] | None,
        *,
        to_end: bool,
    ) -> None:
        """Bring the model to the end of `tokens`, or of their longest prefix.

        Starts from the longest saved state that fits and saves one after each prefix.
        When stopped, it saves how far it got, so the next call continues from there.
        """
        if self._snapshots is None:
            self._snapshots = OrderedDict()
        snapshots = self._snapshots
        keys = {tuple(self._tokenize(p)) for p in prefixes if p}
        keys = {k for k in keys if 0 < len(k) < len(tokens) and tuple(tokens[: len(k)]) == k}
        targets = sorted(map(len, keys))
        end = len(tokens) if to_end else max(targets, default=0)
        # At least one token must be read again to get the model's next-word probabilities.
        limit = end - 1 if to_end else end
        start = max((k for k in snapshots if len(k) <= limit and tuple(tokens[: len(k)]) == k), key=len, default=())
        if start:
            self._load(snapshots[start])
        else:
            self._reset()
        position = len(start)
        for target in [t for t in targets if t > position] + [end]:
            while position < target:
                if should_stop is not None and should_stop():
                    if position > len(start):
                        self._keep(tuple(tokens[:position]))
                    raise _Stopped
                step = min(self.READ_CHUNK, target - position)
                self._eval(tokens[position : position + step])
                position += step
            if position in targets and tuple(tokens[:position]) not in snapshots:
                self._keep(tuple(tokens[:position]))
        for key in sorted(keys, key=len):
            if key in snapshots:
                snapshots.move_to_end(key)

    def _keep(self, key: tuple[int, ...]) -> None:
        assert self._snapshots is not None
        self._snapshots[key] = self._save()
        while len(self._snapshots) > self.MAX_SNAPSHOTS:
            self._snapshots.popitem(last=False)

    def _complete_confident(
        self,
        prompt: str,
        max_tokens: int,
        stop: tuple[str, ...],
        should_stop: Callable[[], bool] | None,
        min_prob: float,
        prefixes: Sequence[str],
    ) -> str:
        """Greedy continuation in whole words, ending before the first unsure word."""
        try:
            self._read(self._tokenize(prompt), prefixes, should_stop, to_end=True)
        except _Stopped:
            return ""
        stops = [s.encode("utf-8") for s in stop]
        done = b""  # finished words
        word = b""  # the word being written
        for _ in range(max_tokens):
            if should_stop is not None and should_stop():
                return ""
            token, piece, prob = self._best_token()
            if piece is None:  # end of text
                return (done + word).decode("utf-8", "ignore")
            cut = min((piece.find(s) for s in stops if s in piece), default=-1)
            if cut == 0 or (piece[:1].isspace() and word.endswith((b".", b"!", b"?"))):
                return (done + word).decode("utf-8", "ignore")
            if piece[:1].isspace():
                done, word = done + word, b""
            if prob < min_prob:
                return done.decode("utf-8", "ignore")
            if cut > 0:  # such as ".\n" in one token
                return (done + word + piece[:cut]).decode("utf-8", "ignore")
            word += piece
            self._accept(token)
        return done.decode("utf-8", "ignore")  # the last word may be cut off

    # Thin wrappers around llama-cpp-python internals.

    def _reset(self) -> None:
        self._llm.reset()

    def _eval(self, tokens: list[int]) -> None:
        self._llm.eval(tokens)

    def _accept(self, token: int) -> None:
        self._llm.eval([token])

    def _best_token(self) -> tuple[int, bytes | None, float]:
        """The most likely next token, its text (None at the end of the text), its probability."""
        import numpy as np

        logits = np.ctypeslib.as_array(self._llm._ctx.get_logits(), shape=(self._llm.n_vocab(),))
        token = int(logits.argmax())
        prob = 1.0 / float(np.exp(logits.astype(np.float64) - float(logits[token])).sum())
        if token == self._llm.token_eos():
            return token, None, prob
        return token, self._llm.detokenize([token]), prob

    def _save(self) -> _Snapshot:
        import ctypes

        import llama_cpp

        ctx = self._llm._ctx.ctx
        size = llama_cpp.llama_state_get_size(ctx)
        buffer = (ctypes.c_uint8 * size)()
        used = llama_cpp.llama_state_get_data(ctx, buffer, size)
        n_tokens = self._llm.n_tokens
        return _Snapshot(bytes(buffer)[:used], n_tokens, self._llm.input_ids[:n_tokens].copy())

    def _load(self, snapshot: _Snapshot) -> None:
        import ctypes

        import llama_cpp

        data = (ctypes.c_uint8 * len(snapshot.data)).from_buffer_copy(snapshot.data)
        if llama_cpp.llama_state_set_data(self._llm._ctx.ctx, data, len(snapshot.data)) != len(snapshot.data):
            raise RuntimeError("could not restore the model state")
        self._llm.n_tokens = snapshot.n_tokens
        self._llm.input_ids[: snapshot.n_tokens] = snapshot.input_ids
        self._llm._requires_eval = True


@dataclass(frozen=True, slots=True)
class _Snapshot:
    """llama.cpp state after a prompt prefix (about 30 MB for 700 tokens)."""

    data: bytes = field(repr=False)
    n_tokens: int
    input_ids: Any = field(repr=False)  # numpy array of the prefix tokens
