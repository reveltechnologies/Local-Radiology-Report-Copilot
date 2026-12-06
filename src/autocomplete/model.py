"""Local language models for the autocomplete fallback.

- `CompletionModel`: the interface the fallback needs (plain text continuation).
- `LlamaCppModel`: runs a 4-bit GGUF model with llama-cpp-python, on the CPU, offline.
  llama-cpp-python is optional and imported only when a model is loaded.
- `models.toml`: the candidate models, with their license status.

Everything runs locally. Weights are loaded from a file path only; nothing is
downloaded at runtime. llama.cpp logging is turned off so that it cannot echo report text.
"""

from __future__ import annotations

import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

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
        criteria = None
        if should_stop is not None:
            criteria = self._stopping([lambda input_ids, logits: should_stop()])
        result = self._llm.create_completion(
            prompt,
            max_tokens=max_tokens,
            stop=list(stop),
            temperature=0.0,
            echo=False,
            stopping_criteria=criteria,
        )
        return result["choices"][0]["text"]
