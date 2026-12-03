"""Rapport validé au format Word ou Excel (cahier des charges 4.6). Le PDF s'obtient en imprimant.

Le texte vient du Markdown produit par `reporting_agent` : titres, listes, gras et italique.
Il cite des documents non fiables : il reste du texte, jamais une formule ni un champ.
"""

import io
import re
from collections.abc import Iterator

import docx
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, RGBColor
from openpyxl import Workbook
from openpyxl.cell import Cell
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.properties import PageSetupProperties

GREEN = "0B6B4A"
_STYLES = {"# ": "Title", "## ": "Heading 1", "- ": "List Bullet"}
_INLINE = re.compile(r"(\*\*[^*]+\*\*|\*[^*]+\*)")
_SOURCES = re.compile(r"\s*\[(S\d+(?:, S\d+)*)\]")
_GLUED = re.compile(r"(?<=\d) (?=\d{3}|FCFA)|(?<=«) | (?=[»:;?!%])")  # ne pas couper un montant en fin de ligne
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")  # refusés par Word et Excel


def _blocks(markdown: str) -> Iterator[tuple[str, str]]:
    """(style, texte) de chaque ligne non vide."""
    for line in _CONTROL.sub("", markdown).splitlines():
        prefix = next((p for p in _STYLES if line.startswith(p)), "")
        if text := line.removeprefix(prefix).strip():
            yield _STYLES.get(prefix, "Normal"), text


def to_docx(markdown: str, *, header: str, footer: str) -> bytes:
    document = docx.Document()
    for name in ("Title", "Heading 1", "Normal"):
        font = document.styles[name].font
        font.name = "Calibri"
        if name != "Normal":
            font.color.rgb = RGBColor.from_string(GREEN)
    document.styles["Normal"].font.size = Pt(11)
    section = document.sections[0]
    section.header.paragraphs[0].text = _CONTROL.sub("", header)
    section.footer.paragraphs[0].text = footer
    section.footer.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
    for style, text in _blocks(markdown):
        paragraph = document.add_paragraph(style=style)
        for part in _INLINE.split(_GLUED.sub("\u00a0", text)):
            run = paragraph.add_run(part.strip("*") if _INLINE.fullmatch(part) else part)
            run.bold = part.startswith("**") or None
            run.italic = (part.startswith("*") and not part.startswith("**")) or None
    return _saved(document)


def to_xlsx(markdown: str, *, header: str, footer: str) -> bytes:
    """Une ligne par élément : rubrique, texte, sources. Se filtre et se trie."""
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Rapport"
    title, section, rows = "", "", []
    for style, text in _blocks(markdown):
        text = _INLINE.sub(lambda match: match[0].strip("*"), text)
        if style == "Title":
            title = text
        elif style == "Heading 1":
            section = text
        elif section == "Sources":  # « [S1] fichier, p. 2 » : le numéro reste avec le document
            number, _, place = text.partition("] ")
            rows.append((section, place, number.lstrip("[")))
        elif section:
            rows.append((section, _SOURCES.sub("", text), ", ".join(_SOURCES.findall(text))))
    for row in [(title,), (header,), (footer,), (), ("Rubrique", "Contenu", "Sources"), *rows]:
        sheet.append([_text(sheet, value) for value in row])
    sheet["A1"].font = Font(bold=True, size=16, color=GREEN)
    for cell in sheet[5]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor=GREEN)
    for cells in sheet.iter_rows(min_row=6):
        for cell in cells:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    for column, width in (("A", 26), ("B", 100), ("C", 14)):
        sheet.column_dimensions[column].width = width
    sheet.page_setup.orientation = "landscape"
    sheet.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    sheet.page_setup.fitToHeight = 0  # autant de pages que nécessaire en hauteur
    sheet.freeze_panes = "A6"
    sheet.auto_filter.ref = f"A5:C{sheet.max_row}"
    return _saved(workbook)


def _text(sheet, value: str) -> Cell:
    cell = Cell(sheet, value=_CONTROL.sub("", value))
    cell.data_type = "s"  # « =… » resterait sinon une formule, exécutée à l'ouverture
    return cell


def _saved(file) -> bytes:
    buffer = io.BytesIO()
    file.save(buffer)
    return buffer.getvalue()


EXPORTS = {
    "docx": (to_docx, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    "xlsx": (to_xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
}
