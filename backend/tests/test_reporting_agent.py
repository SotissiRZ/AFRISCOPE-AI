from datetime import datetime

import pytest

from app.agents.reporting_agent import draft_report, report_title
from app.rag.answering import validate_answer
from tests.test_answering import PASSAGES, model_output

NOW = datetime(2026, 12, 3, 9, 30)


@pytest.mark.parametrize(
    ("request_text", "title"),
    [
        ("Rédige une note sur la trésorerie du premier trimestre.", "La trésorerie du premier trimestre"),
        ("Prépare-moi un rapport concernant les risques financiers", "Les risques financiers"),
        ("Peux-tu écrire une synthèse des décisions du comité ?", "Décisions du comité"),
        ("Synthèse des écarts budgétaires", "Synthèse des écarts budgétaires"),
    ],
)
def test_title_is_derived_from_the_request(request_text: str, title: str) -> None:
    assert report_title(request_text) == title


def test_report_reproduces_the_verified_answer_with_its_sources() -> None:
    answer = validate_answer(
        model_output(
            deductions=[{"enonce": "Le trimestre est bénéficiaire.", "sources": [2]}],
            informations_manquantes=["le détail par client"],
        ),
        PASSAGES,
    )
    draft = draft_report("Rédige une note sur le chiffre d'affaires", answer, generated_at=NOW)
    md = draft.markdown
    assert md.startswith("# Le chiffre d'affaires\n")
    assert "le 03/12/2026 à 09:30" in md
    assert "- Le chiffre d'affaires atteint 472 500 000 FCFA. [S1]" in md
    assert "## Déductions" in md and "[S2]" in md
    assert "- le détail par client" in md
    assert "- [S1] rapport.pdf, p. 1, « 2. Budget »" in md
    assert "## Limites" in md
    assert [c["number"] for c in draft.citations] == [1, 2]
    assert "content" not in str(draft.citations)  # identifiants, pas de texte


def test_unverified_facts_are_flagged_in_the_report() -> None:
    answer = validate_answer(
        model_output(faits=[{"enonce": "Le chiffre d'affaires atteint 999 000 000 FCFA.", "sources": [1]}]),
        PASSAGES,
    )
    draft = draft_report("Synthèse du chiffre d'affaires", answer, generated_at=NOW)
    assert draft.unverified_facts == 1
    assert "**non vérifié**" in draft.markdown
    assert "1 élément(s) factuel(s) n'ont pas pu être vérifiés" in draft.markdown
    assert draft.preview()["unverified_facts"] == 1
