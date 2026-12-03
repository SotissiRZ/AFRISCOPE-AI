"""Décision humaine sur un rapport (nécessite PostgreSQL)."""

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.reporting_agent import ReportDraft
from app.core.permissions import PermissionDenied, RoleName
from app.database.models import AuditLog, Classification, ReportStatus
from app.services.report_service import ReportService
from app.services.storage import LocalFileStorage
from tests.factories import make_actor, make_chunk, make_department, make_document, make_org

pytestmark = pytest.mark.db


def draft_citing(*chunks) -> ReportDraft:
    return ReportDraft(
        title="Trésorerie du trimestre",
        markdown="# Trésorerie du trimestre\n\nSolde : 38 400 000 FCFA [S1]\n",
        citations=[{"number": i, "chunk_id": str(c.id)} for i, c in enumerate(chunks, start=1)],
    )


@pytest.fixture
def setup(db_session: Session, tmp_path):
    org = make_org(db_session)
    finance = make_department(db_session, org, "Finance")
    doc = make_document(db_session, org, classification=Classification.INTERNAL)
    chunk = make_chunk(db_session, doc, 0, "Solde de trésorerie : 38 400 000 FCFA.")
    requester = make_actor(db_session, org, RoleName.DEPARTMENT_MANAGER, finance)
    validator = make_actor(db_session, org, RoleName.EXECUTIVE)
    service = ReportService(db_session, LocalFileStorage(tmp_path))
    return org, finance, chunk, requester, validator, service, tmp_path


def test_approved_report_is_stored_and_audited(db_session: Session, setup) -> None:
    org, _, chunk, requester, validator, service, root = setup
    report = service.record_decision(
        organization_id=org.id, requested_by=requester.user_id, validator=validator,
        draft=draft_citing(chunk), approved=True, comment="  RAS  ",
    )
    assert report.status is ReportStatus.VALIDATED
    assert report.validated_by == validator.user_id and report.validated_at is not None
    assert report.validation_comment == "RAS"
    assert (root / report.storage_path).read_text(encoding="utf-8").startswith("# Trésorerie du trimestre")
    assert report.citations[0]["chunk_id"] == str(chunk.id)
    action = db_session.scalars(select(AuditLog.action).where(AuditLog.resource_id == str(report.id))).one()
    assert action == "report.validated"


def test_rejected_report_keeps_the_decision_but_no_file(db_session: Session, setup) -> None:
    org, _, chunk, requester, validator, service, root = setup
    report = service.record_decision(
        organization_id=org.id, requested_by=requester.user_id, validator=validator,
        draft=draft_citing(chunk), approved=False, comment="Chiffres à recouper avec la banque.",
    )
    assert report.status is ReportStatus.REJECTED
    assert report.storage_path is None and not any(root.iterdir())
    assert report.validation_comment == "Chiffres à recouper avec la banque."


def test_validator_needs_the_validation_permission(db_session: Session, setup) -> None:
    org, _, chunk, requester, _, service, _ = setup
    employee = make_actor(db_session, org, RoleName.EMPLOYEE)
    with pytest.raises(PermissionDenied):
        service.record_decision(organization_id=org.id, requested_by=requester.user_id,
                                validator=employee, draft=draft_citing(chunk), approved=True)


def test_validator_from_another_organization_is_refused(db_session: Session, setup) -> None:
    org, _, chunk, requester, _, service, _ = setup
    outsider = make_actor(db_session, make_org(db_session, "Autre"), RoleName.EXECUTIVE)
    with pytest.raises(PermissionDenied):
        service.record_decision(organization_id=org.id, requested_by=requester.user_id,
                                validator=outsider, draft=draft_citing(chunk), approved=True)


def test_validator_must_see_every_cited_source(db_session: Session, setup) -> None:
    org, finance, chunk, requester, _, service, _ = setup
    secret_doc = make_document(db_session, org, classification=Classification.CONFIDENTIAL, department_id=finance.id)
    secret = make_chunk(db_session, secret_doc, 0, "Plan de restructuration confidentiel.")
    # Responsable d'un autre département : valide des rapports, mais ne lit pas ce document.
    other_manager = make_actor(db_session, org, RoleName.DEPARTMENT_MANAGER, make_department(db_session, org, "RH"))
    with pytest.raises(PermissionDenied, match="toutes les sources"):
        service.check_validator(other_manager, org.id, draft_citing(chunk, secret))
    # Le responsable Finance, lui, y a accès.
    service.check_validator(requester, org.id, draft_citing(chunk, secret))


def test_comment_length_is_bounded(db_session: Session, setup) -> None:
    org, _, chunk, requester, validator, service, _ = setup
    with pytest.raises(ValueError):
        service.record_decision(organization_id=org.id, requested_by=requester.user_id, validator=validator,
                                draft=draft_citing(chunk), approved=False, comment="x" * 2001)
