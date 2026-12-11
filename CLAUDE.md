# CLAUDE.md

## Project
Local editor for **Turkish** radiology reports, built by two people.
Our scope: (1) Tab autocompletion with ghost text, (2) two-layer error linter.
The editor and other parts may belong to the teammate. Do not build or change them without asking.

## Hard rules
- Everything runs locally. No cloud APIs, telemetry, or network calls at runtime.
- Never commit real patient data, indexes built from it, or model weights. Add them to `.gitignore`.
- Use only anonymized or synthetic reports. Test fixtures must be synthetic.
- Never log report text.
- The linter only flags. It never edits the report.
- Autocomplete never fills in measurements, sides (sağ/sol), or negations from past reports.
- UI messages and report text are in Turkish. Code, comments and docs are in English.

## Stack (defaults; ask before changing)
- Python 3.11+, pytest, type hints
- SQLite or an in-memory trie for the phrase index
- llama.cpp (`llama-cpp-python`) with 4-bit GGUF models
- Target hardware is not decided yet: assume CPU only, and keep the model optional

## Layout
    src/core/          normalizer, section and sentence splitter, shared types
    src/autocomplete/  phrase index, templates, model fallback
    src/linter/        rules/, semantic/
    tests/
    eval/              error injection, metrics
    data/              gitignored; synthetic fixtures live in tests/fixtures/

## Interface contract (agree with teammate before changing)
    suggest(text: str, cursor: int, context: ReportContext) -> Suggestion | None
    lint(report: str, context: ReportContext) -> list[Issue]

    ReportContext: patient_sex ("F" | "M" | None), modality, body_part
    Suggestion:    text, source ("template" | "history" | "model")
    Issue:         start, end, message, severity, rule_id

Offsets are character positions in the original, un-normalized text.
Confirm how the editor counts them (JavaScript uses UTF-16 units).

## Turkish text
- Casing: `s.replace("I", "ı").replace("İ", "i").lower()`. Never plain `lower()`.
- Normalize to Unicode NFC. Keep a map back to original offsets.
- Words take suffixes and stems change: böbrek -> böbreğinde.
- Match on word boundaries: `sol` must not match `solid` or `solunum`.
- Decimal comma (2,5 cm). Do not split sentences on decimals or abbreviations.
- Sections: Klinik Bilgi, Teknik, Bulgular, Sonuç / İzlenim.

## Plan
Work one phase at a time. Write tests first. Stop after each phase and report results.

### Phase 1: Core
Normalizer with offset map, section and sentence splitter, shared types, synthetic fixtures.
Done when: tests cover İ/ı, decimals, abbreviations, missing headings.

### Phase 2: History and template autocomplete
Sentence frequency index by modality and body part. Prefix match after 3 words.
Templates with `___` blanks.
Done when: `suggest` takes under 20 ms on 10,000 sentences.
Update (2026-12-10, user feedback): the users are typists transcribing dictation, so the
default is word mode: one word at a time (rest of the word or next word), never a
negation or a verb whose polarity is still open. Sentence mode remains as an option.

### Phase 3: Layer 1 rules
- Laterality: compare the same organ AND finding between Bulgular and Sonuç
- Sex and anatomy: F with prostat, seminal vezikül; M with uterus, over, endometrium
- Measurements: unit and range checks, limits kept in a config file
- Negation: finding negated in Bulgular (izlenmedi, saptanmadı, yoktur) but asserted in Sonuç
- Spelling (added 2026-12-10): a word close to a known medical term, as an info hint
Done when: each rule has positive and negative tests. Mark medical limits as
unverified until a radiologist reviews them.

### Phase 4: Evaluation
Inject errors into correct synthetic reports (swap side, drop negation, change unit,
contradict conclusion). Report precision and recall per rule, and false flags per clean report.

### Phase 5: Model completion
Runs only if phase 2 finds nothing. Plain continuation with a base model; add
Fill-in-the-Middle only if mid-text completion is needed. Debounce 250 ms, cancel
stale requests, about 15 tokens maximum.
Models (candidates and license status in `src/autocomplete/models.toml`):
- First choice: Qwen3.5-2B-Base (Apache-2.0). Keep it fine-tunable (LoRA on the official weights).
- Challenger: Gemma 4 E2B (Apache 2.0).
- Optional Turkish-first candidates: Kumru-2B-Base (VNGRS), Bilge-1B-base (TÜBİTAK).
  Update (2026-12-11): the Bilge family launched, but Bilge-1B-base is still marked
  "stay tuned", with no date. Bilge-9B-base is out but too large for weak hospital
  laptops. No GGUF files are offered. The license (Bilge Community License) is
  Apache-2.0 plus extra terms: a "Built with Bilge" notice, and derived models must
  lead with our own name. Downloading needs a form with name and email.
Compare them on acceptance on held-out text, latency and RAM. Check each license
before use. Ask before downloading weights.

### Phase 6: Layer 2 semantic check
Runs on sentence completion or finalization, never per keystroke.
Model: Qwen3.5-2B, the instruct (post-trained) version, Apache-2.0. It is not the Base
model used for autocomplete. Try Qwen3.5-4B if 2B is too weak, and Gemma 4 E4B-it
(Apache 2.0) only if both fall short.
Give a small instruct model one Bulgular/Sonuç pair and ask a yes/no contradiction
question with constrained JSON output. Discard quotes not found in the report.
Compare against phase 4 data, adding injected contradictions that Layer 1 rules cannot
catch (e.g. reworded ones). Keep it off by default if false flags are too high.

## Working style
- Keep changes small and run `pytest` before saying a task is done.
- Do not invent medical rules or thresholds; list open questions instead.
- Ask before adding heavy dependencies.