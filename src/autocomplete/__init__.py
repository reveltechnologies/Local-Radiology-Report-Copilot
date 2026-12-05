"""Tab autocompletion with ghost text.

The editor calls `suggest(text, cursor, context)`. Call `configure()` once at startup
with an `Autocompleter` that holds the templates and the history index; until then a
default with the bundled templates and no history is used.
"""

from __future__ import annotations

from autocomplete.history import HistoryIndex
from autocomplete.model import ModelUnavailable, load_model
from autocomplete.model_fallback import ModelCompleter
from autocomplete.suggest import Autocompleter
from autocomplete.templates import load_templates
from core.types import ReportContext, Suggestion

__all__ = [
    "Autocompleter",
    "HistoryIndex",
    "ModelCompleter",
    "ModelUnavailable",
    "configure",
    "load_model",
    "load_templates",
    "suggest",
]

_engine: Autocompleter | None = None


def configure(engine: Autocompleter | None) -> Autocompleter | None:
    """Set the engine used by `suggest`. Returns the previous one. None restores the default."""
    global _engine
    previous, _engine = _engine, engine
    return previous


def suggest(text: str, cursor: int, context: ReportContext) -> Suggestion | None:
    global _engine
    if _engine is None:
        _engine = Autocompleter(templates=load_templates())
    return _engine.suggest(text, cursor, context)
