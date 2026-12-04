"""Pipeline d'ingestion de bout en bout (nécessite PostgreSQL)."""

from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.permissions import PermissionDenied, RoleName
from app.database.models import (
    AuditLog,
    Classification,
    Document,
    DocumentChunk,
    ProcessingStatus,
)
from app.ingestion.errors import UnsupportedFileError
from app.ingestion.extractor import ExtractedDocument, is_ocr
from app.services.document_service import (
    GENERIC_ERROR,
    DocumentNotFound,
    DocumentService,
    DuplicateDocumentError,
)
from app.rag.embeddings import HashingEmbedder
from app.services.storage import LocalFileStorage
from scripts.pdf_builder import PdfBuilder, scanned_pdf
from tests.factories import make_actor, make_department, make_org

pytestmark = pytest.mark.db


@pytest.fixture(scope="module")
def report_pdf() -> bytes:
    builder = PdfBuilder(header="Kora Negoce SARL - Document fictif")
    builder.heading("Rapport financier T1 2026", 1)
    builder.paragraph("Le chiffre d'affaires du trimestre progresse de 8 %. " * 15)
    builder.heading("1. Budget et réalisation", 2)
    builder.paragraph("Les achats dépassent le budget en raison du carburant.")
    builder.page_break().heading("2. Trésorerie", 2)
    builder.paragraph("La trésorerie couvre deux mois de charges fixes. " * 10)
    builder.page_break().heading("3. Risques", 2).paragraph("Retards de paiement clients.")
    return builder.build()


@pytest.fixture
def storage(tmp_path: Path) -> LocalFileStorage:
    return LocalFileStorage(tmp_path)


@pytest.fixture
def service(db_session: Session, storage: LocalFileStorage) -> DocumentService:
    return DocumentService(db_session, storage, embedder=HashingEmbedder())


def count(session: Session, model, *where) -> int:
    return session.scalar(select(func.count()).select_from(model).where(*where))


def actions(session: Session, document_id) -> list[str]:
    return list(
        session.scalars(
            select(AuditLog.action)
            .where(AuditLog.resource_id == str(document_id))
            .order_by(AuditLog.timestamp, AuditLog.action)
        )
    )


# --- Import nominal ------------------------------------------------------------


def test_ingest_indexes_chunks_with_metadata(
    db_session: Session, service: DocumentService, storage: LocalFileStorage, report_pdf: bytes
) -> None:
    org = make_org(db_session)
    finance = make_department(db_session, org)
    actor = make_actor(db_session, org)

    result = service.ingest(
        actor,
        "rapport-t1.pdf",
        report_pdf,
        department_id=finance.id,
        classification=Classification.CONFIDENTIAL,
    )

    doc = result.document
    assert result.status is ProcessingStatus.INDEXED
    assert (result.page_count, result.pages_without_text) == (3, [])
    assert doc.filename == "rapport-t1.pdf" and doc.uploaded_by == actor.user_id
    assert storage.read(doc.storage_path) == report_pdf

    chunks = db_session.scalars(
        select(DocumentChunk).where(DocumentChunk.document_id == doc.id).order_by(DocumentChunk.chunk_index)
    ).all()
    assert len(chunks) == result.chunk_count > 0
    assert {c.organization_id for c in chunks} == {org.id}
    assert {c.department_id for c in chunks} == {finance.id}
    assert {c.classification for c in chunks} == {Classification.CONFIDENTIAL}
    assert {c.page_number for c in chunks} == {1, 2, 3}
    assert not any("Kora Negoce" in c.content for c in chunks)  # en-tête retiré
    risk = next(c for c in chunks if c.section_title == "3. Risques")
    assert risk.extra_metadata["section_path"] == ["Rapport financier T1 2026", "3. Risques"]
    assert risk.extra_metadata["chunker"] and risk.extra_metadata["extractor"].startswith("pymupdf")
    assert all(c.embedding is not None and len(c.embedding) == 768 for c in chunks)
    assert {c.embedding_model for c in chunks} == {HashingEmbedder.model_name}
    assert actions(db_session, doc.id) == ["document.uploaded", "document.indexed"]


def test_duplicate_file_is_refused(db_session, service, report_pdf) -> None:
    actor = make_actor(db_session, make_org(db_session))
    first = service.ingest(actor, "a.pdf", report_pdf)
    with pytest.raises(DuplicateDocumentError) as exc:
        service.ingest(actor, "copie.pdf", report_pdf)
    assert exc.value.existing_id == first.document.id


def test_same_file_can_be_imported_by_another_organization(db_session, service, report_pdf) -> None:
    for name in ("Org A", "Org B"):
        actor = make_actor(db_session, make_org(db_session, name))
        assert service.ingest(actor, "a.pdf", report_pdf).status is ProcessingStatus.INDEXED


# --- Refus et échecs -------------------------------------------------------------


def test_employee_cannot_upload(db_session, service, report_pdf) -> None:
    org = make_org(db_session)
    employee = make_actor(db_session, org, RoleName.EMPLOYEE)
    with pytest.raises(PermissionDenied):
        service.ingest(employee, "a.pdf", report_pdf)
    assert count(db_session, Document, Document.organization_id == org.id) == 0


def test_department_manager_is_limited_to_own_department(db_session, service, report_pdf) -> None:
    org = make_org(db_session)
    finance, hr = make_department(db_session, org, "Finance"), make_department(db_session, org, "RH")
    manager = make_actor(db_session, org, RoleName.DEPARTMENT_MANAGER, finance)

    with pytest.raises(PermissionDenied):
        service.ingest(manager, "a.pdf", report_pdf, department_id=hr.id)
    result = service.ingest(manager, "a.pdf", report_pdf)
    assert result.document.department_id == finance.id


def test_cannot_target_department_of_another_organization(db_session, service, report_pdf) -> None:
    other_dept = make_department(db_session, make_org(db_session, "Org B"))
    actor = make_actor(db_session, make_org(db_session, "Org A"))
    with pytest.raises(PermissionDenied):
        service.ingest(actor, "a.pdf", report_pdf, department_id=other_dept.id)


def test_invalid_file_creates_nothing_but_is_audited(db_session, service) -> None:
    org = make_org(db_session)
    actor = make_actor(db_session, org)
    with pytest.raises(UnsupportedFileError):
        service.ingest(actor, "virus.pdf", b"MZ\x90\x00 pas un pdf")
    assert count(db_session, Document, Document.organization_id == org.id) == 0
    assert count(db_session, AuditLog, AuditLog.organization_id == org.id, AuditLog.action == "document.rejected") == 1


def test_pdf_without_text_is_marked_as_error(db_session, service) -> None:
    actor = make_actor(db_session, make_org(db_session))
    blank = PdfBuilder(page_numbers=False).blank_page().blank_page().build()

    result = service.ingest(actor, "vide.pdf", blank)

    assert result.status is ProcessingStatus.ERROR
    assert result.document.error_message == "Aucun texte lisible dans ce PDF."
    assert count(db_session, DocumentChunk, DocumentChunk.document_id == result.document.id) == 0
    assert actions(db_session, result.document.id)[-1] == "document.failed"


def test_scanned_pdf_is_read_and_marked(db_session, service) -> None:
    actor = make_actor(db_session, make_org(db_session))
    pdf = PdfBuilder().paragraph("Le solde de trésorerie est de 38 400 000 FCFA.").build()

    result = service.ingest(actor, "scan.pdf", scanned_pdf(pdf))

    assert result.status is ProcessingStatus.INDEXED
    [chunk] = db_session.scalars(select(DocumentChunk).where(DocumentChunk.document_id == result.document.id))
    assert "38 400 000 FCFA" in chunk.content
    assert is_ocr(chunk.extra_metadata["extractor"])


def test_unexpected_failure_hides_internal_details(db_session, storage, report_pdf) -> None:
    class BrokenExtractor:
        version = "broken"

        def extract(self, data: bytes) -> ExtractedDocument:
            raise RuntimeError("C:\\chemin\\interne\\secret")

    actor = make_actor(db_session, make_org(db_session))
    result = DocumentService(
        db_session, storage, extractor=BrokenExtractor(), embedder=HashingEmbedder()
    ).ingest(
        actor, "a.pdf", report_pdf
    )
    assert result.status is ProcessingStatus.ERROR
    assert result.document.error_message == GENERIC_ERROR


# --- Réindexation et suppression ---------------------------------------------------


def test_reindex_replaces_chunks_without_duplicates(db_session, service, report_pdf) -> None:
    actor = make_actor(db_session, make_org(db_session))
    first = service.ingest(actor, "a.pdf", report_pdf)

    second = service.reindex(actor, first.document.id)

    assert second.status is ProcessingStatus.INDEXED
    assert count(db_session, DocumentChunk, DocumentChunk.document_id == first.document.id) == first.chunk_count


def test_delete_removes_document_chunks_and_file(db_session, service, storage, report_pdf) -> None:
    actor = make_actor(db_session, make_org(db_session))
    doc = service.ingest(actor, "a.pdf", report_pdf).document
    path = doc.storage_path

    service.delete(actor, doc.id)

    assert count(db_session, Document, Document.id == doc.id) == 0
    assert count(db_session, DocumentChunk, DocumentChunk.document_id == doc.id) == 0
    assert not storage.exists(path)
    assert "document.deleted" in actions(db_session, doc.id)


def test_other_organization_cannot_reach_document(db_session, service, report_pdf) -> None:
    owner = make_actor(db_session, make_org(db_session, "Org A"))
    intruder = make_actor(db_session, make_org(db_session, "Org B"))
    doc = service.ingest(owner, "a.pdf", report_pdf).document

    with pytest.raises(DocumentNotFound):
        service.reindex(intruder, doc.id)
    with pytest.raises(DocumentNotFound):
        service.delete(intruder, doc.id)
    assert count(db_session, Document, Document.id == doc.id) == 1
