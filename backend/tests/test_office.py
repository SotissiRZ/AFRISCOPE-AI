"""Lecture des fichiers Word, Excel, CSV et texte."""

import io
from datetime import date
from decimal import Decimal

import docx
import openpyxl
import pytest

from app.ingestion import loaders
from app.ingestion.chunking import Chunker
from app.ingestion.cleaning import clean_document
from app.ingestion.errors import FileTooLargeError, InvalidFileError, UnsupportedFileError
from app.ingestion.extractor import ElementKind
from app.ingestion.office import EXTRACTORS
from app.ingestion.preview import render
from app.rag.answering import page_label
from app.tools.calculation_tools import parse_budget_tables
from app.tools.deadline_tools import parse_deadlines

LIMITS = {"max_bytes": 5 * 1_048_576, "max_pages": 50}


def workbook() -> bytes:
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "Budget T2"
    sheet.append(["Suivi budgétaire 2026"])
    sheet.append([])
    sheet.append([None, "Poste", "Budget", "Réalisé", "Écart %"])
    sheet.append([None, "Ventes", 450_000_000, 472_500_000.00000006, 0.05])
    sheet.append([None, "Transport", 18_000_000, 21_600_000, 0.2])
    for row in sheet.iter_rows(min_row=4, min_col=3, max_col=4):
        for cell in row:
            cell.number_format = "#,##0"
    sheet["E4"].number_format = sheet["E5"].number_format = "0.0%"
    contracts = book.create_sheet("Contrats")
    contracts.append(["Fournisseur", "Échéance", "Préavis"])
    contracts.append(["Liaison Net", date(2027, 2, 14), "1 mois"])
    hidden = book.create_sheet("Salaires")
    hidden.append(["SECRET"])
    hidden.sheet_state = "hidden"
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def contents(file_type: str, data: bytes) -> list[str]:
    document = clean_document(EXTRACTORS[file_type].extract(data))
    return [chunk.content for chunk in Chunker().split(document.elements)]


def test_excel_tables_feed_the_budget_and_deadline_tools() -> None:
    budget, contracts = contents("xlsx", workbook())
    assert "Suivi budgétaire 2026" in budget and "472 500 000" in budget and "5 %" in budget
    [table] = parse_budget_tables(budget)
    assert [(line.label, line.variance, line.issues) for line in table.lines] == [
        ("Ventes", Decimal(22_500_000), ()),
        ("Transport", Decimal(3_600_000), ()),
    ]
    [deadline] = parse_deadlines(contracts)
    assert (deadline.due, deadline.notice_by) == (date(2027, 2, 14), date(2027, 1, 14))
    assert "SECRET" not in budget + contracts


@pytest.mark.parametrize("encoding", ["utf-8-sig", "cp1252", "utf-16"])
def test_csv_separator_and_encoding_are_detected(encoding: str) -> None:
    data = "Poste;Budget;Réalisé\nÉnergie, eau;85 000;93 500,50\n".encode(encoding)
    [content] = contents("csv", data)
    [table] = parse_budget_tables(content)
    assert table.lines[0].label == "Énergie, eau" and table.lines[0].actual == Decimal("93500.50")


def test_word_headings_and_tables_keep_their_order() -> None:
    source = docx.Document()
    source.add_heading("Procédure d'achats", 1)
    source.add_paragraph("Tout achat est approuvé.")
    table = source.add_table(rows=2, cols=2)
    for cell, text in zip(table._cells, ["Seuil", "Approbateur", "1 000 000", "DAF"], strict=True):
        cell.text = text
    source.add_heading("Exceptions", 2)
    source.add_paragraph("Les urgences.")
    buffer = io.BytesIO()
    source.save(buffer)
    elements = EXTRACTORS["docx"].extract(buffer.getvalue()).elements
    assert [(e.kind, e.heading_level) for e in elements] == [
        (ElementKind.HEADING, 1), (ElementKind.PARAGRAPH, None), (ElementKind.TABLE, None),
        (ElementKind.HEADING, 2), (ElementKind.PARAGRAPH, None),
    ]
    assert elements[2].rows == (("Seuil", "Approbateur"), ("1 000 000", "DAF"))


def test_markdown_structure_is_kept() -> None:
    text = "# Charte\nUne phrase\nsur deux lignes.\n- Premier\n- Second\n\n| A | B |\n|---|---|\n| 1 | 2 |\n"
    elements = clean_document(EXTRACTORS["md"].extract(text.encode())).elements
    assert [e.text for e in elements[:4]] == ["Charte", "Une phrase sur deux lignes.", "- Premier", "- Second"]
    assert elements[4].rows == (("A", "B"), ("1", "2"))


def test_preview_neutralizes_imported_html() -> None:
    document = EXTRACTORS["txt"].extract("# Titre\n<script>alert(1)</script>".encode())
    html = render('"><img src=x>.txt', document)
    assert "<script" not in html and "<img" not in html and 'id="page=1"' in html


def test_office_files_are_checked_before_import(monkeypatch: pytest.MonkeyPatch) -> None:
    data = workbook()
    assert loaders.validate_upload("a.xlsx", data, **LIMITS).file_type == "xlsx"
    with pytest.raises(UnsupportedFileError):
        loaders.validate_upload("a.docx", data, **LIMITS)
    with pytest.raises(UnsupportedFileError, match="mot de passe"):  # classeur chiffré
        loaders.validate_upload("a.xlsx", b"\xd0\xcf\x11\xe0" + b"\x00" * 100, **LIMITS)
    with pytest.raises(InvalidFileError):
        loaders.validate_upload("a.csv", b"MZ\x90\x00\x03", **LIMITS)
    monkeypatch.setattr(loaders, "MAX_UNPACKED_BYTES", 100)
    with pytest.raises(FileTooLargeError):
        loaders.validate_upload("a.xlsx", data, **LIMITS)


def test_location_depends_on_the_format() -> None:
    assert page_label("a.pdf", 2, 3) == "p. 2-3" and page_label("a.xlsx", 1, 1) == "feuille 1"
    assert page_label("a.docx", 1, 1) == ""
