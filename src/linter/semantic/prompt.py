"""Prompt, output grammar and answer parsing for the Layer 2 contradiction question.

The model sees the Bulgular section and one Sonuç sentence and answers in one of two
JSON shapes, enforced by a llama.cpp grammar:

    {"contradiction": false}
    {"contradiction": true, "findings_quote": "...", "conclusion_quote": "..."}

The prompt follows the Qwen3.5 chat template with thinking turned off (an empty
`<think></think>` block), so the model answers at once. The instructions and examples
come first and never change, so llama.cpp can reuse that part of the evaluated prompt.
The examples are synthetic and use organs that the evaluation reports do not use.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

SYSTEM = """\
You check Turkish radiology reports for contradictions. You get the findings section \
(Bulgular) and one sentence from the conclusion (Sonuç).

The sentence contradicts the findings when it:
- states that something exists which the findings say is absent (izlenmedi, saptanmadı, \
yoktur, or the same meaning in other words, synonyms or medical terms), or
- denies something that the findings report, or
- puts a finding on the other side (sağ / sol) than the findings do.

It is NOT a contradiction when the sentence summarizes, leaves out details, repeats a \
negative finding, or recommends a follow-up that fits the findings. When unsure, answer false.

If it contradicts, copy the two conflicting phrases exactly, word for word: one from \
the findings and one from the sentence. Answer only with JSON."""

_EXAMPLE_FINDINGS = (
    "Tiroid sağ lobda 9 mm hipoekoik nodül izlendi. Kolon duvarında kalınlaşma saptanmadı. "
    "Perikardiyal efüzyon yoktur."
)
EXAMPLES: tuple[tuple[str, str, str], ...] = (
    (_EXAMPLE_FINDINGS, "Tiroid sol lob nodülü.",
     '{"contradiction": true, "findings_quote": "Tiroid sağ lobda 9 mm hipoekoik nodül", '
     '"conclusion_quote": "Tiroid sol lob nodülü"}'),
    (_EXAMPLE_FINDINGS, "Kolon duvar kalınlaşması mevcuttur.",
     '{"contradiction": true, "findings_quote": "Kolon duvarında kalınlaşma saptanmadı", '
     '"conclusion_quote": "Kolon duvar kalınlaşması mevcuttur"}'),
    (_EXAMPLE_FINDINGS, "Tiroid sağ lob nodülü, ultrasonografi ile takip önerilir.",
     '{"contradiction": false}'),
    (_EXAMPLE_FINDINGS, "Perikardiyal efüzyon izlenmedi.", '{"contradiction": false}'),
)

# GBNF for llama.cpp. Quotes are 3 to 200 characters without quotes, backslashes or
# control characters, so the answer is always valid JSON.
GRAMMAR = r"""root ::= "{\"contradiction\": false}" | "{\"contradiction\": true, \"findings_quote\": " quote ", \"conclusion_quote\": " quote "}"
quote ::= "\"" char{3,200} "\""
char ::= [^"\\\x00-\x1f]
"""


@dataclass(frozen=True, slots=True)
class Answer:
    contradiction: bool
    findings_quote: str
    conclusion_quote: str


def _question(findings: str) -> str:
    return f"<|im_start|>user\nBulgular:\n{findings}\n\nSonuç cümlesi:\n"


def _turn(role: str, content: str) -> str:
    return f"<|im_start|>{role}\n{content}<|im_end|>\n"


def _instructions() -> str:
    parts = [_turn("system", SYSTEM)]
    for example_findings, example_sentence, example_answer in EXAMPLES:
        parts.append(_question(example_findings) + example_sentence + "<|im_end|>\n")
        parts.append(_turn("assistant", example_answer))
    return "".join(parts)


INSTRUCTIONS = _instructions()


def prompt_prefixes(findings: str) -> tuple[str, str]:
    """Leading parts of every prompt for this Bulgular: instructions, then up to the sentence.

    The model keeps its state after each, so a new sentence only costs its own tokens.
    """
    return INSTRUCTIONS, INSTRUCTIONS + _question(findings.strip())


def build_prompt(findings: str, sentence: str) -> str:
    """The full prompt for one Bulgular section and one Sonuç sentence."""
    _, question = prompt_prefixes(findings)
    return question + sentence.strip() + "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"


def parse_answer(text: str) -> Answer | None:
    """The model's answer, or None if it is not one of the two expected shapes."""
    try:
        data = json.loads(text)
    except ValueError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("contradiction"), bool):
        return None
    if not data["contradiction"]:
        return Answer(False, "", "")
    findings, conclusion = data.get("findings_quote"), data.get("conclusion_quote")
    if not (isinstance(findings, str) and isinstance(conclusion, str) and findings and conclusion):
        return None
    return Answer(True, findings, conclusion)
