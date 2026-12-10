# Testing and improving Layer 1 (the rule checks)

> **Türkçe özet:** Bu belge, rapor denetleyicisinin kural katmanını (Layer 1) test etmeniz ve
> Türkçe dil kurallarını düzeltmeniz için hazırlandı. Yapay zekâ (Layer 2) bu işin dışında.
> Gerçek hasta raporu kullanmayın; yalnızca uydurma cümleler yazın. Dil konularında
> (ekler, olumsuzluk, taraf sözcükleri, mesajların Türkçesi) karar sizde. Tıbbi konularda
> (hangi bulgular, ölçü sınırları) radyolog onayı gerekir.

This page is for a Turkish-speaking developer, and for the AI coding agent they work with.
It explains how Layer 1 reads a report, which files hold the Turkish language rules, and how
to change them safely. For the whole project, see [src/README.md](src/README.md) and the
project rules in [CLAUDE.md](CLAUDE.md).

## The task

Layer 1 is a set of fast rules that underline likely mistakes in a Turkish radiology report
while it is being typed. They were written by non-Turkish speakers from synthetic sentences.
Your job:

1. Try them with realistic (made-up) report sentences.
2. Find where the Turkish is handled wrongly: missed suffixes, negation forms, side words,
   clause boundaries, unnatural warning messages.
3. Fix what is language. Write down what is medicine (see [What needs a radiologist](#what-needs-a-radiologist)).

Out of scope: Layer 2 (`src/linter/semantic/`), autocomplete (`src/autocomplete/`), the
playground page and the editor.

## Setup

Needs Python 3.11 or newer and git. No AI model, no internet at runtime.

```bash
git clone https://github.com/reveltechnologies/Local-Radiology-Report-Copilot.git
cd Local-Radiology-Report-Copilot
python -m pip install -e ".[dev]"     # installs pytest; nothing else is needed
python -m pytest                      # all tests should pass (2 model tests are skipped)
```

On Windows, if `python` opens the Microsoft Store, install Python from python.org and tick
"Add Python to PATH".

## Try it in the browser

```bash
python -m playground --rules-only     # or double-click start-rules-test.bat on Windows
```

It opens `http://127.0.0.1:8765/` (use `--port 8766` if that port is taken). Choose the
patient's sex at the top, then type a report with `Bulgular:` and `Sonuç:` headings.
Warnings are underlined as you type, and their messages are listed on the page. Nothing
leaves your computer.

A report to start with (each line should give one warning):

```text
Bulgular:
Sağ böbrekte 5 mm taş izlendi.
Safra kesesinde taş izlenmedi.
Dalak boyutu 112 cm olarak ölçüldü.
Sonuç:
Sol böbrekte taş.
Kolelitiazis ile uyumlu olarak safra kesesinde taş mevcuttur.
```

Expected: `Sol` (side mismatch), `taş` in the second Sonuç line (negated in Bulgular),
`112 cm` (probably mm). With the patient set to male, type `Uterus normal.` to see the
sex check.

## How Layer 1 reads a report

Everything is in `src/`. The steps, in order:

1. **Sections** (`core/sections.py`): finds the headings Klinik Bilgi, Teknik, Bulgular,
   Sonuç / İzlenim at the start of a line.
2. **Sentences** (`core/sentences.py`): splits at `. ! ? …` and line breaks, but not at
   decimals (`2,5 cm`), abbreviations (`Dr.`, `yak.`) or ordinals (`3. lomber`).
3. **Clauses** (`linter/analysis.py`): splits each sentence at `, ; :` and before
   `ancak`, `fakat`, `ama`. Rules compare clauses, not whole sentences.
4. **Words** (`core/lexicon.py`, `word_key`): each word is compared in a simplified form:
   Turkish lowercase, then ASCII letters (`Böbreğinde` → `bobreginde`), no punctuation.
   That's why lists can be written with or without Turkish letters.
5. **What each clause contains:**
   - organs and findings from `linter/vocabulary.toml`. A word matches if it is a listed
     stem plus common Turkish suffixes (`_SUFFIX_RE` in `analysis.py`: plural, possessive,
     case, `-ki`, `-le`);
   - side words: `sağ`, `sol` and some case forms, and `bilateral` (`_SIDE_WORDS` in
     `lexicon.py`);
   - negation: `yok`, `değil` and their forms, or a verb with the `-ma/-me` negative suffix
     (`izlenmedi`, `saptanmamıştır`, `görülmemektedir`; `_NEGATION_SUFFIX_RE`);
   - hedge: "cannot be excluded" forms (`dışlanamaz`, `ekarte edilemez`; `_HEDGE_RE`). A
     hedged clause counts as neither negative nor positive.
6. **Rules** (`linter/rules/`) compare the clauses and return warnings. They never change
   the text.

When the analysis is unsure, it leaves things out, so the rules stay silent. A missed
error is better than a false warning on every report.

### The rules

| Rule | File | Warns when | Example |
| --- | --- | --- | --- |
| `laterality` | `rules/laterality.py` | The same organ **and** finding has another side in Sonuç than in Bulgular | Bulgular `Sağ böbrekte taş`, Sonuç `Sol böbrekte taş` |
| `negation` | `rules/negation.py` | A finding negated in Bulgular is stated as present in Sonuç | Bulgular `Taş izlenmedi`, Sonuç `Taş mevcuttur` |
| `sex_anatomy` | `rules/sex_anatomy.py` | Female patient with prostat or seminal vezikül; male patient with uterus, over or endometrium | Male patient, `Uterus normal` |
| `measurement_unit` / `measurement_range` | `rules/measurements.py`, `linter/measurements.py` | A value outside its limit in `limits.toml`; "unit" if swapping mm and cm would fix it | `Dalak boyutu 112 cm` |
| `spelling` | `rules/spelling.py`, `linter/spelling.py` | A word is almost a term in `core/terms.txt` | `kolelitiyazis` (kolelitiazis) |

The warning messages are written in each rule file (for example `"Taraf uyumsuzluğu: ..."`).

## Where to change what

| What | File | Who decides |
| --- | --- | --- |
| Side words (`sağında`, `her iki`, …) | `src/core/lexicon.py`, `_SIDE_WORDS` | You |
| Negation words and endings | `src/core/lexicon.py`, `_NEGATION_WORDS`, `_NEGATION_SUFFIX_RE` | You |
| Hedge forms ("cannot be excluded") | `src/core/lexicon.py`, `_HEDGE_RE` | You |
| Noun suffixes accepted after a stem | `src/linter/analysis.py`, `_SUFFIX_RE` | You |
| Words that start a new clause | `src/linter/analysis.py`, `_CLAUSE_STARTERS` | You |
| Spellings and stem changes of an organ or finding (`böbrek` → `böbreğ`) | `src/linter/vocabulary.toml`, `forms` | You |
| Wording of the warning messages | `src/linter/rules/*.py` | You |
| Sentence splitting and abbreviations | `src/core/sentences.py` | You |
| Correct spellings of medical terms (spelling rule and word completion) | `src/core/terms.txt` | You; a radiologist for doubtful terms |
| Everyday report words that must never be flagged | `src/core/common_words.txt` | You |
| Which organs and findings exist, synonyms (`kolelitiazis` = gallstone) | `src/linter/vocabulary.toml` | Radiologist |
| Which organs are female-only or male-only | `vocabulary.toml`, `[sex_specific]` | Radiologist |
| Measurement limits | `src/linter/limits.toml` | Radiologist |

`vocabulary.toml` and `limits.toml` are plain text files with comments at the top that
explain the format. Editing them needs no programming.

**Note:** `core/lexicon.py` is also used by autocomplete, to stop it from suggesting sides
and negations. A new side or negation word makes autocomplete more careful, which is fine.
Run the whole test suite after changing it.

### What needs a radiologist

Speaking Turkish is enough to say whether `sağında` is a side word. It is not enough to say
that a spleen of 160 mm is too big, or that `kolelitiazis` means the same as `safra kesesinde
taş`. CLAUDE.md says: "Do not invent medical rules or thresholds; list open questions
instead." Put such points in a list for a radiologist rather than in the code. Keep
`verified = false` on every limit until a radiologist has checked it.

## Gaps found so far (check these first)

Tried on 2026-12-10 with the current code. Each is a question for you, not a decided bug:

| Text | What happens now | Question |
| --- | --- | --- |
| `sağında`, `solunda`, `bilateralde` | Not seen as side words | Add them? Other forms? |
| `her iki böbrekte` | Not seen as both sides | Should `her iki` count as bilateral? |
| `taş ekarte edildi`, `taş dışlandı` | Seen as **present**, not negated | Do these mean "ruled out" (negation)? |
| `negatif`, `olağan`, `normal` | Not negations | Should any of them negate a finding in the same clause? |
| Clause starters | Only `ancak`, `fakat`, `ama` | Should `ve`, `olup`, `ise`, `ile birlikte` start a new clause? |
| `Sağ altıncı kotta deplase olmayan kırık izlendi.` then Sonuç `Sağ altıncı kot fraktürü.` | False negation warning: `olmayan` is read as denying the fracture | A negative participle (`olmayan`, `izlenmeyen`) describes a noun; the verb `izlendi` is positive. How should the rule tell them apart? |

For the spelling rule (added after your first feedback): which common typos of typists does
it miss, and which correct words does it flag? A correct word that is flagged usually
belongs in `core/common_words.txt`; a missing term goes in `core/terms.txt`.

More things worth testing: unusual suffix chains (`böbreklerindeki`), consonant changes
(`kalsifikasyonu`, `nodülü`), and typing without Turkish letters (`sag bobrekte`).

## How to make a change

1. Make a branch: `git checkout -b layer1-<topic>`.
2. **Write a failing test first.** Tests are in `tests/`, one file per rule
   (`test_rule_laterality.py`, `test_rule_negation.py`, …) plus `test_lexicon.py` for word
   lists and `test_linter_analysis.py` for clauses. A test looks like this:

   ```python
   from linter_helpers import flagged, issues, report

   def test_ekarte_edildi_is_a_negation() -> None:
       text = report("Safra kesesinde taş ekarte edildi.", "Safra kesesinde taş mevcuttur.")
       assert flagged(text, "negation") == ["taş"]
   ```

   `report(bulgular, sonuc)` builds a small report; `flagged` returns the underlined words.
   Add a test that must **not** warn as well, so the change doesn't cause false warnings.
3. Change the code or the TOML file until the test passes.
4. Run everything:

   ```bash
   python -m pytest
   python -m eval --reports 500 --seed 0    # Layer 1 scores on synthetic reports
   ```

   The eval scores (in `src/README.md`, section "Linter") should not drop. False flags per
   clean report should stay at 0.00.
5. Push the branch and open a pull request. Describe each change in a sentence, with an
   example.

## Rules for you and your AI agent

From [CLAUDE.md](CLAUDE.md). Give that file to your agent before it starts.

- **No real patient text anywhere:** not in tests, commits, issues or chat with an online AI.
  Make up sentences.
- The linter only warns. It never changes the report.
- Don't change the function signatures `lint(report, context)` and `Issue`. The editor
  depends on them.
- Warning messages and report text are in Turkish; code, comments and docs in English.
- Keep changes small, one topic per pull request, and run `pytest` before saying it's done.
- Don't add new packages without asking.

## Reporting a problem without fixing it

If you don't want to change the code, send one line per problem:

| Sentence(s) typed | Patient sex | What happened | What should happen |
| --- | --- | --- | --- |
| Bulgular `...` / Sonuç `...` | F / M / – | No warning / wrong warning / bad Turkish | ... |

Both kinds of mistake matter: errors the rules miss, and warnings on correct text.
