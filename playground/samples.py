"""Synthetic reports to load in the playground. Invented text, not clinically reviewed."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class Sample:
    id: str
    name: str  # Turkish, shown in the page
    text: str = field(repr=False)
    context: dict[str, str]


_CONTEXT = {"patient_sex": "F", "modality": "BT", "body_part": "abdomen"}

SAMPLES = (
    Sample(
        "rules",
        "Kuralların bulduğu hatalar",
        """\
Klinik bilgi: Karın ağrısı.
Teknik: Kontrastlı abdomen BT incelemesi yapıldı.

Bulgular:
Karaciğer boyutu normal olup parankim dansitesi homojendir.
Dalak boyutu 112 cm olarak ölçüldü.
Sağ böbrekte 12 mm çaplı basit kist izlendi.
Safra kesesinde taş saptanmadı.
Prostat boyutu normaldir.

Sonuç:
Sol böbrekte basit kist.
Safra kesesinde taş izlendi.
""",
        _CONTEXT,
    ),
    Sample(
        "reworded",
        "Yalnızca yapay zekânın bulabileceği çelişki",
        """\
Klinik bilgi: Karın ağrısı.
Teknik: Kontrastlı abdomen BT incelemesi yapıldı.

Bulgular:
Sağ böbrekte 12 mm çaplı basit kist izlendi.
Safra kesesinde taş saptanmadı.
Pankreas doğal görünümdedir.

Sonuç:
Sağ böbrekte basit kist.
Kolelitiazis mevcuttur.
""",
        _CONTEXT,
    ),
    Sample(
        "clean",
        "Hatasız rapor",
        """\
Klinik bilgi: Kontrol.
Teknik: Kontrastlı abdomen BT incelemesi yapıldı.

Bulgular:
Karaciğer boyutu normal olup parankim dansitesi homojendir.
Dalak boyutu 11,2 cm olarak ölçüldü.
Sağ böbrekte 12 mm çaplı basit kist izlendi.
Batın içi serbest sıvı izlenmedi.

Sonuç:
Sağ böbrekte basit kist.
""",
        _CONTEXT,
    ),
)
