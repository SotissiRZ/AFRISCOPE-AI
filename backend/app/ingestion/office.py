"""Extraction des formats autres que PDF : Word, Excel, CSV, texte et Markdown.

Ces formats n'ont pas de pages. Excel fait exception : chaque feuille visible compte pour
une page, ce qui permet de citer « feuille 2 ».

Limites connues : une formule jamais calculée par Excel n'a pas de valeur, les images et
zones de texte sont ignorées.
"""

import csv
import io
import re
from collections.abc import Iterable, Iterator
from datetime import date, datetime
from decimal import Decimal

import docx
import openpyxl
from docx.table import Table

from app.ingestion.errors import FileTooLargeError, InvalidFileError
from app.ingestion.extractor import (
    Element,
    ElementKind,
    ExtractedDocument,
    ExtractedPage,
    Extractor,
    PdfExtractor,
    rows_to_markdown,
)

MAX_ROWS = 20_000  # au-delà, l'indexation sur CPU prendrait plusieurs dizaines de minutes

Row = list[str]


def decode_text(data: bytes) -> str:
    """UTF-8, UTF-16 avec indicateur, ou Windows-1252 (fichiers enregistrés par Excel)."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        encodings = ["utf-16"]
    elif b"\x00" in data:
        encodings = []
    else:
        encodings = ["utf-8-sig", "cp1252"]
    for encoding in encodings:
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise InvalidFileError("Ce fichier n'est pas un texte lisible.")


def _document(pages: Iterable[list[Element]], version: str, title: str | None = None) -> ExtractedDocument:
    numbered = tuple(ExtractedPage(i, tuple(elements)) for i, elements in enumerate(pages, start=1))
    return ExtractedDocument(numbered, title, version)


def _table(rows: list[Row], page: int) -> Element:
    width = max(map(len, rows))
    cells = tuple(tuple(row + [""] * (width - len(row))) for row in rows)
    return Element(ElementKind.TABLE, rows_to_markdown(cells), page, rows=cells)


# --- Feuilles de calcul -------------------------------------------------------------------


def _blocks(rows: Iterable[Row]) -> Iterator[list[Row]]:
    """Groupes de lignes séparés par une ligne vide."""
    block: list[Row] = []
    for count, row in enumerate(rows, start=1):
        if count > MAX_ROWS:
            raise FileTooLargeError(f"Plus de {MAX_ROWS} lignes : découpez le fichier, par exemple par année.")
        if any(row):
            block.append(row)
        elif block:
            yield block
            block = []
    if block:
        yield block


def sheet_elements(rows: Iterable[Row], page: int) -> list[Element]:
    """Titres et notes deviennent du texte ; le reste, des tableaux sans colonne vide."""
    elements: list[Element] = []
    for block in _blocks(rows):
        while block and sum(map(bool, block[0])) == 1:
            elements.append(Element(ElementKind.PARAGRAPH, "".join(block.pop(0)), page))
        if not block:
            continue
        used = [i for i in range(max(map(len, block))) if any(i < len(row) and row[i] for row in block)]
        table = [[row[i] if i < len(row) else "" for i in used] for row in block]
        if len(table) > 1:
            elements.append(_table(table, page))
        else:
            elements.append(Element(ElementKind.PARAGRAPH, " : ".join(filter(None, table[0])), page))
    return elements


def _number(value: float | Decimal, number_format: str) -> str:
    percent = "%" in number_format
    # Arrondi : efface les traces de calcul binaire (334 799 999,99999994).
    text = f"{round(value * 100 if percent else value, 6):,.6f}".rstrip("0").rstrip(".")
    grouped = "#,##" in number_format or "# ##" in number_format
    text = text.replace(",", " " if grouped else "").replace(".", ",")
    return f"{text} %" if percent else text


def format_value(value: object, number_format: str = "") -> str:
    """Valeur d'une cellule ou d'une colonne de base de données, au format français."""
    if value is None or isinstance(value, bytes):
        return ""
    if isinstance(value, bool):
        return "Oui" if value else "Non"
    if isinstance(value, int | float | Decimal):
        return _number(value, number_format)
    if isinstance(value, datetime):
        return value.strftime("%d/%m/%Y %H:%M" if value.hour or value.minute else "%d/%m/%Y")
    if isinstance(value, date):
        return value.strftime("%d/%m/%Y")
    return str(value).strip()


class XlsxExtractor:
    version = f"openpyxl-{openpyxl.__version__}"

    def extract(self, data: bytes) -> ExtractedDocument:
        try:
            book = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        except Exception as exc:
            raise InvalidFileError("Classeur Excel corrompu ou illisible.") from exc
        pages = []
        # Une feuille masquée a été retirée de la vue par son auteur : elle n'est pas lue.
        for number, sheet in enumerate((s for s in book.worksheets if s.sheet_state == "visible"), start=1):
            sheet.reset_dimensions()  # certains logiciels écrivent des dimensions fausses
            rows = ([format_value(cell.value, getattr(cell, "number_format", None) or "") for cell in row] for row in sheet.iter_rows())
            content = sheet_elements(rows, number)
            heading = Element(ElementKind.HEADING, sheet.title, number, heading_level=1)
            pages.append([heading, *content] if content else [])
        return _document(pages, self.version)


class CsvExtractor:
    version = "csv-1"

    def extract(self, data: bytes) -> ExtractedDocument:
        text = decode_text(data)
        first = next((line for line in text.splitlines() if line.strip()), "")
        delimiter = max(";\t|,", key=first.count)
        try:
            rows = [[cell.strip() for cell in row] for row in csv.reader(io.StringIO(text), delimiter=delimiter)]
        except csv.Error as exc:
            raise InvalidFileError("Fichier CSV illisible.") from exc
        return _document([sheet_elements(rows, 1)], self.version)


# --- Word -----------------------------------------------------------------------------------

_HEADING_STYLE = re.compile(r"(?:heading|titre) (\d)", re.IGNORECASE)


class DocxExtractor:
    version = "python-docx-1"

    def extract(self, data: bytes) -> ExtractedDocument:
        try:
            source = docx.Document(io.BytesIO(data))
        except Exception as exc:
            raise InvalidFileError("Document Word corrompu ou illisible.") from exc
        elements: list[Element] = []
        for item in source.iter_inner_content():
            if isinstance(item, Table):
                rows = [[cell.text.strip() for cell in row.cells] for row in item.rows]
                rows = [row for row in rows if any(row)]
                if rows:
                    elements.append(_table(rows, 1))
            elif item.text.strip():
                style = (item.style.name if item.style is not None else "") or ""
                match = _HEADING_STYLE.match(style)
                level = int(match[1]) if match else 1 if style == "Title" else None
                kind = ElementKind.HEADING if level else ElementKind.PARAGRAPH
                elements.append(Element(kind, item.text, 1, heading_level=level))
        return _document([elements], self.version, source.core_properties.title or None)


# --- Texte et Markdown ----------------------------------------------------------------------

_MD_HEADING = re.compile(r"(#{1,6})\s+(.+?)\s*#*$")
_MD_ITEM = re.compile(r"\s*(?:[-*+•]|\d+[.)])\s+")
_MD_CELL = re.compile(r"(?<!\\)\|")


class TextExtractor:
    version = "texte-1"

    def extract(self, data: bytes) -> ExtractedDocument:
        elements: list[Element] = []
        paragraph: list[str] = []
        table: list[Row] = []

        def close() -> None:
            if paragraph:
                elements.append(Element(ElementKind.PARAGRAPH, "\n".join(paragraph), 1))
                paragraph.clear()
            if table:
                elements.append(_table(table, 1))
                table.clear()

        for line in decode_text(data).splitlines():
            if line.strip().startswith("|"):
                if paragraph:
                    close()
                row = [c.strip().replace("\\|", "|") for c in _MD_CELL.split(line.strip().strip("|"))]
                if not all(set(cell) <= {"-", ":"} for cell in row):
                    table.append(row)
                continue
            heading = _MD_HEADING.match(line)
            if table or heading or not line.strip() or _MD_ITEM.match(line):
                close()
            if heading:
                elements.append(Element(ElementKind.HEADING, heading[2], 1, heading_level=len(heading[1])))
            elif line.strip():
                paragraph.append(line)
        close()
        return _document([elements], self.version)


EXTRACTORS: dict[str, Extractor] = {
    "pdf": PdfExtractor(),
    "docx": DocxExtractor(),
    "xlsx": XlsxExtractor(),
    "csv": CsvExtractor(),
    "txt": TextExtractor(),
    "md": TextExtractor(),
}
