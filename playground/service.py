"""What the playground page can ask for, independent of HTTP.

Offsets in and out are UTF-16 units, as JavaScript counts them; they are converted to
code points for `suggest` and `lint`. Models load on first use and are optional.
"""

from __future__ import annotations

import asyncio
import importlib.util
import threading
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any

from autocomplete import Autocompleter, HistoryIndex, ModelCompleter, load_model, load_templates
from autocomplete.suggest import MODES
from autocomplete.model import DEFAULT_MODELS_DIR, CompletionModel, ModelUnavailable, load_registry
from autocomplete.scheduler import SuggestionScheduler
from core.offsets import codepoint_to_utf16, utf16_to_codepoint
from core.types import Issue, ReportContext
from eval.generate import generate_reports
from linter import Linter
from linter.semantic import DEFAULT_MODEL as SEMANTIC_MODEL
from linter.semantic import SemanticChecker, load_checker
from playground.samples import SAMPLES

COMPLETION_MODEL = "qwen3.5-2b-base"
HISTORY_REPORTS = 60  # synthetic reports that stand in for past reports
EXAMPLE_REPORTS = 3


def _installed(model_id: str) -> bool:
    file = DEFAULT_MODELS_DIR / load_registry()[model_id].file
    return file.is_file() and importlib.util.find_spec("llama_cpp") is not None


def _no_models() -> Any:
    raise ModelUnavailable("the playground runs without AI (--rules-only)")


def _example_reports() -> list[str]:
    """Synthetic reports whose style the model imitates, standing in for past reports."""
    folder = Path(__file__).resolve().parent.parent / "eval" / "heldout"
    return [path.read_text(encoding="utf-8") for path in sorted(folder.glob("*.txt"))[:EXAMPLE_REPORTS]]


def _synthetic_history() -> HistoryIndex:
    history = HistoryIndex()
    for report in generate_reports(HISTORY_REPORTS):
        history.add_report(report.text, ReportContext(modality="BT"))
    return history


class Playground:
    def __init__(
        self,
        *,
        linter: Linter | None = None,
        load_completion: Callable[[], CompletionModel] = lambda: load_model(COMPLETION_MODEL),
        load_semantic: Callable[[], SemanticChecker] = load_checker,
        rules_only: bool = False,
    ):
        """rules_only: no AI at all, for testing Layer 1 and the sentence list."""
        if rules_only:
            load_completion = load_semantic = _no_models
        self.rules_only = rules_only
        self._linter = linter or Linter()
        self._load_completion = load_completion
        self._load_semantic = load_semantic
        self._completer: ModelCompleter | None = None
        self._completer_lock = threading.Lock()
        self._checker: SemanticChecker | None = None
        self._checker_lock = threading.Lock()  # one check at a time
        self._check_id = 0

        self._engine = Autocompleter(templates=load_templates(), history=_synthetic_history())
        self._scheduler = SuggestionScheduler(self._engine)
        self._loop = asyncio.new_event_loop()  # the scheduler is async, the server is threaded
        self._thread = threading.Thread(target=self._loop.run_forever, name="scheduler", daemon=True)
        self._thread.start()

    def close(self) -> None:
        self.cancel_semantic()
        self._scheduler.close()
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=2)

    def setup(self) -> dict[str, Any]:
        return {
            "samples": [asdict(s) for s in SAMPLES],
            "rules_only": self.rules_only,
            "mode": self._engine.mode,
            "model": {
                "installed": not self.rules_only and _installed(COMPLETION_MODEL),
                "enabled": self._engine.model is not None,
            },
            "semantic": {"installed": not self.rules_only and _installed(SEMANTIC_MODEL)},
        }

    def suggest(self, text: str, cursor: int, context: ReportContext) -> dict[str, Any]:
        position = utf16_to_codepoint(text, cursor)
        call = self._scheduler.suggest(text, position, context)
        suggestion = asyncio.run_coroutine_threadsafe(call, self._loop).result()
        if suggestion is None:
            return {"suggestion": None}
        return {"suggestion": {"text": suggestion.text, "source": suggestion.source}}

    def set_mode(self, mode: str) -> dict[str, Any]:
        """Suggest one word ("word", for typists) or the rest of the sentence ("sentence")."""
        if mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}")
        self._engine.mode = mode
        self._loop.call_soon_threadsafe(self._scheduler.cancel)
        return {"mode": mode}

    def set_model(self, enabled: bool) -> dict[str, Any]:
        """Turn model suggestions on (loading the model the first time) or off."""
        with self._completer_lock:
            if enabled and self._completer is None:
                completer = ModelCompleter(self._load_completion(), examples=_example_reports())
                completer.warm_up()
                self._completer = completer
            self._engine.model = self._completer if enabled else None
        self._loop.call_soon_threadsafe(self._scheduler.cancel)
        return {"enabled": enabled}

    def lint(self, text: str, context: ReportContext) -> dict[str, Any]:
        return {"issues": _issues(text, self._linter.lint(text, context))}

    def semantic(self, text: str, context: ReportContext) -> dict[str, Any]:
        """Layer 2 on the whole report. A newer check, or `cancel_semantic`, stops it.

        `checked` counts Sonuç sentences; `failed` those the model gave no usable answer for.
        """
        self._check_id += 1
        mine = self._check_id
        with self._checker_lock:
            if self._checker is None:
                self._checker = self._load_semantic()
            stats = self._checker.stats
            checked, failed = stats.calls + stats.cache_hits, stats.failed
            found = self._checker.check(text, context, final=True, should_stop=lambda: mine != self._check_id)
            return {
                "issues": _issues(text, found),
                "checked": stats.calls + stats.cache_hits - checked,
                "failed": stats.failed - failed,
                "cancelled": mine != self._check_id,
            }

    def cancel_semantic(self) -> dict[str, Any]:
        self._check_id += 1
        return {}


def _issues(text: str, issues: list[Issue]) -> list[dict[str, Any]]:
    return [
        {
            **asdict(issue),
            "start": codepoint_to_utf16(text, issue.start),
            "end": codepoint_to_utf16(text, issue.end),
        }
        for issue in issues
    ]
