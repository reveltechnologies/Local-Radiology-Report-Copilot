"""Tests for debouncing and cancelling model suggestions."""

import asyncio
import threading
import time

from autocomplete.history import HistoryIndex
from autocomplete.model_fallback import ModelCompleter
from autocomplete.scheduler import SuggestionScheduler
from autocomplete.suggest import Autocompleter
from core.types import ReportContext

CTX = ReportContext(modality="BT", body_part="abdomen")
DELAY = 0.05


class SlowModel:
    """Fake model that takes `seconds` and stops early when asked to."""

    def __init__(self, output: str = " boyuttadır.", seconds: float = 0.0):
        self.output = output
        self.seconds = seconds
        self.calls = 0
        self.cancelled = 0

    def complete(self, prompt, *, max_tokens, stop, should_stop=None, **kwargs):
        self.calls += 1
        deadline = time.monotonic() + self.seconds
        while time.monotonic() < deadline:
            if should_stop is not None and should_stop():
                self.cancelled += 1
                return ""
            time.sleep(0.005)
        return self.output


def scheduler(model: SlowModel, history: HistoryIndex | None = None) -> SuggestionScheduler:
    engine = Autocompleter(mode="sentence", history=history, model=ModelCompleter(model))
    return SuggestionScheduler(engine, delay=DELAY)


def test_fast_suggestions_do_not_wait() -> None:
    history = HistoryIndex(min_count=1)
    history.add_sentence("Safra kesesi doğal görünümdedir.", CTX)
    model = SlowModel()
    s = scheduler(model, history)

    async def run():
        start = time.monotonic()
        result = await s.suggest("Safra kesesi doğal ", 19, CTX)
        return result, time.monotonic() - start

    result, elapsed = asyncio.run(run())
    assert (result.source, result.text) == ("history", "görünümdedir.")
    assert elapsed < DELAY
    assert model.calls == 0


def test_model_suggestion_after_the_delay() -> None:
    model = SlowModel()

    async def run():
        start = time.monotonic()
        result = await scheduler(model).suggest("Pankreas doğal ", 15, CTX)
        return result, time.monotonic() - start

    result, elapsed = asyncio.run(run())
    assert (result.source, result.text) == ("model", "boyuttadır.")
    assert elapsed >= DELAY * 0.7  # Windows timers have ~15 ms resolution


def test_a_newer_keystroke_cancels_the_waiting_request() -> None:
    model = SlowModel()
    s = scheduler(model)

    async def run():
        first = asyncio.create_task(s.suggest("Pankreas doğal", 14, CTX))
        await asyncio.sleep(DELAY / 5)
        second = asyncio.create_task(s.suggest("Pankreas doğal ", 15, CTX))
        return await first, await second

    first, second = asyncio.run(run())
    assert first is None
    assert second is not None and second.text == "boyuttadır."
    assert model.calls == 1  # the stale request never reached the model


def test_a_newer_keystroke_stops_a_running_generation() -> None:
    model = SlowModel(seconds=1.0)
    s = scheduler(model)

    async def run():
        first = asyncio.create_task(s.suggest("Pankreas doğal ", 15, CTX))
        await asyncio.sleep(DELAY * 2)  # the model is now generating
        s.cancel()  # e.g. the editor reports a keystroke
        return await first

    start = time.monotonic()
    assert asyncio.run(run()) is None
    assert model.cancelled == 1
    assert time.monotonic() - start < 0.5  # did not wait for the full second


def test_only_one_generation_at_a_time() -> None:
    active = 0
    peak = 0
    lock = threading.Lock()

    class Counting(SlowModel):
        def complete(self, prompt, **kwargs):
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
            try:
                return super().complete(prompt, **kwargs)
            finally:
                with lock:
                    active -= 1

    model = Counting(seconds=0.05)
    s = scheduler(model)

    async def run():
        # A second request arrives while the first is generating.
        a = asyncio.create_task(s.suggest("Pankreas doğal ", 15, CTX))
        await asyncio.sleep(DELAY + 0.01)
        b = asyncio.create_task(s.suggest("Pankreas doğal ", 15, CTX))
        return await a, await b

    asyncio.run(run())
    assert peak == 1


def test_finished_sentence_never_waits_for_the_model() -> None:
    model = SlowModel()
    result = asyncio.run(scheduler(model).suggest("Dalak normal. ", 14, CTX))
    assert result is None
    assert model.calls == 0
