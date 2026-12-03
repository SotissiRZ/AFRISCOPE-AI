"""État des services locaux et journal d'audit de l'organisation."""

import uuid
from datetime import datetime

import httpx
from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import and_, select

from app.api.deps import CurrentActor, Db
from app.core.config import get_settings
from app.core.permissions import Permission
from app.database.models import AuditLog, User

router = APIRouter(tags=["système"])

MAX_AUDIT_ENTRIES = 300


class Status(BaseModel):
    model: str
    model_ready: bool


@router.get("/status")
def service_status(actor: CurrentActor) -> Status:
    """Le modèle de langage local répond-il ? La base, elle, vient de répondre."""
    settings = get_settings()
    try:
        tags = httpx.get(f"{settings.ollama_url.rstrip('/')}/api/tags", timeout=2).raise_for_status().json()
        ready = any(model["name"] == settings.llm_model for model in tags["models"])
    except (httpx.HTTPError, ValueError, KeyError):
        ready = False
    return Status(model=settings.llm_model, model_ready=ready)


class AuditEntry(BaseModel):
    id: uuid.UUID
    action: str
    email: str | None  # absent si le compte a été supprimé
    timestamp: datetime


@router.get("/audit")
def audit_log(actor: CurrentActor, db: Db) -> list[AuditEntry]:
    actor.require(Permission.AUDIT_READ)
    rows = db.execute(
        select(AuditLog, User.email)
        .outerjoin(User, and_(User.id == AuditLog.user_id, User.organization_id == AuditLog.organization_id))
        .where(AuditLog.organization_id == actor.organization_id)
        .order_by(AuditLog.timestamp.desc())
        .limit(MAX_AUDIT_ENTRIES)
    )
    return [AuditEntry(id=e.id, action=e.action, email=email, timestamp=e.timestamp) for e, email in rows]
