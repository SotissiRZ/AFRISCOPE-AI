"""Matrice d'accès par rôle et classification (nécessite PostgreSQL)."""

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.access import access_clause
from app.core.permissions import PermissionDenied, RoleName
from app.database.models import Classification, DocumentChunk
from tests.factories import make_actor, make_chunk, make_department, make_document, make_org

pytestmark = pytest.mark.db

C = Classification


@pytest.fixture
def world(db_session: Session):
    """Une organisation, deux départements, un passage par (classification, département)."""
    org = make_org(db_session, "Org A")
    finance, hr = make_department(db_session, org, "Finance"), make_department(db_session, org, "RH")
    for dept in (finance, hr):
        for level in C:
            doc = make_document(db_session, org, classification=level, department_id=dept.id)
            make_chunk(db_session, doc, 0, f"{level.value}/{dept.name}")
    # Passage d'une autre organisation, public : ne doit jamais apparaître.
    other = make_document(db_session, make_org(db_session, "Org B"), classification=C.PUBLIC)
    make_chunk(db_session, other, 0, "public/Org B")
    return org, finance, hr


def visible(session: Session, actor) -> set[str]:
    return set(session.scalars(select(DocumentChunk.content).where(access_clause(actor, DocumentChunk))))


BASE = {"public/Finance", "internal/Finance", "public/RH", "internal/RH"}


@pytest.mark.parametrize(
    ("role", "expected_extra"),
    [
        (RoleName.EMPLOYEE, set()),
        (RoleName.DEPARTMENT_MANAGER, {"confidential/Finance"}),
        (RoleName.ORGANIZATION_ADMIN, {"confidential/Finance", "confidential/RH"}),
        (
            RoleName.EXECUTIVE,
            {"confidential/Finance", "confidential/RH", "restricted/Finance", "restricted/RH"},
        ),
    ],
)
def test_access_matrix(db_session: Session, world, role: RoleName, expected_extra: set[str]) -> None:
    org, finance, _ = world
    actor = make_actor(db_session, org, role, finance)
    assert visible(db_session, actor) == BASE | expected_extra


def test_department_manager_without_department_sees_no_confidential(db_session, world) -> None:
    org, _, _ = world
    actor = make_actor(db_session, org, RoleName.DEPARTMENT_MANAGER, department=None)
    assert visible(db_session, actor) == BASE


def test_platform_admin_cannot_read_any_document(db_session, world) -> None:
    org, _, _ = world
    actor = make_actor(db_session, org, RoleName.PLATFORM_ADMIN)
    with pytest.raises(PermissionDenied):
        access_clause(actor, DocumentChunk)
