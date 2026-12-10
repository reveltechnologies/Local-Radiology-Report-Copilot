"""Generator of correct synthetic radiology reports (abdomen/thorax CT style).

All sentences are invented for testing. They are meant to be internally consistent
(no error a rule should flag), not clinically realistic. While writing a report the
generator records where each error could be injected (see `eval.inject`).
"""

from __future__ import annotations

import random
import re
import string
from dataclasses import dataclass, field

from core.normalize import turkish_lower
from core.terms import load_terms
from core.types import ReportContext
from eval.inject import Injection

# --- sentence catalogue ------------------------------------------------------------
# Lateral findings: "side" is the side word, "size" a number in mm, "organ" a
# sex-specific organ word (only where `sex` is set).
LATERAL = [
    {"bul": "{side} böbrekte {size} {unit} çaplı basit kist izlendi.", "son": "{side} böbrekte basit kist.", "sizes": (5, 40)},
    {"bul": "{side} böbrek alt polde {size} {unit} taş izlendi.", "son": "{side} böbrekte taş.", "sizes": (3, 15)},
    {"bul": "{side} akciğer üst lobda {size} {unit} nodül izlendi.", "son": "{side} akciğerde nodül.", "sizes": (4, 20)},
    {"bul": "{side} adrenal bezde {size} {unit} nodül izlendi.", "son": "{side} adrenal nodül.", "sizes": (8, 30)},
    {"bul": "{side} {organ} {size} {unit} kist izlendi.", "son": "{side} {organ} kisti.", "sizes": (10, 40),
     "sex": "F", "organ_bul": "overde", "organ_son": "over"},
]

# Findings negated in Bulgular. "son" repeats the negation in Sonuç; "contra" asserts it.
# "reword" asserts it in other words (a synonym, a medical term or another spelling), so
# that the Layer 1 rules, which match the finding's own word, cannot see it. Synthetic
# test sentences, not reviewed by a radiologist.
NEGATED = [
    {"bul": "Batın içi {finding} {neg}.", "finding": "serbest sıvı",
     "son": "{finding} izlenmedi.", "son_finding": "Serbest sıvı",
     "contra": "Batında {finding} mevcuttur.",
     "reword": "Batında asit ile uyumlu görünüm."},
    {"bul": "Böbreklerde {finding} {neg}.", "finding": "hidronefroz",
     "son": "{finding} izlenmedi.", "son_finding": "Hidronefroz",
     "contra": "{finding} mevcuttur.", "contra_finding": "Hidronefroz",
     "reword": "Toplayıcı sistemlerde belirgin dilatasyon mevcuttur."},
    {"bul": "Plevral {finding} {neg}.", "finding": "efüzyon",
     "son": "Plevral {finding} izlenmedi.", "contra": "Plevral {finding} mevcuttur.",
     "reword": "Hidrotoraks mevcuttur."},
    {"bul": "Safra kesesinde {finding} {neg}.", "finding": "taş",
     "son": "Safra kesesinde {finding} izlenmedi.", "contra": "Safra kesesinde {finding} izlendi.",
     "reword": "Kolelitiazis mevcuttur."},
    {"bul": "Batın içinde {finding} {neg}.", "finding": "apse",
     "son": "{finding} izlenmedi.", "son_finding": "Apse",
     "contra": "Batın içinde {finding} mevcuttur.",
     "reword": "Batın içinde abse ile uyumlu koleksiyon mevcuttur."},
]
NEGATIONS = ["izlenmedi", "saptanmadı", "yoktur"]
DROPPED = {"izlenmedi": "izlendi"}

NORMALS = [
    "Karaciğer boyutu normal olup parankim dansitesi homojendir.",
    "Pankreas doğal görünümdedir.",
    "Mesane duvarı düzgündür.",
    "Batın içi yağlı planlar doğaldır.",
    "Mediastinal yapılar doğaldır.",
]
SEX_NORMALS = {
    "F": ["{a} ve {b} doğal görünümdedir.", ("Uterus", "overler")],
    "M": ["{a} boyutu normaldir. {b} doğaldır.", ("Prostat", "Seminal veziküller")],
}
SPLEEN = "Dalak boyutu {size} {unit} olarak ölçüldü."
CLINICAL = ["Karın ağrısı.", "Kontrol.", "Öksürük ve ateş.", "Kilo kaybı."]
TECHNIQUE = ["Kontrastlı abdomen BT incelemesi yapıldı.", "Kontrastsız toraks ve abdomen BT incelemesi yapıldı."]
HEADINGS = {
    "klinik": ["KLİNİK BİLGİ:", "Klinik bilgi:", "KLINIK BILGI:"],
    "teknik": ["TEKNİK:", "Teknik:"],
    "bulgular": ["BULGULAR:", "Bulgular:"],
    "sonuc": ["SONUÇ:", "Sonuç:", "İZLENİM:", "Sonuç / İzlenim:"],
}


@dataclass(frozen=True, slots=True)
class SyntheticReport:
    text: str
    context: ReportContext
    injections: tuple[Injection, ...]


@dataclass
class _Writer:
    """Builds the report text and remembers the spans of template fields."""

    parts: list[str] = field(default_factory=list)
    length: int = 0

    def write(self, text: str) -> None:
        self.parts.append(text)
        self.length += len(text)

    def sentence(self, template: str, **values: str) -> dict[str, tuple[int, int]]:
        spans: dict[str, tuple[int, int]] = {}
        for literal, name, _, _ in string.Formatter().parse(template):
            self.write(literal)
            if name is not None:
                spans[name] = (self.length, self.length + len(values[name]))
                self.write(values[name])
        return spans

    @property
    def text(self) -> str:
        return "".join(self.parts)


def generate_reports(n: int, seed: int = 0) -> list[SyntheticReport]:
    rng = random.Random(seed)
    return [_generate(rng) for _ in range(n)]


def _generate(rng: random.Random) -> SyntheticReport:
    sex = rng.choice(["F", "M"])
    w = _Writer()
    injections: list[Injection] = []
    sex_spans: list[tuple[int, int]] = []

    w.write(f"{rng.choice(HEADINGS['klinik'])} {rng.choice(CLINICAL)}\n")
    w.write(f"{rng.choice(HEADINGS['teknik'])} {rng.choice(TECHNIQUE)}\n")
    w.write(f"{rng.choice(HEADINGS['bulgular'])}\n")

    lateral = rng.sample([f for f in LATERAL if f.get("sex", sex) == sex], k=rng.randint(1, 3))
    negated = rng.sample(NEGATED, k=rng.randint(1, 3))
    sides = {id(f): rng.choice(["Sağ", "Sol"]) for f in lateral}

    # Bulgular: findings, negations, normal statements and the spleen, shuffled.
    items: list[tuple[str, dict]] = (
        [("lateral", f) for f in lateral]
        + [("negated", f) for f in negated]
        + [("normal", {"text": t}) for t in rng.sample(NORMALS, k=2)]
        + [("spleen", {}), ("sex", {})]
    )
    rng.shuffle(items)
    for kind, item in items:
        if kind == "lateral":
            spans = w.sentence(
                item["bul"], side=sides[id(item)], size=str(rng.randint(*item["sizes"])),
                unit="mm", organ=item.get("organ_bul", ""),
            )
            injections.append(_unit_injection(spans, "cm"))
            if "organ" in spans and item.get("sex"):
                sex_spans.append(spans["organ"])
        elif kind == "negated":
            w.sentence(item["bul"], finding=item["finding"], neg=rng.choice(NEGATIONS))
        elif kind == "normal":
            w.write(item["text"])
        elif kind == "spleen":
            size = f"{rng.randint(8, 13)},{rng.randint(0, 9)}"
            spans = w.sentence(SPLEEN, size=size, unit="cm")
            injections.append(_unit_injection(spans, "mm"))
        elif kind == "sex":
            template, (a, b) = SEX_NORMALS[sex]
            spans = w.sentence(template, a=a, b=b)
            sex_spans += [spans["a"], spans["b"]]
        w.write(rng.choice([" ", "\n"]))

    # Sonuç: one conclusion per lateral finding, and some repeated negations.
    w.write(f"\n{rng.choice(HEADINGS['sonuc'])}\n")
    for item in lateral:
        side = sides[id(item)]
        spans = w.sentence(item["son"], side=side, organ=item.get("organ_son", ""))
        other = "Sol" if side == "Sağ" else "Sağ"
        start, end = spans["side"]
        injections.append(Injection("swap_side", "laterality", start, end, other, ((start, start + len(other)),)))
        if "organ" in spans and item.get("sex"):
            sex_spans.append(spans["organ"])
        w.write("\n")
    for item in negated:
        if rng.random() < 0.5:
            continue
        finding = item.get("son_finding", item["finding"])
        spans = w.sentence(item["son"], finding=finding)
        neg_start = spans["finding"][1] + 1  # "<finding> izlenmedi."
        neg_end = neg_start + len("izlenmedi")
        injections.append(
            Injection("drop_negation", "negation", neg_start, neg_end, DROPPED["izlenmedi"], (spans["finding"],))
        )
        w.write("\n")
    if not lateral:
        w.write("Akut patoloji saptanmadı.\n")

    text = w.text
    end_of_sonuc = len(text.rstrip("\n"))
    for item in negated:
        injections.append(_contradiction(item, end_of_sonuc))
    for item in negated:  # after the others, so earlier reports and injections stay the same
        injections.append(_reworded(item, end_of_sonuc))
    if sex_spans:
        injections.append(Injection("swap_sex", "sex_anatomy", 0, 0, "", tuple(sex_spans), flip_sex=True))
    typo = _misspelling(text)  # uses no random numbers, so the other reports stay the same
    if typo is not None:
        injections.append(typo)

    return SyntheticReport(text, ReportContext(patient_sex=sex), tuple(injections))


_TERMS = frozenset(load_terms())


def _misspelling(text: str) -> Injection | None:
    """Swap two neighbouring letters in the middle of the first known term in Bulgular."""
    start_of_bulgular = turkish_lower(text).find("bulgular")
    for match in re.finditer(r"\w+", text[start_of_bulgular:]):
        word = match.group()
        if len(word) < 6 or turkish_lower(word) not in _TERMS:
            continue
        middle = len(word) // 2
        if word[middle - 1] == word[middle]:
            continue
        typo = word[: middle - 1] + word[middle] + word[middle - 1] + word[middle + 1 :]
        start = start_of_bulgular + match.start()
        return Injection("misspell", "spelling", start, start + len(word), typo, ((start, start + len(word)),))
    return None


def _unit_injection(spans: dict[str, tuple[int, int]], new_unit: str) -> Injection:
    start, end = spans["unit"]
    return Injection("change_unit", "measurement", start, end, new_unit, ((spans["size"][0], end),))


def _contradiction(item: dict, at: int) -> Injection:
    finding = item.get("contra_finding", item["finding"])
    w = _Writer()
    w.write(" ")
    spans = w.sentence(item["contra"], finding=finding)
    start, end = spans["finding"]
    return Injection("contradict_conclusion", "negation", at, at, w.text, ((at + start, at + end),))


def _reworded(item: dict, at: int) -> Injection:
    sentence = item["reword"]
    return Injection(
        "reworded_contradiction", "semantic", at, at, " " + sentence, ((at + 1, at + 1 + len(sentence)),)
    )
