import io

import docx
import openpyxl

from app.services.report_export import to_docx, to_xlsx

MARKDOWN = """# La trésorerie

*Demande : « note »*

## Synthèse

=HYPERLINK("http://collecte.example";"Cliquez")

## Éléments factuels

- Le solde est de 38 400 000 FCFA. [S1, S2]
- Un montant douteux\x07 [S1] — **non vérifié** : chiffre absent

## Ventes par mois

| Mois | Ventes | Sur un an |
|---|---|---|
| =1+1 | 38 400 000 | +5,0 % |

## Sources

- [S1] Rapport T1.pdf, p. 2, « 3. Trésorerie »
"""
LABELS = {"header": "Kora & Fils, Sénégal", "footer": "Rapport validé le 03/12/2026"}


def test_word_keeps_structure_and_emphasis() -> None:
    document = docx.Document(io.BytesIO(to_docx(MARKDOWN, **LABELS)))
    styles = {p.text.replace("\u00a0", " "): p.style.name for p in document.paragraphs}
    assert styles["La trésorerie"] == "Title" and styles["Synthèse"] == "Heading 1"
    assert styles["Le solde est de 38 400 000 FCFA. [S1, S2]"] == "List Bullet"
    runs = {r.text.replace("\u00a0", " "): r for p in document.paragraphs for r in p.runs}
    assert runs["non vérifié"].bold and runs["Demande : « note »"].italic
    assert any("38\u00a0400\u00a0000\u00a0FCFA" in text for text in (p.text for p in document.paragraphs))
    assert document.sections[0].header.paragraphs[0].text == LABELS["header"]


def test_excel_has_one_row_per_statement_with_its_sources() -> None:
    sheet = openpyxl.load_workbook(io.BytesIO(to_xlsx(MARKDOWN, **LABELS))).active
    rows = list(sheet.iter_rows(values_only=True))
    assert rows[0][0] == "La trésorerie" and rows[4] == ("Rubrique", "Contenu", "Sources")
    assert ("Éléments factuels", "Le solde est de 38 400 000 FCFA.", "S1, S2") in rows
    assert ("Éléments factuels", "Un montant douteux — non vérifié : chiffre absent", "S1") in rows
    assert ("Sources", "Rapport T1.pdf, p. 2, « 3. Trésorerie »", "S1") in rows


def test_tables_are_real_tables() -> None:
    [table] = docx.Document(io.BytesIO(to_docx(MARKDOWN, **LABELS))).tables
    assert [cell.text for cell in table.rows[0].cells] == ["Mois", "Ventes", "Sur un an"]
    sheet = openpyxl.load_workbook(io.BytesIO(to_xlsx(MARKDOWN, **LABELS)))["Ventes par mois"]
    assert [c.value for c in sheet[2]] == ["=1+1", 38_400_000, 0.05] and sheet["A2"].data_type == "s"


def test_excel_never_runs_a_formula_found_in_a_document() -> None:
    sheet = openpyxl.load_workbook(io.BytesIO(to_xlsx(MARKDOWN, **LABELS))).active
    cell = next(c for row in sheet for c in row if str(c.value).startswith("=HYPERLINK"))
    assert cell.data_type == "s"
