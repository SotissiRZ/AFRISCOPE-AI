import uuid

import pytest

from app.core.permissions import PermissionDenied, RoleName
from app.database.models import Classification, ProcessingStatus
from app.tools.finance_tools import BudgetReader, BudgetVarianceTool, ListBudgetTablesTool
from app.tools.registry import ToolRegistry, ToolStatus
from tests.factories import make_actor, make_chunk, make_department, make_document, make_org
from tests.test_calculation_tools import HEADER, TABLE

pytestmark = pytest.mark.db

LIST, COMPUTE = ListBudgetTablesTool.name, BudgetVarianceTool.name


def registry(session) -> ToolRegistry:
    reader = BudgetReader(session)
    return ToolRegistry([ListBudgetTablesTool(reader), BudgetVarianceTool(reader)])


def budget_document(session, org, department=None, content=TABLE, **kwargs):
    options = {"classification": Classification.CONFIDENTIAL, "processing_status": ProcessingStatus.INDEXED} | kwargs
    doc = make_document(session, org, department_id=department.id if department else None, **options)
    make_chunk(session, doc, 0, content, section_title="2. Budget", extra_metadata={"has_table": True})
    return doc


@pytest.fixture
def finance(db_session):
    org = make_org(db_session)
    return org, make_department(db_session, org)


def test_manager_computes_variances_of_the_department(db_session, finance) -> None:
    org, dept = finance
    budget_document(db_session, org, dept)
    actor, tools = make_actor(db_session, org, RoleName.DEPARTMENT_MANAGER, dept), registry(db_session)
    [table] = tools.call(actor, LIST, {}).output
    result = tools.call(actor, COMPUTE, {"tableau": table.id, "postes": ["Transport et carburant"]}).output
    assert [(line.label, line.variance) for line, _ in result.rows] == [("Transport et carburant", 3_600_000)]
    assert result.sources[0].section_title == "2. Budget"


def test_manager_does_not_see_other_departments_even_internal_documents(db_session, finance) -> None:
    org, dept = finance
    other = make_department(db_session, org, "Ventes")
    budget_document(db_session, org, other, classification=Classification.INTERNAL)
    tools = registry(db_session)
    assert tools.call(make_actor(db_session, org, RoleName.DEPARTMENT_MANAGER, dept), LIST, {}).output == []
    assert len(tools.call(make_actor(db_session, org, RoleName.EXECUTIVE), LIST, {}).output) == 1


@pytest.mark.parametrize("role", [RoleName.EMPLOYEE, RoleName.ORGANIZATION_ADMIN])
def test_analysis_requires_an_analytics_permission(db_session, finance, role) -> None:
    org, dept = finance
    budget_document(db_session, org, dept, classification=Classification.PUBLIC)
    actor, tools = make_actor(db_session, org, role, dept), registry(db_session)
    assert tools.call(actor, LIST, {}).status is ToolStatus.DENIED
    # Les droits passent avant la validation des arguments.
    assert tools.call(actor, COMPUTE, {"inconnu": 1}).status is ToolStatus.DENIED
    with pytest.raises(PermissionDenied):  # défense en profondeur : la lecture refuse aussi
        BudgetReader(db_session).tables(actor)


def test_organizations_are_isolated(db_session, finance) -> None:
    org, dept = finance
    budget_document(db_session, org, dept)
    owner = make_actor(db_session, org, RoleName.EXECUTIVE)
    outsider = make_actor(db_session, make_org(db_session, "Autre"), RoleName.EXECUTIVE)
    tools = registry(db_session)
    [table] = tools.call(owner, LIST, {}).output
    assert tools.call(outsider, LIST, {}).output == []
    assert tools.call(outsider, COMPUTE, {"tableau": table.id}).output is None  # identifiant deviné


def test_unindexed_documents_are_ignored(db_session, finance) -> None:
    org, dept = finance
    budget_document(db_session, org, dept, processing_status=ProcessingStatus.ERROR)
    assert BudgetReader(db_session).tables(make_actor(db_session, org, RoleName.EXECUTIVE)) == []


def test_table_split_across_passages_is_rebuilt(db_session, finance) -> None:
    org, dept = finance
    doc = budget_document(db_session, org, dept)
    second = make_chunk(db_session, doc, 1, HEADER + "| Énergie | 100 | 120 | +20 | +20,0 % |",
                        section_title="2. Budget", extra_metadata={"has_table": True})
    [table] = BudgetReader(db_session).tables(make_actor(db_session, org, RoleName.EXECUTIVE))
    line, rank = table.rows[-1]
    assert (line.label, len(table.rows)) == ("Énergie", 5)
    assert table.sources[rank].chunk_id == second.id


def test_unknown_line_gives_no_result(db_session, finance) -> None:
    org, dept = finance
    budget_document(db_session, org, dept)
    actor, tools = make_actor(db_session, org, RoleName.EXECUTIVE), registry(db_session)
    [table] = tools.call(actor, LIST, {}).output
    assert tools.call(actor, COMPUTE, {"tableau": table.id, "postes": ["Loyers", "Marketing"]}).output is None
    assert tools.call(actor, COMPUTE, {"tableau": str(uuid.uuid4())}).output is None
