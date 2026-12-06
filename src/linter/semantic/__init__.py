"""Layer 2 semantic check: does a Sonuç sentence contradict Bulgular? (phase 6)

Off by default. Enable it with `linter.configure_semantic(load_checker())`, then call
`linter.semantic_check(report, context)` when a sentence is finished or the report is
finalized, never on every keystroke.
"""

from __future__ import annotations

from linter.semantic.checker import (
    MESSAGE,
    RULE_ID,
    ConstrainedModel,
    SemanticChecker,
    Stats,
)
from linter.semantic.prompt import GRAMMAR, Answer, build_prompt, parse_answer, prompt_prefixes
from linter.semantic.quotes import find_quote

DEFAULT_MODEL = "qwen3.5-2b"

__all__ = [
    "DEFAULT_MODEL",
    "GRAMMAR",
    "MESSAGE",
    "RULE_ID",
    "Answer",
    "ConstrainedModel",
    "SemanticChecker",
    "Stats",
    "build_prompt",
    "find_quote",
    "load_checker",
    "parse_answer",
    "prompt_prefixes",
]


def load_checker(
    model_id: str = DEFAULT_MODEL, *, n_threads: int | None = None, n_ctx: int = 4096
) -> SemanticChecker:
    """Load a local model from the registry in autocomplete/models.toml."""
    from autocomplete.model import load_model

    return SemanticChecker(load_model(model_id, n_ctx=n_ctx, n_threads=n_threads))
