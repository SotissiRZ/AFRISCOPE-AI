import pytest

from app.ingestion.errors import InvalidFileError
from app.ingestion.extractor import ElementKind, ExtractedDocument, PdfExtractor
from scripts.pdf_builder import PdfBuilder

BUDGET_ROWS = [
    ["Poste", "Budget", "Réalisé"],
    ["Achats", "12 000 000", "13 500 000"],
    ["Salaires", "8 000 000", "7 900 000"],
]


@pytest.fixture(scope="module")
def document() -> ExtractedDocument:
    builder = PdfBuilder(title="Rapport financier T1")
    builder.heading("Rapport financier T1 2026", 1)
    builder.paragraph("Les factures fournisseurs ont été réglées dans les délais. " * 10)
    builder.heading("1. Budget et réalisation", 2)
    builder.paragraph("Le tableau compare le budget et le réalisé.")
    builder.table(BUDGET_ROWS)
    builder.heading("1.1 Détail des achats", 3).paragraph("Hausse du carburant.")
    builder.blank_page().page_break()
    builder.heading("2. Trésorerie", 2).paragraph("La trésorerie reste stable.")
    return PdfExtractor().extract(builder.build())


def test_keeps_page_numbers_and_metadata(document: ExtractedDocument) -> None:
    assert document.page_count == 3
    assert document.title == "Rapport financier T1"
    assert document.extractor.startswith("pymupdf-")
    assert {e.page_number for e in document.elements} == {1, 3}


def test_flags_pages_without_text_for_ocr(document: ExtractedDocument) -> None:
    assert document.pages_without_text == [2]


def test_detects_heading_hierarchy(document: ExtractedDocument) -> None:
    headings = [
        (e.text, e.heading_level) for e in document.elements if e.kind is ElementKind.HEADING
    ]
    assert headings == [
        ("Rapport financier T1 2026", 1),
        ("1. Budget et réalisation", 2),
        ("1.1 Détail des achats", 3),
        ("2. Trésorerie", 2),
    ]


def test_extracts_table_rows_once(document: ExtractedDocument) -> None:
    tables = [e for e in document.elements if e.kind is ElementKind.TABLE]
    assert len(tables) == 1
    assert tables[0].rows == tuple(tuple(r) for r in BUDGET_ROWS)
    assert tables[0].text.startswith("| Poste | Budget | Réalisé |\n|---|---|---|")
    # Les cellules ne doivent pas être dupliquées dans les paragraphes.
    paragraphs = " ".join(e.text for e in document.elements if e.kind is ElementKind.PARAGRAPH)
    assert "13 500 000" not in paragraphs


def test_preserves_reading_order(document: ExtractedDocument) -> None:
    kinds = [e.kind for e in document.elements if e.page_number == 1]
    table_pos = kinds.index(ElementKind.TABLE)
    texts = [e.text for e in document.elements if e.page_number == 1]
    assert texts[table_pos - 1] == "Le tableau compare le budget et le réalisé."
    assert texts[table_pos + 1] == "1.1 Détail des achats"


def test_rejects_unreadable_bytes() -> None:
    with pytest.raises(InvalidFileError):
        PdfExtractor().extract(b"pas un pdf")
