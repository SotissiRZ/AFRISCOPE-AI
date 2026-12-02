import pytest

from app.ingestion.cleaning import clean_document, normalize_text
from app.ingestion.extractor import (
    Element,
    ElementKind,
    ExtractedDocument,
    ExtractedPage,
    PdfExtractor,
)
from scripts.pdf_builder import PdfBuilder


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Rapport ﬁnancier : chiﬀre d'aﬀaires", "Rapport financier : chiffre d'affaires"),
        ("les four-\nnisseurs paient", "les fournisseurs paient"),
        ("Burkina-\nFaso", "Burkina-\nFaso".replace("\n", " ")),  # majuscule : trait conservé
        ("ligne un\n  ligne deux", "ligne un ligne deux"),
        ("montant : 12 000 FCFA", "montant : 12 000 FCFA"),
        ("tré­sorerie", "trésorerie"),
    ],
)
def test_normalize_text(raw: str, expected: str) -> None:
    assert normalize_text(raw) == expected


def _page(number: int, *texts: str) -> ExtractedPage:
    return ExtractedPage(
        number=number,
        elements=tuple(Element(ElementKind.PARAGRAPH, t, number) for t in texts),
    )


def test_removes_repeated_headers_and_page_numbers() -> None:
    doc = ExtractedDocument(
        pages=tuple(
            _page(n, "Kora Négoce - Confidentiel", f"Contenu unique {n}", f"Page {n}/4")
            for n in range(1, 5)
        ),
        title=None,
        extractor="test",
    )
    cleaned = clean_document(doc)
    assert [e.text for e in cleaned.elements] == [f"Contenu unique {n}" for n in range(1, 5)]


def test_keeps_page_references_inside_content() -> None:
    doc = ExtractedDocument(
        pages=tuple(_page(n, f"Chapitre {n}", "Voir le détail page 12") for n in (1, 2)),
        title=None,
        extractor="test",
    )
    assert [e.text for e in clean_document(doc).elements] == [
        "Chapitre 1",
        "Voir le détail page 12",
        "Chapitre 2",
        "Voir le détail page 12",
    ]


def test_strips_page_label_from_repeated_footer() -> None:
    doc = ExtractedDocument(
        pages=tuple(_page(n, f"Kora Négoce - page {n} sur 3", f"Texte {n}") for n in (1, 2, 3)),
        title=None,
        extractor="test",
    )
    assert [e.text for e in clean_document(doc).elements] == ["Texte 1", "Texte 2", "Texte 3"]


def test_keeps_repeated_lines_on_short_documents() -> None:
    doc = ExtractedDocument(
        pages=(_page(1, "Synthèse", "A"), _page(2, "Synthèse", "B")),
        title=None,
        extractor="test",
    )
    assert [e.text for e in clean_document(doc).elements] == ["Synthèse", "A", "Synthèse", "B"]


def test_removes_margin_header_on_single_page_document() -> None:
    pdf = PdfBuilder(header="Kora Negoce SARL - Document fictif").heading("Note").paragraph(
        "Contenu de la note."
    ).build()
    texts = [e.text for e in clean_document(PdfExtractor().extract(pdf)).elements]
    assert texts == ["Note", "Contenu de la note."]


def test_end_to_end_on_generated_pdf() -> None:
    builder = PdfBuilder(header="Kora Negoce SARL - Document fictif")
    for n in range(1, 5):
        builder.heading(f"Chapitre {n}", 2).paragraph(f"Texte propre au chapitre {n}.").page_break()
    cleaned = clean_document(PdfExtractor().extract(builder.build()))
    texts = [e.text for e in cleaned.elements]
    assert not any("Kora" in t or t.startswith("Page ") for t in texts)
    assert "Texte propre au chapitre 3." in texts
