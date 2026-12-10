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
You check one sentence from the conclusion (Sonuç) of a Turkish radiology report against \
the findings (Bulgular).

Answer true (a contradiction) when the sentence:
- says something exists that the findings say is absent (izlenmedi, saptanmadı, yoktur), \
also in other words or as a medical term ("taş izlenmedi" against "kolelitiazis");
- says something is absent, normal or intact that the findings report as present or abnormal;
- gives a finding to an organ or structure that the findings call normal or intact;
- puts a finding on the other side (sağ / sol / bilateral) than the findings do;
- changes a detail: another lobe or part, another degree (kısmi / tam kat), another kind \
(kist / solid kitle).

Answer false when the sentence:
- summarizes the findings, leaves details out, or names them with a medical term or diagnosis;
- repeats a negative finding;
- says something cannot be excluded (dışlanamaz, ekarte edilemez);
- recommends a follow-up or another test.

Compare organ by organ and side by side: a finding that is absent in one organ or on one \
side does not contradict the same finding stated for another organ or side.

If it contradicts, copy one phrase from the findings and one from the sentence, exactly as \
written. Answer only with JSON."""

_NO = '{"contradiction": false}'


def _yes(findings_quote: str, conclusion_quote: str) -> str:
    return json.dumps(
        {"contradiction": True, "findings_quote": findings_quote, "conclusion_quote": conclusion_quote},
        ensure_ascii=False,
    )


# Synthetic examples. Their organs (thyroid, colon, pericardium, breast, axilla, stomach,
# oesophagus, aorta) are kept out of the evaluation cases in eval/layer2_cases.toml.
_NECK = (
    "Tiroid sağ lobda 9 mm hipoekoik nodül izlendi. Kolon duvarında kalınlaşma saptanmadı. "
    "Perikardiyal efüzyon yoktur."
)
_BREAST = (
    "Sol memede saat 3 hizasında 12 mm düzgün sınırlı solid lezyon izlendi. Sağ meme normaldir. "
    "Aksiller bölgelerde lenf nodu izlenmedi."
)
_UPPER = (
    "Mide duvar kalınlığı normaldir. Özofagusta dilatasyon izlenmedi. "
    "Abdominal aort çapı 45 mm ölçüldü, anevrizmatik genişleme mevcuttur."
)
EXAMPLES: tuple[tuple[str, str, str], ...] = (
    (_NECK, "Tiroid sol lob nodülü.", _yes("Tiroid sağ lobda 9 mm hipoekoik nodül", "Tiroid sol lob nodülü")),
    (_NECK, "Kolon duvar kalınlaşması mevcuttur.",
     _yes("Kolon duvarında kalınlaşma saptanmadı", "Kolon duvar kalınlaşması mevcuttur")),
    (_NECK, "Tiroid sağ lob nodülü, ultrasonografi ile takip önerilir.", _NO),
    (_NECK, "Perikardiyal efüzyon izlenmedi.", _NO),
    (_BREAST, "Meme dokusu normaldir.", _yes("Sol memede saat 3 hizasında 12 mm düzgün sınırlı solid lezyon", "Meme dokusu normaldir")),
    (_BREAST, "Aksiller lenfadenopati.", _yes("Aksiller bölgelerde lenf nodu izlenmedi", "Aksiller lenfadenopati")),
    (_BREAST, "Sol memede solid lezyon, malignite dışlanamaz.", _NO),
    (_BREAST, "Sağ memede kitle.", _yes("Sağ meme normaldir", "Sağ memede kitle")),
    (_UPPER, "Abdominal aort anevrizması.", _NO),
    (_UPPER, "Aort çapı normaldir.", _yes("anevrizmatik genişleme mevcuttur", "Aort çapı normaldir")),
    (_UPPER, "Mide duvar kalınlaşması.", _yes("Mide duvar kalınlığı normaldir", "Mide duvar kalınlaşması")),
    (_UPPER, "Özofagus normal genişliktedir.", _NO),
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
