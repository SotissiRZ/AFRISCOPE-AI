"""Lecture dans le navigateur des documents qui ne sont pas des PDF."""

from html import escape

from app.ingestion.extractor import Element, ElementKind, ExtractedDocument

# Aucun script, aucune ressource externe : le contenu importé n'est pas fiable.
PREVIEW_POLICY = "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'self'; base-uri 'none'"

_STYLE = """
body{margin:0;background:#fff;color:#14201d;font:15px/1.55 "Segoe UI",system-ui,sans-serif}
header{display:flex;gap:16px;justify-content:space-between;padding:12px 24px;border-bottom:1px solid #d5dcda}
main{padding:8px 24px 48px;overflow-x:auto}a{color:#0b6b4a}h2,h3{line-height:1.3;margin:28px 0 8px}
table{border-collapse:collapse;margin:14px 0}th,td{border:1px solid #c3cdca;padding:5px 10px;text-align:left}
th{background:#eef2f1}td{font-variant-numeric:tabular-nums}section:target{scroll-margin-top:8px}
"""


def _html(element: Element) -> str:
    if element.kind is ElementKind.TABLE and element.rows:
        head, *body = element.rows
        rows = ["".join(f"<th>{escape(cell)}</th>" for cell in head)]
        rows += ["".join(f"<td>{escape(cell)}</td>" for cell in row) for row in body]
        return "<table>" + "".join(f"<tr>{row}</tr>" for row in rows) + "</table>"
    tag = "p"
    if element.kind is ElementKind.HEADING:
        tag = "h2" if element.heading_level == 1 else "h3"
    return f"<{tag}>{escape(element.text)}</{tag}>"


def render(filename: str, document: ExtractedDocument) -> str:
    """Chaque page porte l'identifiant « page=N », le même repère que dans un PDF."""
    sections = "".join(
        f'<section id="page={page.number}">{"".join(map(_html, page.elements))}</section>' for page in document.pages
    )
    return (
        f'<!doctype html><html lang="fr"><meta charset="utf-8"><title>{escape(filename)}</title>'
        f"<style>{_STYLE}</style><header><span>Contenu lu par l'assistant</span>"
        f'<a href="?original=true">Télécharger le fichier</a></header><main>{sections}</main></html>'
    )
