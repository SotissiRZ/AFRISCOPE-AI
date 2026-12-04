import subprocess

import numpy as np
import pymupdf
import pytest

from app.ingestion import ocr
from app.ingestion.errors import ExtractionError
from app.ingestion.extractor import ElementKind, PdfExtractor, is_ocr
from scripts.pdf_builder import PdfBuilder, scanned_pdf

ROWS = [
    ["Poste", "Budget", "Réalisé"],
    ["Achats", "310 000 000", "334 800 000"],
    ["Marketing", "6 000 000", "4 200 000"],
    ["Écart", "-840 000", "-1 800 000"],
]


def test_reads_text_and_tables_of_scanned_pages() -> None:
    """Première page en texte, deuxième numérisée : chacune garde son numéro."""
    text = PdfBuilder().paragraph("Les factures ont été réglées dans les délais. " * 5).build()
    scan = PdfBuilder().heading("Budget du trimestre", 1).paragraph("Montants en francs CFA.").table(ROWS).build()
    mixed = pymupdf.open(stream=text, filetype="pdf")
    mixed.insert_pdf(pymupdf.open(stream=scanned_pdf(scan), filetype="pdf"))

    document = PdfExtractor().extract(mixed.tobytes())

    assert is_ocr(document.extractor)
    assert "réglées dans les délais" in document.pages[0].elements[0].text
    second = document.pages[1].elements
    assert [e.text for e in second if e.kind is ElementKind.HEADING] == ["Budget du trimestre"]
    [table] = [e for e in second if e.kind is ElementKind.TABLE]
    assert table.rows == tuple(tuple(row) for row in ROWS)
    assert table.page_number == 2


def test_ordinary_pdf_does_not_start_the_reader(monkeypatch) -> None:
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("OCR inutile"))
    document = PdfExtractor().extract(PdfBuilder().paragraph("Texte court.").blank_page().build())
    assert not is_ocr(document.extractor)


def test_reader_failure_is_explained() -> None:
    with pytest.raises(ExtractionError, match="numérisé"):
        ocr.read_scans(b"pas un pdf", [0])


def test_only_straight_lines_are_erased() -> None:
    image = np.full((600, 1000), 230, np.uint8)
    image[100:103, 50:950] = 20  # trait
    image[300:340, 50:950:8] = 20  # lettres serrées
    image[300:340, 51:950:8] = 20
    letters = image[290:350].copy()

    [line] = ocr.erase_lines(image)

    assert line[1] == pytest.approx(101.5, abs=2)
    assert (image[90:110] == 230).all()
    assert (image[290:350] == letters).all()
