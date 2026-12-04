"""Générateur de PDF textuels simples pour les tests et le corpus de démonstration.

Mise en page en flux : titres, paragraphes justifiés à gauche, tableaux à bordures
(détectables par l'extracteur), en-tête et pied de page « Page n/N » répétés.
Polices PDF standard (Helvetica) : éviter les caractères hors Latin-1 (—, ’, …).
"""

from dataclasses import dataclass, field

import pymupdf

PAGE_WIDTH, PAGE_HEIGHT = pymupdf.paper_size("a4")
MARGIN_X = 56.0
TOP = 70.0
BOTTOM = PAGE_HEIGHT - 60.0
BODY_SIZE = 11.0
HEADING_SIZES = {1: 20.0, 2: 15.0, 3: 12.5}
LINE_GAP = 1.35


@dataclass
class PdfBuilder:
    header: str | None = None
    page_numbers: bool = True
    title: str | None = None
    _doc: pymupdf.Document = field(default_factory=pymupdf.open, init=False)
    _page: pymupdf.Page | None = field(default=None, init=False)
    _y: float = field(default=TOP, init=False)

    # --- API publique -------------------------------------------------------

    def heading(self, text: str, level: int = 1) -> "PdfBuilder":
        size = HEADING_SIZES[level]
        self._ensure_space(size * 3)
        self._y += size * 0.8
        self._write_lines(self._wrap(text, size, "hebo"), size, "hebo")
        self._y += size * 0.4
        return self

    def paragraph(self, text: str) -> "PdfBuilder":
        self._write_lines(self._wrap(text, BODY_SIZE, "helv"), BODY_SIZE, "helv")
        self._y += BODY_SIZE * 0.8
        return self

    def table(self, rows: list[list[str]], col_widths: list[float] | None = None) -> "PdfBuilder":
        width = PAGE_WIDTH - 2 * MARGIN_X
        n_cols = len(rows[0])
        widths = col_widths or [width / n_cols] * n_cols
        row_h = BODY_SIZE * 1.9
        for r, row in enumerate(rows):
            if self._page is None or self._y + row_h > BOTTOM:
                self._new_page()
            x = MARGIN_X
            for c, cell in enumerate(row):
                rect = pymupdf.Rect(x, self._y, x + widths[c], self._y + row_h)
                self._page.draw_rect(rect, color=(0, 0, 0), width=0.5)
                self._page.insert_text(
                    (rect.x0 + 4, rect.y1 - row_h * 0.32),
                    cell,
                    fontsize=BODY_SIZE - 1,
                    fontname="hebo" if r == 0 else "helv",
                )
                x += widths[c]
            self._y += row_h
        self._y += BODY_SIZE
        return self

    def page_break(self) -> "PdfBuilder":
        self._new_page()
        return self

    def blank_page(self) -> "PdfBuilder":
        """Page sans aucun texte (simule une page numérisée)."""
        self._doc.new_page(width=PAGE_WIDTH, height=PAGE_HEIGHT)
        self._page = None
        return self

    def build(self) -> bytes:
        if self._doc.page_count == 0:
            self._new_page()
        total = self._doc.page_count
        for page in self._doc:
            if not page.get_text().strip():
                continue  # les pages « numérisées » restent vierges
            if self.header:
                page.insert_text((MARGIN_X, 40), self.header, fontsize=8)
            if self.page_numbers:
                page.insert_text(
                    (PAGE_WIDTH / 2 - 15, PAGE_HEIGHT - 30),
                    f"Page {page.number + 1}/{total}",
                    fontsize=8,
                )
        if self.title:
            self._doc.set_metadata({"title": self.title, "producer": "AfriScope demo"})
        # no_new_id : pas d'identifiant /ID aléatoire, le même contenu donne les mêmes
        # octets (empreinte stable, donc détection des doublons reproductible).
        return self._doc.tobytes(garbage=3, deflate=True, no_new_id=True)

    # --- Mise en page -------------------------------------------------------

    def _new_page(self) -> None:
        self._page = self._doc.new_page(width=PAGE_WIDTH, height=PAGE_HEIGHT)
        self._y = TOP

    def _ensure_space(self, height: float) -> None:
        if self._page is None or self._y + height > BOTTOM:
            self._new_page()

    def _wrap(self, text: str, size: float, font: str) -> list[str]:
        max_width = PAGE_WIDTH - 2 * MARGIN_X
        lines: list[str] = []
        current = ""
        for word in text.split():
            candidate = f"{current} {word}".strip()
            if pymupdf.get_text_length(candidate, fontname=font, fontsize=size) <= max_width:
                current = candidate
            else:
                lines.append(current)
                current = word
        if current:
            lines.append(current)
        return lines

    def _write_lines(self, lines: list[str], size: float, font: str) -> None:
        for line in lines:
            self._ensure_space(size * LINE_GAP)
            self._y += size
            self._page.insert_text((MARGIN_X, self._y), line, fontsize=size, fontname=font)
            self._y += size * (LINE_GAP - 1)


def scanned_pdf(data: bytes, dpi: int = 200, angle: float = 0.8) -> bytes:
    """Même document sous forme d'images un peu penchées, comme à la sortie d'un scanner."""
    scan = pymupdf.open()
    for page in pymupdf.open(stream=data, filetype="pdf"):
        matrix = pymupdf.Matrix(dpi / 72, dpi / 72).prerotate(angle)
        image = page.get_pixmap(matrix=matrix, colorspace=pymupdf.csGRAY).tobytes("jpeg", jpg_quality=70)
        new = scan.new_page(width=page.rect.width, height=page.rect.height)
        new.insert_image(new.rect, stream=image)
    return scan.tobytes()


def encrypted_pdf(password: str = "secret") -> bytes:
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "Contenu protégé")
    return doc.tobytes(
        encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw=password, user_pw=password
    )
