"""Layer 2: ask a small local instruct model whether Sonuç contradicts Bulgular.

One question per Sonuç sentence, with the whole Bulgular section as context. The
answer is cached per (Bulgular, sentence), so calling `check` again after a sentence
is finished only asks about that sentence. It is meant to run when a sentence is
finished or the report is finalized, never on every keystroke.

Like the rest of the linter it only flags; it never edits the report. A flag is kept
only when both quotes in the answer are found in the report. Nothing is logged; the
statistics hold counts and timings only.
"""

from __future__ import annotations

import time
from collections import OrderedDict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Protocol

from core.sections import parse_report
from core.sentences import is_sentence_complete
from core.types import Issue, ReportContext, SectionKind, Sentence
from linter.semantic.prompt import GRAMMAR, Answer, build_prompt, parse_answer, prompt_prefixes
from linter.semantic.quotes import find_quote

RULE_ID = "semantic_contradiction"
SEVERITY = "warning"  # a model's opinion, not a rule: never "error"
MESSAGE = "Bu ifade Bulgular bölümüyle çelişiyor olabilir (yapay zekâ kontrolü, lütfen doğrulayın)."
# A short synthetic question for the warm-up; only the instructions before it are kept.
_WARM_UP_FINDINGS = "Karaciğer boyutu normaldir."
_WARM_UP_SENTENCE = "Normal."


class ConstrainedModel(Protocol):
    def complete_constrained(
        self,
        prompt: str,
        *,
        grammar: str,
        max_tokens: int,
        should_stop: Callable[[], bool] | None = None,
        prefixes: Sequence[str] = (),
    ) -> str:
        """Continue `prompt` with text that matches the GBNF `grammar`.

        `prefixes`: leading parts of `prompt` that later prompts share (a speed hint).
        """
        ...


@dataclass
class Stats:
    calls: int = 0
    cache_hits: int = 0
    flagged: int = 0
    discarded: int = 0  # contradictions dropped because a quote was not in the report
    failed: int = 0  # sentences without a usable answer (model error or cut-off output)
    seconds: list[float] = field(default_factory=list)  # per model call
    warm_up_seconds: float | None = None


class SemanticChecker:
    def __init__(self, model: ConstrainedModel, *, max_tokens: int = 160, cache_size: int = 1024):
        self.model = model
        self.max_tokens = max_tokens
        self.cache_size = cache_size
        self.stats = Stats()
        self._cache: OrderedDict[tuple[str, str], Answer | None] = OrderedDict()

    def warm_up(self, should_stop: Callable[[], bool] | None = None) -> None:
        """Read the instructions now, so the first check does not wait for them.

        Every prompt starts with the same instructions and examples, which take most of
        the first check (about 20 s on a laptop CPU). The model keeps its state after
        reading them, so later checks skip them. Call this once after loading, in the
        background, on the same worker that runs the checks: the model is not
        thread-safe. It never raises; if it fails, the first check simply takes longer.
        """
        started = time.perf_counter()
        try:
            self.model.complete_constrained(
                build_prompt(_WARM_UP_FINDINGS, _WARM_UP_SENTENCE),
                grammar=GRAMMAR,
                max_tokens=1,
                should_stop=should_stop,
                prefixes=prompt_prefixes(_WARM_UP_FINDINGS)[:1],  # the instructions only
            )
        except Exception:  # never log the text
            pass
        finally:
            self.stats.warm_up_seconds = time.perf_counter() - started

    def check(
        self,
        report: str,
        context: ReportContext,
        *,
        final: bool = False,
        should_stop: Callable[[], bool] | None = None,
    ) -> list[Issue]:
        """Flags for Sonuç sentences that contradict Bulgular.

        Unfinished sentences are skipped unless `final` is True. If `should_stop`
        returns True the check is abandoned and returns no flags.
        """
        parsed = parse_report(report)
        bulgular = parsed.section(SectionKind.BULGULAR)
        if bulgular is None or bulgular.body.start == bulgular.body.end:
            return []
        findings = report[bulgular.body.start : bulgular.body.end]

        issues: list[Issue] = []
        for section in parsed.sections_of(SectionKind.SONUC):
            for sentence in section.sentences:
                if not final and not _finished(report, sentence):
                    continue
                if should_stop is not None and should_stop():
                    return []
                answer = self._answer(findings, sentence.text, should_stop)
                if should_stop is not None and should_stop():
                    return []
                if answer is None:
                    self.stats.failed += 1
                    continue
                if not answer.contradiction:
                    continue
                source = find_quote(report, bulgular.body.start, bulgular.body.end, answer.findings_quote)
                target = find_quote(report, sentence.start, sentence.end, answer.conclusion_quote)
                if source is None or target is None:
                    self.stats.discarded += 1
                    continue
                self.stats.flagged += 1
                issues.append(Issue(target.start, target.end, MESSAGE, SEVERITY, RULE_ID))
        return issues

    def _answer(
        self, findings: str, sentence: str, should_stop: Callable[[], bool] | None
    ) -> Answer | None:
        key = (findings, sentence)
        if key in self._cache:
            self._cache.move_to_end(key)
            self.stats.cache_hits += 1
            return self._cache[key]

        self.stats.calls += 1
        started = time.perf_counter()
        try:
            raw = self.model.complete_constrained(
                build_prompt(findings, sentence),
                grammar=GRAMMAR,
                max_tokens=self.max_tokens,
                should_stop=should_stop,
                prefixes=prompt_prefixes(findings),
            )
        except Exception:  # a broken model must not break the editor; never log the text
            return None
        finally:
            self.stats.seconds.append(time.perf_counter() - started)
        if should_stop is not None and should_stop():
            return None  # cut short: do not cache

        answer = parse_answer(raw)
        self._cache[key] = answer
        if len(self._cache) > self.cache_size:
            self._cache.popitem(last=False)
        return answer


def _finished(report: str, sentence: Sentence) -> bool:
    """A sentence is finished when it ends with a full stop or its line has ended."""
    return is_sentence_complete(sentence.text) or "\n" in report[sentence.end :]
