"""Debounce and cancel model suggestions while the user types.

    scheduler = SuggestionScheduler(autocompleter)
    suggestion = await scheduler.suggest(text, cursor, context)   # call on every keystroke

- Template and history suggestions return at once.
- The model is asked only after `delay` seconds (default 250 ms) without a newer request.
- A newer request, or `cancel()`, makes older ones stale: a waiting request never reaches
  the model, a running generation is stopped early, and a stale result is dropped (None).
- One generation at a time: llama.cpp runs one model in one worker thread.

How the editor calls this (in-process, or through a local server) is still to be agreed
with the editor side.
"""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor

from autocomplete.suggest import Autocompleter
from core.types import ReportContext, Suggestion

DEBOUNCE_SECONDS = 0.25


class SuggestionScheduler:
    def __init__(self, engine: Autocompleter, *, delay: float = DEBOUNCE_SECONDS):
        self.engine = engine
        self.delay = delay
        self._generation = 0
        self._lock = asyncio.Lock()
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="model")

    def cancel(self) -> None:
        """Make every pending or running request stale."""
        self._generation += 1

    async def suggest(self, text: str, cursor: int, context: ReportContext) -> Suggestion | None:
        self.cancel()
        mine = self._generation

        fast, wants_model = self.engine.suggest_fast(text, cursor, context)
        if fast is not None or not wants_model:
            return fast

        await asyncio.sleep(self.delay)
        if mine != self._generation:
            return None
        async with self._lock:
            if mine != self._generation:
                return None
            loop = asyncio.get_running_loop()
            result = await loop.run_in_executor(
                self._executor,
                self.engine.suggest_model,
                text,
                cursor,
                lambda: mine != self._generation,
            )
        return result if mine == self._generation else None

    def close(self) -> None:
        self.cancel()
        self._executor.shutdown(wait=False, cancel_futures=True)
