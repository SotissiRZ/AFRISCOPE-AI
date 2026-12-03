"""Documents : import, suivi du traitement, consultation, suppression."""

import uuid
from datetime import datetime
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Form, Response, UploadFile, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from app.api.deps import CurrentActor, Db, Jobs
from app.database.models import Classification, Document
from app.ingestion.preview import PREVIEW_POLICY
from app.services.document_service import DocumentService

router = APIRouter(prefix="/documents", tags=["documents"])


class DocumentOut(BaseModel):
    id: uuid.UUID
    filename: str
    classification: str
    department_id: uuid.UUID | None
    status: str
    error: str | None
    size_bytes: int | None
    created_at: datetime


def _document(doc: Document) -> DocumentOut:
    return DocumentOut(
        id=doc.id,
        filename=doc.filename,
        classification=doc.classification.value,
        department_id=doc.department_id,
        status=doc.processing_status.value,
        error=doc.error_message,
        size_bytes=doc.size_bytes,
        created_at=doc.created_at,
    )


@router.get("")
def documents(actor: CurrentActor, db: Db) -> list[DocumentOut]:
    return [_document(d) for d in DocumentService(db).documents(actor)]


@router.post("", status_code=status.HTTP_202_ACCEPTED)
def upload(
    file: UploadFile,
    actor: CurrentActor,
    db: Db,
    jobs: Jobs,
    classification: Annotated[Classification, Form()] = Classification.INTERNAL,
    department_id: Annotated[uuid.UUID | None, Form()] = None,
) -> DocumentOut:
    service = DocumentService(db)
    # Un octet de plus que la limite suffit à la dépasser : le reste n'est pas chargé.
    data = file.file.read(service.max_bytes + 1)
    document = service.receive(
        actor, file.filename or "", data, department_id=department_id, classification=classification
    )
    jobs.index(document.id, actor.user_id)
    return _document(document)


@router.get("/{document_id}/file")
def open_document(document_id: uuid.UUID, actor: CurrentActor, db: Db, original: bool = False) -> Response:
    """PDF tel quel ; les autres formats en page de lecture, ou en téléchargement (`original`)."""
    service = DocumentService(db)
    document, data = service.open(actor, document_id)
    is_pdf = document.file_type == "pdf"
    if not is_pdf and not original:
        return HTMLResponse(service.preview(document, data), headers={"Content-Security-Policy": PREVIEW_POLICY})
    return Response(
        data,
        media_type="application/pdf" if is_pdf else "application/octet-stream",
        headers={
            "Content-Disposition": f"{'inline' if is_pdf else 'attachment'}; filename*=UTF-8''{quote(document.filename)}"
        },
    )


@router.post("/{document_id}/reindex", status_code=status.HTTP_202_ACCEPTED)
def reindex(document_id: uuid.UUID, actor: CurrentActor, db: Db, jobs: Jobs) -> None:
    DocumentService(db).prepare_reindex(actor, document_id)
    jobs.index(document_id, actor.user_id)


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete(document_id: uuid.UUID, actor: CurrentActor, db: Db) -> None:
    DocumentService(db).delete(actor, document_id)
