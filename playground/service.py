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
from core.usage import UsageCounter
from eval.generate import generate_reports
from linter import Linter
from linter.semantic import DEFAULT_MODEL as SEMANTIC_MODEL
from linter.semantic import SemanticChecker, load_checker
from playground.samples import SAMPLES

COMPLETION_MODEL = "qwen3.5-2b-base"
HISTORY_REPORTS = 60  # synthetic reports that stand in for past reports
EXAMPLE_REPORTS = 3
USAGE_FILE = Path(__file__).resolve().parent.parent / "data" / "usage.json"  # gitignored


def _load_usage(path: Path | None) -> UsageCounter:
    """Counts saved earlier. A damaged file is kept aside as .bad, never overwritten."""
    if path is None or not path.is_file():
        return UsageCounter()
    try:
        return UsageCounter.from_json(path.read_text(encoding="utf-8"))
    except ValueError:
        path.replace(path.with_suffix(".bad"))
        return UsageCounter()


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
        usage_file: Path | None = None,
    ):
        """rules_only: no AI at all, for testing Layer 1 and the sentence list.

        usage_file: where to keep the usage counts (numbers only); None keeps none.
        """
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
        self._closed = False
        self._usage_file = usage_file
        self._usage = _load_usage(usage_file)
        self._session = self._usage.start_report()
        self._session_used = False  # the current report has had text
        self._usage_lock = threading.Lock()

        self._engine =Autocompleter(templates=load_templates(), history=_synthetic_history())
        self._scheduler = SuggestionScheduler(self._engine)
        self._loop = asyncio.new_event_loop()  # the scheduler is async, the server is threaded
        self._thread = threading.Thread(target=self._loop.run_forever, name="scheduler", daemon=True)
        self._thread.start()

    def preload_semantic(self) -> threading.Thread:
        """Load the Layer 2 model and read its instructions in the background.

        The first check then takes seconds instead of half a minute. A check asked for
        meanwhile waits for it to finish. Failures are left for that check to report.
        """
        thread = threading.Thread(target=self._preload_semantic, name="layer2-warm-up", daemon=True)
        thread.start()
        return thread

    def _preload_semantic(self) -> None:
        with self._checker_lock:
            if self._closed:
                return
            try:
                if self._checker is None:
                    self._checker = self._load_semantic()
            except Exception:  # missing model or package: the first check says so
                return
            self._checker.warm_up(should_stop=lambda: self._closed)

    def close(self) -> None:
        self._closed = True
        self._save_usage()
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
            "usage": self._usage_file is not None,
        }

    def suggest(self, text: str, cursor: int, context: ReportContext) -> dict[str, Any]:
        position = utf16_to_codepoint(text, cursor)
        call = self._scheduler.suggest(text, position, context)
        suggestion = asyncio.run_coroutine_threadsafe(call, self._loop).result()
        if suggestion is None:
            return {"suggestion": None}
        with self._usage_lock:
            self._usage.suggestion_shown(suggestion.source, self._engine.mode)
        return {"suggestion": {"text": suggestion.text, "source": suggestion.source}}

    def accepted(self, source: str) -> dict[str, Any]:
        """The user took a suggestion from `source` (ValueError for an unknown source)."""
        with self._usage_lock:
            self._usage.suggestion_accepted(source, self._engine.mode)
        return {}

    def finish_report(self, text: str, context: ReportContext) -> dict[str, Any]:
        """The report is done (another one is loaded, or the page closes): count its warnings."""
        issues = self._linter.lint(text, context)
        with self._usage_lock:
            if self._session_used:
                self._session.finish(text, issues)
                self._session = self._usage.start_report()
                self._session_used = False
        self._save_usage()
        return {}

    def usage(self) -> UsageCounter:
        return self._usage

    def _track(self, text: str, issues: list[Issue], layer: str) -> None:
        with self._usage_lock:
            self._session.update(text, issues, layer=layer)
            self._session_used |= bool(text.strip())

    def _save_usage(self) -> None:
        if self._usage_file is None:
            return
        with self._usage_lock:
            content = self._usage.to_json()
        self._usage_file.parent.mkdir(parents=True, exist_ok=True)
        partial = self._usage_file.with_suffix(".tmp")
        partial.write_text(content, encoding="utf-8")
        partial.replace(self._usage_file)  # never leave a half-written file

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
        issues = self._linter.lint(text, context)
        self._track(text, issues, "rules")
        return {"issues": _issues(text, issues)}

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
            if mine == self._check_id:
                self._track(text, found, "ai")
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
