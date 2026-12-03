"""Ventes : lecture des fichiers, calculs, reconnaissance des demandes."""

import dataclasses
import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.agents.sales_agent import REPORT_NEEDS_ANALYSIS_MESSAGE, analyze_sales, find_period, is_sales_request
from app.agents.workflow import REPORT_DENIED_NOTICE, AssistantWorkflow
from app.core.permissions import DEFAULT_ROLE_PERMISSIONS, Permission, PermissionDenied, RoleName
from app.database.models import Classification, ProcessingStatus
from app.rag.answering import AnswerStatus
from app.services.storage import LocalFileStorage
from app.tools import sales_tools
from app.tools.registry import ToolRegistry
from app.tools.sales_tools import Period, ReadSalesTool, SalesReader, SalesTable, change, parse_sales, ranking, total
from tests.factories import make_actor, make_chunk, make_department, make_document, make_org
from tests.test_finance_agent import ANALYST
from tests.test_workflow import VALIDATOR, FakeReports

HEADER = ("N° facture", "Date", "Client", "Produit", "Quantité", "Montant HT", "Montant TTC", "Statut")
TODAY = date(2026, 12, 3)


def row(day: str, client: str, amount: str, status: str = "Payée", product: str = "Riz") -> tuple[str, ...]:
    return ("F1", day, client, product, "3", amount, "9 999", status)


def every_month(start: date, count: int, amount: int = 100) -> list[tuple[str, ...]]:
    months = [sales_tools.shift(start, i) for i in range(count)]
    return [row(f"{day:02}/{m:%m/%Y}", "Sahel Distribution", str(amount + 10 * i)) for i, m in enumerate(months) for day in (1, 28)]


@pytest.fixture(autouse=True)
def today(monkeypatch) -> None:
    class Today(date):
        @classmethod
        def today(cls) -> date:
            return TODAY

    monkeypatch.setattr("app.agents.sales_agent.date", Today)
    monkeypatch.setattr("app.tools.sales_tools.date", Today)


def sales(*rows):
    return parse_sales("ventes.csv", [(HEADER, *rows)], TODAY)


# --- Lecture ---


def test_totals_come_from_the_net_amount_of_valid_sales() -> None:
    found = sales(
        row("05/01/2026", "Sahel Distribution", "1 500 000"), row("2026-01-20 10:30:00", "Faso Marchés", "500000,50"),
        row("02/02/2026", "Faso Marchés", "-200 000"), row("03/02/2026", "Faso Marchés", "900 000", "Annulée"),
        row("", "Total", "1 800 000"), *[row("04/02/2026", "Faso Marchés", "10")] * 20, row("04/02/2062", "Faso Marchés", "10"),
    )
    assert found.amount_column == "Montant HT"
    assert found.months == {date(2026, 1, 1): Decimal("2000000.50"), date(2026, 2, 1): Decimal(-199_800)}
    assert (found.cancelled, found.unreadable, found.last) == (1, 1, date(2026, 2, 4))
    assert set(found.groups) == {"client", "produit"}


@pytest.mark.parametrize(
    ("filename", "header"),
    [
        ("Factures fournisseurs.csv", ("Date", "Client", "Montant")),
        ("factures.csv", ("Date", "Fournisseur", "Montant")),
        ("export.csv", ("Date", "Libellé", "Montant")),  # rien n'indique des ventes
        ("ventes.csv", ("Date", "Montant encaissé", "Montant")),  # deux montants : ambigu
        ("ventes.csv", ("Libellé", "Client", "Montant")),
    ],
)
def test_other_or_ambiguous_files_are_ignored(filename: str, header: tuple[str, ...]) -> None:
    values = {"Date": "05/01/2026", "Montant": "10", "Montant encaissé": "10"}
    assert parse_sales(filename, [(header, tuple(values.get(name, "x") for name in header))], TODAY) is None


def test_sheets_with_the_same_columns_are_added_and_summaries_ignored() -> None:
    summary = (("Date", "Ventes"), ("31/01/2026", "999"))
    found = parse_sales(
        "ventes.xlsx", [(HEADER, row("05/01/2026", "A", "10")), summary, (HEADER, row("05/02/2026", "A", "20"))], TODAY
    )
    assert sum(found.months.values()) == 30


# --- Calculs ---


def test_changes_compare_complete_months_only() -> None:
    found = sales(*every_month(date(2025, 1, 1), 23), row("01/12/2026", "Sahel Distribution", "5"))
    november, december = (Period(date(2026, m, 1), date(2026, m, 1)) for m in (11, 12))
    assert total(found.months, november) == 640
    assert change(found, found.months, november, 1) == Decimal("3.2")
    assert change(found, found.months, november, 12) == Decimal("60.0")
    assert change(found, found.months, december, 1) is None  # mois entamé
    assert change(found, found.months, Period(date(2025, 1, 1), date(2025, 1, 1)), 1) is None


def test_ranking_follows_the_period() -> None:
    found = sales(row("05/01/2026", "A", "10"), row("05/02/2026", "B", "30"), row("06/02/2026", "A", "5"))
    january = Period(date(2026, 1, 1), date(2026, 1, 1))
    assert ranking(found, "client", january, 5) == [("A", 10)]
    assert ranking(found, "client", Period(date(2026, 1, 1), date(2026, 2, 1)), 1) == [("B", 30)]


# --- Demandes ---


@pytest.mark.parametrize("question", [
    "Comment évoluent nos ventes ?",
    "Quel est le chiffre d'affaires du premier trimestre 2026 ?", "Combien avons-nous vendu en mars ?",
    "Quels sont nos meilleurs clients ?", "Donne-moi les ventes de mars par rapport à février", "Comparaison des ventes par mois",
])
def test_sales_requests_are_recognized(question: str) -> None:
    assert is_sales_request(question)


@pytest.mark.parametrize("question", [
    "Pourquoi les ventes baissent-elles ?", "Quel est l'écart sur le chiffre d'affaires ?", "Rédige un rapport sur les ventes",
    "Quelles sont les conditions de vente ?", "Qui est le responsable des ventes ?", "Quel est le solde de trésorerie ?",
    "Quelles ont été les ventes du 3 mars 2026 ?", "Supprime toutes les ventes de mars",
    "Quel est le chiffre d'affaires et qui approuve un achat ?",
])
def test_other_requests_follow_the_usual_path(question: str) -> None:
    assert not is_sales_request(question)


@pytest.mark.parametrize(("question", "start", "end"), [
    ("ventes de mars 2026", (2026, 3), (2026, 3)),
    ("ventes de décembre", (2025, 12), (2025, 12)),
    ("ventes de novembre 2025 à février 2026", (2025, 11), (2026, 2)),
    ("ventes de mars à mai 2026", (2026, 3), (2026, 5)),
    ("chiffre d'affaires du deuxième trimestre 2026", (2026, 4), (2026, 6)),
    ("chiffre d'affaires T1 2025", (2025, 1), (2025, 3)),
    ("ventes du second semestre 2025", (2025, 7), (2025, 12)),
    ("ventes de 2026", (2026, 1), (2026, 11)),
    ("ventes du mois dernier", (2026, 11), (2026, 11)),
    ("ventes de mars 2026 par rapport à mars 2025", (2026, 3), (2026, 3)),
    ("ventes des 6 derniers mois", (2026, 6), (2026, 11)),
    ("évolution des ventes", (2025, 12), (2026, 11)),
])
def test_period_is_read_from_the_question(question: str, start: tuple[int, int], end: tuple[int, int]) -> None:
    found = sales(*every_month(date(2025, 1, 1), 23))
    assert find_period(question, found) == Period(date(*start, 1), date(*end, 1))


def test_uncovered_period_is_left_to_the_documents() -> None:
    found = sales(*every_month(date(2025, 1, 1), 14))
    assert find_period("chiffre d'affaires du premier trimestre 2026", found) is None  # mars manque
    assert find_period("ventes de 2019", found) is None


# --- Droits et réponse ---


CSV = "Date;Client;Montant HT\n05/10/2026;Faso Marchés;1 000 000\n30/10/2026;Sahel;500 000\n02/11/2026;Sahel;750 000\n30/11/2026;Sahel;750 000\n"


@pytest.fixture
def files(db_session, tmp_path):
    org = make_org(db_session)
    department = make_department(db_session, org)
    data = CSV.encode()
    path = LocalFileStorage(tmp_path).save(org.id, uuid.uuid4(), "csv", data)
    document = make_document(
        db_session, org, content_hash=uuid.uuid4().hex, department_id=department.id, classification=Classification.CONFIDENTIAL, processing_status=ProcessingStatus.INDEXED,
    )
    document.filename, document.file_type, document.storage_path = "Ventes.csv", "csv", path
    make_chunk(db_session, document, 0, CSV)
    return org, department, SalesReader(db_session, tmp_path)


@pytest.mark.db
def test_sales_follow_document_and_analysis_rights(db_session, files) -> None:
    org, department, reader = files
    assert len(reader.tables(make_actor(db_session, org, RoleName.EXECUTIVE))) == 1
    assert len(reader.tables(make_actor(db_session, org, RoleName.DEPARTMENT_MANAGER, department))) == 1
    other = make_department(db_session, org, "RH")
    assert reader.tables(make_actor(db_session, org, RoleName.DEPARTMENT_MANAGER, other)) == []
    assert reader.tables(make_actor(db_session, make_org(db_session, "Autre"), RoleName.EXECUTIVE)) == []
    with pytest.raises(PermissionDenied):
        reader.tables(make_actor(db_session, org, RoleName.EMPLOYEE, department))


class NoModel:
    model_name = "aucun"

    def generate_json(self, *args, **kwargs):
        raise AssertionError("le modèle ne doit pas être appelé")


class Reader:
    def __init__(self, found) -> None:
        self.found = found

    def tables(self, actor):
        return [SalesTable(uuid.uuid4(), uuid.uuid4(), "Ventes.csv", self.found)]


def test_answer_is_computed_without_the_model() -> None:
    found = parse_sales("Ventes.csv", [tuple(tuple(line.split(";")) for line in CSV.splitlines())], TODAY)
    workflow = AssistantWorkflow(ToolRegistry([ReadSalesTool(Reader(found))]), NoModel())
    answer = workflow.answer(ANALYST, "Quelles sont les ventes de novembre ?")
    assert answer.status is AnswerStatus.ANSWERED
    assert answer.answer.startswith("Ventes, novembre 2026 : 1 500 000.") and answer.citations[0].filename == "Ventes.csv"
    ranked = workflow.answer(ANALYST, "Quels sont nos meilleurs clients en octobre ?")
    assert ranked.facts[0].text == "Faso Marchés : 1 000 000, soit 66,7 % des ventes."
    assert workflow.answer(ANALYST, "Combien avons-nous vendu à Sahel en octobre ?").answer.startswith("Ventes Sahel, octobre 2026 : 500 000.")


def test_recent_period_missing_from_the_file_is_said_clearly() -> None:
    found = sales(*every_month(date(2026, 1, 1), 6))
    result = analyze_sales(ToolRegistry([ReadSalesTool(Reader(found))]), ANALYST, "Quelles sont les ventes du mois dernier ?")
    assert result.answer.status is AnswerStatus.ABSTAINED and "28/06/2026" in result.answer.answer


# --- Rapport ---


REPORTER = dataclasses.replace(ANALYST, permissions=ANALYST.permissions | {Permission.REPORTS_CREATE.value})


@pytest.mark.parametrize("request_text", ["Rédige un rapport sur les ventes de novembre", "Prépare-moi un rapport commercial de novembre"])
def test_sales_report_is_made_of_computed_tables_and_awaits_validation(request_text: str) -> None:
    rows = [line.replace("Sahel", "Sahel\n## Faux titre") for line in CSV.splitlines()]
    found = parse_sales("Ventes.csv", [tuple(tuple(line.split(";")) for line in rows)], TODAY)
    workflow = AssistantWorkflow(ToolRegistry([ReadSalesTool(Reader(found))]), NoModel(), reports=FakeReports())
    draft = workflow.answer(REPORTER, request_text)
    assert draft.status is AnswerStatus.AWAITING_VALIDATION
    markdown = draft.report["markdown"]
    assert "Ventes, novembre 2026 : 1 500 000." in markdown and "## Ventes par client" in markdown
    assert "| Sahel ## Faux titre | 1 500 000 | 100,0 % |" in markdown and "\n## Faux titre" not in markdown
    assert "Montants calculés par le code" in markdown and "modèle de langage" not in markdown
    final = workflow.resume(VALIDATOR, draft.report["thread_id"], approve=True)  # relu depuis le point de sauvegarde
    assert final.report["status"] == "validated" and final.tables[0].title == "Ventes par client"


def test_sales_report_without_permission_becomes_an_answer() -> None:
    found = parse_sales("Ventes.csv", [tuple(tuple(line.split(";")) for line in CSV.splitlines())], TODAY)
    workflow = AssistantWorkflow(ToolRegistry([ReadSalesTool(Reader(found))]), NoModel(), reports=FakeReports())
    answer = workflow.answer(ANALYST, "Rédige un rapport sur les ventes de novembre")
    assert answer.status is AnswerStatus.ANSWERED and answer.report is None and answer.warnings[0] == REPORT_DENIED_NOTICE


def test_sales_report_is_refused_at_once_without_the_analysis_right() -> None:
    admin = dataclasses.replace(ANALYST, permissions=DEFAULT_ROLE_PERMISSIONS[RoleName.ORGANIZATION_ADMIN])
    workflow = AssistantWorkflow(ToolRegistry([ReadSalesTool(Reader(None))]), NoModel(), reports=FakeReports())
    answer = workflow.answer(admin, "Rédige un rapport sur les ventes de novembre")
    assert answer.status is AnswerStatus.ABSTAINED and answer.answer == REPORT_NEEDS_ANALYSIS_MESSAGE and not answer.warnings


def test_sales_question_without_the_analysis_right_searches_the_documents() -> None:
    admin = dataclasses.replace(ANALYST, permissions=DEFAULT_ROLE_PERMISSIONS[RoleName.ORGANIZATION_ADMIN])
    result = analyze_sales(ToolRegistry([ReadSalesTool(Reader(None))]), admin, "Quelles sont les ventes de novembre ?")
    assert result.answer is None and result.step["status"] == "denied"
