"""Extraction du contenu des PDF (pipeline 5.1, étapes 4 à 6).

Produit, page par page, une suite ordonnée d'éléments typés (titre, paragraphe,
tableau). Les titres sont détectés par la typographie : taille de police
supérieure au corps du texte, ou ligne courte en gras. Les pages numérisées sont d'abord
converties en texte (`ocr.py`).

Limites connues : mise en page multicolonne lue ligne à ligne, tableaux sans
bordures traités comme du texte.
"""

from collections import Counter
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

import pymupdf

from app.ingestion.errors import InvalidFileError
from app.ingestion.ocr import read_scans

EXTRACTOR_VERSION = f"pymupdf-{pymupdf.__version__}"
OCR_SUFFIX = "+ocr"  # ajouté à la version quand au moins une page a été lue par OCR

_BOLD_FLAG = getattr(pymupdf, "TEXT_FONT_BOLD", 16)
_HEADING_SIZE_RATIO = 1.15  # un titre est au moins 15 % plus grand que le corps
_HEADING_MAX_CHARS = 200
_HEADING_MAX_LINES = 3
_MAX_HEADING_LEVELS = 6
_MIN_TABLE_DRAWINGS = 4  # un tableau à bordures compte au moins 4 traits
_MARGIN_RATIO = 0.08  # bandes haute et basse de la page où vivent en-têtes et pieds
_SCAN_MAX_CHARS = 100  # une page numérisée peut porter un court tampon ou numéro en texte
_SCAN_MIN_COVERAGE = 0.5  # part de la page occupée par des images
# Page lue par OCR : la taille des lettres est estimée, donc variable d'une ligne à l'autre.
_OCR_SIZE_TOLERANCE = 0.85
_OCR_LINE_TOLERANCE = 6


def is_ocr(extractor: str | None) -> bool:
    return (extractor or "").endswith(OCR_SUFFIX)


class ElementKind(StrEnum):
    HEADING = "heading"
    PARAGRAPH = "paragraph"
    TABLE = "table"


@dataclass(frozen=True, slots=True)
class Element:
    kind: ElementKind
    text: str
    page_number: int  # numérotation humaine, à partir de 1
    heading_level: int | None = None
    rows: tuple[tuple[str, ...], ...] | None = None  # tableaux : ligne d'en-tête incluse
    # Texte en marge haute/basse, plus petit que le corps : en-tête ou pied de page.
    margin: bool = False


@dataclass(frozen=True, slots=True)
class ExtractedPage:
    number: int
    elements: tuple[Element, ...]

    @property
    def has_text(self) -> bool:
        return any(element.text.strip() for element in self.elements)


@dataclass(frozen=True, slots=True)
class ExtractedDocument:
    pages: tuple[ExtractedPage, ...]
    title: str | None
    extractor: str

    @property
    def page_count(self) -> int:
        return len(self.pages)

    @property
    def pages_without_text(self) -> list[int]:
        return [page.number for page in self.pages if not page.has_text]

    @property
    def elements(self) -> list[Element]:
        return [element for page in self.pages for element in page.elements]


class Extractor(Protocol):
    """Interface commune : permet de remplacer PyMuPDF (licence AGPL) si nécessaire."""

    version: str

    def extract(self, data: bytes) -> ExtractedDocument: ...


def rows_to_markdown(rows: tuple[tuple[str, ...], ...]) -> str:
    """Rendu Markdown d'un tableau ; la première ligne sert d'en-tête."""

    def fmt(row: tuple[str, ...]) -> str:
        return "| " + " | ".join(cell.replace("|", "\\|") for cell in row) + " |"

    header, *body = rows
    lines = [fmt(header), "|" + "---|" * len(header)]
    lines.extend(fmt(row) for row in body)
    return "\n".join(lines)


@dataclass(frozen=True, slots=True)
class _RawBlock:
    page_number: int
    y0: float
    x0: float
    text: str  # lignes séparées par « \n »
    size: float  # taille dominante (pondérée par le nombre de caractères)
    bold: bool
    n_lines: int
    in_margin: bool


@dataclass(frozen=True, slots=True)
class _RawTable:
    page_number: int
    y0: float
    x0: float
    rows: tuple[tuple[str, ...], ...]


def _round_size(size: float) -> float:
    return round(size * 2) / 2


def _is_bold(span: dict) -> bool:
    return bool(span["flags"] & _BOLD_FLAG) or "bold" in span.get("font", "").lower()


def _read_block(block: dict, page_number: int, page_height: float) -> _RawBlock | None:
    lines: list[str] = []
    sizes: Counter[float] = Counter()
    bold_chars = total_chars = 0
    for line in block.get("lines", []):
        text = "".join(span["text"] for span in line["spans"])
        if not text.strip():
            continue
        lines.append(text)
        for span in line["spans"]:
            n = len(span["text"].strip())
            sizes[_round_size(span["size"])] += n
            total_chars += n
            if _is_bold(span):
                bold_chars += n
    if not lines:
        return None
    x0, y0, _, y1 = block["bbox"]
    band = page_height * _MARGIN_RATIO
    return _RawBlock(
        page_number=page_number,
        y0=y0,
        x0=x0,
        text="\n".join(lines),
        size=sizes.most_common(1)[0][0],
        bold=bold_chars >= 0.9 * total_chars,
        n_lines=len(lines),
        in_margin=y1 <= band or y0 >= page_height - band,
    )


def _is_scanned(page: pymupdf.Page) -> bool:
    if len(page.get_text().strip()) >= _SCAN_MAX_CHARS:
        return False
    images = sum(abs(pymupdf.Rect(i["bbox"]) & page.rect) for i in page.get_image_info())
    return images >= _SCAN_MIN_COVERAGE * abs(page.rect)


def _read_tables(
    page: pymupdf.Page, page_number: int, scanned: bool
) -> tuple[list[_RawTable], list[pymupdf.Rect]]:
    # find_tables charge un modèle ONNX (~0,5 s par page) : on ne l'appelle que si la
    # page contient des tracés vectoriels, sans lesquels un tableau à bordures n'existe pas.
    if len(page.get_cdrawings()) < _MIN_TABLE_DRAWINGS:
        return [], []
    try:
        found = page.find_tables()
    except Exception:  # détection best effort : ne doit pas bloquer l'extraction du texte
        return [], []
    tables, rects = [], []
    options = {"y_tolerance": _OCR_LINE_TOLERANCE} if scanned else {}
    for table in found.tables:
        rows = tuple(
            tuple((cell or "").strip() for cell in row) for row in table.extract(**options)
        )
        rows = tuple(row for row in rows if any(row))
        if len(rows) < 2 or len(rows[0]) < 2:
            continue
        x0, y0, *_ = table.bbox
        tables.append(_RawTable(page_number, y0, x0, rows))
        rects.append(pymupdf.Rect(table.bbox))
    return tables, rects


def _inside_any(block: dict, rects: list[pymupdf.Rect]) -> bool:
    x0, y0, x1, y1 = block["bbox"]
    center = pymupdf.Point((x0 + x1) / 2, (y0 + y1) / 2)
    return any(center in rect for rect in rects)


class PdfExtractor:
    version = EXTRACTOR_VERSION

    def extract(self, data: bytes) -> ExtractedDocument:
        try:
            doc = pymupdf.open(stream=data, filetype="pdf")
        except Exception as exc:
            raise InvalidFileError("PDF corrompu ou illisible.") from exc

        with doc:
            title = (doc.metadata or {}).get("title") or None
            blocks: list[_RawBlock] = []
            tables: list[_RawTable] = []
            scans = [page.number for page in doc if _is_scanned(page)]
            read = pymupdf.open(stream=read_scans(data, scans), filetype="pdf") if scans else None
            rank = {index: position for position, index in enumerate(scans)}
            for index in range(doc.page_count):
                page = read[rank[index]] if index in rank else doc[index]
                page_tables, table_rects = _read_tables(page, index + 1, index in rank)
                tables.extend(page_tables)
                content = page.get_text("dict", flags=pymupdf.TEXT_MEDIABOX_CLIP, sort=True)
                for block in content["blocks"]:
                    if block.get("type") != 0 or _inside_any(block, table_rects):
                        continue
                    raw = _read_block(block, index + 1, page.rect.height)
                    if raw is not None:
                        blocks.append(raw)
            page_count = doc.page_count

        return ExtractedDocument(
            pages=_assemble_pages(page_count, blocks, tables, _OCR_SIZE_TOLERANCE if scans else 1),
            title=title.strip() if title else None,
            extractor=self.version + (OCR_SUFFIX if scans else ""),
        )


def _body_size(blocks: list[_RawBlock]) -> float:
    """Taille de police du corps du texte, hors marges (en-têtes et pieds de page)."""
    weights: Counter[float] = Counter()
    for block in blocks:
        if not block.in_margin:
            weights[block.size] += len(block.text)
    return weights.most_common(1)[0][0] if weights else 0.0


def _is_heading_candidate(block: _RawBlock, body: float) -> bool:
    text = block.text.strip()
    if (
        block.n_lines > _HEADING_MAX_LINES
        or len(text) > _HEADING_MAX_CHARS
        or text.endswith((".", ",", ";"))
        or block.size < body - 0.1
    ):
        return False
    return block.size >= body * _HEADING_SIZE_RATIO or (block.bold and block.n_lines <= 2)


def _assemble_pages(
    page_count: int, blocks: list[_RawBlock], tables: list[_RawTable], size_tolerance: float
) -> tuple[ExtractedPage, ...]:
    body = _body_size(blocks)
    headings = {id(b) for b in blocks if _is_heading_candidate(b, body)}
    # Plus la police est grande, plus le niveau est haut (1 = titre principal).
    level_of: dict[float, int] = {}
    level, level_size = 0, float("inf")
    for size in sorted({b.size for b in blocks if id(b) in headings}, reverse=True):
        if size < level_size * size_tolerance:
            level, level_size = min(level + 1, _MAX_HEADING_LEVELS), size
        level_of[size] = level

    positioned: dict[int, list[tuple[float, float, Element]]] = {
        n: [] for n in range(1, page_count + 1)
    }
    for block in blocks:
        if id(block) in headings:
            element = Element(
                ElementKind.HEADING,
                block.text,
                block.page_number,
                heading_level=level_of[block.size],
            )
        else:
            element = Element(
                ElementKind.PARAGRAPH,
                block.text,
                block.page_number,
                margin=block.in_margin and block.size < body,
            )
        positioned[block.page_number].append((block.y0, block.x0, element))
    for table in tables:
        element = Element(
            ElementKind.TABLE, rows_to_markdown(table.rows), table.page_number, rows=table.rows
        )
        positioned[table.page_number].append((table.y0, table.x0, element))

    return tuple(
        ExtractedPage(
            number=n,
            elements=tuple(e for _, _, e in sorted(positioned[n], key=lambda t: (t[0], t[1]))),
        )
        for n in range(1, page_count + 1)
    )
