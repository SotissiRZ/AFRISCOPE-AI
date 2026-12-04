"""Agent d'analyse financière, dans le workflow complet et sans base de données."""

import dataclasses
import uuid

import pytest

from app.agents.finance_agent import ALL, NONE, SOME, is_budget_report
from app.agents.supervisor import SCHEMA as SUPERVISOR_SCHEMA
from app.agents.workflow import ANALYSIS_DENIED_NOTICE, AssistantWorkflow
from app.core.permissions import Actor, Permission
from app.rag.answering import AnswerStatus
from app.rag.llm import LLMError, LLMResult
from app.tools.calculation_tools import parse_budget_tables
from app.tools.finance_tools import BudgetTable, BudgetVarianceTool, ListBudgetTablesTool, TableSource
from app.tools.registry import ToolRegistry
from app.tools.search_tools import SearchDocumentsTool
from tests.test_answering import model_output
from tests.test_calculation_tools import HEADER, TABLE
from tests.test_knowledge_agent import ACTOR, CA, KeywordRetriever
from tests.test_workflow import FakeReports

ANALYST = Actor(
    user_id=uuid.uuid4(),
    organization_id=ACTOR.organization_id,
    permissions=ACTOR.permissions | {Permission.ANALYTICS_ORGANIZATION.value},
)


def budget_table(content: str = TABLE) -> BudgetTable:
    [parsed] = parse_budget_tables(content)
    source = TableSource(uuid.uuid4(), uuid.uuid4(), "Rapport T1.pdf", 1, 1, "2. Budget")
    return BudgetTable("t1", (source,), parsed.budget_column, parsed.actual_column,
                       tuple((line, 0) for line in parsed.lines), parsed.unreadable)


class FakeReader:
    def __init__(self, *tables: BudgetTable) -> None:
        self._tables = list(tables)

    def tables(self, actor):
        return self._tables


class AnalysisModel:
    model_name = "fake-llm"

    def __init__(self, selection: dict | Exception) -> None:
        self.selection = selection
        self.answers = 0

    def generate_json(self, system, user, schema, *, max_tokens=None) -> LLMResult:
        if schema is SUPERVISOR_SCHEMA:
            return LLMResult({"intention": "analyse"}, self.model_name, 1, 1, 0.01)
        if "tableau" in schema.get("properties", {}):
            if isinstance(self.selection, Exception):
                raise self.selection
            return LLMResult(self.selection, self.model_name, 1, 1, 0.01)
        self.answers += 1
        return LLMResult(model_output(), self.model_name, 1, 1, 0.01)


def choice(scope: str, *postes: str, table: int = 1) -> dict:
    return {"tableau": table, "portee": scope, "postes": list(postes)}


def ask(model, *tables, actor=ANALYST):
    reader = FakeReader(*tables)
    tools = ToolRegistry([SearchDocumentsTool(KeywordRetriever({}, default=[CA])),
                          ListBudgetTablesTool(reader), BudgetVarianceTool(reader)])
    return AssistantWorkflow(tools, model).answer(actor, "Quels postes dépassent le budget ?")


def test_whole_budget_is_computed_without_generating_text() -> None:
    model, table = AnalysisModel(choice(ALL)), budget_table()
    answer = ask(model, table)
    assert answer.status is AnswerStatus.ANSWERED and model.answers == 0
    assert "défavorables : Transport et carburant +3 600 000 (+20,0 %) ; Résultat d'exploitation -3 260 000" in answer.answer
    assert "favorables : Chiffre d'affaires +22 500 000 (+5,0 %)" in answer.answer
    assert "Conformes au budget : Loyers." in answer.answer
    assert len(answer.facts) == 4 and all(f.verified and f.sources == [1] for f in answer.facts)
    assert answer.citations[0].chunk_id == table.sources[0].chunk_id
    assert [s["step"] for s in answer.trace] == ["supervision", "tool", "analysis_selection", "tool", "verification"]
    assert "21 600 000" not in str(answer.trace)  # aucun montant dans le journal


def test_scanned_table_is_to_be_checked() -> None:
    table = budget_table()
    source = dataclasses.replace(table.sources[0], scanned=True)
    scanned = dataclasses.replace(table, sources=(source,))
    assert "numérisé" in ask(AnalysisModel(choice(ALL)), scanned).warnings[0]
    assert ask(AnalysisModel(choice(ALL)), table).warnings == []


def test_selected_lines_only() -> None:
    answer = ask(AnalysisModel(choice(SOME, "Transport et carburant")), budget_table())
    assert [f.text.split(" :")[0] for f in answer.facts] == ["Transport et carburant"]


def test_disagreement_with_the_document_is_a_warning() -> None:
    table = budget_table(HEADER + "| Transport | 18 000 000 | 21 600 000 | +3 600 000 | +12,0 % |")
    answer = ask(AnalysisModel(choice(ALL)), table)
    assert not answer.facts[0].verified
    assert "à confirmer" in answer.warnings[0] and "+20,0 %" in answer.warnings[0]


@pytest.mark.parametrize(
    ("selection", "reason"),
    [
        (choice(NONE), "not_in_tables"),
        (choice(SOME), "not_in_tables"),
        (choice(SOME, "Inventé"), "not_in_tables"),
        (choice(ALL, table=9), "not_in_tables"),
        ({}, "not_in_tables"),
        (LLMError("hors ligne"), "model_failure"),
    ],
)
def test_without_a_usable_selection_the_documentary_path_takes_over(selection, reason) -> None:
    model = AnalysisModel(selection)
    answer = ask(model, budget_table())
    assert model.answers == 1 and answer.citations[0].chunk_id == CA.chunk_id
    assert {"step": "analysis_handover", "reason": reason} in answer.trace


def test_no_table_hands_over_without_asking_the_model_to_choose() -> None:
    answer = ask(AnalysisModel(AssertionError("ne doit pas être appelé")))
    assert {"step": "analysis_handover", "reason": "no_budget_table"} in answer.trace


def test_user_without_analytics_permission_gets_a_documentary_answer() -> None:
    answer = ask(AnalysisModel(choice(ALL)), budget_table(), actor=ACTOR)
    assert answer.warnings[0] == ANALYSIS_DENIED_NOTICE
    assert answer.citations[0].chunk_id == CA.chunk_id


def test_budget_report_reuses_the_computed_variances() -> None:
    class ReportModel(AnalysisModel):
        def generate_json(self, system, user, schema, *, max_tokens=None) -> LLMResult:
            if schema is SUPERVISOR_SCHEMA:
                return LLMResult({"intention": "rapport"}, self.model_name, 1, 1, 0.01)
            return super().generate_json(system, user, schema, max_tokens=max_tokens)

    reader, model = FakeReader(budget_table()), ReportModel(choice(ALL))
    actor = dataclasses.replace(ANALYST, permissions=ANALYST.permissions | {Permission.REPORTS_CREATE.value})
    tools = ToolRegistry([ListBudgetTablesTool(reader), BudgetVarianceTool(reader)])
    draft = AssistantWorkflow(tools, model, reports=FakeReports()).answer(actor, "Rédige une note sur les écarts budgétaires")
    assert draft.status is AnswerStatus.AWAITING_VALIDATION and model.answers == 0
    assert "| Transport et carburant | 18 000 000 | 21 600 000 | +3 600 000 | +20,0 % | défavorable |" in draft.report["markdown"]


@pytest.mark.parametrize(("subject", "computed"), [
    ("les écarts budgétaires", True), ("le budget du trimestre", True),
    ("les causes des écarts budgétaires", False), ("la trésorerie", False), (None, False),
])
def test_only_figures_are_computed(subject: str | None, computed: bool) -> None:
    assert is_budget_report(subject) is computed
