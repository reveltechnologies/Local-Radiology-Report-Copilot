# Local Radiology Report Copilot: source

Offline writing assistance for **Turkish** radiology reports:

1. **Tab autocompletion** that shows ghost text from report templates and from
   previously written sentences, with an optional small local language model as a fallback.
2. **A two-layer error linter**: fast rule checks (laterality, sex vs. anatomy, measurement
   units and ranges, negation) and an optional semantic check that compares Bulgular with Sonuç.

Everything runs on the local machine: no cloud APIs, no telemetry, no network calls.
The linter only flags problems; it never changes the report. Autocomplete never fills in
measurements, sides (sağ/sol) or negations from past reports.

> This is a writing aid, not a diagnostic tool. A radiologist remains responsible for every report.
> Medical limits used by the rules are unverified until a radiologist reviews them.

## Status

| Phase | Scope | State |
| --- | --- | --- |
| 1 | Core: normalizer, section and sentence splitter, shared types | Done |
| 2 | History and template autocomplete | Done |
| 3 | Layer 1 linter rules | Planned |
| 4 | Evaluation with injected errors | Planned |
| 5 | Model completion (llama.cpp, CPU) | Planned |
| 6 | Layer 2 semantic check | Planned |

The editor is maintained separately by a teammate and calls this code through:

```python
suggest(text: str, cursor: int, context: ReportContext) -> Suggestion | None
lint(report: str, context: ReportContext) -> list[Issue]
```

Offsets are character (code point) positions in the original, un-normalized report text.
`core.offsets` converts them to and from JavaScript UTF-16 offsets.

## Packages

```
core/          normalizer, section and sentence splitter, shared types
autocomplete/  phrase index, templates, model fallback   (phase 2; model in phase 5)
linter/        rules/, semantic/                          (phase 3, 6)
```

### `core`

- `normalize(text)`: NFC, typography cleanup (curly apostrophes, dashes, non-breaking
  spaces, soft hyphens) and Turkish lowercasing (`I` to `ı`, `İ` to `i`). The result maps
  spans back with `to_original(start, end)` and maps a cursor in with `from_original(offset)`.
- `ascii_fold(text)`: `ı` to `i`, `ç` to `c`, and so on, one character for one, for text typed
  on a non-Turkish keyboard.
- `parse_report(text)`: sections Klinik Bilgi, Teknik, Bulgular, Sonuç / İzlenim. A heading
  counts at the start of a line when it is followed by a colon or stands alone on its line.
  Text before the first heading, or a report without headings, gets `kind=None`.
- `split_sentences(text, start, end)`: splits at `. ! ? …` plus whitespace and at line
  breaks. It keeps decimals (`2,5 cm`), abbreviations (`Dr.`, `yak.`) and ordinals
  (`3. lomber`) intact and drops list markers (`1.`, `-`, `•`).

- `lexicon`: shared word tests `is_side_word`, `is_negation_word` and `has_digit`. They
  match whole words only (`sol` is not `solid`) and are reused by the linter.

Types that carry report text keep it out of `repr()`, so it cannot leak into logs.

### `autocomplete`

```python
from autocomplete import Autocompleter, HistoryIndex, configure, load_templates, suggest

history = HistoryIndex()                      # sentences must be seen twice to be suggested
history.add_report(report_text, ReportContext(modality="BT", body_part="abdomen"))
configure(Autocompleter(templates=load_templates(), history=history))
suggest(text, cursor, context)                # -> Suggestion | None
```

- **Templates** (`autocomplete/templates.toml`): sentences with `___` blanks, optionally
  limited to a modality, body part or section. They trigger after 2 typed words and are
  tried first. The bundled ones are synthetic examples, not clinically reviewed.
- **History**: the most frequent past sentence that starts like the one being typed,
  after 3 words. Same section preferred; modality and body part must match when both
  are known.
- **Safety:** numbers and sides (sağ, sol, bilateral and their case forms) become `___`
  in every suggestion; a history suggestion stops before a negation the user has not typed
  (izlenmedi, saptanmadı, yoktur, ...); a number or side being typed is never completed.
- Matching ignores case and Turkish letters (`dogal` matches `doğal`), and a typed number or
  side matches any number or side.
- Only offered when the cursor is at the end of its line and the sentence is unfinished.
- Speed: about 0.25 ms per call (p95) with 10,000 indexed sentences.

## Development

Requires Python 3.11+. From the repository root:

```bash
python -m pip install -e ".[dev]"
python -m pytest
```

Tests live in `tests/`; synthetic fixtures in `tests/fixtures/`. Real data goes only in
the gitignored `data/` folder.
