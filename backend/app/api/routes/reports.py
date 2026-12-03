"""Rapports : brouillons à valider, décisions et lecture."""

import uuid
from datetime import datetime
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, Response, status
from pydantic import BaseModel, Field

from app.agents.workflow import MAX_COMMENT_CHARS
from app.api.deps import Chat, CurrentActor, CurrentIdentity, Db
from app.core.config import get_settings
from app.database.models import Report
from app.services.report_export import EXPORTS
from app.services.report_service import ReportService
from app.services.storage import LocalFileStorage

router = APIRouter(prefix="/reports", tags=["rapports"])


class PendingReport(BaseModel):
    execution_id: uuid.UUID
    title: str
    markdown: str
    unverified_facts: int
    created_at: datetime


class Decision(BaseModel):
    approve: bool
    comment: str | None = Field(default=None, max_length=MAX_COMMENT_CHARS)


class ReportOut(BaseModel):
    id: uuid.UUID
    title: str | None
    status: str
    comment: str | None
    validated_at: datetime | None


class ReportContent(ReportOut):
    markdown: str


def _service(db: Db) -> ReportService:
    return ReportService(db, LocalFileStorage(get_settings().reports_dir))


def _report(report: Report) -> dict:
    return {"id": report.id, "title": report.title, "status": report.status.value,
            "comment": report.validation_comment, "validated_at": report.validated_at}


@router.get("")
def reports(actor: CurrentActor, db: Db) -> list[ReportOut]:
    return [ReportOut(**_report(r)) for r in _service(db).reports(actor)]


@router.get("/pending")
def pending(actor: CurrentActor, chat: Chat) -> list[PendingReport]:
    return [
        PendingReport(execution_id=execution.id, title=draft.title, markdown=draft.markdown,
                      unverified_facts=draft.unverified_facts, created_at=execution.created_at)
        for execution, draft in chat.pending_reports(actor)
    ]


@router.post("/pending/{execution_id}", status_code=status.HTTP_204_NO_CONTENT)
def decide(execution_id: uuid.UUID, body: Decision, actor: CurrentActor, chat: Chat) -> None:
    chat.decide_report(actor, execution_id, approve=body.approve, comment=body.comment)


@router.get("/{report_id}")
def report(report_id: uuid.UUID, actor: CurrentActor, db: Db) -> ReportContent:
    found, markdown = _service(db).read(actor, report_id)
    return ReportContent(**_report(found), markdown=markdown)


@router.get("/{report_id}/export")
def export(
    report_id: uuid.UUID, format: Literal["docx", "xlsx"], actor: CurrentActor, identity: CurrentIdentity, db: Db
) -> Response:
    found, markdown = _service(db).export(actor, report_id, format)
    build, media_type = EXPORTS[format]
    company = identity.organization
    data = build(
        markdown,
        header=", ".join(filter(None, [company.name, company.country])),
        footer=f"Rapport validé le {found.validated_at.astimezone():%d/%m/%Y}, généré par AfriScope",
    )
    name = quote(f"{found.title or 'Rapport'}.{format}", safe="")
    return Response(data, media_type=media_type, headers={"Content-Disposition": f"attachment; filename*=UTF-8''{name}"})
