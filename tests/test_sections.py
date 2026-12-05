"""Tests for section splitting: heading variants, Turkish casing, missing headings."""

from pathlib import Path

from core.sections import parse_report
from core.types import SectionKind

FIXTURES = Path(__file__).parent / "fixtures"


def load(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def body(text: str, section) -> str:
    return text[section.body.start : section.body.end]


def test_full_report_has_all_sections_in_order() -> None:
    text = load("bt_abdomen_full.txt")
    report = parse_report(text)
    assert [s.kind for s in report.sections] == [
        SectionKind.KLINIK_BILGI,
        SectionKind.TEKNIK,
        SectionKind.BULGULAR,
        SectionKind.SONUC,
    ]
    assert body(text, report.section(SectionKind.KLINIK_BILGI)) == "Karın ağrısı."
    assert body(text, report.section(SectionKind.SONUC)) == "Sağ böbrekte basit kist."
    bulgular = report.section(SectionKind.BULGULAR)
    assert len(bulgular.sentences) == 6
    assert bulgular.sentences[1].text == "Sağ böbrekte 2,5 cm çaplı basit kist izlendi."


def test_heading_spans_point_at_original_text() -> None:
    text = load("bt_abdomen_full.txt")
    report = parse_report(text)
    headings = [text[s.heading.start : s.heading.end] for s in report.sections]
    assert headings == ["KLİNİK BİLGİ:", "TEKNİK:", "BULGULAR:", "SONUÇ:"]


def test_no_headings_gives_one_unlabelled_section() -> None:
    text = load("mr_lomber_no_headings.txt")
    report = parse_report(text)
    assert len(report.sections) == 1
    only = report.sections[0]
    assert only.kind is None
    assert only.heading is None
    assert body(text, only) == text.strip()
    assert [s.text for s in only.sentences] == [
        "L4-5 düzeyinde diffüz disk taşması izlendi.",
        "L5-S1 düzeyinde sağ paramedian protrüzyon mevcuttur.",
        "3. lomber vertebra korpusunda hemanjiyom ile uyumlu sinyal değişikliği izlendi.",
    ]
    assert report.section(SectionKind.BULGULAR) is None


def test_missing_sonuc_and_title_before_first_heading() -> None:
    text = load("bt_kranial_missing_sonuc.txt")
    report = parse_report(text)
    assert [s.kind for s in report.sections] == [
        None,
        SectionKind.KLINIK_BILGI,
        SectionKind.BULGULAR,
    ]
    assert body(text, report.sections[0]) == "Kranial BT"
    assert report.section(SectionKind.SONUC) is None
    assert report.section(SectionKind.TEKNIK) is None
    assert [s.text for s in report.section(SectionKind.BULGULAR).sentences] == [
        "İnceleme Dr. Kaya'nın talebi üzerine yapıldı.",
        "Lateral ventriküller simetriktir.",
        "Sol frontalde yak. 4,5 mm boyutunda kalsifikasyon izlendi.",
        "Orta hat yapıları yerindedir.",
    ]


def test_headings_typed_without_turkish_letters() -> None:
    text = load("bt_toraks_ascii_izlenim.txt")
    report = parse_report(text)
    assert [s.kind for s in report.sections] == [
        SectionKind.KLINIK_BILGI,
        SectionKind.BULGULAR,
        SectionKind.SONUC,
    ]
    assert [s.text for s in report.section(SectionKind.BULGULAR).sentences] == [
        "Sağ akciğer üst lobda 6 mm nodül izlendi.",
        "Plevral efüzyon saptanmadı.",
        "Mediastinal lenf nodu büyümesi yoktur.",
    ]


def test_heading_variants() -> None:
    for heading in ["Sonuç:", "SONUÇ :", "sonuc:", "İzlenim:", "Sonuç / İzlenim:", "SONUÇ/İZLENİM"]:
        text = f"Bulgular: Kist izlendi.\n{heading}\nKist."
        report = parse_report(text)
        sonuc = report.section(SectionKind.SONUC)
        assert sonuc is not None, heading
        assert body(text, sonuc) == "Kist.", heading
        assert text[sonuc.heading.start : sonuc.heading.end] == heading.rstrip(), heading


def test_indented_heading() -> None:
    report = parse_report("   Bulgular:  Kist izlendi.")
    assert report.sections[0].kind is SectionKind.BULGULAR


def test_heading_word_starting_a_sentence_is_not_a_heading() -> None:
    text = "Bulgular arasında kist izlendi.\nTeknik olarak yeterli inceleme.\nSonuçta kist."
    report = parse_report(text)
    assert len(report.sections) == 1
    assert report.sections[0].kind is None


def test_empty_section_body() -> None:
    text = "Bulgular:\nSonuç: Kist."
    report = parse_report(text)
    bulgular = report.section(SectionKind.BULGULAR)
    assert bulgular.body.start == bulgular.body.end
    assert bulgular.sentences == ()
    assert body(text, report.section(SectionKind.SONUC)) == "Kist."


def test_decomposed_heading_maps_to_original_offsets() -> None:
    text = "Bulgular: Kist.\nSonuç: Kist."
    report = parse_report(text)
    sonuc = report.section(SectionKind.SONUC)
    assert text[sonuc.heading.start : sonuc.heading.end] == "Sonuç:"
    assert body(text, sonuc) == "Kist."


def test_repeated_heading_keeps_both_sections() -> None:
    text = "Bulgular: A normal.\nBulgular: B normal."
    report = parse_report(text)
    assert len(report.sections_of(SectionKind.BULGULAR)) == 2
    assert report.section(SectionKind.BULGULAR).sentences[0].text == "A normal."


def test_empty_report() -> None:
    assert parse_report("").sections == ()
    assert parse_report("  \n ").sections == ()


def test_sentences_stay_inside_their_section() -> None:
    for path in FIXTURES.glob("*.txt"):
        text = path.read_text(encoding="utf-8")
        report = parse_report(text)
        for section in report.sections:
            for sentence in section.sentences:
                assert section.body.start <= sentence.start < sentence.end <= section.body.end
                assert text[sentence.start : sentence.end] == sentence.text
        assert list(report.sentences) == [s for sec in report.sections for s in sec.sentences]
