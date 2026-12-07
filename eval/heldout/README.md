# Held-out synthetic reports

Invented reports for measuring the autocomplete model. They share no sentence with the
generator (`eval/generate.py`), the templates or the test fixtures, so a good score
cannot come from copying those. Not clinically reviewed. Do not tune on them.

    python -m eval.model_compare --model qwen3.5-2b-base --texts eval/heldout --examples 3
