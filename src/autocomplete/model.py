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
    ) -> str:
        """Continue `prompt`; return only the new text.

        `should_stop` is polled during generation; when it returns True the model stops
        early (the result is then discarded by the caller).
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

    MAX_SNAPSHOTS = 4  # prompt prefix states kept in memory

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
    ) -> str:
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
                self._restore_longest_prefix(tokens, prefixes)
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

    def _restore_longest_prefix(self, tokens: list[int], prefixes: Sequence[str]) -> None:
        """Load the state after the longest prefix of `tokens`, computing missing ones."""
        snapshots = self._snapshots
        assert snapshots is not None
        loaded: tuple[int, ...] | None = None
        for prefix in sorted(prefixes, key=len):
            key = tuple(self._tokenize(prefix))
            if not 0 < len(key) < len(tokens) or tuple(tokens[: len(key)]) != key:
                continue  # not a token prefix of this prompt
            if key not in snapshots:
                if loaded is None:
                    self._llm.reset()
                    done = 0
                else:
                    self._load(snapshots[loaded])
                    done = len(loaded)
                self._llm.eval(list(key[done:]))
                snapshots[key] = self._save()
                while len(snapshots) > self.MAX_SNAPSHOTS:
                    snapshots.popitem(last=False)
            snapshots.move_to_end(key)
            loaded = key
        if loaded is not None:
            self._load(snapshots[loaded])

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
