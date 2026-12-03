"""Connexions aux bases de données de l'entreprise (administrateur)."""

import uuid

from fastapi import APIRouter, status
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy.orm import Session

from app.api.deps import CurrentActor, Db, Jobs
from app.database.models import Classification
from app.services.document_service import DocumentService
from app.services.source_service import SourceKind, SourceService

router = APIRouter(prefix="/sources", tags=["sources de données"])


class SourceIn(BaseModel):
    kind: SourceKind
    # Nom ou adresse, avec une instance SQL Server éventuelle : « SERVEUR\SAGE100 ».
    host: str = Field(max_length=200, pattern=r"^[A-Za-z0-9._-]+(\\[A-Za-z0-9_$-]+)?$")
    port: int | None = Field(default=None, ge=1, le=65535)
    database: str = Field(min_length=1, max_length=128, pattern=r"^[^=:;/\\]+$")
    username: str = Field(min_length=1, max_length=128)
    password: SecretStr = Field(max_length=256)


class SourceOut(BaseModel):
    id: uuid.UUID
    kind: str
    host: str
    database: str
    username: str
    tables: list[str]  # déjà importées


class TableIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    classification: Classification = Classification.CONFIDENTIAL
    department_id: uuid.UUID | None = None


class Synchronized(BaseModel):
    changed: bool


def _service(db: Session) -> SourceService:
    return SourceService(db, DocumentService(db))


@router.get("")
def sources(actor: CurrentActor, db: Db) -> list[SourceOut]:
    return [
        SourceOut(id=s.id, kind=s.kind, host=s.host, database=s.database, username=s.username, tables=sorted(s.tables))
        for s in _service(db).sources(actor)
    ]


@router.post("", status_code=status.HTTP_201_CREATED)
def create(body: SourceIn, actor: CurrentActor, db: Db) -> None:
    _service(db).create(
        actor, body.kind, body.host, body.port, body.database, body.username, body.password.get_secret_value()
    )


@router.delete("/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete(source_id: uuid.UUID, actor: CurrentActor, db: Db) -> None:
    _service(db).delete(actor, source_id)


@router.get("/{source_id}/tables")
def tables(source_id: uuid.UUID, actor: CurrentActor, db: Db) -> list[str]:
    return _service(db).tables(actor, source_id)


@router.post("/{source_id}/tables", status_code=status.HTTP_202_ACCEPTED)
def synchronize(source_id: uuid.UUID, body: TableIn, actor: CurrentActor, db: Db, jobs: Jobs) -> Synchronized:
    """Importe une table ou actualise son contenu."""
    document = _service(db).synchronize(
        actor, source_id, body.name, classification=body.classification, department_id=body.department_id
    )
    if document is not None:
        jobs.index(document.id, actor.user_id)
    return Synchronized(changed=document is not None)
