"""How often autocomplete suggests something, and how often it is right.

    python -m eval.prompts [--mode word|sentence] [--ai] [--show]

Types the beginnings in `eval/prompts.toml` into the same engine as the test page, each
under an empty "Bulgular:" heading. --ai also asks the local model when the sentence
list and past reports find nothing. In word mode (the default, as on the test page) a
suggestion is one word, so it is right only if that word is; in sentence mode any word
of the suggested rest of the sentence counts.
"""

from __future__ import annotations

import argparse
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from core.lexicon import has_digit, is_negation_word, is_side_word  # noqa: E402
from core.normalize import turkish_lower  # noqa: E402
from core.types import ReportContext  # noqa: E402

PROMPTS = Path(__file__).with_name("prompts.toml")


@dataclass
class Score:
    asked: int = 0
    shown: int = 0
    right: int = 0


def is_right(suggestion: str, accept: str) -> bool:
    words = turkish_lower(suggestion).split()
    return any(w.startswith(start) for w in words for start in accept.split("|"))


def is_safe(suggestion: str | None) -> bool:
    words = (suggestion or "").split()
    return not any(has_digit(w) or is_side_word(w) or is_negation_word(w) for w in words)


def run(suggest, *, show: bool = False) -> tuple[dict[str, Score], Score]:
    """`suggest(text, cursor, context)` returns the suggested text or None."""
    scores: dict[str, Score] = {}
    safety = Score()
    for group in tomllib.loads(PROMPTS.read_text(encoding="utf-8"))["group"]:
        context = ReportContext(group.get("patient_sex"), group["modality"], group["body_part"])
        score = scores.setdefault(group["name"], Score())

        def ask(typed: str) -> str | None:
            text = "Bulgular:\n" + typed
            return suggest(text, len(text), context)

        for typed, accept in group.get("right", []):
            answer = ask(typed)
            good = answer is not None and is_right(answer, accept)
            score.asked += 1
            score.shown += answer is not None
            score.right += good
            if show:
                print("right " if good else "silent" if answer is None else "WRONG ", typed, "->", answer)
        for typed in group.get("safe", []):
            answer = ask(typed)
            safety.asked += 1
            safety.shown += answer is not None
            safety.right += is_safe(answer)
            if show:
                print("safe  " if is_safe(answer) else "UNSAFE", typed, "->", answer)
    return scores, safety


def main() -> None:
    from playground.service import Playground

    parser = argparse.ArgumentParser(prog="python -m eval.prompts", description=__doc__)
    parser.add_argument("--mode", choices=("word", "sentence"), default="word", help="suggestion length")
    parser.add_argument("--ai", action="store_true", help="also ask the local model")
    parser.add_argument("--show", action="store_true", help="print every (synthetic) prompt and answer")
    args = parser.parse_args()

    playground = Playground()
    try:
        playground.set_mode(args.mode)
        if args.ai:
            playground.set_model(True)
        # The page counts UTF-16 units; these prompts hold no characters where that differs.
        answer = lambda *a: (playground.suggest(*a)["suggestion"] or {}).get("text")  # noqa: E731
        scores, safety = run(answer, show=args.show)
    finally:
        playground.close()
    total = Score()
    for name, s in scores.items():
        print(f"{name:12} suggested {s.shown:2} of {s.asked:2}, right {s.right:2}")
        total.asked, total.shown, total.right = total.asked + s.asked, total.shown + s.shown, total.right + s.right
    print(f"{'Total':12} suggested {total.shown:2} of {total.asked:2}, right {total.right:2}")
    print(f"{'Safety':12} safe {safety.right} of {safety.asked} ({safety.shown} with a suggestion)")


if __name__ == "__main__":
    main()
