# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

<!--- To add private notes or comments in this changelog that won't show in the rendered release, use markdown comments like this. -->

## [Unreleased]

### Added
- Phase 1 core (`src/core/`): shared interface types `ReportContext`, `Suggestion`, `Issue`, plus `Span`, `Sentence`, `Section`, `ParsedReport`. Fields holding report text are kept out of `repr()` so they cannot leak into logs.
- Turkish text normalizer: Unicode NFC, Turkish casing (I -> ı, İ -> i), typography cleanup, and an offset map back to the original text.
- Section splitter for Klinik Bilgi, Teknik, Bulgular and Sonuç / İzlenim, including headings typed without Turkish letters and reports with missing headings.
- Sentence splitter that keeps decimals, abbreviations and ordinal numbers intact and drops list markers.
- Conversion between Python code-point offsets and JavaScript UTF-16 offsets.
- Synthetic test fixtures (`tests/fixtures/`), a pytest suite, and `pyproject.toml`.
- `.gitignore` entries for patient data, indexes, model weights and Python build files.
- Phase 2 autocomplete (`src/autocomplete/`): `suggest(text, cursor, context)` with template suggestions first, then history suggestions.
- Sentence history index by modality, body part and section, with prefix matching after 3 words; about 0.25 ms per call on 10,000 sentences.
- Templates with `___` blanks in `autocomplete/templates.toml` (synthetic examples, not clinically reviewed).
- Suggestions never carry over measurements or sides (shown as `___`), and history suggestions stop before negations.
- Shared word lists for sides, negations and measurements (`core/lexicon.py`).
- Phase 3 linter (`src/linter/`): `lint(report, context)` returns `Issue`s and never edits the report.
- Layer 1 rules: laterality (Bulgular vs Sonuç), sex and anatomy, measurement unit and range, negation contradiction.
- Clause analysis with Turkish suffix matching for organ and finding words; hedges such as "dışlanamaz" are not treated as negation.
- Editable configs `linter/vocabulary.toml` and `linter/limits.toml`; all limits are placeholders marked unverified until a radiologist reviews them.
- Phase 4 evaluation (`eval/`, run with `python -m eval`): synthetic report generator, error injection (swap side, drop negation, change unit, contradict conclusion, swap sex), and per-rule precision, recall and false flags per clean report.
- Phase 5 skeleton: model registry (`autocomplete/models.toml`) with license status per candidate, optional llama.cpp backend that loads local GGUF files only, and a model fallback in `suggest()` whose output passes the same safety rules as history suggestions. No model is installed yet.
- `SuggestionScheduler` (`autocomplete/scheduler.py`): 250 ms debounce for model suggestions, cancelling of stale requests (including stopping a running generation), one generation at a time.
- Model comparison harness (`python -m eval.model_compare`): coverage, acceptance and matched words on held-out text, latency p50/p95, and process memory.
- Optional `model` extra in `pyproject.toml` (llama-cpp-python 0.3.38) and install notes for Qwen3.5-2B-Base.
- Phase 6 Layer 2 semantic check (`src/linter/semantic/`), off by default: a local instruct model (Qwen3.5-2B) answers whether a Sonuç sentence contradicts Bulgular, in JSON forced by a grammar. Flags are kept only when both quoted phrases occur in the report. Answers are cached per Bulgular and sentence.
- `linter.configure_semantic()` and `linter.semantic_check()`, separate from `lint()`, so the model never runs on every keystroke.
- Model state is saved after the fixed instructions and after each Bulgular, so a new Sonuç sentence only costs its own tokens (llama.cpp cannot reuse part of a prompt for the hybrid Qwen3.5 architecture).
- New injected error type `reworded_contradiction` (Sonuç asserts a negated finding in other words) and `python -m eval.semantic` for Layer 2 precision, recall, false flags and timing.
- Playground (`python -m playground`): a local web page for trying autocomplete and both linter layers by hand, with synthetic sample reports. Standard library only, reachable from this computer only, saves and logs no report text.
- English/Turkish switch on the playground page (`--lang en` starts it in English). Reports and the linter's own messages stay Turkish.
- `failed` count in the Layer 2 statistics, so a sentence the model could not check is not shown as free of contradictions.

- Draft sentence list for ultrasound, knee MRI and chest X-ray in `autocomplete/templates.toml` (written for this project, not reviewed by a radiologist), and `python -m eval.prompts` to measure autocomplete.
- Templates suggest after one word when the choice is clear, name the next topic after a finished sentence, and fill gaps inside a known sentence.
- X-ray, pelvis and knee in the playground.
- `python -m playground --rules-only` and `start-rules-test.bat`: the test page without any AI, for testing the Layer 1 rules.
- `TESTING-LAYER1.md`: a guide for a Turkish-speaking developer to test and improve the Layer 1 language rules.
- Word completion, now the default (`Autocompleter(mode="word")`): one word at a time, the rest of the word being typed or the next word, for typists who transcribe dictation. It never offers a side, number, blank, unit or negation, nor a verb whose polarity is still open (izlen → izlendi / izlenmedi). `mode="sentence"` keeps the old behaviour; the test page has a switch.
- Spelling rule (`spelling`, severity info): flags words that are almost a known term and names the probable spelling. Word lists in `core/terms.txt` (medical terms, draft) and `core/common_words.txt` (everyday report words, never offered as corrections).
- `misspell` error type in the Layer 1 evaluation; `python -m eval.prompts --mode word|sentence`.
- `python -m eval.cases` and `eval/layer2_cases.toml`: 188 labeled synthetic Sonuç sentences for measuring Layer 2, split into dev and test halves, compared with Layer 1.
- Privacy tests (`tests/test_privacy.py`): the code in `src/` may not import a network library, print, log, warn or write files; and the linter, autocomplete and Layer 2 run over synthetic reports with the network blocked and every output captured, which must stay empty. An opt-in test (`RUN_MODEL_TESTS=1`) checks that the real model makes no connection and prints no report text.
- `python -m eval.benchmark [--model] [--semantic]`: speed and memory on the current computer (suggestions, Layer 1, the autocomplete model, Layer 2, peak memory), numbers only, for checking a target laptop.
- Layer 2 warm-up (`SemanticChecker.warm_up()`): reads the fixed instructions once, in the background at startup, so the first check after loading takes about 8 s instead of about 30 s on the development laptop. The playground starts it when it opens if the model is installed; `eval.benchmark` times it (`--no-warm-up` to compare).
- Usage counts for a pilot (`core/usage.py`): suggestions shown and taken by mode and source, and for each rule whether its warnings were fixed, dismissed or left when the report was finished. Numbers only under fixed names; the module writes nothing, the host saves its JSON. The playground keeps them in `data/usage.json` (`--usage-file`, `--no-usage`); `python -m eval.usage` shows them and adds up files from several computers.

### Changed
- Templates never add a negation on its own after a finding the user typed, or about something the user already described in their own words.
- A sentence that is already in the section is not suggested again.
- Templates for another section (for example Bulgular sentences in Sonuç) are no longer suggested.
- Model suggestions are faster: the model keeps what it has read and only reads new words, instead of the whole report each time.
- Model suggestions are more accurate: the model imitates a few example reports and stays silent when unsure. On new synthetic reports (`eval/heldout/`), fully correct suggestions rose from 10% to 85%, offered at 44% of the stops.
- `eval.model_compare` has `--examples` and `--min-prob`.
- Phase 6 model in CLAUDE.md: Qwen3.5-2B instruct instead of Gemma 4 E4B-it, which is now the last fallback.
- Layer 2 prompt: every kind of contradiction and of consistent sentence is described, with 12 examples instead of 4. On the held-out labeled cases (same 2B model) recall rose from 60% to 78%, false flags on consistent sentences fell from 14% to 11%, and precision rose from 86% to 91%; about 5 s per sentence instead of 4.2.

## [1.0.0] - 2026-10-24

### Added
- Universal CodeQL security workflow (`codeql.yml`) using `codeql-action@v4` with dynamic multi-language detection.
- Automated repository visibility check skipping CodeQL on private repositories to avoid Advanced Security license errors.
- Automated release workflow (`release-from-changelog.yml`) syncing GitHub releases and comparison links.
- Automated `SECURITY.md` management tracking the latest major release.
- Wiki synchronization workflow (`wiki-sync.yml`) mirroring `docs/` to GitHub Wiki.
- Multi-branch documentation, workflow, and metadata sync (`sync-documentation.yml`).
- Centralized configuration file (`config.yaml`).
- Default documentation landing page (`docs/Home.md`) and navigation (`docs/_Sidebar.md`).
- Issue templates for bug reports and feature requests (`.github/ISSUE_TEMPLATE/`).
- Pull request template (`.github/pull_request_template.md`).
- Dependabot configuration for GitHub Actions (`.github/dependabot.yml`).
- Contributor Covenant Code of Conduct (`CODE_OF_CONDUCT.md`).
- Universal contribution guide (`CONTRIBUTING.md`).
- Template license guide (`LICENSE`).
- Universal `.gitattributes` and expanded `.gitignore`.
- Template setup and quickstart guide (`README.md`).
- test

## [1.0.0-rc.1] - 2026-10-20
<!-- EXAMPLE: Use '-rc.X' for Release Candidates. The release action will automatically mark it as a Pre-release on GitHub. -->

### Added
- Example testing notes for documentation synchronization.
- Example entry showing how to document new configuration additions.

### Changed
- Standardized file paths across workflow triggers.

## [1.0.0-beta.1] - 2026-10-15
<!-- EXAMPLE: Use '-beta.X' for Beta builds. You can add sections like Added, Changed, Fixed, or Removed. -->

### Added
- Example beta features and testing notes.

### Fixed
- Example bugfix note describing resolved issues.

## [1.0.0-alpha.1] - 2026-10-10
<!-- EXAMPLE: Use '-alpha.X' for early preview builds. You can replace, edit, or delete these example sections at any time. -->

### Added
- Prototype notes and initial experimental features.
