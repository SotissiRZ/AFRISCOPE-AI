"""Rapports soumis à validation humaine (cahier des charges 6.3 et 6.5).

Règles appliquées à la décision, quel que soit le chemin qui y mène :
- le validateur a la permission `reports:validate` et appartient à l'organisation ;
- il a lui-même accès à toutes les sources citées : un brouillon fondé sur un document
  confidentiel n'est pas montré à quelqu'un qui ne peut pas lire ce document ;
- un rapport validé est écrit dans le stockage ; un rapport rejeté ne l'est pas, mais la
  décision, son auteur et son commentaire sont conservés ;
- chaque décision est inscrite au journal d'audit.
"""

import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents.reporting_agent import REPORT_TYPE, ReportDraft
from app.core.access import access_clause
from app.core.permissions import Actor, Permission, PermissionDenied, has_permission
from app.database.models import Document, DocumentChunk, Report, ReportStatus
from app.services import audit
from app.services.storage import LocalFileStorage

MAX_COMMENT_CHARS = 2000


class ReportNotFound(Exception):
    """Rapport absent, rejeté ou hors des habilitations de l'acteur."""


class ReportService:
    def __init__(self, session: Session, storage: LocalFileStorage) -> None:
        self.session = session
        self.storage = storage

    def check_validator(self, validator: Actor, organization_id: uuid.UUID, draft: ReportDraft) -> None:
        """Lève PermissionDenied si `validator` ne peut pas voir ni décider ce brouillon."""
        validator.require(Permission.REPORTS_VALIDATE)
        if validator.organization_id != organization_id:
            raise PermissionDenied("Rapport introuvable.")
        chunk_ids = {uuid.UUID(c["chunk_id"]) for c in draft.citations}
        if chunk_ids:
            visible = self.session.scalar(
                select(func.count())
                .select_from(DocumentChunk)
                .where(DocumentChunk.id.in_(chunk_ids), access_clause(validator, DocumentChunk))
            )
            if visible != len(chunk_ids):
                raise PermissionDenied("Vous n'avez pas accès à toutes les sources de ce rapport.")

    # --- Consultation ---------------------------------------------------------

    def reports(self, actor: Actor) -> list[Report]:
        """Rapports demandés par l'acteur, et tous ceux de l'organisation s'il peut valider.
        Toujours limités à ceux dont il peut lire toutes les sources."""
        query = select(Report).where(Report.organization_id == actor.organization_id)
        if not has_permission(actor.permissions, Permission.REPORTS_VALIDATE):
            query = query.where(Report.created_by == actor.user_id)
        readable = set(self.session.scalars(select(Document.id).where(access_clause(actor, Document))))
        return [
            report
            for report in self.session.scalars(query.order_by(Report.created_at.desc()))
            if {uuid.UUID(c["document_id"]) for c in report.citations} <= readable
        ]

    def read(self, actor: Actor, report_id: uuid.UUID) -> tuple[Report, str]:
        report = next((r for r in self.reports(actor) if r.id == report_id and r.storage_path), None)
        if report is None:
            raise ReportNotFound("Rapport introuvable.")
        return report, self.storage.read(report.storage_path).decode("utf-8")

    def export(self, actor: Actor, report_id: uuid.UUID, file_format: str) -> tuple[Report, str]:
        """Lecture en vue d'un téléchargement : le contenu sort de la plateforme, c'est journalisé."""
        report, markdown = self.read(actor, report_id)
        audit.record(
            self.session, actor, "report.exported",
            resource_type="report", resource_id=report.id, details={"format": file_format},
        )
        self.session.commit()
        return report, markdown

    # --- Décision ---------------------------------------------------------------

    def record_decision(
        self,
        *,
        organization_id: uuid.UUID,
        requested_by: uuid.UUID,
        validator: Actor,
        draft: ReportDraft,
        approved: bool,
        comment: str | None = None,
    ) -> Report:
        self.check_validator(validator, organization_id, draft)
        comment = (comment or "").strip() or None
        if comment and len(comment) > MAX_COMMENT_CHARS:
            raise ValueError(f"Le commentaire dépasse {MAX_COMMENT_CHARS} caractères.")

        report = Report(
            id=uuid.uuid4(),
            organization_id=organization_id,
            created_by=requested_by,
            report_type=REPORT_TYPE,
            title=draft.title,
            status=ReportStatus.VALIDATED if approved else ReportStatus.REJECTED,
            citations=draft.citations,
            validated_by=validator.user_id,
            validated_at=datetime.now(UTC),
            validation_comment=comment,
        )
        self.session.add(report)
        self.session.flush()  # contraintes vérifiées avant d'écrire le fichier
        if approved:
            report.storage_path = self.storage.save(
                organization_id, report.id, "md", draft.markdown.encode("utf-8")
            )
        audit.record(
            self.session,
            validator,
            "report.validated" if approved else "report.rejected",
            resource_type="report",
            resource_id=report.id,
            details={
                "requested_by": str(requested_by),
                "citations": len(draft.citations),
                "unverified_facts": draft.unverified_facts,
                "with_comment": comment is not None,
            },
        )
        return report
