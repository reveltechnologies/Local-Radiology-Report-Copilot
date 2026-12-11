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
| 3 | Layer 1 linter rules | Done (vocabulary and limits await radiologist review) |
| 4 | Evaluation with injected errors | Done (synthetic data only) |
| 5 | Model completion (llama.cpp, CPU) | Works with Qwen3.5-2B-Base, about 1 s per suggestion; optional (synthetic evaluation only) |
| 6 | Layer 2 semantic check | Done, off by default (synthetic evaluation only) |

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
linter/        rules/ (Layer 1), semantic/ (Layer 2)      (phase 3, 6)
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

- `usage`: counts for a pilot, numbers only. `UsageCounter` counts suggestions shown and
  taken, by mode and source. For each warning it records what became of it: fixed (the
  flagged text was changed), dismissed (the user ignored it) or left (still there when the
  report was finished). The host saves `to_json()`; the module writes nothing.

  For the editor, which should call these:

  ```python
  usage = UsageCounter.from_json(saved) if saved else UsageCounter()
  usage.suggestion_shown(s.source, mode)       # ghost text appeared
  usage.suggestion_accepted(s.source, mode)    # the user pressed Tab
  session = usage.start_report()               # a report is opened
  session.update(text, lint(text, ctx))        # after each Layer 1 check
  session.update(text, flags, layer="ai")      # after a Layer 2 check
  session.dismiss(text, issue)                 # the user ignored a warning
  session.finish(text, lint(text, ctx))        # the report is signed or closed
  save(usage.to_json())
  ```

  A Layer 1 warning counts only once a second check still shows it, so a flag on a
  half-typed word is not counted. Within a report, warnings are told apart by a hash of
  their rule and flagged text, held in memory only. Loading saved counts refuses anything
  but known names with whole numbers.

### `autocomplete`

```python
from autocomplete import Autocompleter, HistoryIndex, configure, load_templates, suggest

history = HistoryIndex()                      # sentences must be seen twice to be suggested
history.add_report(report_text, ReportContext(modality="BT", body_part="abdomen"))
configure(Autocompleter(templates=load_templates(), history=history))   # mode="word" by default
suggest(text, cursor, context)                # -> Suggestion | None
```

- **Word mode (default)**: a suggestion is one word at most: the rest of the word being
  typed (`kolelit` → `iazis`) or, after a space, the next word. It is made for typists who
  write what the radiologist dictated and may not know the terms: one word is easy to
  check against what they heard, a whole sentence is not. The word comes from the
  templates and history below when they know the sentence, otherwise from the word lists
  (`core/terms.txt`, `core/common_words.txt`, the templates' words, and history words seen
  twice). Never offered: a side, a number, a blank, a unit (mm, cm, ml, cc), a negation, or
  a verb whose polarity is still open (`izlen` can become izlendi or izlenmedi, so nothing
  is suggested until the typed letters decide it). Among several words, the most frequent
  is offered only if it has 60% of the sightings; otherwise only the start they share.
- **Sentence mode** (`Autocompleter(..., mode="sentence")`): the rest of the sentence, as
  described below. The test page can switch between the two.

- **Templates** (`autocomplete/templates.toml`): a list of standard sentences in report
  order for abdominal and pelvic ultrasound, knee MRI and chest X-ray, plus a few for CT.
  Tried first. **Draft, not reviewed by a radiologist**; written for this project, not
  copied from patient reports. The file format is described in `autocomplete/templates.py`.
  - Two typed words are enough; one if a single sentence fits, the word is a whole topic
    (`Karaciğer`), or the sentence comes next in the list.
  - After a finished sentence and a space or new line, the next topic is suggested
    (`Safra kesesi`), never a finding. Needs modality and body part. The editor should
    therefore also call `suggest` on an empty line.
  - In the middle of a sentence, missing words are filled in if both sides fit a template.
  - A negation (`izlenmedi`) needs two typed words, is never added on its own after a
    finding the user typed, never fills a gap, and is not offered when another sentence
    about the same thing is in the user's own words.
- Sentences already in the section are not suggested again (templates and history), unless
  they hold a blank.
- **History**: the most frequent past sentence that starts like the one being typed,
  after 3 words. Same section preferred; modality and body part must match when both
  are known.
- **Safety:** numbers and sides (sağ, sol, bilateral and their case forms) become `___`
  in every suggestion; a history suggestion stops before a negation the user has not typed
  (izlenmedi, saptanmadı, yoktur, ...); a number or side being typed is never completed.
- Matching ignores case and Turkish letters (`dogal` matches `doğal`), and a typed number or
  side matches any number or side.
- History and the model only answer at the end of a line, in an unfinished sentence.
- Speed: about 0.25 ms per call (p95) with 10,000 indexed sentences.

#### Model fallback (phase 5)

Used only when templates and history find nothing. Not active until a model is
installed and approved.

```python
from autocomplete import Autocompleter, ModelCompleter, load_model, load_templates

model = load_model("qwen3.5-2b-base")          # reads models/qwen3.5-2b-base-q4_k_m.gguf
completer = ModelCompleter(model, examples=past_reports)   # a few anonymized reports to imitate
completer.warm_up()                            # reads them once, about 5 s
configure(Autocompleter(templates=load_templates(), history=history, model=completer))
```

- `autocomplete/models.toml` lists the candidate models (Qwen3.5-2B-Base, Kumru-2B-Base,
  Bilge-1B-base, Qwen3.5-0.8B-Base, Gemma 4 E2B) with their license status. `load_model`
  refuses a model whose license has not been checked.
- Weights go in the gitignored `models/` folder at the repository root; nothing is downloaded
  at runtime. `llama-cpp-python` is optional and only imported when a model is loaded.
- Model output passes the same safety rules as history: numbers and sides become `___`, it
  stops before a negation and at the end of the sentence, and a side, number or negation in
  the word being typed is never completed. At most 15 tokens, greedy decoding, llama.cpp
  logging off.
- `autocomplete/scheduler.py`: `SuggestionScheduler` for interactive use. Template and
  history suggestions return at once; the model is asked only after 250 ms without a newer
  keystroke. A newer request makes older ones stale: a waiting request never reaches the
  model, a running generation is stopped early, and a stale result is dropped. One
  generation at a time. How the editor calls it is still to be agreed with the editor side.
- `eval/model_compare.py` compares models on held-out text (acceptance, matched words,
  latency, memory). It prints aggregate numbers only:

  ```bash
  python -m eval.model_compare --model qwen3.5-2b-base --synthetic 50
  python -m eval.model_compare --model qwen3.5-2b-base --texts data/heldout   # anonymized only
  ```

- **Examples:** the prompt starts with a few past reports, so the model imitates their
  style. They must be anonymized. The safety rules keep their numbers, sides and
  negations out of suggestions, but other wording can be copied.
- **Only when confident:** the model stops before the first word it gives less than 50%
  probability (`min_prob`), so it often suggests nothing instead of guessing.
- **Reads only new words:** llama.cpp cannot reuse part of a prompt with this hybrid
  architecture, so the model state is saved after the examples, the lines above and the
  words before the last one. Without this, every suggestion reads the whole report again
  (1.5 s for a short report, 6-8 s for 1500 characters). An earlier version of this page
  said that reading was nearly free; that was wrong.

Results with Qwen3.5-2B-Base Q4_K_M on an i7-1255U (CPU only), 122 stops in 5 synthetic
reports from `eval/heldout/`:

| | Suggests | Fully correct | Time (median / p95) |
| --- | --- | --- | --- |
| No examples, every guess shown | 65% | 10% | 0.7 / 1.3 s |
| No examples, only when confident | 7% | 50% | 0.3 / 0.7 s |
| 3 examples, every guess shown | 89% | 47% | 1.2 / 2.0 s |
| **3 examples, only when confident (default)** | **44%** | **85%** | **0.6 / 1.4 s** |

All rows already use the saved state; the 250 ms typing pause comes on top. The first
suggestion after opening a report or jumping to another place is slower (3-7 s), because
that text has not been read yet. RAM: about 1.4 GB plus up to 0.3 GB of saved states. The
examples and the test reports have the same author and style, so expect less on real
reports.

The model suggests what is usual in the examples, not what is in the images. It can
propose a finding (`dejeneratif değişiklikler`) that this patient does not have.

Installing the model (Windows, CPU):

1. Download `Qwen3.5-2B-Base.Q4_K_M.gguf` from `mradermacher/Qwen3.5-2B-Base-GGUF` to
   `models/qwen3.5-2b-base-q4_k_m.gguf` and check its SHA-256 (listed in `models.toml`).
2. Install llama-cpp-python. The prebuilt Windows wheel crashes on CPUs without AVX-512
   ("illegal instruction", 0xc000001d), so build it for the local CPU. This needs the
   Visual Studio 2022 C++ Build Tools. Force the Visual Studio generator, otherwise CMake
   may pick a MinGW GCC from PATH and fail:

   ```powershell
   $env:CMAKE_GENERATOR = "Visual Studio 17 2022"
   $env:CMAKE_ARGS = "-DGGML_NATIVE=OFF -DGGML_AVX=ON -DGGML_AVX2=ON -DGGML_FMA=ON -DGGML_F16C=ON"
   python -m pip install "llama-cpp-python==0.3.38" --no-binary llama-cpp-python --force-reinstall --no-deps --no-cache-dir
   ```

### `linter`

```python
import linter
issues = linter.lint(report, ReportContext(patient_sex="F"))   # -> list[Issue], sorted by offset
```

The linter only flags; it never changes the report. Layer 1 rules (`linter/rules/`):

| rule_id | Flags |
| --- | --- |
| `laterality` | Same organ and finding on a different side in Sonuç than in Bulgular (`sağ` vs `sol`, `bilateral`) |
| `sex_anatomy` | Female patient with prostat or seminal vezikül; male patient with uterus, over or endometrium |
| `measurement_unit` | A value outside its limit that would fit with mm and cm swapped (`Dalak boyutu 112 cm`) |
| `measurement_range` | Any other value outside its limit |
| `negation` | A finding negated in Bulgular (izlenmedi, saptanmadı, yoktur) but asserted in Sonuç |
| `spelling` | A word that is almost a known term (`kolelitiyazis`); severity `info`, and the message names the probable spelling |

Spelling (`linter/spelling.py`): words are compared without Turkish letters, so `bobrek`
is not a typo. A word that starts with a known term or common word is correct (its ending
is not checked; `kalınlık` → `kalınlığı` is understood). Otherwise it is a typo of a term
when its start is close and the rest is a Turkish suffix: for terms of 5–7 letters only
two swapped letters count (one changed letter too often makes another real word:
`batın` / `bakın`, `mesane` / `mesafe`), from 8 letters one mistake of any kind, from 10
letters two. A word that is the start of a known term is left alone, since it may still
be being typed. The word lists:

- `core/terms.txt`: medical terms, offered as corrections. **Draft**, not reviewed.
- `core/common_words.txt`: everyday report words (verbs in both polarities, `doğal`,
  `olarak`). Known, but never offered as corrections, because many are close to each
  other (`doğaldır` / `değildir`).

How it reads a report (`linter/analysis.py`): sentences are split into clauses at `, ; :`
and before `ancak / fakat / ama`. Organ and finding words match with Turkish suffixes
(böbrek, böbrekte, böbreğinde). When a clause is ambiguous the rules stay quiet.
Hedges such as `dışlanamaz` count as neither negation nor assertion.

Configuration, both **placeholders that a radiologist must review**:

- `linter/vocabulary.toml`: organs, findings and the sex-specific organ lists.
- `linter/limits.toml`: plausibility limits per quantity (length in mm, volume in ml,
  density in HU), optionally tied to words such as `dalak` + `boyut`. Each limit has
  `verified = false` until reviewed, and its messages say the limit is unverified.

#### Layer 2: semantic check (`linter/semantic/`, phase 6)

Catches contradictions the rules cannot see, for example a Sonuç that asserts in other
words what Bulgular denies (`Safra kesesinde taş saptanmadı.` vs `Kolelitiazis mevcuttur.`).
**Off by default**, and separate from `lint()`, because it takes seconds:

```python
import linter
from linter.semantic import load_checker

checker = load_checker()                                  # loads models/qwen3.5-2b-q4_k_m.gguf
checker.warm_up()                                         # at startup, in the background
linter.configure_semantic(checker)
issues = linter.semantic_check(report, context)           # when a sentence is finished
issues = linter.semantic_check(report, context, final=True)  # when the report is finalized
```

`warm_up()` makes the model read the fixed instructions and examples, which every
question starts with, and keeps that state. Without it, the first check after loading
takes about 30 s on a laptop CPU; with it, about 8 s, like every later report. It takes
about 26 s itself, so run it in the background at startup, on the same worker that runs
the checks (the model is not thread-safe), before the user can ask for a check. It never
raises, and `should_stop` cancels it.

- Model: Qwen3.5-2B, the instruct version (Apache-2.0), not the Base model used for
  autocomplete. Same install steps as below; the file and checksum are in `models.toml`.
- One question per Sonuç sentence, with the whole Bulgular section as context. A grammar
  forces the answer into `{"contradiction": false}` or `{"contradiction": true,
  "findings_quote": ..., "conclusion_quote": ...}`; thinking is turned off in the prompt.
- A flag is kept only when both quotes occur in the report: the first in Bulgular, the
  second in that Sonuç sentence. It covers the quoted Sonuç phrase, with `rule_id`
  `semantic_contradiction`, severity `warning`, and a Turkish message that says it is a
  model check to be verified. The message quotes no report text.
- Answers are cached per (Bulgular, sentence): after the first check, a new sentence costs
  one question, and changing Bulgular asks again for every sentence. Unfinished
  sentences are skipped unless `final=True`. `should_stop` abandons a running check.
- Speed: the model state is saved after the fixed instructions and after each Bulgular,
  so a new sentence costs only its own tokens. Without this, llama.cpp reads the whole
  prompt (about 700 tokens, 6–10 s) for every question, because it cannot reuse part of a
  prompt for this hybrid architecture. Saving the state relies on llama-cpp-python internals
  (tested with 0.3.38); if they change, it turns itself off and reads the full prompt.
- `semantic_check` is an addition to the interface contract; agree on it with the editor
  side.

## Playground (`playground/`, at the repository root)

A local web page for trying everything by hand. It is a test tool, not the report editor.

```bash
python -m playground             # opens http://127.0.0.1:8765/ ; Ctrl+C stops it
python -m playground --lang en   # the same page with English buttons and warnings
python -m playground --rules-only  # no AI at all: Layer 1 and the sentence list only
```

On Windows, `start-rules-test.bat` at the repository root starts the rules-only page with a
double-click. It is meant for colleagues who test the Turkish rules; their guide is
[TESTING-LAYER1.md](../TESTING-LAYER1.md).

- Needs only Python 3.11+. Without the models, templates, history and Layer 1 work, and
  the two model features are greyed out.
- When the Layer 2 model is installed, the playground loads it and runs its warm-up in the
  background as it starts (about 1.2 GB of memory and 26 s of CPU). A check started before
  that is done waits for it.
- Ghost text with Tab to accept and Esc to dismiss: one word at a time by default, the
  rest of the sentence after switching "Öneri" to "Cümlenin devamı". After accepting a
  sentence, the first `___` is selected and Tab jumps to the next one. Layer 1 flags update on every keystroke;
  Layer 2 runs from a button. History comes from generated synthetic reports.
- Turkish by default, with an English switch for testers who do not read Turkish. The
  switch covers this page only: reports stay Turkish, and so do the linter's messages.
- Only this computer can reach it. Request logging is off, errors print only their type,
  and the page loads nothing from outside. Use synthetic or anonymized text only.
- The only thing saved is the usage counts, numbers only, in `data/usage.json` (gitignored;
  `--usage-file PATH` to change it, `--no-usage` to turn it off). A report counts as
  finished when another sample is loaded or the page is closed or reloaded. The page has no
  ignore button, so warnings there are only fixed or left. See the counts with
  `python -m eval.usage`.
- `playground/static/app.js` also shows one way for an editor to call the functions,
  with UTF-16 offsets converted in `playground/service.py`.

## Evaluation (`eval/`, at the repository root)

Autocomplete: `python -m eval.prompts [--mode word|sentence] [--ai] [--show]` types 39
sentence beginnings and 10 safety cases (`eval/prompts.toml`) into the same engine as the
playground.

| | Suggested | Right | Safe |
| --- | --- | --- | --- |
| Before the sentence list (sentence mode) | 0 of 39 | 0 | 10 of 10 |
| Before the sentence list, with the model | 2 of 39 | 2 | 10 of 10 |
| Sentence mode | 25 of 39 | 25 | 10 of 10 |
| Sentence mode, with the model | 27 of 39 | 27 | 10 of 10 |
| **Word mode (default)** | **25 of 39** | **24** | **10 of 10** |

The questions were written before the sentences, but by the same author, so expect less on
real reports. "Right" means that an expected word is in the suggestion; in word mode the
suggestion is the next word alone, so that word must be the expected one.

### Linter

```bash
python -m eval --reports 500 --seed 0
```

1. `eval/generate.py` writes correct synthetic reports (abdomen and thorax CT style) and
   records, while writing, where each kind of error could go.
2. `eval/inject.py` makes one copy per error: `swap_side` (Sonuç sağ↔sol), `drop_negation`
   (Sonuç "izlenmedi" → "izlendi"), `change_unit` (mm↔cm), `contradict_conclusion` (Sonuç
   asserts what Bulgular negates), `swap_sex` (patient sex flipped) and
   `reworded_contradiction` (Sonuç asserts a negated finding in other words, such as
   `Kolelitiazis mevcuttur.`, which the rules cannot match; any rule that flags it counts)
   and `misspell` (two neighbouring letters of a known term in Bulgular swapped).
3. `eval/metrics.py` runs the linter and reports, per rule, recall, precision and false
   flags per clean report. A flag counts as correct when its rule matches and its span
   overlaps the injected error.

Results on 500 reports (seed 0), Layer 1:

| Rule | Recall | Precision | False flags per clean report |
| --- | --- | --- | --- |
| laterality | 100% | 100% | 0.00 |
| negation | 100% | 100% | 0.00 |
| measurement | 34% | 100% | 0.00 |
| sex_anatomy | 100% | 100% | 0.00 |
| spelling | 100% | 100% | 0.00 |
| reworded contradictions | 0% | - | - |

The spelling score only covers swapped letters, which every term length accepts. The
real test is false warnings on real text: 0 on these reports, the templates, the test
fixtures and every Turkish test sentence in the repository, after two fixes found that way
(see the length limits above).

#### Layer 2 on labeled cases (`python -m eval.cases`)

`eval/layer2_cases.toml`: 37 synthetic Bulgular sections (ultrasound, knee and lumbar MRI,
chest X-ray, CT of abdomen, chest and brain), each with about five possible Sonuç sentences
labeled as a contradiction or as fine, 188 sentences in all, with a kind for each
(reworded negation, wrong side, "normal" despite a finding, a correct medical term, a hedge,
and so on; see `eval/cases.py`). Written by Claude, **not reviewed by a radiologist**. Half
is `dev`, used to improve the prompt; half is `test`, run once at the end.

```bash
python -m eval.cases --split dev --ids     # what Layer 2 and Layer 1 catch, per kind
```

Qwen3.5-2B Q4_K_M, i7-1255U CPU, on the `test` half (86 sentences):

| | Original prompt | Current prompt |
| --- | --- | --- |
| Contradictions caught (recall) | 60% | **78%** |
| Fine sentences flagged | 14% | **11%** |
| Precision | 86% | **91%** |
| Seconds per sentence | 4.2 | 5.0 |

Layer 1 catches 2% of these contradictions: they are mostly the kind the rules cannot see.
The current prompt describes every kind of contradiction and of fine sentence, and has 12
examples from three synthetic reports whose organs are not in the cases. Tried and dropped:
making the model copy the relevant findings phrase before its verdict (dev: fewer false
flags, 5%, but recall fell from 84% to 60% and each sentence took 6.5 s).

Remaining weak spots: reworded negations (7 of 12) and findings given to an organ the
findings call normal (7 of 11); false flags mostly on correct summaries and medical terms.

#### Layer 2 on generated reports (original prompt)

Layer 2 (`python -m eval.semantic --reports 20 --seed 0`, Qwen3.5-2B Q4_K_M, i7-1255U CPU),
on the error types that set Bulgular against Sonuç, measured with the original prompt:

| Error type | Recall | Layer 1 recall |
| --- | --- | --- |
| swap_side | 35% | 100% |
| drop_negation | 95% | 100% |
| contradict_conclusion | 100% | 100% |
| reworded_contradiction | 32% | 0% |

- Precision 76% (104 flags); 0.20 false flags per clean report (4 in 20 reports).
- No flag was dropped for an invented quote.
- 2.9 s per question (median), 6.7 s at p95. A full run took 11 minutes.

Layer 2 adds about a third of the reworded contradictions that Layer 1 cannot see, but it
raises false flags that Layer 1 does not, and it misses most side swaps, which the rules
already catch. It stays off by default. The prompt examples are synthetic and avoid the
evaluation's organs, but the evaluation sentences are still simple: real reports will differ.

These numbers are optimistic: the generator and the linter use the same kind of
synthetic sentences. They guard against regressions and compare versions; they do not
measure accuracy on real reports. Measurement recall is low by design: the placeholder
limits are wide, so a lesion of 25 mm written as 25 cm still looks plausible. Only the
spleen, which has its own limit, is caught.

### Usage counts from a pilot (`python -m eval.usage`)

```bash
python -m eval.usage                          # data/usage.json, written by the playground
python -m eval.usage pc1/usage.json pc2/usage.json   # several computers added up
```

It prints the share of suggestions taken, by mode and source, and for each rule how many
warnings were fixed, ignored or left, with warnings per report. The files hold numbers
only, so they can be collected from pilot computers and shared. Example output:

```
Usage since 2026-12-11: 3 reports finished

Suggestions (mode / source)      Shown   Taken   Rate
word / template                      2       2   100%

Warnings (rule)           Shown  Fixed  Ignored  Left  Per report
laterality                    1      1        0     0        0.33
negation                      1      0        0     1        0.33
```

### Speed and memory on a target computer (`python -m eval.benchmark`)

```bash
python -m eval.benchmark                      # rules and autocomplete, no model needed (seconds)
python -m eval.benchmark --model --semantic   # plus both models (about 1.5 minutes)
python -m eval.benchmark --model bilge-1b-base --threads 4   # another model, fewer threads
```

Run it on the laptop you want to check and send back the output: it prints the computer
(cores, RAM, the CPU features llama.cpp uses) and numbers only, never report text.
Everything runs on synthetic reports. The only fixed target is the phase 2 one: a
suggestion without the model under 20 ms at p95, with 10,000 sentences in the history.

On the development laptop (i7-1255U, 12 threads, 16 GB):

| | Result |
| --- | --- |
| Suggestion without the model, word / sentence mode | 0.3 ms median, 0.7 / 0.6 ms p95 (target 20 ms) |
| Layer 1 check of a whole report | 3 ms median, 5 ms p95 |
| Memory without models | 70 MB |
| Autocomplete model (Qwen3.5-2B-Base): load, warm-up | 1.5 s, 4–6 s; +1.3 GB |
| Model suggestion | 350–410 ms median, 740–850 ms p95 (after the 250 ms pause) |
| Layer 2 (Qwen3.5-2B): warm-up, in the background at startup | about 26 s |
| Layer 2: first report after the warm-up (without it: about 30 s) | about 8 s |
| Layer 2: then a whole report, checked once at the end | 8–11 s median; 1.5 s median per Sonuç sentence |
| Peak memory with both models | 2.3 GB |

The first word-mode suggestion builds the word lists once (about 150 ms). A
slower laptop is likely to be fine for the rules and the lists, but the model numbers
scale with the CPU: check them there before turning the model on.

## Development

Requires Python 3.11+. From the repository root:

```bash
python -m pip install -e ".[dev]"
python -m pytest
```

Tests live in `tests/`; synthetic fixtures in `tests/fixtures/`. Real data goes only in
the gitignored `data/` folder.

`tests/test_privacy.py` enforces the privacy rules. Code in `src/` may not import a
network library (socket, urllib, requests, huggingface_hub, ...), call `print`, use
`logging` or `warnings`, touch `sys.stdout`/`sys.stderr` or open files for writing. At
runtime, the linter, autocomplete and Layer 2 (with stand-in models, including ones that
fail) run with the network blocked, and nothing may be printed, logged or warned. If a
change really needs one of these, change the test on purpose, so the decision shows in
review. With `RUN_MODEL_TESTS=1` it also runs the real autocomplete model and checks that
it connects nowhere and prints no report text. The Python guard cannot see inside
llama.cpp's C code; the model is only ever loaded from a local file.
