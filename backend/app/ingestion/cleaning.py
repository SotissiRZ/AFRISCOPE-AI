"""Nettoyage du texte extrait (pipeline 5.1, étape 6).

- Normalisation Unicode NFKC : ligatures (ﬁ, ﬀ), espaces insécables.
- Suppression des césures de fin de ligne et fusion des lignes d'un paragraphe.
- Suppression des en-têtes et pieds de page : repérés par leur position (marge,
  petite police) ou par leur répétition d'une page à l'autre ; numéros de page.
"""

import re
import unicodedata
from collections import Counter
from dataclasses import replace

from app.ingestion.extractor import (
    Element,
    ElementKind,
    ExtractedDocument,
    ExtractedPage,
    rows_to_markdown,
)

_SOFT_HYPHEN = "­"
_HYPHENATION = re.compile(r"(?<=[a-zà-ÿœæ])-\n(?=[a-zà-ÿœæ])")
_LINE_BREAK = re.compile(r"\s*\n\s*")
_SPACES = re.compile(r"[^\S\n]+")
# « Page 3/12 », « Kora - page 3 sur 12 » : étiquette de page en fin de ligne.
_PAGE_LABEL = re.compile(
    r"[\s\-–|·]*\b(page|p\.)\s*\d{1,4}(\s*(/|sur|of|de)\s*\d{1,4})?\s*$", re.IGNORECASE
)
# « 3 », « 3/12 », « 3 sur 12 » seuls sur la ligne.
_PAGE_ONLY = re.compile(r"^\d{1,4}(\s*(/|sur|of|de)\s*\d{1,4})?$", re.IGNORECASE)

# En-tête / pied de page : texte court présent sur au moins la moitié des pages.
BOILERPLATE_MAX_CHARS = 120
BOILERPLATE_MIN_PAGES = 3
BOILERPLATE_PAGE_RATIO = 0.5


def normalize_text(text: str) -> str:
    """Texte d'un bloc → paragraphe sur une ligne, normalisé."""
    text = unicodedata.normalize("NFKC", text).replace(_SOFT_HYPHEN, "")
    text = _HYPHENATION.sub("", text)
    text = _LINE_BREAK.sub(" ", text)
    return _SPACES.sub(" ", text).strip()


def _signature(text: str) -> str:
    """Texte sans son étiquette de page, pour comparer les pages entre elles.

    Chaîne vide si la ligne n'est qu'un numéro de page. Les autres chiffres sont
    conservés : « Chapitre 3 » et « Chapitre 4 » restent distincts.
    """
    remainder = _PAGE_LABEL.sub("", text).strip()
    return "" if not remainder or _PAGE_ONLY.match(remainder) else remainder.lower()


def _is_boilerplate_candidate(element: Element) -> bool:
    return element.kind is not ElementKind.TABLE and len(element.text) <= BOILERPLATE_MAX_CHARS


def _repeated_signatures(pages: list[ExtractedPage]) -> set[str]:
    pages_with_text = [p for p in pages if p.has_text]
    if len(pages_with_text) < BOILERPLATE_MIN_PAGES:
        return set()
    counts: Counter[str] = Counter()
    for page in pages_with_text:
        counts.update(
            {_signature(e.text) for e in page.elements if _is_boilerplate_candidate(e)}
        )
    threshold = max(BOILERPLATE_MIN_PAGES, BOILERPLATE_PAGE_RATIO * len(pages_with_text))
    return {sig for sig, count in counts.items() if count >= threshold}


def _clean_element(element: Element) -> Element | None:
    if element.kind is ElementKind.TABLE and element.rows:
        rows = tuple(tuple(normalize_text(cell) for cell in row) for row in element.rows)
        return replace(element, rows=rows, text=rows_to_markdown(rows))
    text = normalize_text(element.text)
    return replace(element, text=text) if text else None


def clean_document(document: ExtractedDocument) -> ExtractedDocument:
    normalized = [
        ExtractedPage(
            number=page.number,
            elements=tuple(
                e for e in (_clean_element(el) for el in page.elements) if e is not None
            ),
        )
        for page in document.pages
    ]
    repeated = _repeated_signatures(normalized)

    def keep(element: Element) -> bool:
        if element.margin:
            return False  # en-tête ou pied de page repéré par sa position
        if not _is_boilerplate_candidate(element):
            return True
        signature = _signature(element.text)
        return bool(signature) and signature not in repeated

    pages = tuple(
        ExtractedPage(number=p.number, elements=tuple(e for e in p.elements if keep(e)))
        for p in normalized
    )
    return replace(document, pages=pages)
