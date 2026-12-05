# Test fixtures

Every report in this folder is **synthetic**: it was written by hand for testing and
describes no real patient. Never add real or merely de-identified clinical reports here.
Real data belongs in the gitignored `data/` folder.

| File | What it exercises |
| --- | --- |
| `bt_abdomen_full.txt` | All four headings, decimal commas, a side mentioned in both Bulgular and Sonuç |
| `mr_lomber_no_headings.txt` | No headings at all, ordinal numbers (`3. lomber`) |
| `bt_kranial_missing_sonuc.txt` | A title line before the first heading, mixed-case headings, abbreviations, no Sonuç |
| `bt_toraks_ascii_izlenim.txt` | Headings typed without Turkish letters (`KLINIK BILGI`, `IZLENIM`), list markers |
